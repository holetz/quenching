"""`cq git window open|close|show` — the release window: while a release is under test, a merge into
the integration branch that touches what the release touches waits (spec 2698).

The window is the ref `refs/quenching/release-window` on `origin`: a parentless commit whose tree
holds one `window.json` (`spec`, `members`, `dirs`, `openedAt`, `openedBy`). Opening and closing it
are pushes with `--force-with-lease`, so the server compares and swaps and two `open` never both
win. One window at a time, and it never expires: only `close` ends it. The commit carries the
configured git identity, which the pre-push allowlist judges like any other commit.

The unit is the directory: the parent of each file the members' pending commits change, against the
parent of each file the pull request changes (`git diff base...head`). `merge_refusal` is what
`cq git pr merge` asks on both providers. Two heads pass: the primary itself (the back-merge that
ends the release) and the work branch of a member (the fix of what the test found); a fork's
branch never does, whatever its name.

Exit 0 ok · 1 a window already open, another release's, or the swap lost · 2 refusal."""
from __future__ import annotations

import json
import os
import posixpath
from types import SimpleNamespace

from quenching.common.config import GitFlowRefusal, declared_flow, find_repo_root, load_config
from quenching.common.git import _git_run, path_text
from quenching.common.output import FINDINGS, OK, REFUSAL, emit, emit_err
from quenching.common.workref import branch_spec
from quenching.git.base import branch_flow
from quenching.git.inventory import InventoryRefusal, build_inventory
from quenching.specs import claims

REF = "refs/quenching/release-window"
FILE = "window.json"
REMOTE = "origin"
REASON = "release-window"
UNREADABLE = "release-window-unreadable"


class WindowError(Exception):
    """git could not answer: never read as "no window is open"."""


def _run(repo: str, *argv: str, **kwargs) -> str:
    code, out, err = _git_run(repo, *argv, **kwargs)
    if code != 0:
        raise WindowError(f"git {argv[0]} failed: {(err or out).strip()}")
    return out


def _has(repo: str, sha: str) -> bool:
    return _git_run(repo, "cat-file", "-e", f"{sha}^{{commit}}")[0] == 0


def _has_remote(repo: str) -> bool:
    return _git_run(repo, "remote", "get-url", "--", REMOTE)[0] == 0


def _remote_sha(repo: str) -> str | None:
    return _run(repo, "ls-remote", "--", REMOTE, REF).partition("\t")[0].strip() or None


def read(repo: str) -> tuple[str | None, dict | None]:
    """`(sha, window)` as the remote holds it now; `(None, None)` when none is open. Raises
    `WindowError` when git cannot answer or the document is not a window."""
    sha = _remote_sha(repo)
    if sha is None:
        return None, None
    if not _has(repo, sha):
        _run(repo, "fetch", "--quiet", "--no-tags", "--", REMOTE, REF)
    try:
        window = json.loads(_run(repo, "cat-file", "blob", f"{sha}:{FILE}"))
    except ValueError:
        window = None
    if not (isinstance(window, dict) and isinstance(window.get("spec"), str)
            and all(isinstance(window.get(k), list) for k in ("members", "dirs"))):
        raise WindowError(f"{REF} on {REMOTE} holds no readable {FILE}")
    return sha, window


def _make(repo: str, window: dict) -> str:
    blob = _run(repo, "hash-object", "-w", "--stdin",
                stdin=json.dumps(window, indent=2, sort_keys=True) + "\n").strip()
    tree = _run(repo, "mktree", stdin=f"100644 blob {blob}\t{FILE}\n").strip()
    return _run(repo, "commit-tree", tree, "-m", f"release window {window['spec']}").strip()


def _swap(repo: str, new: str | None, expected: str | None) -> bool:
    """Move the ref from `expected` to `new` (None: absent): False when another writer won."""
    code, out, err = _git_run(repo, "push", "--quiet", "--porcelain",
                              f"--force-with-lease={REF}:{expected or ''}", "--", REMOTE,
                              f"{new or ''}:{REF}")
    if code == 0:
        return True
    if _remote_sha(repo) != expected:
        return False
    raise WindowError(f"git could not move {REF}: {(err or out).strip()}")


def _dirs(raw: str) -> set[str]:
    """The parent directory of each path of a `-z` name list; a file at the root is in `.`."""
    names = (name.lstrip("\n") for name in raw.split("\0"))
    return {posixpath.dirname(path_text(name)) or "." for name in names if name}


