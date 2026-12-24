"""Whose checkout this is: the one rule every text that decides isolation reads, as
`cq git state`'s `isolation`.

With a spec, `own` when the record's `work` is the current branch; or, with no record or one whose
branch no longer exists, when the name or the `quenching-specs:` marking gives the id; or in a
linked, non-slot worktree (the harness's, or one the person made by hand) on a branch that is no
spec's. Without one, `own` on a work branch of no spec. Never on the base, the release branch or
detached. A read that failed gives `own: false` and an entry in `errors`."""
from __future__ import annotations

import os
import re

from quenching.common.config import GitFlowRefusal, find_repo_root
from quenching.common.worktree_list import worktree_list
from quenching.git.audit import _error, _run
from quenching.git.base import branch_flow
from quenching.git.slots import is_slot_path
from quenching.git.slugs import LINE_RE
from quenching.specs.backends import open_backend
from quenching.specs.parse.records import record_of, unreadable_record

# Wider than `workref.branch_spec`, which names work branches: `feature/12-x` or `fix/12` is
# still spec 12's, and taking it for a branch of no spec would adopt it.
_NAMED = re.compile(r"(?:^|/)(?!\d{4}-\d{2}-\d{2})(\d+)(?:-[^/]*)?$")


class _Unread(Exception):
    def __init__(self, why: str, read: tuple, code: int, message: str) -> None:
        super().__init__(message)
        self.why, self.entry = why, _error(read, code, message)


def _read(cwd: str, env: dict, why: str, *argv: str, missing: int | None = None) -> str:
    code, out = _run(cwd, *argv, env=env)
    if code != 0 and code != missing:
        raise _Unread(why, argv[:2], code, f"git {argv[0]} failed")
    return out if code == 0 else ""


def _ids(cwd: str, env: dict, branch: str) -> tuple[set[str], set[str]]:
    """The spec ids the branch's name gives, and those its marking does."""
    named = _NAMED.search(branch)
    text = _read(cwd, env, "marking-unreadable", "config", "--get",
                 f"branch.{branch}.description", missing=1)
    marked = {s.strip() for line in text.splitlines() if (m := LINE_RE.match(line))
              for s in m.group(1).split(",") if s.strip()}
    return ({named[1]} if named else set()), marked


def _records(cwd: str, branch: str) -> dict[str, dict]:
    """`{id: branch record}` of every live spec in the store."""
    try:
        backend, err = open_backend(find_repo_root(cwd))
        if err:
            raise ValueError(err.get("message", "the store does not open"))
        ids = [row["id"] for row in backend.list_specs() if row["phase"] != "archive"]
        infos = backend.read_specs(ids) if ids else {}
        found = {}
        for sid, info in infos.items():
            raw = unreadable_record(info, "branch") if info else ""
            if info is None or (raw and branch in raw):
                raise ValueError(f"spec {sid} cannot be read")
            found[str(sid)] = record_of(info, "branch")
        return found
    except Exception as exc:  # any store failure: the owner is unknown, never nobody
        raise _Unread("store-unreadable", ("specs", "read"), 1, str(exc)) from exc


def _linked(cwd: str, env: dict, top: str) -> bool:
    """Whether this is a linked worktree outside the slot pool."""
    lines = _read(cwd, env, "git-unreadable", "rev-parse", "--git-dir",
                  "--git-common-dir").splitlines()
    trees = worktree_list(cwd)
    if len(lines) != 2 or not trees:
        raise _Unread("git-unreadable", ("worktree", "list"), 1, "the worktrees cannot be listed")
    gitdir, common = (os.path.realpath(os.path.join(cwd, line)) for line in lines)
    return gitdir != common and not is_slot_path(trees[0]["path"], top)


def _decide(cwd: str, env: dict, top: str, branch: str | None, spec: str | None) -> tuple[bool, str]:
    if not branch:
        return False, "detached"
    try:
        flow = branch_flow(cwd)
    except GitFlowRefusal as exc:
        raise _Unread("flow-unreadable", ("git", "base"), 2, exc.err["message"]) from exc
    if branch == flow["base"]:
        return False, "base"
    if branch == flow["releaseBranch"]:
        return False, "release"
    named, marked = _ids(cwd, env, branch)
    ids = named | marked
    if spec is None and ids:
        return False, "other-spec"
    records = _records(cwd, branch)
    recorded = {sid for sid, record in records.items() if record.get("work") == branch}
    if spec is None:
        return (False, "other-spec") if recorded else (True, "work-branch")
    if spec not in records:
        raise _Unread("spec-unknown", ("specs", "read"), 1, f"no live spec {spec}")
    work = records[spec].get("work")
    if work == branch:
        return True, "record"
    others = (ids | recorded) - {spec}
    if work and _read(cwd, env, "git-unreadable", "for-each-ref", "--format=%(refname)",
                      f"refs/heads/{work}", f"refs/remotes/*/{work}").strip():
        return False, "other-spec" if others and spec not in ids else "record-elsewhere"
    if spec in ids:
        return True, "name" if spec in named else "marking"
    if others:
        return False, "other-spec"
    return (True, "linked") if _linked(cwd, env, top) else (False, "no-spec")


def isolation(cwd: str, env: dict, top: str, branch: str | None, spec: str | None,
              errors: list[dict]) -> dict:
    """`{own, why}` for `spec` (or for no spec) on this checkout."""
    if errors:
        return {"own": False, "why": "git-unreadable"}
    try:
        own, why = _decide(cwd, env, top, branch, spec)
    except _Unread as exc:
        errors.append(exc.entry)
        own, why = False, exc.why
    return {"own": own, "why": why}
