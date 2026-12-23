"""Share the machine's worker budget across the gates that run at the same time.

`-n auto` is right on an idle machine and wrong in company: measured on this repository, one gate
alone ran in 57 s, two gates at full `auto` took 399 s, and the same two at four workers each took
227 s. What is wrong is not `auto`; it is every gate resolving `auto` against the whole machine
independently. This plugin gives them one budget.

Slots are ordinary files under the user cache, each held with the kernel's own file lock
(`flock` on POSIX, `LockFileEx` through `msvcrt.locking` on Windows). A process that dies releases
its locks with its file descriptors, so a killed gate leaks nothing and no cleanup runs on the
failure path. Each gate also registers itself, so a second gate knows how many peers are live and
takes `cores / max(2, live)` — half the machine for one gate, because the peer that starts a second
later must find its half free. Every pytest request, `-n auto` or `-n N`, is cut to that share. A
budget declared through `QUENCHING_TEST_SLOTS` is the operator's own and a lone gate may take it
whole (a dedicated runner has no peer to leave room for). A gate that finds no slot waits, printing
the holders' pids, up to `QUENCHING_TEST_SLOT_TIMEOUT` seconds (`acquire` then returns no slot). The
pytest plugin never turns that into a serial run of the whole suite: it waits `EXTRA_CYCLES` more
cycles, then fails with a clear message.

Waiting gates are served in arrival order. Each takes a numbered ticket file, locked like a slot,
and only the oldest live ticket may take slots; `queue.lock` makes reading the queue and taking them
one step. A dead waiter's ticket is unlocked by the kernel and the next scan removes it.

Load it with `-p scripts.toolchain.slots`; `scripts/toolchain/test.py` and the gate do. The
`unittest` fallback path does not, and simply runs without a budget.

Knobs (all optional):

* `QUENCHING_TEST_SLOTS` — total slots, default the physical core count;
* `QUENCHING_TEST_SLOT_ROOT` — where the slot files live;
* `QUENCHING_TEST_SLOT_TIMEOUT` — seconds to wait for a free slot (default 300).
"""

from __future__ import annotations

import atexit
import contextlib
import dataclasses
import importlib.util
import os
import pathlib
import re
import sys
import tempfile
import time

SLOTS_ENV = "QUENCHING_TEST_SLOTS"
ROOT_ENV = "QUENCHING_TEST_SLOT_ROOT"
TIMEOUT_ENV = "QUENCHING_TEST_SLOT_TIMEOUT"
# Set by a run that already holds slots; a pytest it spawns from inside a test is nested and must
# not queue behind its own parent, nor add workers the parent did not budget for. It runs serially.
HELD_ENV = "QUENCHING_TEST_SLOTS_HELD"
HAS_XDIST = importlib.util.find_spec("xdist") is not None
DEFAULT_TIMEOUT = 300.0
EXTRA_CYCLES = 3  # further waits of the plugin before it fails instead of going serial
_POLL = 0.2
_STALE_SECONDS = 5.0
_QUEUE_WAIT = 1.0
_TICKET = re.compile(r"wait-(\d+)-")


@dataclasses.dataclass
class Slot:
    """One held slot: the open descriptor is the lock, so it lives as long as this object."""

    index: int
    fd: int

    def release(self) -> None:
        if self.fd < 0:
            return
        with contextlib.suppress(OSError):
            _unlock(self.fd)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        self.fd = -1


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def _open(path: pathlib.Path) -> int:
    flag = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flag, 0o600)
    if os.fstat(fd).st_size == 0:
        os.write(fd, b"0")
    return fd


def cache_root(environ=None, platform: str | None = None) -> pathlib.Path:
    """The user's cache directory, per platform, with a temp-dir fallback."""
    env = os.environ if environ is None else environ
    system = (platform or sys.platform).lower()
    if system.startswith("win"):
        base = env.get("LOCALAPPDATA") or env.get("APPDATA")
        if base:
            return pathlib.Path(base)
        return pathlib.Path(tempfile.gettempdir())
    base = env.get("XDG_CACHE_HOME")
    if base:
        return pathlib.Path(base)
    home = env.get("HOME")
    if home:
        return pathlib.Path(home) / ".cache"
    return pathlib.Path(tempfile.gettempdir())


