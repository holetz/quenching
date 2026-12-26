"""The contention measurement: its plan, its refusals, its counters and its decision rules.

No real suite runs here: the runs are replaced by tiny stand-in processes.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from scripts.toolchain import measure_contention as mc  # noqa: E402


class StandIn(mc.Bench):
    """A bench whose runs are no-op Python processes and whose machine is what the test says."""

    def __init__(self, out, busy=(), foreign=(), code="pass"):
        self.root = self.neighbour_root = self.out = pathlib.Path(out)
        self.cores, self.device, self.delay_scale = 4, None, 0.01
        self._busy, self._foreign, self.code = list(busy), list(foreign), code
        self.head = "abc"
        self.commands = []

    def busy(self):
        return self._busy

    def foreign(self):
        return self._foreign.pop(0) if self._foreign else []

    def counters(self):
        return {"disk": 100, "user": None, "some": 0, "full": 0}

    def prepare(self):
        return {"head": self.head}

    def command(self, condition, role):
        self.commands.append((condition, role))
        return [sys.executable, "-S", "-c", self.code], dict(os.environ), self.out


def measure(bench, repetitions=1):
    lines = []
    with mock.patch.object(mc.time, "sleep", lambda _: None):
        code = mc.measure(bench, repetitions, say=lines.append)
    return code, "\n".join(lines)


def runs_of(out):
    return json.loads((pathlib.Path(out) / "state.json").read_text())["runs"]


def spread(low, high=None):
    high = low if high is None else high
    return {"median": (low + high) / 2, "min": low, "max": high}


class PlanTests(unittest.TestCase):
    def test_the_five_conditions_alternate(self):
        runs, order = [], []
        while (name := mc.next_condition(runs, 2)) is not None:
            order.append(name)
            runs.append({"condition": name, "valid": True})
        self.assertEqual("".join(order), "ABCDEABCDE")

    def test_an_invalid_run_is_repeated(self):
        self.assertEqual(mc.next_condition([{"condition": "A", "valid": False}], 1), "A")

    def test_estimate_uses_measured_medians_then_the_calibration(self):
        self.assertEqual(mc.estimate([], 10, 1), 90)
        self.assertEqual(mc.estimate([{"condition": "C", "valid": True, "seconds": 99}], 10, 1), 60)

    def test_commands_follow_the_table(self):
        bench = StandIn("/nowhere")
        bench.python = "py"
        for name in mc.CONDITIONS:
            argv, env, _ = mc.Bench.command(bench, name, "gate")
            self.assertIn("scripts.toolchain.slots", argv)
            self.assertEqual(env.get(mc.slots.SLOTS_ENV), "4" if name in "BE" else None, name)
        for name, budgeted in (("C", False), ("D", True), ("E", True)):
            argv, env, _ = mc.Bench.command(bench, name, "neighbour")
            self.assertEqual("scripts.toolchain.slots" in argv, budgeted, name)
            self.assertNotIn(mc.slots.SLOTS_ENV, env)

    def test_the_listed_tests_exist(self):
        for name in mc.TESTS:
            self.assertTrue((mc.ROOT / name).is_file(), name)


class VerdictTests(unittest.TestCase):
    def test_share_needs_a_fifth_less_and_no_overlap(self):
        base = {"A": spread(60), "B": spread(60), "C": spread(100), "E": spread(80)}
        self.assertTrue(mc.verdicts({**base, "D": spread(80)})["share_budget"])
        self.assertFalse(mc.verdicts({**base, "D": spread(81)})["share_budget"])
        overlapping = {**base, "D": spread(50, 101)}
        self.assertFalse(mc.verdicts(overlapping)["share_budget"])

    def test_all_cores_also_needs_the_late_peer_within_a_tenth(self):
        base = {"A": spread(100), "B": spread(80), "C": spread(200), "D": spread(100)}
        self.assertTrue(mc.verdicts({**base, "E": spread(110)})["lone_gate_all_cores"])
        self.assertFalse(mc.verdicts({**base, "E": spread(111)})["lone_gate_all_cores"])


class CounterTests(unittest.TestCase):
    def test_a_missing_counter_is_not_measured_never_zero(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / "io.stat").write_text("259:0 rbytes=1 wbytes=500 rios=1\n")
            before = mc.read_counters("259:0", root, root / "no-pressure")
        self.assertEqual(before, {"disk": 500, "user": None, "some": None, "full": None})
        figures = mc.io_figures(before, {**before, "disk": 900}, 10)
        self.assertEqual(figures["disk_written_bytes"], 400)
        for key in ("user_written_bytes", "other_written_bytes", "io_some_percent"):
            self.assertIsNone(figures[key], key)
        run = {"condition": "A", "valid": True, "seconds": 1, **figures}
        report = mc.summarize({"runs": [run]}, 1)
        self.assertIsNone(report["conditions"]["A"]["user_written_bytes"])
        self.assertIn("not measured", mc.markdown(report))

    def test_the_split_and_the_pressure_when_present(self):
        figures = mc.io_figures({"disk": 0, "user": 0, "some": 0, "full": 0},
                                {"disk": 30, "user": 10, "some": 5_000_000, "full": 0}, 10)
        self.assertEqual(figures["other_written_bytes"], 20)
        self.assertEqual(figures["io_some_percent"], 50.0)
        self.assertEqual(figures["io_full_percent"], 0.0)


@unittest.skipUnless(pathlib.Path("/proc/self/stat").exists(), "needs /proc")
class RunTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = folder.name

    def test_a_busy_machine_is_refused_before_any_run(self):
        bench = StandIn(self.out, busy=["load average 9.00"])
        code, said = measure(bench)
        self.assertEqual(code, 2)
        self.assertIn("load average 9.00", said)
        self.assertEqual(bench.commands, [])

    def test_a_complete_dry_run_writes_the_report(self):
        bench = StandIn(self.out)
        code, _ = measure(bench)
        self.assertEqual(code, 0)
        self.assertEqual([run["condition"] for run in runs_of(self.out)], list("ABCDE"))
        report = json.loads((pathlib.Path(self.out) / "report.json").read_text())
        self.assertTrue(report["complete"])
        self.assertIsNotNone(report["conditions"]["D"]["neighbour_seconds"])
        self.assertIsNone(report["conditions"]["D"]["user_written_bytes"])

    def test_a_new_call_resumes_without_repeating_runs_or_calibration(self):
        foreign = [[], []] + [[]] * 2 + [["7: pytest"]] * 3
        first = StandIn(self.out, foreign=foreign)
        code, said = measure(first)
        self.assertEqual(code, 1, said)
        kept = [run for run in runs_of(self.out) if run["valid"]]
        second = StandIn(self.out)
        self.assertEqual(measure(second)[0], 0)
        self.assertEqual([run for run in runs_of(self.out) if run["valid"]][:len(kept)], kept)
        self.assertEqual(sorted(run["condition"] for run in runs_of(self.out) if run["valid"]),
                         list("ABCDE"))
        self.assertNotIn(kept[0]["condition"], [name for name, _ in second.commands])

    def test_a_changed_commit_is_not_resumed(self):
        measure(StandIn(self.out))
        other = StandIn(self.out)
        other.head = "def"
        code, said = measure(other, repetitions=2)
        self.assertEqual(code, 2)
        self.assertIn("changed", said)

    def test_a_failing_calibration_records_nothing(self):
        code, said = measure(StandIn(self.out, code="raise SystemExit(3)"))
        self.assertEqual(code, 2, said)
        self.assertFalse((pathlib.Path(self.out) / "state.json").exists())

    def test_only_a_pytest_outside_the_tree_is_foreign(self):
        self.assertTrue(mc.is_pytest(["/x/python3", "-u", "-m", "pytest", "a"]))
        self.assertTrue(mc.is_pytest(["/x/python", "/x/bin/pytest"]))
        self.assertFalse(mc.is_pytest(["bash", "-c", "python -m pytest"]))
        with tempfile.TemporaryDirectory() as folder:
            for pid, parent, argv in ((10, 1, "sh"), (11, 10, "pytest"), (20, 1, "pytest")):
                entry = pathlib.Path(folder, str(pid))
                entry.mkdir()
                (entry / "stat").write_text(f"{pid} (a b) S {parent} 0")
                (entry / "cmdline").write_bytes(argv.encode() + b"\0")
            self.assertEqual(mc.foreign_pytests(10, pathlib.Path(folder)), ["20: pytest"])


class QuoteTests(unittest.TestCase):
    def test_every_median_must_be_quoted(self):
        with tempfile.TemporaryDirectory() as folder:
            report = pathlib.Path(folder, "report.json")
            report.write_text(json.dumps({"conditions": {"A": {"seconds": spread(61)},
                                                         "B": {"seconds": spread(48)}}}))
            doc = pathlib.Path(folder, "doc.md")
            doc.write_text("| A | 61 s |\n| B | 148 s |\n")
            with mock.patch("sys.stderr"):
                self.assertEqual(mc.quoted_in(report, doc), 1)
            doc.write_text("| A | 61 s |\n| B | 48 s |\n")
            self.assertEqual(mc.quoted_in(report, doc), 0)


if __name__ == "__main__":
    unittest.main()
