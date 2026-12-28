"""A turn among the writers of one clone: an advisory lock in its common git directory.

A courtesy only. Whoever writes under it still moves its ref by compare-and-swap, so a turn that
cannot be taken (no repository found, a file system with no locks, the wait ended) lets the caller
go on. The operating system drops the lock with the process that held it. Never hold it over the
network.
"""

from __future__ import annotations

import contextlib
import errno
import os
import random
import time

from quenching.common.git import time_left

TURN_FILE = "quenching-write.turn"
WAIT_S = 10.0
_MAX_PAUSE_S = 0.05
#: What a lock already held answers; `EDEADLK` is Windows' own word for it.
_HELD = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}

if os.name == "nt":
    import msvcrt

    def _try(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _release(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _release(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


def turn_file(root: str) -> str | None:
    """The lock file of the repository `root` is in, one for a clone and all its worktrees; None
    when none is found. Read from `.git` and `commondir`: a lone writer starts no git for it."""
    folder = os.path.abspath(root)
    while not os.path.exists(dot := os.path.join(folder, ".git")):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    try:
        if os.path.isfile(dot):                 # a worktree: `gitdir: <its own git directory>`
            dot = os.path.join(folder, _read(dot).removeprefix("gitdir:").strip())
        common = os.path.join(dot, "commondir")
        if os.path.isfile(common):
            dot = os.path.join(dot, _read(common))
    except (OSError, UnicodeError):
        return None
    return os.path.join(os.path.realpath(dot), TURN_FILE)


@contextlib.contextmanager
def turn(root: str):
    """Hold the turn of the clone at `root` for the block, waiting at most `WAIT_S` and no longer
    than the thread's deadline. Yields whether somebody else had it, so whatever was read before
    is read again."""
    fd, held, waited = None, False, False
    try:
        if path := turn_file(root):
            with contextlib.suppress(OSError):
                fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
        if fd is not None:
            left = time_left()
            stop = time.monotonic() + (WAIT_S if left is None else min(WAIT_S, left))
            pause = 0.001
            while not held:
                try:
                    _try(fd)
                    held = True
                except OSError as exc:
                    if exc.errno not in _HELD:
                        break
                    waited = True
                    if time.monotonic() >= stop:
                        break
                    time.sleep(random.uniform(pause / 2, pause))
                    pause = min(pause * 1.5, _MAX_PAUSE_S)
        yield waited
    finally:
        if fd is not None:
            if held:
                with contextlib.suppress(OSError):
                    _release(fd)
            os.close(fd)