def slot_root(environ=None, platform: str | None = None) -> pathlib.Path:
    """Where the slot and registration files live; the env override wins."""
    env = os.environ if environ is None else environ
    override = env.get(ROOT_ENV)
    root = pathlib.Path(override) if override else cache_root(env, platform) / "quenching" / "gate-slots"
    root.mkdir(parents=True, exist_ok=True)
    return root


def physical_cores(cpuinfo: str | None = None, available: int | None = None) -> int:
    """Physical cores when the platform can say, else the CPUs available to this process."""
    fallback = available or os.cpu_count() or 1
    if cpuinfo is None:
        try:
            cpuinfo = pathlib.Path("/proc/cpuinfo").read_text(encoding="utf-8")
        except OSError:
            return fallback
    cores: dict[str, int] = {}
    for block in cpuinfo.split("\n\n"):
        fields = dict(
            (match.group(1).strip(), match.group(2).strip())
            for match in (re.match(r"([^:]+):\s*(.*)", line) for line in block.splitlines()) if match
        )
        if "physical id" in fields and "cpu cores" in fields:
            try:
                cores[fields["physical id"]] = int(fields["cpu cores"])
            except ValueError:
                return fallback
    total = sum(cores.values())
    return total or fallback


def total_slots(environ=None) -> int:
    env = os.environ if environ is None else environ
    raw = env.get(SLOTS_ENV)
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            return max(1, physical_cores())
    return max(1, physical_cores())


def _holders(root: pathlib.Path) -> list[int]:
    pids: list[int] = []
    for path in sorted(root.glob("slot-*.lock")):
        try:
            fd = _open(path)
        except OSError:
            continue
        if _try_lock(fd):
            _unlock(fd)
            os.close(fd)
            continue
        with contextlib.suppress(OSError):
            os.lseek(fd, 0, os.SEEK_SET)
            pids.append(int(os.read(fd, 32).decode("ascii", "replace").strip() or 0))
        os.close(fd)
    return [pid for pid in pids if pid]


@dataclasses.dataclass
class Gate:
    """This process's registration file; its lock proves the gate is alive to its peers."""

    path: pathlib.Path
    fd: int

    def release(self) -> None:
        if self.fd < 0:
            return
        with contextlib.suppress(OSError):
            _unlock(self.fd)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        self.fd = -1
        with contextlib.suppress(OSError):
            self.path.unlink()


def _register(root: pathlib.Path) -> Gate | None:
    name = f"gate-{os.getpid()}-{os.urandom(4).hex()}.lock"
    path = root / name
    try:
        fd = _open(path)
    except OSError:
        return None
    if not _try_lock(fd):
        os.close(fd)
        return None
    os.lseek(fd, 0, os.SEEK_SET)
    os.truncate(fd, 0)
    os.write(fd, str(os.getpid()).encode("ascii"))
    return Gate(path, fd)


def live_gates(root: pathlib.Path) -> int:
    """How many gates currently hold a registration, counting the caller's own."""
    live = 0
    for path in sorted(root.glob("gate-*.lock")):
        try:
            fd = _open(path)
        except OSError:
            continue
        if _try_lock(fd):
            _unlock(fd)
            os.close(fd)
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime > _STALE_SECONDS:
                    path.unlink()
            continue
        live += 1
        os.close(fd)
    return max(1, live)


def declared_total(environ=None) -> bool:
    """Whether the operator declared the budget, rather than the machine's cores setting it."""
    env = os.environ if environ is None else environ
    return env.get(SLOTS_ENV, "").strip().isdigit()


@dataclasses.dataclass
class Place:
    """A waiter's ticket in the queue; holding it across calls keeps the arrival order."""

    path: pathlib.Path | None = None
    fd: int = -1

    def release(self) -> None:
        if self.fd < 0:
            return
        with contextlib.suppress(OSError):
            _unlock(self.fd)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        self.fd = -1
        with contextlib.suppress(OSError):
            self.path.unlink()