def _member_dirs(repo: str, rows: list[dict]) -> list[str]:
    shas = [c["sha"] for row in rows for c in row["commits"]]
    return sorted(_dirs(_run(repo, "show", "--no-renames", "--name-only", "-z", "--format=",
                             *shas, "--", raw=True)))


def _pr_dirs(repo: str, base: str, source: str, head: str) -> set[str]:
    """The directories the pull request changes, on the head the merge pins."""
    tracked = f"refs/remotes/{REMOTE}/{base}"
    _run(repo, "fetch", "--quiet", "--no-tags", "--", REMOTE, f"+refs/heads/{base}:{tracked}")
    # A host that refuses a fetch by sha still serves the branch that carries it.
    for want in (head, f"refs/heads/{source}"):
        if _has(repo, head):
            break
        _git_run(repo, "fetch", "--quiet", "--no-tags", "--", REMOTE, want)
    return _dirs(_run(repo, "diff", "--name-only", "-z", "--no-renames", f"{tracked}...{head}",
                      "--", raw=True))


def _unreadable(why) -> dict:
    return {"reason": UNREADABLE, "message": f"the release window could not be judged: {why}"}


def merge_refusal(cwd: str, base: str, source: str, head: str, fork: bool) -> dict | None:
    """`{reason, message, …}` when an open window holds this pull request, else None. Outside the
    integration flow, or for a PR into another base, nothing is read. A configuration that does
    not parse, or an integration flow with no PR base, cannot be judged and is held."""
    cfg = load_config(cwd, detect_provider_info=False)
    integration, _ = declared_flow(cfg)
    if cfg["unparseable"]:
        return _unreadable(f"{cfg['path']} does not parse: {cfg['unparseable']}")
    if integration and not base:
        return _unreadable("the provider reported no base branch for this PR")
    if not integration or base != integration:
        return None
    try:
        repo = find_repo_root(cwd)
        _sha, window = read(repo)
        if window is None:
            return None
        if not fork and (source == branch_flow(repo, cfg)["releaseBranch"]
                         or branch_spec(source) in window["members"]):
            return None
        held = sorted(_pr_dirs(repo, base, source, head) & set(window["dirs"]))
    except (WindowError, GitFlowRefusal) as exc:
        return _unreadable(exc)
    if not held:
        return None
    return {"reason": REASON, "dirs": held,
            "window": {k: window.get(k) for k in ("spec", "members", "openedAt", "openedBy")},
            "message": f"release {window['spec']} is under test since {window.get('openedAt')} "
                       f"(opened by {window.get('openedBy')}) and this PR touches {len(held)} of "
                       "its directories; the PR stays open until the window closes"}


def risk(root: str, at=None) -> dict | None:
    """The open window as `cq specs context` shows it, None when none is open. Without a declared
    integration branch or an `origin` no window can exist, and the remote is not read."""
    if not declared_flow(load_config(root, detect_provider_info=False))[0] or not _has_remote(root):
        return None
    try:
        _sha, window = read(root)
    except WindowError as exc:
        return {"status": "unreadable", "message": str(exc)}
    if window is None:
        return None
    opened = claims._parse(window.get("openedAt"))
    return {"status": "open", "release": window["spec"], "members": window["members"],
            "openedBy": window.get("openedBy"), "openedAt": window.get("openedAt"),
            "ageDays": max(0, ((at or claims.now()) - opened).days) if opened else None}


def _refuse(args, code: str, message: str, **extra) -> int:
    return emit_err(args.json, {"code": code, "exit": REFUSAL, "message": message, **extra})


def _finding(args, reason: str, message: str, **extra) -> int:
    emit(args.json, {"ok": False, "reason": reason, "message": message, **extra}, message)
    return FINDINGS


