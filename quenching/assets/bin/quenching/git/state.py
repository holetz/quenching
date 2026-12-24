"""`cq git state` — the checkout facts the git commands read before they act: the current branch,
the porcelain status, the staged paths, the stash entries and the remotes. One fixed argv, run with `audit.SAFE` under
`audit._inert_env` — the repository's `filter.<x>` drivers blanked and the lazy fetch off — so a caller needs no `Bash(git …)` grant to read
them. A REPORT only, exit 0 on any facts; a read that failed is an entry of `errors`
(`complete: false`), never an empty list. A path arrives as it is on disk, accents and spaces
included; only one that is not UTF-8 keeps git's quoted form (`common.git.path_text`). A remote's URL
arrives without the credential embedded in it. `branchSpecs` and `checkout` answer whether this
checkout is a spec's isolation: the specs the current branch belongs to (the id in its name and
its `quenching-specs:` marking) and `primary`, `slot` or `linked` (another linked worktree)."""
from __future__ import annotations

import os

from quenching.common.output import emit, refuse
from quenching.common.remote import without_credentials
from quenching.common.workref import branch_spec
from quenching.common.worktree_list import worktree_list
from quenching.git.audit import _error, _inert_env, _lines, _names, _run, _status
from quenching.git.slots import is_slot_path
from quenching.git.slugs import _read_specs


def _checkout(cwd: str, top: str, env: dict) -> str | None:
    code, out = _run(cwd, "rev-parse", "--git-dir", "--git-common-dir", env=env)
    lines = out.splitlines()
    if code != 0 or len(lines) != 2:
        return None
    gitdir, common = (os.path.realpath(os.path.join(cwd, line)) for line in lines)
    if gitdir == common:
        return "primary"
    trees = worktree_list(cwd)
    if not trees:
        return None
    return "slot" if is_slot_path(trees[0]["path"], top) else "linked"


def _branch_specs(cwd: str, branch: str | None) -> list[str]:
    if not branch:
        return []
    named = branch_spec(branch)
    return sorted(set(_read_specs(cwd, branch)[1]) | ({named} if named else set()))


def cmd_state(args) -> int:
    cwd = os.getcwd()
    errors: list[dict] = []
    env = _inert_env(cwd, errors)
    code, top = _run(cwd, "rev-parse", "--show-toplevel", env=env)
    if code != 0:
        return refuse({"code": "git-state-not-repository",
                       "message": "the current directory is not inside a git repository"},
                      args.json)
    remotes = {}
    for name in _lines(cwd, "remote", env=env, errors=errors):
        code, url = _run(cwd, "remote", "get-url", "--", name, env=env)
        remotes[name] = without_credentials(url.strip()) if code == 0 else None
        if code != 0:
            errors.append(_error(("remote", "get-url"), code, f"remote {name} url unreadable"))
    branch = "".join(_lines(cwd, "branch", "--show-current", env=env, errors=errors)) or None
    payload = {
        "ok": True,
        "root": top.strip(),
        "branch": branch,
        "branchSpecs": _branch_specs(cwd, branch),
        "checkout": _checkout(cwd, top.strip(), env),
        "status": _status(cwd, env, errors),
        "staged": _names(cwd, "diff", "--cached", "--name-only", "-z", env=env, errors=errors),
        "stash": _lines(cwd, "stash", "list", env=env, errors=errors),
        "remotes": remotes,
        "errors": errors,
        "complete": not errors,
    }
    human = [f"branch: {payload['branch'] or '(detached)'}",
             f"branch specs: {', '.join(payload['branchSpecs']) or 'none'}",
             f"checkout: {payload['checkout']}",
             f"status: {len(payload['status'])} entries", f"staged: {len(payload['staged'])} path(s)",
             f"stash: {len(payload['stash'])} entries",
             *(f"remote {n}: {u}" for n, u in remotes.items())]
    human += [f"ERROR {e['read']} (exit {e['code']}): {e['message']}" for e in errors]
    emit(args.json, payload, "\n".join(human))
    return 0
