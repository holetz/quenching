"""`memory` — the folder where Claude Code keeps the current repository's project memory.

The caller deletes files from the folder this verb names, so it never looks above the repository,
and it says when the folder is not proven to be this repository's alone: two directories such as
`a_b` and `a-b` share one. The proof is the directory its session transcripts recorded. No folder
of another project is ever listed."""
from __future__ import annotations

import os
from pathlib import Path

from quenching.common.output import FINDINGS, OK, emit, refuse
from quenching.session.transcript import project_dirs, projects_root, repository_dirs, started_in
from quenching.session.worktrees import _common_dir, _main_path, same_repository


def _places(cwd: Path) -> list[Path]:
    """`cwd` up to its checkout's root, then the main checkout, where a worktree's memory lives."""
    common = _common_dir(os.fspath(cwd))
    main = _main_path(common, os.fspath(cwd)) if common else None
    return list(dict.fromkeys([*repository_dirs(cwd), *([Path(main)] if main else [])]))


def _row(place: Path, project: Path, cwd: Path) -> dict:
    own = foreign = 0
    for transcript in project.glob("*.jsonl"):
        where = started_in(transcript)
        if where is not None:
            here = same_repository(where, cwd)
            own, foreign = own + here, foreign + (not here)
    files = sorted(f.name for f in (project / "memory").glob("*.md"))
    return {"directory": str(project / "memory"), "of": str(place),
            "confirmed": own > 0 and foreign == 0, "ownSessions": own, "foreignSessions": foreign,
            "memories": sum(name != "MEMORY.md" for name in files), "files": files}


def locate(cwd: Path, root: Path) -> dict | None:
    """The nearest folder that holds memory and is proven this repository's; without one, the
    nearest that holds memory, then the nearest empty one."""
    folders = project_dirs(root)
    rows = [_row(place, project, cwd) for place in _places(cwd) for project in folders(place)
            if (project / "memory").is_dir()]
    rows.sort(key=lambda row: (not row["files"], not row["confirmed"]))   # stable: nearest first
    return rows[0] if rows else None


def cmd_memory(args) -> int:
    cwd = Path.cwd().resolve()
    row = locate(cwd, projects_root())
    if row is None:
        return refuse({"code": "se-no-memory", "message": f"no memory folder for the repository of {cwd}"},
                      args.json)
    unproven = bool(row["files"]) and not row["confirmed"]
    payload = {"ok": not unproven, **row}
    lines = [f"{row['directory']}  {row['memories']} memories, of {row['of']}", *(f"  {f}" for f in row["files"])]
    if unproven:
        payload["code"] = "se-memory-unconfirmed"
        payload["message"] = ("this folder is not proven to belong to this repository alone "
                              f"({row['ownSessions']} session(s) of it, {row['foreignSessions']} of another "
                              "directory): delete nothing before a person confirms the path")
        lines.append(payload["message"])
    emit(args.json, payload, "\n".join(lines))
    return FINDINGS if unproven else OK