def _open(args, repo: str) -> int:
    release = str(args.spec)
    ids = list(dict.fromkeys(i.strip() for part in args.specs for i in part.split(",")
                             if i.strip()))
    if not claims.valid_id(release) or not ids or not all(map(claims.valid_id, ids)):
        return _refuse(args, "git-window-id", "--spec takes one spec id and --specs a "
                       "comma-separated list of them")
    _sha, window = read(repo)
    if window is not None:
        return _finding(args, "already-open", f"release {window['spec']} already holds the window",
                        window=window)
    cfg = load_config(repo, detect_provider_info=False)
    _run(repo, "fetch", "--quiet", "--no-tags", "--", REMOTE)
    flow = branch_flow(repo, cfg)
    if flow["flow"] != "integration":
        return _refuse(args, "git-window-trunk", "a release window needs "
                       "shared.git.integrationBranch: the trunk flow has no merge to hold")
    listed = {row["spec"]: row for row in build_inventory(repo, cfg, flow, REMOTE)["specs"]}
    missing = [i for i in ids if i not in listed]
    if missing:
        return _refuse(args, "git-window-not-in-inventory", "not waiting on the integration "
                       f"branch: {', '.join(missing)}", specs=missing,
                       remedy="cq git inventory lists the specs a release may carry")
    window = {"spec": release, "members": ids,
              "dirs": _member_dirs(repo, [listed[i] for i in ids]),
              "openedAt": claims._stamp(claims.now()),
              "openedBy": claims.holder_of(claims.machine_id(repo), claims.session_id())}
    if not _swap(repo, _make(repo, window), None):
        return _finding(args, "lost", "another release opened the window first",
                        window=read(repo)[1])
    emit(args.json, {"ok": True, "opened": True, "window": window},
         f"release window open for {release}: {len(window['dirs'])} directories")
    return OK


def _record_abandon(repo: str, window: dict, reason: str) -> dict:
    """The reason as a `## Discoveries` line of the release spec: the store write puts the event in
    the activity feed. A failure is reported, never raised: the window is closed already."""
    from quenching.git.pull import _Quiet
    from quenching.specs.commands.task import cmd_discover

    quiet = _Quiet()
    line = f"release window abandoned (opened {window.get('openedAt')}): {reason}"
    try:
        code = cmd_discover(SimpleNamespace(spec=window["spec"], text=line, json=True), repo, quiet)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)}
    return {"ok": True} if code == 0 else {
        "ok": False, "message": quiet.seen.get("message", f"discover exited {code}")}


def _close(args, repo: str) -> int:
    reason = " ".join((args.reason or "").split())
    if bool(args.spec) == args.abandon or args.abandon != bool(reason):
        return _refuse(args, "git-window-close-args",
                       "pass --spec <release>, or --abandon with --reason <why>")
    sha, window = read(repo)
    if window is None:
        emit(args.json, {"ok": True, "closed": False, "reason": "absent"}, "no release window open")
        return OK
    if not args.abandon and str(args.spec) != window["spec"]:
        return _finding(args, "not-owner", f"the window belongs to release {window['spec']}",
                        window=window)
    if not _swap(repo, None, sha):
        return _finding(args, "lost", "the window moved while closing it", window=read(repo)[1])
    payload = {"ok": True, "closed": True, "window": window}
    human = f"release window of {window['spec']} closed"
    if args.abandon:
        payload["recorded"] = recorded = _record_abandon(repo, window, reason)
        if not recorded["ok"]:
            payload.update(ok=False, reason="record-failed", message=recorded["message"])
            emit(args.json, payload, f"{human}; reason not recorded: {recorded['message']}")
            return FINDINGS
    emit(args.json, payload, human)
    return OK


def _show(args, repo: str) -> int:
    from quenching.specs.selective import load_release_window

    commands, error = load_release_window(repo)
    if error:
        return emit_err(args.json, error)
    window = read(repo)[1]
    emit(args.json, {"ok": True, "open": window is not None, "window": window,
                     "commands": commands},
         "no release window open" if window is None else
         f"release {window['spec']} · members {', '.join(window['members'])} · since "
         f"{window.get('openedAt')} · {window.get('openedBy')}")
    return OK


def cmd_window(args) -> int:
    code, top, _err = _git_run(os.getcwd(), "rev-parse", "--show-toplevel")
    if code != 0 or not _has_remote(top.strip()):
        return _refuse(args, "git-window-no-remote",
                       f"the release window lives on the `{REMOTE}` remote, and there is none here")
    try:
        return {"open": _open, "close": _close, "show": _show}[args.action](args, top.strip())
    except (WindowError, claims.ClaimError) as exc:
        return _refuse(args, "git-window-git", str(exc))
    except (GitFlowRefusal, InventoryRefusal) as exc:
        return emit_err(args.json, exc.err)
