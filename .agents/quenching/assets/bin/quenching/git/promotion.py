"""`cq git promotion-branch` — the branch a selective promotion opens its PR from (spec 2696).

Cuts `--name` from `<remote>/<releaseBranch>` and copies, with `cherry-pick -x`, the pending commits
of the chosen specs in the order they entered the integration branch (the inventory's order, never
the order they were typed in: a wrong order makes a false conflict). It never fetches and never
pushes: the caller fetches `<remote>` first and pushes through `cq git push`.

Generated files (`shared.git.generated`, globs) and their command (`shared.git.regenerate`, run
without a shell at the repository root, with a timeout): on a conflict touching only generated
files the branch's own version stays, and every copy that touches a generated file is regenerated,
the result entering that same commit. Those commits — the one that concludes a picked conflict and
the amend of a regeneration — run with the repository's hooks on; a hook that refuses stops the run
(`git-promotion-hook-refused`) with its output, the branch as it stands.

After a refused amend, `--resume` takes the fix staged in files of that commit.

A conflict on a source file stops the run (`git-promotion-conflict`) with the files and the original
commit's diff; the person promoting resolves it — the primary prevails, so a hotfix already there is
kept — stages it and reruns with `--resume`, which skips what the branch's trailers show applied.

Exit 0 ok · 2 refusal or a stop the caller resolves."""
from __future__ import annotations

import fnmatch
import os
import shlex
import subprocess

from quenching.common.config import GitFlowRefusal, declared_generated, load_config, resolve_promotion
from quenching.common.output import OK, REFUSAL, emit, emit_err
from quenching.git.inventory import TRAILER_RE, InventoryRefusal, build_inventory

REGENERATE_TIMEOUT_S = 900
DIFF_LIMIT = 20000


class PromotionStop(Exception):
    def __init__(self, err: dict) -> None:
        super().__init__(err["message"])
        self.err = err


def _stop(code: str, message: str, **extra) -> PromotionStop:
    return PromotionStop({"code": code, "exit": REFUSAL, "message": message, **extra})


