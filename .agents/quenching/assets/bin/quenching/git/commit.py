"""`cq git commit` — the one deterministic commit boundary of `/quenching-specs execute`.

Commits the index with the subject the caller passes: it never amends and never passes
`--no-verify`, so the repository's hooks run. The caller resolves the subject
(`.agents/quenching/references/git/commit.md` §Commit messages); this verb refuses a blank one rather than
derive a generic one, refuses an empty index, and reports the subject git actually recorded.

`--path` stages exactly the named paths first, and refuses when the index already holds a staged
path outside them. A refusal or a commit git rejects puts the index back as it was.

`--spec` with `--task` ticks the task with the recorded subject and sha once the commit exists;
whatever the tick would refuse is refused before anything is staged. `--renew` (CLI only) then
renews the spec's reservation.

Exit 0 committed · 1 git refused the commit (HEAD unchanged), or it landed and the tick, the
subject or the reservation did not follow, or anything else raised (`sha` in the payload: never
commit again) ·
2 refusal: a present `index.lock` (`git-index-lock`), blank or missing option value, nothing
staged, a path or task refused, or an unreadable `--body-file` · 130 interrupted (after a commit,
with the same answer).

`--body-file <path>` adds a body (provenance, co-authors, an ADR reference) after a blank line; the
subject check stays: `subjectMatches` compares the recorded first line with the subject passed."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from types import SimpleNamespace

from quenching.common.config import find_repo_root
from quenching.common.output import FINDINGS, OK, REFUSAL, emit, emit_err, refuse, shell_line
from quenching.common.remote import without_credentials


def _git(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *argv], capture_output=True, text=True, encoding="utf-8", errors="replace")


def _index_lock_refusal(as_json: bool) -> int | None:
    """A present `index.lock` refuses by name, before git's raw fatal; the verb never removes it."""
    lock = os.path.abspath(_git("rev-parse", "--git-path", "index.lock").stdout.strip() or ".git/index.lock")
    if not os.path.exists(lock):
        return None
    remove = shell_line(["del" if os.name == "nt" else "rm", lock])
    return refuse({"code": "git-index-lock", "lock": lock,
                   "ageSeconds": int(time.time() - os.path.getmtime(lock)), "remove": remove,
                   "message": "index.lock exists; remove it only when no git process runs in "
                              f"this worktree: {remove}"}, as_json)


def _refused(as_json: bool, message: str, code: str | None = None, **extra) -> int:
    return emit_err(as_json, {**({"code": code} if code else {}), **extra,
                              "message": message, "exit": REFUSAL})


def _listed(*argv: str) -> list[str]:
    """The NUL-separated names a git command prints."""
    return [name for name in _git(*argv).stdout.split("\0") if name]


def _named_paths(paths: list[str]) -> tuple[str, list[str], str | None]:
    """`(toplevel, names relative to it, refusal)` for the `--path` values."""
    top = os.path.realpath(_git("rev-parse", "--show-toplevel").stdout.strip() or ".")
    names = []
    for path in paths:
        full = os.path.abspath(path)
        # The parent is resolved and the name is not: a symlink named here is staged as the link.
        full = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
        try:
            name = os.path.relpath(full, top).replace(os.sep, "/")
        except ValueError:      # another drive on Windows
            name = ".."
        if not path.strip() or name in (".", "..") or name.startswith("../"):
            return top, [], (f"--path {path!r} is blank, the repository root or outside the "
                             "worktree; name the files to commit")
        names.append(name)
    return top, names, None


def _covers(names: list[str], path: str) -> bool:
    return any(path == name or path.startswith(name + "/") for name in names)


