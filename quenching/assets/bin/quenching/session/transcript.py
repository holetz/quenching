"""Where a session transcript lives, and how a cwd is spelled to find it.

Moved verbatim out of the pre-refactor session script."""
from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path

from quenching.common.paths import claude_project_name, claude_project_names

encode_cwd = claude_project_name


def projects_root() -> Path:
    """Return an explicitly configured transcript root or the active platform's root."""
    configured = os.environ.get("QUENCHING_TRANSCRIPTS_ROOT")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".claude" / "projects"


NAME_IT = "pass the session id to read another session"


def repository_dirs(cwd: Path) -> list[Path]:
    """`cwd` and its parents up to the checkout's root, then the main checkout when it contains this
    worktree. Outside a repository, `cwd` alone: nothing above it is known to be the same project."""
    from quenching.session.worktrees import _common_dir, _main_path  # circular at module level
    dirs: list[Path] = []
    for p in (cwd, *cwd.parents):
        dirs.append(p)
        if os.path.lexists(p / ".git"):
            common = _common_dir(os.fspath(p))
            main = _main_path(common, os.fspath(p)) if common else None
            return [*dirs, Path(main)] if main and Path(main) in p.parents else dirs
    return [cwd]


def started_in(transcript: Path) -> str | None:
    """The first `cwd` a transcript records: where its session started, whatever it entered later."""
    try:
        with transcript.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"cwd"' not in line:
                    continue
                try:
                    where = json.loads(line).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if isinstance(where, str) and where:
                    return where
    except OSError:
        pass
    return None


def ran_here(transcript: Path, cwd: Path) -> bool:
    """Whether a transcript is of `cwd`'s repository. The folder name does not say: `a.b`, `a_b`
    and `a/b` share one. A transcript that records no directory is not confirmed."""
    from quenching.session.worktrees import same_repository  # circular at module level
    where = started_in(transcript)
    return where is not None and same_repository(where, cwd)


def own_sessions(project: Path, cwd: Path) -> Iterator[Path]:
    """The sessions in `project` that ran in `cwd`'s repository, newest first."""
    files = sorted(project.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    return (f for f in files if ran_here(f, cwd))


def project_dirs(root: Path):
    """`folders(path)`: the existing folders of `path` under `root`, the current spelling first."""
    # .lower(): a Windows drive letter's case is not stable (c:\ vs C:\); the rest is exact.
    # An exact name wins, so two projects that differ only in case never hide each other.
    dirs = [d for d in root.glob("*") if d.is_dir()]
    have = {d.name.lower(): d for d in dirs} | {d.name: d for d in dirs}

    def folders(path) -> list[Path]:
        hits = (have.get(name) or have.get(name.lower()) for name in claude_project_names(path))
        return list(dict.fromkeys(hit for hit in hits if hit))
    return folders


def resolve_project_dir(cwd: Path, beyond: bool = False) -> tuple[Path | None, str]:
    """The transcript directory for `cwd`, nearest first, never above its repository.

    A subdirectory has no directory of its own and falls back to its checkout, and a worktree inside
    the main checkout to that one. A directory above the repository holds other conversations, so
    only `beyond` (a session already named by its id) walks there. Without it, a directory counts
    only when it holds a session of this repository (`own_sessions`).
    """
    root = projects_root()
    if not root.is_dir():
        return None, f"no transcript root at {root}"
    folders = project_dirs(root)
    unconfirmed = None
    for p in (cwd, *cwd.parents) if beyond else repository_dirs(cwd):
        for hit in folders(p):
            if beyond or next(own_sessions(hit, cwd), None) is not None:
                return hit, "exact" if p == cwd else f"ancestor {p}"
            unconfirmed = unconfirmed or hit
    if unconfirmed:
        return None, f"no transcript in {unconfirmed} is confirmed as of {cwd}'s repository; {NAME_IT}"
    return None, f"no transcript directory for {cwd} inside its repository; {NAME_IT}"


def resolve_transcript(arg: str | None, cwd: Path) -> tuple[Path | None, str]:
    """An explicit path, a bare session id, or the most recent session of `cwd`'s repository."""
    if arg:
        p = Path(arg).expanduser()
        if p.is_file():
            return p, "explicit path"
        d, how = resolve_project_dir(cwd, beyond=True)
        if d is not None:
            byid = d / f"{arg}.jsonl"
            if byid.is_file():
                return byid, f"session id in {how} project dir"
        # A sibling worktree has no project dir of its own and no ancestor that is the checkout's,
        # so a session id is also looked up across every project dir: ids are unique.
        root = projects_root()
        hits = sorted(root.glob(f"*/{arg}.jsonl")) if root.is_dir() and "/" not in arg else []
        if len(hits) == 1:
            return hits[0], "session id across project dirs"
        if len(hits) > 1:
            return None, f"session id {arg} is ambiguous across project dirs"
        return None, f"no transcript at {arg}"
    d, how = resolve_project_dir(cwd)
    if d is None:
        return None, how
    return next(own_sessions(d, cwd)), f"most recent in {how} project dir"