@contextlib.contextmanager
def _queue(root: pathlib.Path):
    """Hold `queue.lock` for one short step; yields False when it could not be taken."""
    fd = -1
    locked = False
    deadline = time.monotonic() + _QUEUE_WAIT
    while True:
        with contextlib.suppress(OSError):
            fd = _open(root / "queue.lock") if fd < 0 else fd
            locked = _try_lock(fd)
        if locked or time.monotonic() >= deadline:
            break
        time.sleep(0.01)
    try:
        yield locked
    finally:
        if locked:
            with contextlib.suppress(OSError):
                _unlock(fd)
        if fd >= 0:
            os.close(fd)


def _ahead(root: pathlib.Path, place: Place) -> int | None:
    """How many live waiters arrived before `place`, giving it a ticket first if it has none.

    Call it only under `_queue`: a ticket is created and locked there, so no scan can mistake a
    newborn one for a dead one. None means no ticket could be taken."""
    others: list[int] = []
    for path in root.glob("wait-*.lock"):
        match = _TICKET.match(path.name)
        if path == place.path or not match:
            continue
        try:
            fd = _open(path)
        except OSError:
            continue
        if _try_lock(fd):
            _unlock(fd)
            os.close(fd)
            with contextlib.suppress(OSError):
                path.unlink()
            continue
        os.close(fd)
        others.append(int(match.group(1)))
    if place.fd < 0:
        name = f"wait-{max(others, default=0) + 1:012d}-{os.getpid()}-{os.urandom(4).hex()}.lock"
        try:
            fd = _open(root / name)
        except OSError:
            return None
        if not _try_lock(fd):
            os.close(fd)
            return None
        place.path, place.fd = root / name, fd
    mine = int(_TICKET.match(place.path.name).group(1))
    return sum(1 for number in others if number < mine)


