#!/usr/bin/env python3
"""Measure whether test runs of different repositories on one machine need a shared worker budget.

    python3 -m scripts.toolchain.measure_contention             start, or resume where it stopped
    python3 -m scripts.toolchain.measure_contention --report    the figures so far
    python3 -m scripts.toolchain.measure_contention --check     exit 0 once every condition is complete
    python3 -m scripts.toolchain.measure_contention --quoted-in docs/standards/ci-cd/test-cost.md

Every run executes the same fixed list of test files (`TESTS`). The neighbour runs it in a clone
of this checkout, as another repository's runner would. The figure that decides is the time until
the last run ends, counted from the start of this gate. `CONDITIONS` alternate until each has
`REPETITIONS` valid runs. A run is invalid, and is repeated, when a pytest that does not descend
from this script is seen, when a run exits non-zero, or when it passes `RUN_TIMEOUT`.

Condition F is A with the temp root on the SSD; in A to E it is in RAM. Beside the time: the CPU
seconds and the bytes the measured process tree wrote, orphans included, since this script adopts
and reaps them. A run is also invalid when the rest of the machine used more than
`--max-outside-cpus` or `--max-outside-disk` (MB/s), averaged over the run; the limits are fixed
for one measurement. I/O pressure is context. A
counter the machine does not offer is reported as not measured.

Linux only. State and logs go to `.quenching/measure/contention/`.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import pathlib
import re
import shutil
import signal
import statistics
import subprocess
import sys
import time

from scripts.toolchain import gate_lock, measure_io, slots, test, tmproot

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ".quenching/measure/contention"
COMMITTED = "scripts/toolchain/contention_report.json"
# Git- and file-heavy, so the disk is exercised. Their length on this machine is unknown until the
# calibration: the stored weights they were picked by (`shard_weights.json`) are stale.
TESTS = [f"quenching/tests/{name}.py" for name in (
    "test_specs_okrs", "test_deploy_keep_format", "test_portal_tarefas",
    "test_specs_merge_record", "test_git_promotion_reverts")]
REPETITIONS = 5
MAX_LOAD = 2.0
MAX_INVALID_IN_A_ROW = 3
RUN_TIMEOUT = 1800.0
LATE_START = 5.0
# What the rest of the machine may average during a run. Disk is read and written, the run's own
# journal and metadata included.
MAX_OUTSIDE = {"outside_cpus": 1.5, "outside_disk_mb_s": 10.0}
# `all_cores`: this gate declares every physical core; `neighbour`: None, "unbudgeted" or "slots";
# `disk`: the temp root is on the SSD instead of in RAM.
CONDITIONS = {
    name: {"all_cores": all_cores, "neighbour": neighbour, "delay": delay, "disk": disk}
    for name, all_cores, neighbour, delay, disk in (
        ("A", False, None, 0.0, False), ("B", True, None, 0.0, False),
        ("C", False, "unbudgeted", 0.0, False), ("D", False, "slots", 0.0, False),
        ("E", True, "slots", LATE_START, False), ("F", False, None, 0.0, True))}
# Guess of each condition's length, in calibration runs, until it has been measured once.
GUESS = {"A": 1, "B": 1, "C": 3, "D": 2, "E": 2, "F": 1}
FIGURES = ("seconds", "gate_seconds", "neighbour_seconds", "cpu_seconds", "written_bytes",
           "io_some_percent", "io_full_percent", "outside_cpus",
           "outside_disk_mb_s")
DROPPED_ENV = (slots.SLOTS_ENV, slots.ROOT_ENV, slots.TIMEOUT_ENV, slots.HELD_ENV,
               "PYTEST_XDIST_AUTO_NUM_WORKERS", "PYTEST_ADDOPTS", "QUENCHING_TEST_TMPROOT")


# ----------------------------------------------------------------------------- the machine
def tree_io(path=pathlib.Path("/proc/self/io")) -> dict[str, int]:
    """Bytes read and dirtied by this process and the ones it reaped.

    `cancelled_write_bytes` is left out: a reaped child's does not reach its parent here."""
    try:
        values = dict(line.split(": ") for line in path.read_text().splitlines())
        return {"read": int(values["read_bytes"]), "written": int(values["write_bytes"])}
    except (OSError, ValueError, KeyError):
        return {}


