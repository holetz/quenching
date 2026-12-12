"""Count the gates and full suites running on this machine, one number per run.

`pgrep -fc verify_repo.sh` counts processes, and one gate is three of them (`bash -c`, `timeout`,
`sh`), plus any shell whose command line merely contains the string; it also cannot see a full
`pytest` run started outside the gate. This is a lock-directory semaphore instead: `verify_repo.sh`
and a whole-suite `scripts.toolchain.test` run take one entry under the repository's git common
directory (shared by every worktree and slot of the clone) and drop it when they end, so the count
does not depend on how the caller wrapped the command.

    python -m scripts.toolchain.gate_lock acquire [--pid N] [--kind gate|suite] [--max N]
    python -m scripts.toolchain.gate_lock release ENTRY
    python -m scripts.toolchain.gate_lock count

`acquire` prints the entry name (stdout) and takes the first free slot of `--max` (default 64) with
an atomic `mkdir`; exit 1 and no output when every slot is taken, which is how a worker asks
"fewer than two running?" in one step. `count` prints the live entries. An entry is live while its
owner pid is alive (POSIX) and for no longer than `STALE_SECONDS` (any platform), so a killed run
leaks nothing for longer than that. `QUENCHING_GATE_LOCK_ROOT` moves the directory. Stdlib only.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

ROOT_ENV = "QUENCHING_GATE_LOCK_ROOT"
HELD_ENV = "QUENCHING_GATE_LOCK_HELD"  # set by the run that holds an entry; a nested run adds none
STALE_SECONDS = 12 * 3600.0
NO_OWNER_GRACE = 60.0  # an entry between its `mkdir` and its owner file
DEFAULT_MAX = 64
OWNER = "owner.json"


def lock_root(cwd: pathlib.Path | None = None) -> pathlib.Path:
    """`<git common dir>/quenching-gate-locks`, so every worktree of the clone shares one count."""
    override = os.environ.get(ROOT_ENV)
    if override:
        return pathlib.Path(override)
    try:
        done = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                              cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False)
        common = done.stdout.strip() if done.returncode == 0 else ""
    except OSError:
        common = ""
    base = pathlib.Path(common) if common else pathlib.Path(os.environ.get("TMPDIR", "/tmp"))
    return base / "quenching-gate-locks"


def _alive(pid: int) -> bool:
    if os.name == "nt":  # `os.kill(pid, 0)` terminates the process there; age alone decides
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _live(entry: pathlib.Path, now: float) -> bool:
    try:
        age = now - entry.stat().st_mtime
    except OSError:
        return False
    try:
        pid = int(json.loads((entry / OWNER).read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return age <= NO_OWNER_GRACE
    return age <= STALE_SECONDS and _alive(pid)


def entries(root: pathlib.Path) -> list[pathlib.Path]:
    """The live entries; a dead or stale one is removed on the way."""
    if not root.is_dir():
        return []
    now = time.time()
    live = []
    for entry in sorted(root.glob("slot-*")):
        if not entry.is_dir():
            continue
        if _live(entry, now):
            live.append(entry)
        else:
            shutil.rmtree(entry, ignore_errors=True)
    return live


def acquire(root: pathlib.Path, pid: int, kind: str = "gate", limit: int = DEFAULT_MAX) -> str | None:
    """The first free slot, or `None` when all `limit` are held by live runs."""
    root.mkdir(parents=True, exist_ok=True)
    entries(root)  # reap the dead before looking for a free index
    for index in range(max(1, limit)):
        entry = root / f"slot-{index}"
        try:
            entry.mkdir()
        except FileExistsError:
            continue
        owner = {"pid": pid, "kind": kind, "cwd": os.getcwd(),
                 "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        (entry / OWNER).write_text(json.dumps(owner) + "\n", encoding="utf-8")
        return entry.name
    return None


def release(root: pathlib.Path, name: str) -> bool:
    entry = root / pathlib.Path(name).name
    if not entry.name.startswith("slot-") or not entry.is_dir():
        return False
    shutil.rmtree(entry, ignore_errors=True)
    return True


def count(root: pathlib.Path) -> int:
    return len(entries(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gate_lock", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)
    taker = sub.add_parser("acquire")
    taker.add_argument("--pid", type=int, default=os.getppid())
    taker.add_argument("--kind", choices=("gate", "suite"), default="gate")
    taker.add_argument("--max", dest="limit", type=int, default=DEFAULT_MAX)
    dropper = sub.add_parser("release")
    dropper.add_argument("entry")
    sub.add_parser("count")
    args = parser.parse_args(argv)
    root = lock_root()
    if args.action == "acquire":
        name = acquire(root, args.pid, args.kind, args.limit)
        if name is None:
            print(f"gate lock: all {args.limit} slot(s) are held", file=sys.stderr)
            return 1
        print(name)
        return 0
    if args.action == "release":
        return 0 if release(root, args.entry) else 1
    print(count(root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