def share(total: int, live: int, declared: bool = False) -> int:
    """Slots one gate may take: half for a lone gate, all of a declared budget, else an even split."""
    return max(1, total // max(1 if declared else 2, live))


@dataclasses.dataclass
class Held:
    """The slots this process holds, plus its registration; `release` undoes both."""

    slots: list[Slot]
    gate: Gate | None = None
    exported: str | None = None

    def __len__(self) -> int:
        return len(self.slots)

    def release(self) -> None:
        for slot in self.slots:
            slot.release()
        if self.gate is not None:
            self.gate.release()
        if self.exported is not None and os.environ.get(HELD_ENV) == self.exported:
            os.environ.pop(HELD_ENV, None)


def _take(root: pathlib.Path, total: int, want: int) -> list[Slot]:
    """Lock up to `want` of the free slots, never waiting."""
    held: list[Slot] = []
    for index in range(total):
        if len(held) >= want:
            break
        try:
            fd = _open(root / f"slot-{index}.lock")
        except OSError:
            continue
        if _try_lock(fd):
            os.lseek(fd, 0, os.SEEK_SET)
            os.truncate(fd, 0)
            os.write(fd, str(os.getpid()).encode("ascii"))
            held.append(Slot(index, fd))
        else:
            os.close(fd)
    return held


def acquire(limit: int | None = None, root: pathlib.Path | None = None, total: int | None = None,
            timeout: float | None = None, stream=None, fair: bool = False,
            place: Place | None = None) -> Held:
    """Hold up to `limit` slots (or this gate's share), waiting when none is free.

    `fair` also cuts an explicit `limit` to the share. A caller that retries passes its own `place`
    and releases it; otherwise the ticket lasts for this call."""
    out = sys.stderr if stream is None else stream
    declared = total is None and declared_total()
    total = total if total is not None else total_slots()
    root = root if root is not None else slot_root()
    timeout = timeout if timeout is not None else float(
        os.environ.get(TIMEOUT_ENV, DEFAULT_TIMEOUT))
    gate = _register(root)
    want = limit
    if want is None or fair:
        fair_share = share(total, live_gates(root), declared)
        want = fair_share if want is None else min(want, fair_share)
    want = max(1, min(want, total))
    deadline = time.monotonic() + timeout
    held: list[Slot] = []
    waited = False
    own = place is None
    place = Place() if place is None else place
    try:
        while True:
            with _queue(root) as locked:
                ahead = _ahead(root, place) if locked else None
                if ahead == 0:
                    held = _take(root, total, want)
                    if held:
                        place.release()
            if held or time.monotonic() >= deadline:
                break
            if not waited:
                holders = ", ".join(f"pid {pid}" for pid in _holders(root)) or "unknown"
                queued = f"; {ahead} gate(s) ahead in the queue" if ahead else ""
                print(f"[slots] no free slot ({holders}){queued}; waiting up to {timeout:.0f} s",
                      file=out, flush=True)
                waited = True
            time.sleep(_POLL)
    finally:
        if own:
            place.release()
    print(f"[slots] {len(held)} of {total} slot(s) under {root}", file=out, flush=True)
    if not held:
        # An empty result is never released by its caller, so its registration would stay live
        # (and shrink every peer's share) until the process exits; drop it with the wait.
        if gate is not None:
            gate.release()
        return Held([])
    held_result = Held(held, gate)
    held_result.exported = str(len(held))
    os.environ[HELD_ENV] = held_result.exported
    atexit.register(held_result.release)
    return held_result


# --------------------------------------------------------------------------- #
# The pytest plugin. `-n auto` is answered before `pytest_configure` runs, so
# `pytest_xdist_auto_num_workers` is where the budget is taken; an explicit `-n N` is clamped in
# `pytest_configure`, including the worker list xdist already materialised.
# --------------------------------------------------------------------------- #
def _budget(config, want: int | None = None) -> int:
    cached = getattr(config, "_quenching_held", None)
    if cached is not None:
        return len(cached)
    inherited = os.environ.get(HELD_ENV, "")
    if inherited.isdigit() and int(inherited) > 0:
        config._quenching_slots = 0
        return 0
    place = Place()  # kept across the cycles, so a retry does not go to the back of the queue
    try:
        held = acquire(limit=want, fair=True, place=place)
        # A timeout with no slot never means "run the whole suite serially": wait more cycles,
        # then fail with a clear message.
        for cycle in range(EXTRA_CYCLES):
            if len(held):
                break
            print(f"[slots] still no slot; retry {cycle + 1} of {EXTRA_CYCLES}", file=sys.stderr,
                  flush=True)
            held = acquire(limit=want, fair=True, place=place)
    finally:
        place.release()
    if not len(held):
        try:
            from pytest import UsageError as failure
        except ImportError:  # the budget is a plugin hook, but stay clear without pytest too
            failure = RuntimeError
        raise failure(
            f"no test slot became free after {EXTRA_CYCLES + 1} wait cycle(s) under "
            f"{slot_root()}; raise {TIMEOUT_ENV} or retry when the other gates finish")
    config._quenching_held = held
    return len(held)


def xdist_auto_num_workers(config) -> int:  # pragma: no cover - exercised by real runs
    if hasattr(config, "workerinput"):
        return 0
    return _budget(config)


# Without xdist the hookspec does not exist and pluggy refuses an unknown hook at collection. A
# serial run needs no budget either, so both the hook and the acquisition are absent there.
# `tryfirst`: xdist registers its own answer after this plugin, so without it xdist answers `auto`
# first, with every CPU, and the budget only ever sees an explicit `-n`.
if HAS_XDIST:
    with contextlib.suppress(ImportError):  # the module also runs as a script, without pytest
        import pytest

        pytest_xdist_auto_num_workers = pytest.hookimpl(tryfirst=True)(xdist_auto_num_workers)


def pytest_configure(config) -> None:  # pragma: no cover - exercised by real runs
    if hasattr(config, "workerinput") or not HAS_XDIST:
        return
    requested = getattr(config.option, "numprocesses", None)
    if requested in (None, 0):
        return  # a serial run asks for no workers, so it reserves no budget
    budget = _budget(config, want=requested if isinstance(requested, int) else None)
    if isinstance(requested, int) and requested > budget:
        config.option.numprocesses = budget
        if getattr(config.option, "tx", None):
            config.option.tx = ["popen"] * budget


def main(argv: list[str] | None = None) -> int:
    """`python -m scripts.toolchain.slots` prints what this machine and this gate would get."""
    del argv
    root = slot_root()
    total = total_slots()
    live = live_gates(root)
    print(f"slots: {total} total, root {root}, live gates {live}, share "
          f"{share(total, live, declared_total())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