def host_counters(device: str | None, proc=pathlib.Path("/proc")) -> dict:
    """The machine's busy CPU seconds, bytes moved by `device` and stalled microseconds."""
    out = {"cpu": None, "disk": None, "some": None, "full": None}
    with contextlib.suppress(OSError, ValueError, IndexError):
        ticks = [int(n) for n in (proc / "stat").read_text().split("\n", 1)[0].split()[1:9]]
        out["cpu"] = (sum(ticks) - ticks[3] - ticks[4]) / os.sysconf("SC_CLK_TCK")  # not idle/iowait
    with contextlib.suppress(OSError, ValueError, IndexError):
        for line in (proc / "diskstats").read_text().splitlines():
            fields = line.split()
            if fields[2] == device:
                out["disk"] = (int(fields[5]) + int(fields[9])) * 512
    with contextlib.suppress(OSError):
        text = (proc / "pressure" / "io").read_text()
        out.update({m[1]: int(m[2]) for m in re.finditer(r"^(some|full) .*total=(\d+)", text, re.M)})
    return out


def filesystem(path: pathlib.Path) -> str:
    target = os.path.realpath(path)
    return next((fstype for mount, fstype in tmproot._mounts()
                 if target == mount or target.startswith(mount.rstrip("/") + "/")), "unknown")


def is_pytest(argv: list[str]) -> bool:
    """Whether a command line runs pytest; a shell string that only mentions it does not."""
    if not argv:
        return False
    names = [os.path.basename(arg) for arg in argv[:2]]
    if names[0] in ("pytest", "py.test"):
        return True
    if not names[0].startswith(("python", "pypy")):
        return False
    return (len(names) > 1 and names[1] in ("pytest", "py.test")) or any(
        flag == "-m" and module == "pytest" for flag, module in zip(argv, argv[1:]))


def process_table(proc=pathlib.Path("/proc")) -> dict[int, tuple[int, list[str]]]:
    """Each process's parent and command line."""
    table = {}
    for entry in proc.glob("[0-9]*"):
        try:
            stat = (entry / "stat").read_text(errors="replace")
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
        table[int(entry.name)] = (int(stat.rsplit(")", 1)[1].split()[1]), argv)
    return table


def descends(table: dict, pid: int, own: int) -> bool:
    seen = set()
    while pid in table and pid not in seen:
        seen.add(pid)
        pid = table[pid][0]
        if pid == own:
            return True
    return False


def foreign_pytests(own: int, proc=pathlib.Path("/proc")) -> list[str]:
    """`pid: command` of each pytest that does not descend from `own`."""
    table = process_table(proc)
    return [f"{pid}: {' '.join(argv)[:160]}" for pid, (_, argv) in sorted(table.items())
            if is_pytest(argv) and pid != own and not descends(table, pid, own)]