def _stage(top: str, names: list[str], as_json: bool) -> int | None:
    """Stage exactly `names`; a refusal when the index already holds anything else."""
    staged = _listed("diff", "--cached", "--name-only", "--no-renames", "-z")
    others = [path for path in staged if not _covers(names, path)]
    if others:
        return _refused(as_json, "the index already holds staged paths that --path does not name, "
                                 f"and the commit would carry them: {', '.join(others)}",
                        "git-commit-staged-outside", paths=others)
    # A removal already staged (`git rm`) is in neither tree: `git add` would refuse its name.
    add = [n for n in names
           if os.path.lexists(os.path.join(top, n)) or _listed("-C", top, "ls-files", "-z", "--", n)
           or not any(_covers([n], path) for path in staged)]
    if not add:
        return None
    done = _git("-C", top, "--literal-pathspecs", "add", "-A", "--", *add)
    if done.returncode != 0:
        return _refused(as_json, f"git add failed: {done.stderr.strip()}", "git-commit-path")
    return None


def _index_snapshot() -> tuple[str, bytes | None, int]:
    index = os.path.abspath(_git("rev-parse", "--git-path", "index").stdout.strip())
    try:
        with open(index, "rb") as handle:
            return index, handle.read(), os.fstat(handle.fileno()).st_mtime_ns
    except FileNotFoundError:
        return index, None, 0


def _restore_index(snapshot: tuple[str, bytes | None, int]) -> None:
    """Put the index back byte for byte, under git's own lock. The mtime goes back too: a newer
    one would make git trust the stat of a file changed in the same instant it was staged."""
    index, data, mtime = snapshot
    try:
        if data is None:
            if os.path.exists(index):
                os.remove(index)
            return
        with open(index + ".lock", "xb") as handle:
            handle.write(data)
        os.utime(index + ".lock", ns=(mtime, mtime))
        os.replace(index + ".lock", index)
    except OSError as exc:      # another git holds the lock: the refusal still gets said
        print(f"warning: the index was not put back: {exc}", file=sys.stderr)


INTERRUPTED = 130    # the shell's code for a run ended by SIGINT


def _head() -> str | None:
    """HEAD's sha, `""` on a branch with no commit yet, None when git cannot say."""
    done = _git("rev-parse", "-q", "--verify", "HEAD")
    if done.returncode == 0:
        return done.stdout.strip()
    unborn = done.returncode == 1 and _git("symbolic-ref", "-q", "HEAD").returncode == 0
    return "" if unborn else None


def _landed(marker: str, done: subprocess.CompletedProcess | None) -> str | None:
    """The sha of the commit THIS call made, None when it made none, `""` when it made one whose
    sha cannot be read. The reflog entry carries the call's own marker, so a commit that another
    process, or a hook, put on HEAD is never taken for it. A hook's `git reset` inherits the marker
    too, so the entry must also name the subject of the commit it points at."""
    log = _git("log", "-g", "--format=%H%x1f%gs%x1f%s", "-n", "200", "HEAD")
    own = []
    for line in log.stdout.split("\n"):
        sha, _, rest = line.partition("\x1f")
        entry, _, subject = rest.partition("\x1f")
        head, found, said = entry.partition(f"{marker}: ")
        # git squeezes the whitespace of a reflog message.
        if found and not head and " ".join(subject.split()).startswith(" ".join(said.split())):
            own.append(sha)
    if own:
        return own[-1]          # the oldest: a hook that commits inherits the marker
    if done is not None and done.returncode == 0:
        return _head() or ""
    return None


def _undo_staging(before: str | None, snapshot: tuple[str, bytes | None, int]) -> str:
    """Put the index back, only when HEAD is where it was; else what to say about it."""
    now = _head()
    if before is not None and now == before:
        _restore_index(snapshot)
        return ""
    why = "HEAD could not be read" if now is None or before is None else "HEAD moved meanwhile"
    note = f"the index was not put back, because {why}: check `git status` and `git log`"
    print(f"warning: {note}", file=sys.stderr)
    return note


def _sha_unknown(args, spec: str | None, payload: dict, marker: str) -> int:
    """The commit landed and git will not give its sha: say how to get it, offer no broken call."""
    from quenching.common.workspace import CQ

    said = (f"committed, but the sha could not be read. Do not commit again; find it with "
            f"`git reflog` (the entry marked {marker})")
    if spec is not None:
        ident = args.task.strip()
        payload.update(spec=spec, task=ident)
        call = shell_line([CQ, "specs", "task", spec, "--check", ident,
                           "--subject", payload["subject"]])
        said += f", then tick task {ident}: {call} --commit <that sha>"
        if getattr(args, "renew", False):
            said += f", then renew: {shell_line([CQ, 'specs', 'claim', 'renew', spec])}"
    payload.update(ok=False, sha=None, reason="sha-unreadable", message=said)
    emit(args.json, payload, f"error: {said}")
    return FINDINGS


