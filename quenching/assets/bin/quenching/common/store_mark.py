"""The note a clone keeps that its specs are in Postgres, so a configuration file that is lost, broken or
hidden is not taken for a choice of git.

One file for each folder whose configuration named the Postgres store the clone used, in the common folder
of git: every worktree of the clone shares it, and git versions nothing of it. Its name is a hash of the
folder, which it holds. A repository that never used Postgres has no such folder, and pays one look for
it."""
from __future__ import annotations

import contextlib
import os
import re

from quenching.common.checkouts import _checkout_root, _common_dir

MARKS = "quenching-postgres"
DECLARE = 'write `"backend": "git"` in the file if the specs are on the `quenching` branch'


def _marks(folder: str) -> str | None:
    common = _common_dir(folder)
    return os.path.join(common, MARKS) if common and os.path.isdir(common) else None


def _below(folder: str) -> str:
    """The path of `folder` from the top of its checkout, with `/`; empty at the top."""
    top = _checkout_root(folder) or folder
    below = os.path.relpath(os.path.realpath(folder), top)
    return "" if below == "." else below.replace(os.sep, "/")


def _mark(marks: str, folder: str) -> str:
    """The file that stands for `folder`."""
    import hashlib      # only a clone that used Postgres pays for it
    name = hashlib.sha256(_below(folder).encode("utf-8", "surrogateescape")).hexdigest()
    return os.path.join(marks, f"at-{name}")


def _look(path: str) -> bool | None:
    """Whether `path` is there; None when that cannot be read."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    return True


def _places(home: str, checkouts: tuple[str, ...]) -> dict[str, str]:
    """Common folder of git -> the folder noted there: `home`, and each of `checkouts` with another one. A
    worktree of the same clone has none of its own, and would stand for the whole repository."""
    places: dict[str, str] = {}
    for folder in (home, *checkouts):
        if marks := _marks(folder):
            places.setdefault(marks, folder)
    return places


def note(home: str, *checkouts: str) -> None:
    """Remember that this clone used the Postgres store of `home`, which governs `checkouts` too. A note that
    cannot be written stops nothing."""
    for marks, folder in _places(home, checkouts).items():
        with contextlib.suppress(OSError, ValueError):
            if not os.path.isfile(mark := _mark(marks, folder)):
                os.makedirs(marks, exist_ok=True)
                with open(mark, "w", encoding="utf-8", errors="surrogateescape") as handle:
                    handle.write(_below(folder))


def _submodules(folder: str) -> list[str]:
    """The submodules checked out below `folder`, at any depth, that no configuration file of their own or
    of a folder in between governs: the file of `folder` does."""
    from quenching.common.config import CONFIG_FILES      # it imports this module
    top = _checkout_root(folder) or folder
    try:
        with open(os.path.join(top, ".gitmodules"), encoding="utf-8", errors="surrogateescape") as handle:
            listed = re.findall(r"^\s*path\s*=\s*(.+?)\s*$", handle.read(), re.MULTILINE)
    except OSError:
        return []
    home, found = os.path.realpath(folder), []
    for name in listed:
        inside = current = os.path.realpath(os.path.join(top, name))
        if not current.startswith(home + os.sep) or not os.path.lexists(os.path.join(current, ".git")):
            continue
        while current != home and not any(os.path.isfile(os.path.join(current, file)) for file in CONFIG_FILES):
            current = os.path.dirname(current)
        if current == home:
            found += [inside, *_submodules(inside)]
    return found


def forget(home: str, *checkouts: str) -> None:
    for marks, folder in _places(home, (*checkouts, *_submodules(home))).items():
        with contextlib.suppress(OSError, ValueError):
            os.unlink(_mark(marks, folder))


def held(folder: str) -> bool:
    """Whether this clone used the Postgres store of `folder` and nothing took the note back. A folder of
    notes that is there and cannot be read counts as one that holds it."""
    marks = _marks(folder)
    return bool(marks) and _look(marks) is not False and _look(_mark(marks, folder)) is not False


def part_below(start: str, home: str | None) -> str | None:
    """The nearest folder from `start` up that has a note, below both `home` and the top of its checkout."""
    marks = _marks(start)
    if not marks or not os.path.isdir(marks):
        return None
    current = os.path.abspath(start)
    while current != home and not os.path.lexists(os.path.join(current, ".git")):
        if _look(_mark(marks, current)):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent
    return None


def way_out(folder: str) -> str:
    """What to do about a lost file besides bringing it back."""
    return DECLARE if held(folder) else "commit the deletion if it was meant"


def refusal(root: str) -> dict | None:
    """Why the store branch of `root` is not opened: this clone used Postgres, and the configuration file
    does not say `git`. A file that says it takes the note back. None for a file that names Postgres, and in
    a clone with no note."""
    from quenching.common.config import (CONFIG_FILE, DEFAULT_PROVIDER, OWN_STORES, config_name, find_repo_root,
                                         governed_checkouts, keeps_git_store, posix_path, repository_document,
                                         store_declaration)     # it notes the marks, so it imports this module
    folder = find_repo_root(root)
    if not held(folder):
        return None
    document, info, unread = repository_document(root)
    if unread:
        return unread
    declared = store_declaration(document)
    if declared in OWN_STORES:
        if keeps_git_store(document) and info["name"] == DEFAULT_PROVIDER:
            forget(*governed_checkouts(folder))
        return None
    below = _below(folder)
    top = f"{below}/" if below else ""          # a file is named from the top of the repository
    name = top + posix_path(config_name(info["path"]))
    if info["unparseable"]:
        why = f"cannot be read ({info['unparseable']})"
    elif not info["present"]:
        why = "is not there"
    elif declared == "undeclared":
        why = "names no spec store"
    else:
        why = f"names `{document['backend'].strip()}` as the spec store"
    back = f"bring back the {name} that names `postgres`"
    if info.get("shadowedPath"):
        home = top + posix_path(CONFIG_FILE)
        why += f", and it is read in the place of {home}"
        back = f"remove {name} if {home} names `postgres`"
    remedy = f"{back}, or {DECLARE}"
    said = "this clone kept its specs in Postgres"
    if _look(_mark(_marks(folder), folder)) is None:
        said = f"the folder `{MARKS}` of the git directory, which says whether {said}, cannot be read"
    return {"code": "sp-store-was-postgres", "exit": 2, "config": name, "remedy": remedy,
            "message": f"{said}, and {name} {why}; no spec was read or written — {remedy}"}