def outside_sample(own: int, proc=pathlib.Path("/proc")) -> dict:
    """`(pid, start)` -> name, CPU seconds and bytes moved, of each process not under `own`.

    The bytes of another user's process are not readable: None."""
    table, sample = process_table(proc), {}
    for pid in table:
        if pid == own or descends(table, pid, own):
            continue
        try:
            head, tail = (proc / str(pid) / "stat").read_text(errors="replace").rsplit(")", 1)
        except OSError:
            continue
        fields = tail.split()
        io = tree_io(proc / str(pid) / "io")
        sample[pid, int(fields[19])] = (
            head.split("(", 1)[1], (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"),
            io["read"] + io["written"] if io else None)
    return sample


def top_outside(first: dict, last: dict, seconds: float, count: int = 3) -> str:
    """The outside processes that used the most CPU, and the most disk, between two samples."""
    used = []
    for (pid, start), (name, cpu, moved) in last.items():
        _, cpu0, moved0 = first.get((pid, start), (name, 0.0, 0))
        rate = None if moved is None or moved0 is None else (moved - moved0) / seconds / 2**20
        used.append((f"{name}[{pid}]", (cpu - cpu0) / seconds, rate))
    top = sorted(used, key=lambda row: -row[1])[:count]
    top += [row for row in sorted(used, key=lambda row: -(row[2] or 0))[:count]
            if row[2] and row not in top]
    return "; ".join(f"{name} {cpus:.1f} CPUs, "
                     + ("disk unreadable" if rate is None else f"{rate:.1f} MB/s")
                     for name, cpus, rate in top) or "none seen"


def adopt_orphans(on: bool) -> None:
    """Orphaned descendants become this process's children, so reaping them counts their use."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None).prctl(36, int(on), 0, 0, 0)  # PR_SET_CHILD_SUBREAPER


def end_descendants() -> None:
    """Kill and reap everything this process started, whatever group or session it moved to."""
    while True:
        table = process_table()
        for pid in table:
            if descends(table, pid, os.getpid()):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            return
        time.sleep(0.02)


class Bench:
    """What one measurement runs and what it reads; tests and dry runs replace the parts."""

    def __init__(self, root: pathlib.Path, out: pathlib.Path):
        self.root, self.out = root, out
        self.neighbour_root = out / "neighbour"
        self.cores = slots.physical_cores()
        self.device = measure_io._device_of(root)
        folder = f"quenching-contention-{os.getuid()}"
        self.temp_ram = tmproot.resolve().path / folder
        self.temp_disk = pathlib.Path("/var/tmp") / folder
        self.python = ""
        self.delay_scale = 1.0

    max_outside = MAX_OUTSIDE

    def processes(self) -> dict:
        return outside_sample(os.getpid())

    def busy(self) -> list[str]:
        """Why the machine is not free to start; empty when it is."""
        reasons = []
        load = os.getloadavg()[0]
        if load >= MAX_LOAD:
            reasons.append(f"load average {load:.2f}, must be below {MAX_LOAD:.0f}")
        gates = gate_lock.entries(gate_lock.lock_root(self.root))
        live = [path.name for path in gates if gate_lock._live(path, time.time())]
        if live:
            reasons.append(f"live gate(s) of this repository: {', '.join(live)}")
        holders = slots._holders(slots.slot_root())
        if holders:
            reasons.append(f"test slots held by pid(s): {sorted(set(holders))}")
        reasons += [f"foreign pytest {line}" for line in self.foreign()]
        return reasons

    def foreign(self) -> list[str]:
        return foreign_pytests(os.getpid())

    def host(self) -> dict:
        os.sync()  # what the run left in memory belongs to it, not to the next one
        return host_counters(self.device)

    def git(self, *args: str, cwd: pathlib.Path | None = None) -> str:
        done = subprocess.run(["git", *args], cwd=cwd or self.root, capture_output=True,
                              text=True, check=True)
        return done.stdout.strip()

    def prepare(self) -> dict:
        """Check the interpreter and the neighbour's clone; returns what a resume must match."""
        self.python, has_xdist, _ = test.interpreter(self.root)
        if not has_xdist:
            raise Refusal(f"{self.python} has no pytest-xdist: run `uv sync` in {self.root}")
        if self.git("status", "--porcelain", "--untracked-files=no"):
            raise Refusal(f"tracked files are modified in {self.root}; the clone would differ")
        head = self.git("rev-parse", "HEAD")
        if not self.neighbour_root.exists():
            self.git("clone", "--quiet", "--local", str(self.root), str(self.neighbour_root))
        if self.git("rev-parse", "HEAD", cwd=self.neighbour_root) != head:
            self.git("switch", "--quiet", "--detach", head, cwd=self.neighbour_root)
        roots = {name: {"path": str(path), "filesystem": filesystem(path.parent)}
                 for name, path in (("A-E", self.temp_ram), ("F", self.temp_disk))}
        if roots["F"]["filesystem"] == "tmpfs":
            raise Refusal(f"{self.temp_disk.parent} is a tmpfs: condition F needs the disk")
        return {"head": head, "tests": TESTS, "cores": self.cores, "temp_roots": roots}

    def command(self, condition: str, role: str) -> tuple[list[str], dict, pathlib.Path]:
        spec = CONDITIONS[condition]
        budgeted = role == "gate" or spec["neighbour"] == "slots"
        env = {key: value for key, value in os.environ.items() if key not in DROPPED_ENV}
        env[slots.ROOT_ENV] = str(self.out / "slots")
        if role == "gate" and spec["all_cores"]:
            env[slots.SLOTS_ENV] = str(self.cores)
        argv = [self.python, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider"]
        # `pyproject.toml` loads the slots plugin for every run: an unbudgeted one drops that line.
        argv += (["-p", "scripts.toolchain.slots"] if budgeted
                 else ["-o", "addopts=--strict-markers"])
        return [*argv, "-n", "auto", *TESTS], env, self.root if role == "gate" else self.neighbour_root


class Refusal(Exception):
    """The measurement cannot start."""


# ----------------------------------------------------------------------------- one run
def _cpu() -> tuple[float, float]:
    """CPU seconds of the reaped tree and of this script."""
    import resource

    return tuple(used.ru_utime + used.ru_stime for used in map(
        resource.getrusage, (resource.RUSAGE_CHILDREN, resource.RUSAGE_SELF)))


def usage(before: dict, after: dict, seconds: float) -> dict:
    """One run's figures from two readings; None wherever a counter is missing."""
    def delta(part, key):
        first, last = before[part].get(key), after[part].get(key)
        return None if first is None or last is None else last - first

    tree = {key: delta("io", key) for key in ("read", "written")}
    cpu, host, disk = before["cpu"], delta("host", "cpu"), delta("host", "disk")
    tree_cpu, own_cpu = after["cpu"][0] - cpu[0], after["cpu"][1] - cpu[1]
    out = {"cpu_seconds": round(tree_cpu, 1), "written_bytes": tree["written"],
           "outside_cpus": None if host is None
           else round(max(0.0, host - tree_cpu - own_cpu) / seconds, 2),
           "outside_disk_mb_s": None if disk is None or None in tree.values() else round(max(
               0, disk - tree["read"] - tree["written"]) / seconds / 2**20, 2)}
    for kind in ("some", "full"):
        stalled = delta("host", kind)
        out[f"io_{kind}_percent"] = None if stalled is None else round(stalled / (seconds * 1e4), 1)
    return out


def run_condition(bench: Bench, condition: str, label: str, poll: float = 0.5,
                  say=lambda _: None) -> dict:
    spec = CONDITIONS[condition]
    logs = bench.out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    base = bench.temp_disk if spec["disk"] else bench.temp_ram
    temp = base / label

    def clean() -> None:
        end_descendants()
        adopt_orphans(False)
        shutil.rmtree(base, ignore_errors=True)

    def reading() -> dict:
        return {"host": bench.host(), "cpu": _cpu(), "io": tree_io()}

    running: dict[str, subprocess.Popen] = {}
    ended: dict[str, float] = {}
    started: dict[str, float] = {}
    codes: dict[str, int] = {}
    foreign: set[str] = set()
    pending = ["gate"] + (["neighbour"] if spec["neighbour"] else [])
    timed_out = False

    def start(role: str) -> None:
        argv, env, cwd = bench.command(condition, role)
        env.update(dict.fromkeys((*tmproot.ENV_KEYS, tmproot.OVERRIDE), str(temp)))
        with (logs / f"{label}-{role}.log").open("w") as log:
            group = running["gate"].pid if running else 0
            running[role] = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                             stdout=log, stderr=subprocess.STDOUT,
                                             process_group=group)
        started[role] = time.monotonic()
        pending.remove(role)
        if role == "gate":
            say(f"  to stop everything: kill -TERM -- {os.getpid()} -{running[role].pid}")

    try:
        shutil.rmtree(base, ignore_errors=True)  # what a killed measurement left
        temp.mkdir(parents=True, mode=0o700)
        adopt_orphans(True)
        before = reading()
        first = last = bench.processes()
        t0 = time.monotonic()
        start("gate")
        next_scan = 0.0
        while pending or len(codes) < len(running):
            now = time.monotonic()
            if pending and now - t0 >= spec["delay"] * bench.delay_scale:
                start(pending[0])
            for role, process in running.items():
                if role not in codes and not pending and process.poll() is not None:
                    codes[role], ended[role] = process.returncode, time.monotonic()
            if now >= next_scan:
                foreign.update(bench.foreign())
                last = {**last, **bench.processes()}
                next_scan = now + 1.0
            if now - t0 > RUN_TIMEOUT:
                timed_out = True
                break
            time.sleep(poll if not pending else min(poll, 0.1))
        last = {**last, **bench.processes()}
    finally:
        try:
            clean()
        except KeyboardInterrupt:  # a signal during the cleanup: the next ones are ignored
            clean()
            raise
    seconds = max(ended.values(), default=time.monotonic()) - t0
    after = reading()
    figures = usage(before, after, max(time.monotonic() - t0, 0.001))
    reasons = [f"foreign pytest {line}" for line in sorted(foreign)]
    reasons += [f"{role} exited {code}" for role, code in codes.items() if code != 0]
    if timed_out:
        reasons.append(f"no end within {RUN_TIMEOUT:.0f} s")
    over = [f"{figures[key]} {unit} outside the measured tree, limit {bench.max_outside[key]:g}"
            for key, unit in (("outside_cpus", "CPUs busy"), ("outside_disk_mb_s", "MB/s of disk"))
            if figures[key] is not None and figures[key] > bench.max_outside[key]]
    if over:
        reasons += [*over, f"top outside processes: {top_outside(first, last, seconds or 0.001)}"]
    length = {role: round(ended[role] - started[role], 1) for role in ended}
    return {"condition": condition, "label": label, "valid": not reasons, "reasons": reasons,
            "seconds": round(seconds, 1), "gate_seconds": length.get("gate"),
            "neighbour_seconds": length.get("neighbour"), **figures}


# ----------------------------------------------------------------------------- plan and report
def valid_count(runs: list[dict], condition: str) -> int:
    return sum(1 for run in runs if run["condition"] == condition and run["valid"])


def next_condition(runs: list[dict], repetitions: int = REPETITIONS) -> str | None:
    """The condition with the fewest valid runs, in table order, so they alternate."""
    name = min(CONDITIONS, key=lambda item: valid_count(runs, item))
    return name if valid_count(runs, name) < repetitions else None


def estimate(runs: list[dict], calibration: float, repetitions: int = REPETITIONS) -> float:
    """Seconds still to run, from each condition's measured median, else from the calibration."""
    total = 0.0
    for name in CONDITIONS:
        done = [run["seconds"] for run in runs if run["condition"] == name and run["valid"]]
        each = statistics.median(done) if done else GUESS[name] * calibration
        total += each * max(0, repetitions - len(done))
    return total


def _beats(fast: dict, slow: dict) -> bool:
    """At least 20% less, on the medians: one slow run moves a median no further than the next one."""
    return fast["median"] <= 0.8 * slow["median"]


def verdicts(seconds: dict[str, dict]) -> dict:
    """Simulated with 5 runs each; yes to no gain / no to a real 43% gain (E equal to D):

    noise, each run 1.6x slow with 1 in 5:  share 5-9% / 3-5%, lone gate 5-7% / 12-30% (5-15%)
    no slow runs, 5% noise:                 all four under 1%
    no slow runs, 10% and 15% noise:        share 0.2% and 2.4% / under 1%,
                                            lone gate 0.2% and 2.1% / 10% and 20%"""
    return {"share_budget": _beats(seconds["D"], seconds["C"]),
            "lone_gate_all_cores": _beats(seconds["B"], seconds["A"])
            and seconds["E"]["median"] <= 1.1 * seconds["D"]["median"]}


def summarize(state: dict, repetitions: int = REPETITIONS) -> dict:
    """The report: per condition, the median, minimum and maximum of each figure over valid runs.

    A figure missing from any of those runs is null, never zero."""
    conditions = {}
    for name in CONDITIONS:
        runs = [run for run in state["runs"] if run["condition"] == name]
        good = [run for run in runs if run["valid"]]
        row = {"valid": len(good), "invalid": len(runs) - len(good)}
        for figure in FIGURES:
            values = [run.get(figure) for run in good]
            row[figure] = None if not values or None in values else {
                "median": statistics.median(values), "min": min(values), "max": max(values)}
        conditions[name] = row
    complete = all(row["valid"] >= repetitions for row in conditions.values())
    return {"complete": complete, "repetitions": repetitions,
            "fingerprint": state.get("fingerprint"), "conditions": conditions,
            "verdicts": verdicts({n: r["seconds"] for n, r in conditions.items()})
            if complete else None,
            "limits": LIMITS}


LIMITS = [
    "The neighbour asks for `-n auto`; a fixed `-n N` ignores PYTEST_XDIST_AUTO_NUM_WORKERS.",
    "Tree writes are pages the run's processes dirtied, files deleted before writeback included: "
    "an upper bound of what reaches the disk.",
    "Not in them: the filesystem journal and metadata written by kernel threads, and the work of "
    "daemons outside the tree, an antivirus scanning the run's files included.",
    "Outside disk use is the device total less the tree's reads and writes, so dropped writes "
    "hide some of it. Outside figures are run averages: a short burst is diluted.",
]


def markdown(report: dict) -> str:
    def cell(row, figure, scale=1.0, spread=False, digits=0):
        value = row[figure]
        if value is None:
            return "not measured"
        text = f"{value['median'] / scale:.{digits}f}"
        return f"{text} ({value['min'] / scale:.0f}-{value['max'] / scale:.0f})" if spread else text

    lines = ["| condition | valid | invalid | until the last ends, s (min-max) | CPU s | "
             "tree wrote MB | outside CPUs | outside disk MB/s | "
             "context: I/O some % | full % |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name, row in report["conditions"].items():
        lines.append("| " + " | ".join([
            name, str(row["valid"]), str(row["invalid"]), cell(row, "seconds", spread=True),
            cell(row, "cpu_seconds"), cell(row, "written_bytes", 2**20),
            cell(row, "outside_cpus", digits=1),
            cell(row, "outside_disk_mb_s", digits=1), cell(row, "io_some_percent"),
            cell(row, "io_full_percent")]) + " |")
    for name, root in ((report["fingerprint"] or {}).get("temp_roots") or {}).items():
        lines.append(f"\nTemp root of {name}: {root['path']} ({root['filesystem']})")
    if limits := (report["fingerprint"] or {}).get("limits"):
        lines.append(f"\nA run was repeated above {limits['outside_cpus']:g} CPUs or "
                     f"{limits['outside_disk_mb_s']:g} MB/s of disk used outside it.")
    lines += ["", *(f"Limit: {limit}" for limit in report["limits"]), ""]
    if report["verdicts"] is None:
        lines.append("Verdicts: not yet, the measurement is incomplete.")
    else:
        lines += [f"- {name}: {'yes' if passed else 'no'}"
                  for name, passed in report["verdicts"].items()]
    return "\n".join(lines) + "\n"


def quoted_in(report_path: pathlib.Path, doc: pathlib.Path) -> int:
    """Exit 1 unless every condition's median appears in `doc` as `<whole seconds> s`."""
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        text = doc.read_text(encoding="utf-8")
        if not report["complete"]:
            print(f"cannot compare: {report_path} is incomplete", file=sys.stderr)
            return 1
        wanted = {name: f"{row['seconds']['median']:.0f} s"
                  for name, row in report["conditions"].items()}
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"cannot compare: {error}", file=sys.stderr)
        return 1
    missing = [f"{name}: {value}" for name, value in wanted.items()
               if not re.search(rf"(?<![\d.]){value}\b", text)]
    if missing:
        print(f"{doc} does not quote: {', '.join(missing)}", file=sys.stderr)
    return 1 if missing else 0


# ----------------------------------------------------------------------------- the run
def load_state(path: pathlib.Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"fingerprint": None, "calibration": None, "runs": []}


def save(path: pathlib.Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def measure(bench: Bench, repetitions: int = REPETITIONS, say=print) -> int:
    """Start or resume. Exit 0 complete, 1 too many invalid runs, 2 refused."""
    import fcntl

    bench.out.mkdir(parents=True, exist_ok=True)
    with (bench.out / "lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("refused: another measurement holds this folder")
            return 2
        path = bench.out / "state.json"
        state = load_state(path)
        if next_condition(state["runs"], repetitions) is None:
            say(f"already complete: {bench.out}")
            return 0
        reasons = bench.busy()
        if reasons:
            say("refused: the machine is busy\n  " + "\n  ".join(reasons))
            return 2
        try:
            fingerprint = {**bench.prepare(), "limits": bench.max_outside}
        except (Refusal, subprocess.CalledProcessError) as error:
            say(f"refused: {error}")
            return 2
        if state["fingerprint"] not in (None, fingerprint):
            say(f"refused: the commit, test list, core count or limits changed since the first run "
                f"(recorded limits: {state['fingerprint'].get('limits')}); move {bench.out} away "
                f"to start over")
            return 2
        state["fingerprint"] = fingerprint
        if state["calibration"] is None:
            say("calibration: one run of condition A, and one in the clone to warm it (not counted)")
            first = run_condition(bench, "A", "calibration", say=say)
            warm = run_condition(Warmup(bench), "A", "warmup", say=say)
            broken = first["reasons"] + warm["reasons"]
            if broken:
                say(f"refused: calibration failed: {broken}; logs in {bench.out / 'logs'}")
                return 2
            state["calibration"] = first["seconds"]
            save(path, json.dumps(state, indent=2))
        in_a_row = 0
        while (name := next_condition(state["runs"], repetitions)) is not None:
            left = estimate(state["runs"], state["calibration"], repetitions)
            number = sum(1 for run in state["runs"] if run["condition"] == name) + 1
            say(f"{name}, attempt {number} ({valid_count(state['runs'], name)}/{repetitions} "
                f"valid); about {left / 60:.0f} min left")
            run = run_condition(bench, name, f"{name}-{number}", say=say)
            state["runs"].append(run)
            save(path, json.dumps(state, indent=2))
            say(f"  {run['seconds']} s" + ("" if run["valid"] else f", INVALID: {run['reasons']}"))
            in_a_row = 0 if run["valid"] else in_a_row + 1
            if in_a_row >= MAX_INVALID_IN_A_ROW:
                say(f"stopped after {in_a_row} invalid runs in a row; fix the cause and run again")
                return 1
        write_report(bench.out, state, repetitions, say)
        return 0


class Warmup:
    """Runs the gate's command inside the neighbour's clone, so both checkouts start warm."""

    def __init__(self, bench):
        self.bench = bench

    def __getattr__(self, name):
        return getattr(self.bench, name)

    def command(self, condition, role):
        argv, env, _ = self.bench.command(condition, role)
        return argv, env, self.bench.neighbour_root


def write_report(out: pathlib.Path, state: dict, repetitions: int, say=print) -> None:
    out.mkdir(parents=True, exist_ok=True)
    report = summarize(state, repetitions)
    text = markdown(report)
    save(out / "report.json", json.dumps(report, indent=2) + "\n")
    save(out / "report.md", text)
    say(text + f"written: {out / 'report.json'} and report.md")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--report", action="store_true", help="write and print the figures so far")
    action.add_argument("--check", action="store_true", help="exit 0 when the measurement is complete")
    action.add_argument("--quoted-in", type=pathlib.Path, help="check a document against the figures")
    parser.add_argument("--out", type=pathlib.Path, default=ROOT / OUT)
    parser.add_argument("--max-outside-cpus", type=float, default=MAX_OUTSIDE["outside_cpus"])
    parser.add_argument("--max-outside-disk", type=float, metavar="MB_S",
                        default=MAX_OUTSIDE["outside_disk_mb_s"])
    args = parser.parse_args(argv)
    if args.quoted_in:
        return quoted_in(ROOT / COMMITTED, args.quoted_in)
    state = load_state(args.out / "state.json")
    if args.report:
        write_report(args.out, state, REPETITIONS)
        return 0
    if args.check:
        counts = {name: valid_count(state["runs"], name) for name in CONDITIONS}
        print(f"valid runs of {REPETITIONS}: {counts}")
        return 0 if next_condition(state["runs"]) is None else 1
    if not pathlib.Path("/proc/self/stat").exists():
        print("refused: this measurement reads /proc and runs on Linux only", file=sys.stderr)
        return 2
    stops = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def stop(*_) -> None:
        for number in stops:
            signal.signal(number, signal.SIG_IGN)  # a second signal must not cut the cleanup
        raise KeyboardInterrupt

    for number in stops:
        signal.signal(number, stop)
    # The runs are in a background group: asking the terminal must fail, not pause them.
    for number in (signal.SIGTTIN, signal.SIGTTOU):
        signal.signal(number, signal.SIG_IGN)
    try:
        bench = Bench(ROOT, args.out.resolve())
        bench.max_outside = {"outside_cpus": args.max_outside_cpus,
                             "outside_disk_mb_s": args.max_outside_disk}
        return measure(bench)
    except KeyboardInterrupt:
        print("interrupted; the run in progress was not recorded, the same command resumes")
        return 130


if __name__ == "__main__":
    sys.exit(main())