def _run(repo: str, *argv: str, input_text: str | None = None) -> subprocess.CompletedProcess:
    """One git command with no timeout of its own: a commit runs the repository's hooks."""
    return subprocess.run(["git", *argv], cwd=repo, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", input=input_text)


def _out(repo: str, *argv: str) -> str:
    proc = _run(repo, *argv)
    return proc.stdout if proc.returncode == 0 else ""


def _git_path(repo: str, name: str) -> str:
    path = _out(repo, "rev-parse", "--git-path", name).strip()
    return path if os.path.isabs(path) else os.path.join(repo, path)


def _picking(repo: str) -> str | None:
    """The sha `CHERRY_PICK_HEAD` names while a pick is in progress, else None."""
    if not os.path.exists(_git_path(repo, "CHERRY_PICK_HEAD")):
        return None
    return _out(repo, "rev-parse", "CHERRY_PICK_HEAD").strip() or None


def _paths(repo: str, *argv: str) -> list[str]:
    """A git path list read with `-z`: git quotes and escapes a non-ASCII name otherwise."""
    return [p for p in (chunk.lstrip("\n") for chunk in _out(repo, *argv).split("\0")) if p]


def _status(repo: str, untracked: str) -> list[tuple[str, str]]:
    """`(XY, path)` of every entry of `git status`."""
    return [(entry[:2], entry[3:]) for entry in _paths(
        repo, "status", "--porcelain", "-z", "--no-renames", f"--untracked-files={untracked}")]


def _dirty(repo: str) -> list[str]:
    return [path for _, path in _status(repo, "no")]


def _unmerged(repo: str) -> list[str]:
    return _paths(repo, "diff", "--name-only", "-z", "--diff-filter=U")


def _resumable(repo: str, source: str, globs: list[str]) -> bool:
    """What a refused amend may leave for `--resume`: generated files, and changes to the files of
    the commit in progress that are wholly staged."""
    mine = set(_touched(repo, "HEAD")) | set(_touched(repo, source))
    return (all(is_generated(path, globs) or (xy[1] == " " and path in mine)
                for xy, path in _status(repo, "no"))
            and not any(xy == "??" and path in mine and not is_generated(path, globs)
                        for xy, path in _status(repo, "all")))


def is_generated(path: str, globs: list[str]) -> bool:
    for glob in globs:
        if fnmatch.fnmatchcase(path, glob):
            return True
        if glob.endswith("/**") and (path == glob[:-3] or path.startswith(glob[:-2])):
            return True
    return False


def _touched(repo: str, sha: str) -> list[str]:
    return _paths(repo, "show", "--no-renames", "--name-only", "-z", "--format=", sha)


def _applied_sources(repo: str, base: str) -> set[str]:
    """The integration shas the promotion branch already carries, by trailer."""
    return set(TRAILER_RE.findall(_out(repo, "log", "--format=%B", f"{base}..HEAD")))


def _regenerate(repo: str, command: str | None, globs: list[str]) -> None:
    """Run the declared command and stage what it changed among the generated files.
    A failure raises `git-promotion-regenerate-failed`."""
    if command:
        try:
            proc = subprocess.run(shlex.split(command), cwd=repo, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace",
                                  timeout=REGENERATE_TIMEOUT_S)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise _stop("git-promotion-regenerate-failed",
                        f"shared.git.regenerate could not run: {exc}", command=command)
        if proc.returncode != 0:
            raise _stop("git-promotion-regenerate-failed",
                        f"shared.git.regenerate exited {proc.returncode}", command=command,
                        output=(proc.stdout + proc.stderr)[-DIFF_LIMIT:])
    if globs:
        picked = [p for _, p in _status(repo, "all") if is_generated(p, globs)]
        if picked:
            _run(repo, "add", "-A", "--", *picked)


def _message(repo: str, source: str) -> str:
    """The pick's message without git's commented lines, with the `-x` trailer guaranteed."""
    try:
        with open(_git_path(repo, "MERGE_MSG"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        text = _out(repo, "log", "-1", "--format=%B", source)
    lines = [ln for ln in text.splitlines() if not ln.startswith("#")]
    text = "\n".join(lines).strip()
    trailer = f"(cherry picked from commit {source})"
    if trailer not in text:
        text = f"{text}\n\n{trailer}"
    return text + "\n"


def _commit(repo: str, argv: list[str], source: str, spec: str,
            input_text: str | None = None) -> None:
    proc = _run(repo, "commit", *argv, input_text=input_text)
    if proc.returncode != 0:
        raise _stop("git-promotion-hook-refused",
                    "a hook refused the promotion commit; the branch is left as it stands",
                    spec=spec, source=source, output=(proc.stdout + proc.stderr)[-DIFF_LIMIT:],
                    remedy="fix what the hook names, stage it, then rerun with --resume")


def _finish(repo: str, source: str, spec: str, globs: list[str], command: str | None,
            picking: bool) -> bool | None:
    """Regenerate when the copy touches a generated file, then conclude the commit: the pick's
    own when one is in progress, else an amend of HEAD when the index differs. True when the command ran;
    None when the copy ended empty and was dropped (skipped, or the clean copy taken back)."""
    touches = any(is_generated(p, globs) for p in _touched(repo, source)) if globs else False
    if touches:
        _regenerate(repo, command, globs)
    if picking:
        if _run(repo, "diff", "--cached", "--quiet").returncode == 0:
            _run(repo, "cherry-pick", "--skip")
            return None
        _commit(repo, ["--cleanup=verbatim", "-F", "-"], source, spec,
                input_text=_message(repo, source))
    elif _run(repo, "diff", "--cached", "--quiet").returncode != 0:
        if _run(repo, "diff", "--cached", "--quiet", "HEAD~1").returncode == 0:
            # regenerated back to the branch's own content: the copy carries nothing, drop it
            _run(repo, "reset", "-q", "--soft", "HEAD~1")
            return None
        _commit(repo, ["--amend", "--no-edit"], source, spec)
    return touches and command is not None


def _pick(repo: str, source: str, spec: str, globs: list[str], command: str | None) -> dict:
    proc = _run(repo, "cherry-pick", "-x", source)
    if proc.returncode == 0:
        regenerated = _finish(repo, source, spec, globs, command, picking=False)
        if regenerated is None:
            return {"spec": spec, "source": source, "sha": None, "regenerated": False,
                    "skipped": "empty"}
        return {"spec": spec, "source": source, "sha": _out(repo, "rev-parse", "HEAD").strip(),
                "regenerated": regenerated}
    if not _picking(repo):
        raise _stop("git-promotion-pick-failed", "git cherry-pick failed without a pick in progress",
                    spec=spec, source=source, output=(proc.stdout + proc.stderr)[-DIFF_LIMIT:])
    return _settle(repo, source, spec, globs, command)


def _settle(repo: str, source: str, spec: str, globs: list[str], command: str | None) -> dict:
    """A pick in progress: keep the branch's side of generated conflicts, stop on a source one,
    else conclude it (`_finish` drops a copy that turned out empty)."""
    conflicts = _unmerged(repo)
    generated = [p for p in conflicts if is_generated(p, globs)]
    for path in generated:
        if _run(repo, "checkout", "--ours", "--", path).returncode != 0:
            # deleted on the branch: leaves the tree too, or the regeneration's add brings it back
            _run(repo, "rm", "-q", "-f", "--", path)
        else:
            _run(repo, "add", "--", path)
    source_conflicts = [p for p in conflicts if p not in generated]
    if source_conflicts:
        diff = _out(repo, "show", "--format=%H %s%n", source)
        raise _stop("git-promotion-conflict",
                    "a source file conflicts; the primary prevails — resolve keeping a hotfix "
                    "already on it, stage the result, then rerun with --resume",
                    spec=spec, source=source, files=source_conflicts, generatedKept=generated,
                    diff=diff[:DIFF_LIMIT], truncated=len(diff) > DIFF_LIMIT)
    regenerated = _finish(repo, source, spec, globs, command, picking=True)
    if regenerated is None:
        return {"spec": spec, "source": source, "sha": None, "regenerated": False,
                "skipped": "empty"}
    return {"spec": spec, "source": source, "sha": _out(repo, "rev-parse", "HEAD").strip(),
            "regenerated": regenerated}


def _complete(repo: str, base: str, owner: dict, globs: list[str],
              command: str | None) -> dict | None:
    """The newest copy may have stopped before its commit was whole (a regeneration that failed,
    a hook that refused the amend): regenerate it again and amend only when something differs."""
    copies = TRAILER_RE.findall(_out(repo, "log", "--format=%B", f"{base}..HEAD"))
    if not copies:
        return None
    source, spec = copies[0], owner.get(copies[0], "?")
    unstaged = [path for xy, path in _status(repo, "no") if xy[1] != " "]
    if unstaged:
        _run(repo, "add", "-A", "--", *unstaged)
    before = _out(repo, "rev-parse", "HEAD").strip()
    regenerated = _finish(repo, source, spec, globs, command, picking=False)
    after = _out(repo, "rev-parse", "HEAD").strip()
    if after == before:
        return None
    return {"spec": spec, "source": source, "sha": None if regenerated is None else after,
            "regenerated": bool(regenerated)}


def promote(repo: str, cfg: dict, flow: dict, specs: list[str], name: str,
            remote: str = "origin", resume: bool = False) -> dict:
    """Build or resume the promotion branch; raises `GitFlowRefusal`, `InventoryRefusal` or
    `PromotionStop`."""
    if resolve_promotion(cfg, flow) != "selective":
        raise _stop("git-promotion-not-selective",
                    "shared.git.promotion is `merge`: /quenching-git promote merges the whole "
                    "integration branch, there is no promotion branch to build",
                    remedy="declare shared.git.promotion: selective")
    picking = _picking(repo)
    if picking and not resume:
        raise _stop("git-promotion-pick-in-progress",
                    "a cherry-pick is in progress; finish it with --resume or abort it",
                    source=picking)
    current = _out(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    exists = bool(_out(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}").strip())
    if exists and not resume:
        raise _stop("git-promotion-branch-exists", f"branch `{name}` already exists",
                    branch=name, remedy="pass --resume to continue it, or choose another --name")
    globs, command = declared_generated(cfg)
    dirty = _dirty(repo)
    head_source = TRAILER_RE.findall(_out(repo, "log", "-1", "--format=%B", "HEAD"))
    pending_amend = bool(resume and exists and current == name and dirty and not picking
                         and head_source and _resumable(repo, head_source[-1], globs))
    if dirty and not picking and not pending_amend:
        raise _stop("git-promotion-dirty", "the working tree has uncommitted changes",
                    paths=dirty, remedy="commit or set them aside first")
    if picking and current != name:
        raise _stop("git-promotion-pick-in-progress",
                    f"a cherry-pick is in progress on `{current}`, not on `{name}`",
                    source=picking)
    inventory = build_inventory(repo, cfg, flow, remote)
    listed = {row["spec"]: row for row in inventory["specs"]}
    wanted = [str(s).strip().lstrip("#") for s in specs if str(s).strip()]
    unknown = [s for s in wanted if s not in listed]
    if unknown or not wanted:
        raise _stop("git-promotion-unknown-spec",
                    "every --specs id must be listed by `cq git inventory`",
                    unknown=unknown, listed=list(listed))
    base = f"{remote}/{flow['releaseBranch']}"
    if not exists:
        proc = _run(repo, "switch", "--no-track", "-c", name, base)
        if proc.returncode != 0:
            raise _stop("git-promotion-cut-failed", f"could not cut `{name}` from `{base}`",
                        output=proc.stdout + proc.stderr)
    elif current != name:
        proc = _run(repo, "switch", name)
        if proc.returncode != 0:
            raise _stop("git-promotion-cut-failed", f"could not switch to `{name}`",
                        output=proc.stdout + proc.stderr)
    order = [row["spec"] for row in inventory["specs"] if row["spec"] in wanted]
    owner = {c["sha"]: row["spec"] for row in inventory["specs"] for c in row["commits"]}
    applied, skipped = [], []
    if picking:
        if _unmerged(repo):
            raise _stop("git-promotion-conflict", "the pick in progress still has unmerged files",
                        source=picking, files=_unmerged(repo),
                        remedy="resolve and stage them, then rerun with --resume")
        applied.append(_settle(repo, picking, owner.get(picking, "?"), globs, command))
    elif resume and exists:
        completed = _complete(repo, base, owner, globs, command)
        if completed:
            applied.append(completed)
    done = _applied_sources(repo, base)
    for spec in order:
        for commit in listed[spec]["commits"]:
            if commit["sha"] in done or any(a["source"] == commit["sha"] for a in applied):
                skipped.append({"spec": spec, "source": commit["sha"], "reason": "already-applied"})
                continue
            applied.append(_pick(repo, commit["sha"], spec, globs, command))
    return {"branch": name, "base": base, "specs": order, "resumed": bool(resume and exists),
            "applied": [a for a in applied if a.get("sha")],
            "skipped": skipped + [{"spec": a["spec"], "source": a["source"], "reason": "empty"}
                                  for a in applied if not a.get("sha")]}


def cmd_promotion_branch(args) -> int:
    from quenching.git.base import branch_flow
    cwd = os.getcwd()
    top = _out(cwd, "rev-parse", "--show-toplevel").strip()
    if not top:
        return emit_err(args.json, {"code": "git-promotion-no-repo", "exit": REFUSAL,
                                    "message": "not inside a git repository"})
    cfg = load_config(top, detect_provider_info=False)
    specs = [s for chunk in args.specs for s in chunk.split(",")]
    try:
        flow = branch_flow(top, cfg, remote=args.remote)
        payload = promote(top, cfg, flow, specs, args.name, args.remote, args.resume)
    except (GitFlowRefusal, InventoryRefusal, PromotionStop) as exc:
        return emit_err(args.json, exc.err)
    lines = [f"branch: {payload['branch']} (from {payload['base']})"]
    lines += [f"applied {a['source'][:7]} -> {a['sha'][:7]} spec {a['spec']}"
              + (" (regenerated)" if a["regenerated"] else "") for a in payload["applied"]]
    lines += [f"skipped {s['source'][:7]} spec {s['spec']} ({s['reason']})" for s in payload["skipped"]]
    emit(args.json, {"ok": True, **payload}, "\n".join(lines))
    return OK
