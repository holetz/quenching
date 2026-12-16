"""Where a session transcript lives, and how a cwd is spelled to find it.

Moved verbatim out of the pre-refactor session script."""
from __future__ import annotations

import os
from pathlib import Path

# Claude Code encodes a project's cwd by replacing \ / : . with '-'. chr(92) IS the
# backslash, spelled this way so no quoting layer can eat the escape. Same rule as
# /quenching-knowledge import-memory uses to find `memory/` — one encoding, not two.
PUNCT = set(chr(92) + "/:.")


def encode_cwd(path) -> str:
    return "".join("-" if c in PUNCT else c for c in str(path))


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


def resolve_project_dir(cwd: Path, beyond: bool = False) -> tuple[Path | None, str]:
    """The transcript directory for `cwd`, nearest first, never above its repository.

    A subdirectory has no directory of its own and falls back to its checkout, and a worktree inside
    the main checkout to that one. A directory above the repository holds other conversations, so
    only `beyond` (a session already named by its id) walks there.
    """
    root = projects_root()
    if not root.is_dir():
        return None, f"no transcript root at {root}"
    # .lower(): a Windows drive letter's case is not stable (c:\ vs C:\); the rest is exact.
    have = {d.name.lower(): d for d in root.glob("*") if d.is_dir()}
    for p in (cwd, *cwd.parents) if beyond else repository_dirs(cwd):
        hit = have.get(encode_cwd(p).lower())
        if hit is not None:
            return hit, "exact" if p == cwd else f"ancestor {p}"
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
    files = sorted(d.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    if not files:
        return None, f"no transcript files in {d}; {NAME_IT}"
    return files[0], f"most recent in {how} project dir"