def _task_refusal(spec: str, ident: str, subject: str, as_json: bool) -> tuple[str, int | None]:
    """`(spec id, None)` when `task --check` would accept this tick, asked before any write."""
    from quenching.git.pull import _spec_vs_head
    from quenching.specs.backends import open_backend
    from quenching.specs.commands.task import _find_task
    from quenching.specs.parse.epics import parse_items
    from quenching.specs.parse.fields import scalar_break
    from quenching.specs.parse.tasks import SUBJECT_RE, verify_pipe_masked

    head = _git("symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
    bad = _spec_vs_head(spec, head)
    if bad:
        return spec, _refused(as_json, bad["message"], bad["code"])
    backend, err = open_backend(find_repo_root(os.getcwd()))
    info, err = (None, err) if err else backend.read_spec(spec)
    if err or not info:
        return spec, _refused(as_json, (err or {}).get("message", "no such spec"),
                              (err or {}).get("code"))
    sid = str(info["id"])
    blocked = backend.write_blocker()
    if blocked:
        return spec, _refused(as_json, f"{blocked}; the tick would fail after the commit",
                              "sp-read-only")
    task = _find_task(info["tasks"], ident)
    if any(str(item["label"]) == ident for item in parse_items(info)):
        why = ("sp-link-derived-task", f"'{ident}' in {sid} is a member spec's item, never ticked")
    elif not task:
        why = ("sp-unknown-task", f"no task '{ident}' in {sid}")
    elif task["state"].lower() == "x":
        why = ("sp-task-already-checked", f"task '{ident}' of {sid} is already checked")
    elif verify_pipe_masked(task.get("verify")):
        why = ("sp-verify-pipe-masked", f"task '{ident}' declares `verify: {task['verify']}` — "
                                        f"{verify_pipe_masked(task['verify'])}")
    elif not SUBJECT_RE.match(subject) or scalar_break(subject):
        why = ("sp-bad-subject", "a commit subject must be one non-empty line")
    else:
        return sid, None
    return sid, _refused(as_json, why[1], why[0])


def _tick(spec: str, ident: str, subject: str, sha: str) -> dict:
    """`cq specs task --check` in process. The commit exists: every failure is reported."""
    from quenching.git.pull import STALE_CODES, STALE_PAUSE_S, STALE_TRIES, _Quiet
    from quenching.specs.backends.base import BackendRefusal
    from quenching.specs.commands.task import cmd_task

    quiet = _Quiet()
    ns = SimpleNamespace(spec=spec, check=ident, uncheck=None, block=None, descope=None,
                         subject=subject, commit=sha, reason=None, replaced_by=None, json=True)
    try:
        for attempt in range(STALE_TRIES):
            try:
                code = cmd_task(ns, find_repo_root(os.getcwd()), quiet)
                break
            except BackendRefusal as exc:
                if exc.err.get("code") not in STALE_CODES or attempt == STALE_TRIES - 1:
                    raise
                time.sleep(STALE_PAUSE_S)
    except Exception as exc:  # noqa: BLE001 — a tick that blew up never hides the sha
        return {"ok": False, "message": str(exc)}
    if code != 0:
        return {"ok": False, "message": quiet.seen.get("message", f"task exited {code}")}
    return {"ok": True, "warnings": quiet.seen.get("warnings", [])}


def _renew_call(spec: str) -> str:
    from quenching.common.workspace import CQ

    return shell_line([CQ, "specs", "claim", "renew", spec])


def _tick_call(payload: dict, spec: str, ident: str, renew: bool) -> str:
    """The call that ticks an existing commit, under the target's own launcher; never commits.
    `renew` adds the reservation the run had still to renew."""
    from quenching.common.workspace import CQ

    sha, subject = payload["sha"], payload["subject"]
    payload["retry"] = retry = shell_line([CQ, "specs", "task", spec, "--check", ident,
                                           "--subject", subject, "--commit", sha])
    payload["retryTool"] = {"tool": "specs_write", "verb": "task", "spec": spec, "action": "check",
                            "task": ident, "subject": subject, "commit": sha}
    if renew:
        payload["retry"] = retry = f"{retry} && {_renew_call(spec)}"
    return retry


def _broke_after_commit(args, spec: str | None, payload: dict, exc: Exception) -> int:
    """Anything that raised once the commit existed: the sha, what was done and what was not."""
    said = f"committed {payload['sha'][:7]}"
    if spec is not None:
        ident = args.task.strip()
        payload.update(spec=spec, task=ident)
        renew = args.renew and "claim" not in payload
        if not payload.get("ticked"):
            retry = _tick_call(payload, spec, ident, renew)
            said += f", task {ident} not ticked; finish with: {retry}"
        elif renew:
            payload["retry"] = retry = _renew_call(spec)
            said += f", task {ident} ticked, reservation not renewed; finish with: {retry}"
        else:
            said += f", task {ident} ticked"
    message = f"{said}. Then this failed: {type(exc).__name__}: {exc}. Do not commit again."
    payload.update(ok=False, reason="after-commit-failed", message=message)
    emit(args.json, payload, f"error: {message}")
    return INTERRUPTED if isinstance(exc, KeyboardInterrupt) else FINDINGS


def _renew(spec: str) -> dict:
    """`cq specs claim renew`. No reservation to renew is not a failure."""
    from quenching.git.pull import _Quiet
    from quenching.specs.commands.claim import cmd_claim

    quiet = _Quiet()
    ns = SimpleNamespace(claim_action="renew", claim_id=spec, remote="origin", session=None,
                         label=None, json=True)
    code = cmd_claim(ns, find_repo_root(os.getcwd()), quiet)
    reason = quiet.seen.get("reason")
    if code == 0 or reason == "absent":
        return {"ok": True, "renewed": code == 0}
    holder = (quiet.seen.get("heldBy") or {}).get("holder")
    # Exit 2 (git could not answer) is reported and the build goes on, as execute does.
    return {"ok": code != 1, "renewed": False, "reason": reason, "heldBy": holder,
            "message": quiet.seen.get("message") or f"held by {holder or 'nobody'}"}


def _after_commit(args, spec: str, payload: dict, human: str) -> int:
    """The tick and the renewal of a commit that exists; `payload` already carries its sha."""
    sha, subject, ident = payload["sha"], payload["subject"], args.task.strip()
    payload.update(spec=spec, task=ident)

    def stop(reason: str, message: str) -> int:
        payload.update(ok=False, reason=reason, message=message)
        emit(args.json, payload, f"{human}\nerror: {message}")
        return FINDINGS

    if args.subject.strip() not in subject:
        retry = _tick_call(payload, spec, ident, args.renew)
        return stop("subject-replaced", f"committed {sha[:7]}, but a hook replaced the subject: "
                                        f"task {ident} is not ticked. Report it; once settled, "
                                        f"tick with: {retry}")
    tick = _tick(spec, ident, subject, sha)
    if not tick["ok"]:
        retry = _tick_call(payload, spec, ident, args.renew)
        return stop("tick-failed", f"committed {sha[:7]}, task {ident} not ticked: "
                                   f"{tick['message']}. Do not commit again; run: {retry}")
    payload.update(ticked=True, warnings=tick["warnings"])
    human += f"\ntask {ident} of {spec} checked" + "".join(
        f"\nwarning: {w['message']} — {w['remedy']}" for w in tick["warnings"])
    if args.renew:
        payload["claim"] = claim = _renew(spec)
        if not claim["ok"]:
            return stop(claim["reason"], f"committed {sha[:7]} and ticked {ident}, but the "
                                         f"reservation is not this machine's: {claim['message']}. "
                                         "Do not commit again; taking it is the human's call")
        if "message" in claim:
            claim["retry"] = _renew_call(spec)
            human += (f"\nwarning: the reservation was not renewed: {claim['message']} — "
                      f"{claim['retry']}")
    emit(args.json, payload, human)
    return OK


def cmd_commit(args) -> int:
    locked = _index_lock_refusal(args.json)
    if locked is not None:
        return locked
    subject = (args.subject or "").strip()
    if not subject:
        return _refused(args.json, "--subject is required and may not be blank")
    spec, task = args.spec, args.task
    if any(value is not None and not value.strip() for value in (spec, task)):
        return _refused(args.json, "--spec and --task may not be blank")
    if (spec is None) != (task is None):
        return _refused(args.json, "--spec and --task go together")
    if args.renew and spec is None:
        return _refused(args.json, "--renew goes with --spec and --task")
    message = subject
    if args.body_file:
        try:
            with open(args.body_file, encoding="utf-8") as handle:
                body = handle.read().strip()
        except (OSError, UnicodeDecodeError) as exc:
            return _refused(args.json, f"--body-file is unreadable: {exc}")
        if body:
            message = f"{subject}\n\n{body}"
    if spec is not None:
        try:
            spec, refused = _task_refusal(spec.strip(), task.strip(), subject, args.json)
        except Exception as exc:  # noqa: BLE001 — nothing is written yet: any failure refuses
            err = getattr(exc, "err", {})
            return _refused(args.json, f"the task could not be checked, so nothing was committed: "
                                       f"{err.get('message', exc)}", err.get("code"))
        if refused is not None:
            return refused
    top, names, bad = _named_paths(args.paths or [])
    if bad:
        return _refused(args.json, bad, "git-commit-path")
    snapshot = _index_snapshot() if names else None
    before = _head()
    # The reflog action stays a `commit`: `has_own_work` and the audit read it by that prefix.
    kind = "commit (initial)" if before == "" else "commit"
    marker = f"{kind} (quenching {uuid.uuid4().hex[:12]})"
    done = sha = interrupted = None
    attempted = False
    note = ""
    try:
        try:
            if names:
                refused = _stage(top, names, args.json)
                if refused is not None:
                    return refused
            if _git("diff", "--cached", "--quiet").returncode == 0:
                return _refused(args.json, "nothing is staged; name what to commit with --path, "
                                           "or stage it first")
            attempted = True
            done = subprocess.run(
                ["git", "-c", "core.logAllRefUpdates=true", "commit", "-F", "-"],
                input=message + "\n", capture_output=True, text=True, encoding="utf-8",
                errors="replace", env={**os.environ, "GIT_REFLOG_ACTION": marker})
        except KeyboardInterrupt as exc:
            interrupted = exc
        finally:
            # Whether it committed is HEAD's to say, never the subprocess's return.
            if attempted:
                sha = _landed(marker, done)
            if sha is None and snapshot:
                note = _undo_staging(before, snapshot)
    except KeyboardInterrupt as exc:      # a second one, while asking
        interrupted = exc
        if attempted and sha is None:
            sha = _landed(marker, done)
    if sha is None:
        if interrupted is not None:
            raise interrupted
        detail = without_credentials(done.stderr or done.stdout).strip()
        return emit_err(args.json, {"message": f"git commit failed: {detail}"
                                               + (f"; {note}" if note else ""),
                                    "exit": FINDINGS})
    payload = {"ok": True, "sha": sha, "subject": subject}
    if not sha:
        return _sha_unknown(args, spec, payload, marker)
    try:
        if interrupted is not None:
            raise interrupted
        payload["subject"] = recorded = _git("log", "-1", "--format=%s", sha).stdout.strip()
        payload["subjectMatches"] = recorded == subject
        if names:
            payload["paths"] = _listed("log", "-1", "--first-parent", "-m", "--format=",
                                       "--name-only", "--no-renames", "-z", sha)
        human = f"committed {sha[:7]} — {recorded}"
        if spec is not None:
            return _after_commit(args, spec, payload, human)
        emit(args.json, payload, human)
        return OK
    except (Exception, KeyboardInterrupt) as exc:  # the commit exists: the answer must carry it
        return _broke_after_commit(args, spec, payload, exc)
