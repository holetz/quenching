"""The worktrees git registers, read once for every verb that acts on one.

`git worktree list --porcelain -z` is asked first. A git older than 2.36 does not know `-z`, so a
failed read is asked again without it; a second failure is a refusal, never an empty list: a pool
read as empty cuts a new folder on every `acquire` and leaves every slot unreleasable.

Without `-z` git prints the path raw, so a line break in a folder name starts a line of its own and
the path reads as another folder's. These paths feed `worktree remove`, so the read is refused
unless no registered path carries a line break and every line is one git prints."""
from __future__ import annotations

import os
import re

from quenching.common.config import GitFlowRefusal
from quenching.common.git import _git_run, unquote_path
from quenching.common.output import REFUSAL
from quenching.common.paths import native_path

_NO_ANSWER = (124, 127)   # a timeout, or no git to run: the second form would fail the same way
_HEAD = re.compile(r"HEAD [0-9a-f]{40,64}")


def _refusal(message: str) -> GitFlowRefusal:
    return GitFlowRefusal({"code": "git-worktree-list-failed", "exit": REFUSAL,
                           "message": f"{message}; nothing was changed"})


def _broken_path(cwd: str, safe: tuple[str, ...]) -> str | None:
    """The first registered path that carries a line break, from the files git keeps; raises when
    they do not read."""
    code, out, err = _git_run(cwd, *safe, "rev-parse", "--path-format=absolute",
                              "--git-common-dir", raw=True)
    if code != 0:
        raise _refusal(f"git could not name its common directory: {err.strip() or code}")
    common = out.removesuffix("\n")
    if "\n" in common:
        return common
    entries = os.path.join(common, "worktrees")
    try:
        for name in sorted(os.listdir(entries)) if os.path.isdir(entries) else ():
            pointer = os.path.join(entries, name, "gitdir")
            if not os.path.isfile(pointer):
                continue   # git does not list an entry without one
            with open(pointer, "rb") as stream:
                path = os.fsdecode(stream.read()).rstrip()
            if "\n" in path:
                return os.path.dirname(path)
    except OSError as exc:
        raise _refusal(f"the registered worktrees could not be read: {exc}") from exc
    return None


def _in_order(fields: list[str]) -> bool:
    """Whether one record holds only the lines git prints, in the order it prints them."""
    if not fields[0].startswith("worktree "):
        return False
    rest = fields[1:]
    if rest[:1] == ["bare"]:
        rest = rest[1:]
    elif rest and _HEAD.fullmatch(rest[0]):
        # A worktree whose HEAD does not read has neither of the two lines.
        rest = rest[1:]
        if rest and (rest[0] == "detached" or rest[0].startswith("branch refs/")):
            rest = rest[1:]
    else:
        return False
    for key in ("locked", "prunable"):
        if rest and rest[0].partition(" ")[0] == key:
            rest = rest[1:]
    return not rest


def _record(fields: list[str], quoted: bool) -> dict:
    row = {"path": "", "head": None, "branch": None, "detached": False, "locked": None,
           "prunable": False}
    for field in fields:
        key, _, value = field.partition(" ")
        if key == "worktree":
            row["path"] = native_path(value)
        elif key == "HEAD":
            row["head"] = value
        elif key == "branch":
            row["branch"] = value.removeprefix("refs/heads/")
        elif key == "detached":
            row["detached"] = True
        elif key == "locked":
            row["locked"] = unquote_path(value) if quoted else value
        elif key == "prunable":
            row["prunable"] = True
    return row


def worktree_list(cwd: str) -> list[dict]:
    """`{path, head, branch, detached, locked, prunable}` of every registered worktree, the primary
    first; `branch` is None when detached, `locked` is the reason (`""` for none given) or None.
    Raises `GitFlowRefusal` when git does not answer or the answer names no path for certain."""
    from quenching.git.audit import SAFE   # deferred: `audit` reads this list too

    argv = (*SAFE, "worktree", "list", "--porcelain")
    code, out, err = _git_run(cwd, *argv, "-z", raw=True)
    plain = code != 0 and code not in _NO_ANSWER
    if plain:
        code, out, err = _git_run(cwd, *argv, raw=True)
    if code != 0:
        raise _refusal(f"git could not list the worktrees: {err.strip() or code}")
    end = "\n" if plain else "\0"
    records = [record.split(end) for record in out.split(end * 2) if record]
    if plain:
        broken = _broken_path(cwd, SAFE)
        if broken is not None:
            raise _refusal(f"the worktree path {broken!r} has a line break, which this git cannot "
                           "list apart from another path: rename the folder with `git worktree "
                           "move`, or use git 2.36 or newer")
        if not all(_in_order(fields) for fields in records):
            raise _refusal("git listed the worktrees in a form that names no path for certain")
    return [_record(fields, plain) for fields in records]
