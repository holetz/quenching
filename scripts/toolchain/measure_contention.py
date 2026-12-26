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

Beside the time: CPU seconds of the runs, bytes written to the physical disk (all, and the split
between `user.slice` and the rest, from the cgroups' `io.stat`) and the I/O pressure. A counter the
machine does not offer is reported as not measured. These figures do not enter the decision rules.

Linux only. State and logs go to `.quenching/measure/contention/`.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import signal
import statistics
import subprocess
import sys
import time

from scripts.toolchain import gate_lock, measure_io, slots, test

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ".quenching/measure/contention"
COMMITTED = "scripts/toolchain/contention_report.json"
# About one minute alone at five workers: 329 s of stored weight (`shard_weights.json`), git- and
# file-heavy so the disk is exercised.
TESTS = [f"quenching/tests/{name}.py" for name in (
    "test_specs_okrs", "test_deploy_keep_format", "test_portal_tarefas",
    "test_specs_merge_record", "test_git_promotion_reverts")]
REPETITIONS = 5
MAX_LOAD = 2.0
MAX_INVALID_IN_A_ROW = 3
RUN_TIMEOUT = 1800.0
LATE_START = 5.0
# `all_cores`: this gate declares every physical core; `neighbour`: None, "unbudgeted" or "slots".
CONDITIONS = {
    "A": {"all_cores": False, "neighbour": None, "delay": 0.0},
    "B": {"all_cores": True, "neighbour": None, "delay": 0.0},
    "C": {"all_cores": False, "neighbour": "unbudgeted", "delay": 0.0},
    "D": {"all_cores": False, "neighbour": "slots", "delay": 0.0},
    "E": {"all_cores": True, "neighbour": "slots", "delay": LATE_START},
}
# Guess of each condition's length, in calibration runs, until it has been measured once.
GUESS = {"A": 1, "B": 1, "C": 3, "D": 2, "E": 2}
FIGURES = ("seconds", "gate_seconds", "neighbour_seconds", "cpu_seconds", "tree_written_bytes",
           "disk_written_bytes", "user_written_bytes", "other_written_bytes",
           "io_some_percent", "io_full_percent")
DROPPED_ENV = (slots.SLOTS_ENV, slots.ROOT_ENV, slots.TIMEOUT_ENV, slots.HELD_ENV,
               "PYTEST_XDIST_AUTO_NUM_WORKERS", "PYTEST_ADDOPTS", "QUENCHING_TEST_TMPROOT")


# ----------------------------------------------------------------------------- the machine
def read_io_stat(path: pathlib.Path, device: str | None) -> int | None:
    """`wbytes` of one `maj:min` device in a cgroup's `io.stat`; None when it cannot be read."""
    try:
        text = path.read_text()
    except OSError:
        return None
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[0] == device:
            values = dict(item.split("=", 1) for item in fields[1:] if "=" in item)
            return int(values["wbytes"]) if "wbytes" in values else None
    return None


def read_pressure(path: pathlib.Path) -> dict[str, int]:
    """The stalled microseconds so far, by `some` and `full`; empty when unavailable."""
    try:
        text = path.read_text()
    except OSError:
        return {}
    return {m[1]: int(m[2]) for m in re.finditer(r"^(some|full) .*total=(\d+)", text, re.M)}


def physical_disk(root: pathlib.Path) -> str | None:
    """`maj:min` of the physical disk under the checkout."""
    name = measure_io._device_of(root)
    try:
        return pathlib.Path(f"/sys/class/block/{name}/dev").read_text().strip() if name else None
    except OSError:
        return None


def read_counters(device: str | None, cgroups=pathlib.Path("/sys/fs/cgroup"),
                  pressure=pathlib.Path("/proc/pressure/io")) -> dict:
    stalled = read_pressure(pressure)
    return {"disk": read_io_stat(cgroups / "io.stat", device),
            "user": read_io_stat(cgroups / "user.slice" / "io.stat", device),
            "some": stalled.get("some"), "full": stalled.get("full")}


def io_figures(before: dict, after: dict, seconds: float) -> dict:
    def delta(key):
        if before.get(key) is None or after.get(key) is None:
            return None
        return after[key] - before[key]

    disk, user = delta("disk"), delta("user")
    out = {"disk_written_bytes": disk, "user_written_bytes": user,
           "other_written_bytes": None if disk is None or user is None else max(0, disk - user)}
    for kind in ("some", "full"):
        stalled = delta(kind)
        out[f"io_{kind}_percent"] = None if stalled is None else round(stalled / (seconds * 1e4), 1)
    return out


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


def foreign_pytests(own: int, proc=pathlib.Path("/proc")) -> list[str]:
    """`pid: command` of each pytest that does not descend from `own`."""
    parents, found = {}, {}
    for entry in proc.glob("[0-9]*"):
        try:
            stat = (entry / "stat").read_text(errors="replace")
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        pid = int(entry.name)
        parents[pid] = int(stat.rsplit(")", 1)[1].split()[1])
        argv = [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
        if is_pytest(argv):
            found[pid] = " ".join(argv)[:160]
    foreign = []
    for pid, command in sorted(found.items()):
        node, seen = pid, set()
        while node in parents and node != own and node not in seen:
            seen.add(node)
            node = parents[node]
        if node != own:
            foreign.append(f"{pid}: {command}")
    return foreign


class Bench:
    """What one measurement runs and what it reads; tests and dry runs replace the parts."""

    def __init__(self, root: pathlib.Path, out: pathlib.Path):
        self.root, self.out = root, out
        self.neighbour_root = out / "neighbour"
        self.cores = slots.physical_cores()
        self.device = physical_disk(root)
        self.python = ""
        self.delay_scale = 1.0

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

    def counters(self) -> dict:
        os.sync()  # written pages still in memory would be charged to the next run
        return read_counters(self.device)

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
        return {"head": head, "tests": TESTS, "cores": self.cores}

    def command(self, condition: str, role: str) -> tuple[list[str], dict, pathlib.Path]:
        spec = CONDITIONS[condition]
        budgeted = role == "gate" or spec["neighbour"] == "slots"
        env = {key: value for key, value in os.environ.items() if key not in DROPPED_ENV}
        env[slots.ROOT_ENV] = str(self.out / "slots")
        if role == "gate" and spec["all_cores"]:
            env[slots.SLOTS_ENV] = str(self.cores)
        argv = [self.python, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider"]
        if budgeted:
            argv += ["-p", "scripts.toolchain.slots"]
        return [*argv, "-n", "auto", *TESTS], env, self.root if role == "gate" else self.neighbour_root


class Refusal(Exception):
    """The measurement cannot start."""


# ----------------------------------------------------------------------------- one run
def _cpu_and_blocks() -> tuple[float, int]:
    import resource

    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime, used.ru_oublock


def run_condition(bench: Bench, condition: str, label: str, poll: float = 0.5) -> dict:
    spec = CONDITIONS[condition]
    logs = bench.out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    before = bench.counters()
    cpu0, blocks0 = _cpu_and_blocks()
    running: dict[str, subprocess.Popen] = {}
    ended: dict[str, float] = {}
    started: dict[str, float] = {}
    codes: dict[str, int] = {}
    foreign: set[str] = set()
    pending = ["gate"] + (["neighbour"] if spec["neighbour"] else [])
    timed_out = False

    def start(role: str) -> None:
        argv, env, cwd = bench.command(condition, role)
        with (logs / f"{label}-{role}.log").open("w") as log:
            running[role] = subprocess.Popen(argv, cwd=cwd, env=env, stdout=log,
                                             stderr=subprocess.STDOUT, start_new_session=True)
        started[role] = time.monotonic()
        pending.remove(role)

    t0 = time.monotonic()
    try:
        start("gate")
        next_scan = 0.0
        while pending or len(codes) < len(running):
            now = time.monotonic()
            if pending and now - t0 >= spec["delay"] * bench.delay_scale:
                start(pending[0])
            for role, process in running.items():
                if role not in codes and process.poll() is not None:
                    codes[role], ended[role] = process.returncode, time.monotonic()
            if now >= next_scan:
                foreign.update(bench.foreign())
                next_scan = now + 1.0
            if now - t0 > RUN_TIMEOUT:
                timed_out = True
                break
            time.sleep(poll if not pending else min(poll, 0.1))
    finally:
        for process in running.values():
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    seconds = max(ended.values(), default=time.monotonic()) - t0
    cpu1, blocks1 = _cpu_and_blocks()
    after = bench.counters()
    reasons = [f"foreign pytest {line}" for line in sorted(foreign)]
    reasons += [f"{role} exited {code}" for role, code in codes.items() if code != 0]
    if timed_out:
        reasons.append(f"no end within {RUN_TIMEOUT:.0f} s")
    length = {role: round(ended[role] - started[role], 1) for role in ended}
    return {"condition": condition, "label": label, "valid": not reasons, "reasons": reasons,
            "seconds": round(seconds, 1), "gate_seconds": length.get("gate"),
            "neighbour_seconds": length.get("neighbour"), "cpu_seconds": round(cpu1 - cpu0, 1),
            "tree_written_bytes": (blocks1 - blocks0) * 512,
            **io_figures(before, after, max(time.monotonic() - t0, 0.001))}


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
    """At least 20% less on the medians, with ranges that do not overlap."""
    return fast["median"] <= 0.8 * slow["median"] and fast["max"] < slow["min"]


def verdicts(seconds: dict[str, dict]) -> dict:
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
            "limits": "The neighbour asks for `-n auto`; a fixed `-n N` ignores "
                      "PYTEST_XDIST_AUTO_NUM_WORKERS."}


def markdown(report: dict) -> str:
    def cell(row, figure, scale=1.0, spread=False):
        value = row[figure]
        if value is None:
            return "not measured"
        text = f"{value['median'] / scale:.0f}"
        return f"{text} ({value['min'] / scale:.0f}-{value['max'] / scale:.0f})" if spread else text

    lines = ["| condition | valid | invalid | until the last ends, s (min-max) | CPU s | "
             "disk MB | user.slice MB | rest MB | I/O some % | I/O full % |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name, row in report["conditions"].items():
        lines.append("| " + " | ".join([
            name, str(row["valid"]), str(row["invalid"]), cell(row, "seconds", spread=True),
            cell(row, "cpu_seconds"), cell(row, "disk_written_bytes", 2**20),
            cell(row, "user_written_bytes", 2**20), cell(row, "other_written_bytes", 2**20),
            cell(row, "io_some_percent"), cell(row, "io_full_percent")]) + " |")
    lines.append("")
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
            fingerprint = bench.prepare()
        except (Refusal, subprocess.CalledProcessError) as error:
            say(f"refused: {error}")
            return 2
        if state["fingerprint"] not in (None, fingerprint):
            say(f"refused: the commit, test list or core count changed since the first run; move "
                f"{bench.out} away to start over")
            return 2
        state["fingerprint"] = fingerprint
        if state["calibration"] is None:
            say("calibration: one run of condition A, and one in the clone to warm it (not counted)")
            first = run_condition(bench, "A", "calibration")
            warm = run_condition(Warmup(bench), "A", "warmup")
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
            run = run_condition(bench, name, f"{name}-{number}")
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
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    signal.signal(signal.SIGHUP, signal.default_int_handler)
    try:
        return measure(Bench(ROOT, args.out.resolve()))
    except KeyboardInterrupt:
        print("interrupted; the run in progress was not recorded, the same command resumes")
        return 130


if __name__ == "__main__":
    sys.exit(main())
