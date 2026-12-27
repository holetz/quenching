"""The files the dependency check reads, as one commit holds them (spec 3189).

A release is of a commit, not of the checkout. The files are copied out of that commit's tree into a
temporary folder that is its own repository top, and the readers of the checkout run on it. Nothing
is checked out, fetched or written in the repository, and `checkout` and `archive` are never used:
the first changes the tree, the second honours `export-ignore`."""
from __future__ import annotations

import os
import posixpath
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from quenching.common.config import CONFIG_FILES, DEFAULT_PROVIDER, active_provider
from quenching.common.ecosystems import is_read
from quenching.common.git import _git_run, path_text
from quenching.specs.selective import load_vulnerability_policy

# No replace ref stands in for what the host holds, and a partial clone is never filled in here.
_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"}
_LINK = "120000"


class Unreadable(Exception):
    """git could not tell what the commit holds."""


@dataclass
class Snapshot:
    sha: str
    root: Path                       # the folder that answers for the root that was asked
    checkout: Path                   # that root itself
    top: Path                        # the temporary folder, the top of the copied tree
    files: list[str] = field(default_factory=list)              # written, relative to `root`
    listed: set[str] = field(default_factory=set)               # named by the commit, likewise
    unreadable: dict[str, str] = field(default_factory=dict)    # path in the commit -> why


def _git(repo: str, *argv: str) -> tuple[int, str, str]:
    return _git_run(repo, *argv, env={**os.environ, **_ENV}, raw=True)


def commit_of(repo: str, rev: str) -> str | None:
    """The sha of the commit `rev` names, None when it names none."""
    code, out, _err = _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options",
                           f"{rev}^{{commit}}")
    return out.strip() if code == 0 else None


def _entries(repo: str, sha: str) -> list[tuple[str, str, str, str]]:
    """`(mode, type, oid, path)` of every entry of the commit's tree."""
    code, out, err = _git(repo, "ls-tree", "-r", "-z", "--full-tree", sha)
    if code != 0:
        raise Unreadable(f"git could not list the tree of {sha}: {err.strip()}")
    rows = []
    for record in filter(None, out.split("\0")):
        head, _, path = record.partition("\t")
        rows.append((*head.split(" ", 2), path))
    return rows


def _place(top: Path, path: str) -> Path | None:
    """Where `path` is written, None when it would leave the folder or enter a `.git`."""
    parts = path.split("/")
    if any(part in ("", ".", "..") or part.lower() == ".git" or os.sep in part
           or (os.altsep and os.altsep in part) or (os.name == "nt" and ":" in part)
           for part in parts):
        return None
    return top.joinpath(*parts)


def _copy(repo: str, oid: str, target: Path) -> str | None:
    """Write one blob; why it could not be, None when it was."""
    code, out, _err = _git(repo, "cat-file", "blob", oid)
    if code != 0:
        return "git could not read it at that commit"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "xb") as handle:   # two names one file system holds as one stay apart
            handle.write(out.encode("utf-8", "surrogateescape"))
    except (OSError, ValueError):
        return "it could not be copied out of the commit"
    return None


def materialize(repo: str, sha: str, folder: str, *, only=is_read) -> Snapshot:
    """Copy the files of `sha` the check reads into `folder`. `repo` is the root that was asked
    about, the top of the repository or a folder below it."""
    code, out, err = _git(repo, "rev-parse", "--show-prefix")
    if code != 0:
        raise Unreadable(f"git could not place {repo} in its repository: {err.strip()}")
    prefix = out.strip("\n")
    top = Path(folder)
    (top / ".git").mkdir()   # stops every search for a configuration or a repository above
    (top / prefix).mkdir(parents=True, exist_ok=True)
    snapshot = Snapshot(sha, top / prefix, Path(repo), top)
    for mode, kind, oid, path in _entries(repo, sha):
        if kind != "blob":   # a submodule is another tree
            continue
        link = mode == _LINK
        if link and posixpath.basename(path) in (".agents", ".claude"):
            _linked_home(repo, sha, oid, path, prefix)
        # A folder below the top has its own workflows, as it has in the checkout.
        if not only(path.removeprefix(prefix)):
            continue
        name = path_text(path)
        if name.startswith(prefix):
            snapshot.listed.add(name[len(prefix):])
        target = _place(top, path)
        why = ("it is a symbolic link, which is not followed" if link
               else "its name is not UTF-8" if name != path
               else "its path leaves the folder" if target is None
               else _copy(repo, oid, target))
        if why:
            snapshot.unreadable[name] = why
        elif path.startswith(prefix):
            snapshot.files.append(path[len(prefix):])
    return snapshot


def _linked_home(repo: str, sha: str, oid: str, path: str, prefix: str) -> None:
    """A configuration folder that is a link to anything but its twin may hide a declaration."""
    folder = posixpath.dirname(path)
    if folder and not prefix.startswith(folder + "/"):
        return
    code, out, _err = _git(repo, "cat-file", "blob", oid)
    if code != 0 or out.rstrip("/") not in (".agents", ".claude"):
        raise Unreadable(f"`{path}` is a symbolic link at {sha}, so the configuration it holds "
                         "cannot be read")


def _is_configuration(path: str) -> bool:
    return any(path == name or path.endswith(f"/{name}") for name in CONFIG_FILES)


def hidden(snapshot: Snapshot) -> str:
    """Why a configuration file the commit lists could not be read, "" when each could: read as
    undeclared, it would turn a block off in silence."""
    return "; ".join(f"at {snapshot.sha[:12]}, {path}: {why}"
                     for path, why in snapshot.unreadable.items() if _is_configuration(path))


def policy_root(snapshot: Snapshot, repo: str) -> str:
    """Where the policy of the commit is loaded from. Another provider than the file one holds no
    file in the commit, so it is asked about the repository."""
    provider = active_provider()[0]
    return str(snapshot.root) if provider is not None and provider.name == DEFAULT_PROVIDER else repo


def named(refusal: dict, snapshot: Snapshot) -> dict:
    """A refusal that names the commit instead of the temporary folder."""
    if "message" not in refusal:
        return refusal
    return {**refusal, "message": refusal["message"].replace(str(snapshot.top) + os.sep,
                                                             f"{snapshot.sha[:12]}:")}


def policy_at(repo: str, sha: str) -> tuple[str | None, dict]:
    """The vulnerability policy `sha` declares, or a refusal."""
    with tempfile.TemporaryDirectory(prefix="cq-policy-") as folder:
        try:
            snapshot = materialize(repo, sha, folder, only=_is_configuration)
        except Unreadable as failed:
            return None, {"code": "tc-revision-unreadable", "message": str(failed)}
        if why := hidden(snapshot):
            return None, {"code": "tc-revision-unreadable", "message": why}
        policy, refusal = load_vulnerability_policy(policy_root(snapshot, repo))
        return policy, named(refusal, snapshot)
