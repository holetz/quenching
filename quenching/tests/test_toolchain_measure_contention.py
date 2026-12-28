"""The contention measurement: its plan, its refusals, its counters and its decision rules.

No real suite runs here: the runs are replaced by tiny stand-in processes.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from _tools import fake_sleep  # noqa: E402
from scripts.toolchain import measure_contention as mc  # noqa: E402


def setUpModule() -> None:
    if os.name == "nt":
        raise unittest.SkipTest("the measurement runs on POSIX only")


class StandIn(mc.Bench):
    """A bench whose runs are no-op Python processes and whose machine is what the test says."""

    def __init__(self, out, busy=(), foreign=(), code="pass", load=(0.0, 0.0), disk=True):
        self.root = self.neighbour_root = self.out = pathlib.Path(out)
        self.cores, self.delay_scale = 4, 0.01
        self.temp_ram, self.temp_disk = self.out / "ram", self.out / "ssd"
        self.load, self.disk, self.reads, self.scans = load, disk, 0, 0
        self._busy, self._foreign, self.code = list(busy), list(foreign), code
        self.head = "abc"
        self.commands = []

    def busy(self):
        return self._busy

    def foreign(self):
        return self._foreign.pop(0) if self._foreign else []

    def host(self):
        """The machine's totals: each reading adds `load` (CPU seconds, disk bytes)."""
        self.reads += 1
        cpu, written = self.load
        return {"cpu": cpu * self.reads, "disk": written * self.reads if self.disk else None,
                "some": None, "full": None}

    def prepare(self):
        return {"head": self.head}

    def processes(self):
        """What runs outside the tree: a scanner that keeps using the machine."""
        self.scans += 1
        return {(7, 1): ("ds_am", 50.0 * self.scans, self.scans << 30), (8, 1): ("quiet", 1.0, None)}

    def command(self, condition, role):
        self.commands.append((condition, role))
        return [sys.executable, "-S", "-c", self.code], dict(os.environ), self.out


def measure(bench, repetitions=1):
    lines = []
    with fake_sleep(mc):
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
        self.assertEqual("".join(order), "ABCDEFABCDEF")

    def test_an_invalid_run_is_repeated(self):
        self.assertEqual(mc.next_condition([{"condition": "A", "valid": False}], 1), "A")

    def test_estimate_uses_measured_medians_then_the_calibration(self):
        self.assertEqual(mc.estimate([], 10, 1), 100)
        self.assertEqual(mc.estimate([{"condition": "C", "valid": True, "seconds": 99}], 10, 1), 70)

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
            self.assertEqual("addopts=--strict-markers" in argv, not budgeted, name)
            self.assertNotIn(mc.slots.SLOTS_ENV, env)

    def test_the_listed_tests_exist(self):
        for name in mc.TESTS:
            self.assertTrue((mc.ROOT / name).is_file(), name)


class VerdictTests(unittest.TestCase):
    def test_one_slow_run_in_five_does_not_turn_a_real_gain(self):
        runs = [{"condition": name, "valid": True,
                 "seconds": seconds * (2 if name == "D" and number == 0 else 1)}
                for name, seconds in zip("ABCDEF", (60, 60, 100, 57, 60, 60))
                for number in range(5)]
        self.assertTrue(mc.summarize({"runs": runs}, 5)["verdicts"]["share_budget"])

    def test_share_needs_a_fifth_less_on_the_medians(self):
        base = {"A": spread(60), "B": spread(60), "C": spread(100), "E": spread(80)}
        self.assertTrue(mc.verdicts({**base, "D": spread(80)})["share_budget"])
        self.assertFalse(mc.verdicts({**base, "D": spread(81)})["share_budget"])

    def test_all_cores_also_needs_the_late_peer_within_a_tenth(self):
        base = {"A": spread(100), "B": spread(80), "C": spread(200), "D": spread(100)}
        self.assertTrue(mc.verdicts({**base, "E": spread(110)})["lone_gate_all_cores"])
        self.assertFalse(mc.verdicts({**base, "E": spread(111)})["lone_gate_all_cores"])


class CounterTests(unittest.TestCase):
    def test_a_missing_counter_is_not_measured_never_zero(self):
        run = {"condition": "A", "valid": True, "seconds": 1, "written_bytes": None}
        report = mc.summarize({"runs": [run]}, 1)
        self.assertIsNone(report["conditions"]["A"]["written_bytes"])
        self.assertIn("not measured", mc.markdown(report))
        self.assertEqual(mc.tree_io(pathlib.Path("/nonexistent")), {})

    def test_the_tree_counters_are_read_from_the_process_io(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, "io")
            path.write_text("read_bytes: 7\nwrite_bytes: 30\ncancelled_write_bytes: 10\n")
            self.assertEqual(mc.tree_io(path), {"read": 7, "written": 30})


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
        self.assertEqual([run["condition"] for run in runs_of(self.out)], list("ABCDEF"))
        report = json.loads((pathlib.Path(self.out) / "report.json").read_text())
        self.assertTrue(report["complete"])
        self.assertIsNotNone(report["conditions"]["D"]["neighbour_seconds"])
        for figure in ("disk_written_bytes", "user_written_bytes", "other_written_bytes"):
            self.assertNotIn(figure, report["conditions"]["D"])
        self.assertIn(f"kill -TERM -- {os.getpid()} -", _)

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
                         list("ABCDEF"))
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

    def test_a_load_outside_the_tree_repeats_the_run(self):
        for load in ((1000.0, 0), (0.0, 10**10)):
            with self.subTest(load=load):
                folder = tempfile.TemporaryDirectory()
                self.addCleanup(folder.cleanup)
                code, said = measure(StandIn(folder.name, load=load,
                                             code="import time; time.sleep(0.05)"))
                self.assertEqual(code, 2, said)
                self.assertIn("outside the measured tree", said)

    def test_a_missing_host_counter_leaves_the_run_valid(self):
        self.assertEqual(measure(StandIn(self.out, disk=False))[0], 0)
        self.assertIsNone(runs_of(self.out)[0]["outside_disk_mb_s"])

    def test_the_cpu_of_an_orphan_is_counted(self):
        burn = "import time\nwhile time.process_time() < 0.4: pass"
        middle = f"import subprocess, sys; subprocess.Popen([sys.executable, '-S', '-c', {burn!r}])"
        gate = (f"import subprocess, sys, time; subprocess.run([sys.executable, '-S', '-c', {middle!r}]);"
                " time.sleep(1.5)")
        bench = StandIn(self.out, code=gate)
        run = mc.run_condition(bench, "A", "orphan", poll=0.1)
        self.assertGreaterEqual(run["cpu_seconds"], 0.35, run)

    def test_the_disk_condition_puts_the_temp_root_on_the_disk_base(self):
        measure(StandIn(self.out, code="import os; print(os.environ.get('TMPDIR'))"))
        logs = pathlib.Path(self.out, "logs")
        self.assertIn(f"{self.out}/ssd/", (logs / "F-1-gate.log").read_text())
        self.assertIn(f"{self.out}/ram/", (logs / "A-1-gate.log").read_text())

    def test_a_rejection_names_the_outside_processes(self):
        code, said = measure(StandIn(self.out, load=(1000.0, 0), code="import time; time.sleep(0.05)"))
        self.assertEqual(code, 2, said)
        self.assertRegex(said, r"ds_am\[7\] [\d.]+ CPUs, [\d.]+ MB/s")
        self.assertRegex(said, r"quiet\[8\] 0.0 CPUs, disk unreadable")

    def test_the_limits_are_recorded_and_fixed_for_the_measurement(self):
        bench = StandIn(self.out, load=(0.4, 0), code="import time; time.sleep(0.05)")
        bench.max_outside = {"outside_cpus": 1e9, "outside_disk_mb_s": 10.0}
        self.assertEqual(measure(bench)[0], 0)
        self.assertEqual(json.loads((pathlib.Path(self.out) / "report.json").read_text())
                         ["fingerprint"]["limits"], bench.max_outside)
        other = StandIn(self.out)
        code, said = measure(other, repetitions=2)
        self.assertEqual(code, 2, said)
        self.assertIn("limits", said)

    def test_the_limits_are_flags(self):
        seen = []
        with mock.patch.object(mc, "measure", lambda bench: seen.append(bench.max_outside) or 0), \
                mock.patch.object(mc.signal, "signal"), \
                mock.patch.object(mc, "Bench", type("B", (StandIn,), {
                    "__init__": lambda self, root, out: None})), mock.patch("sys.stderr"):
            mc.main(["--out", self.out, "--max-outside-cpus", "3", "--max-outside-disk", "40"])
            mc.main(["--out", self.out])
        self.assertEqual(seen, [{"outside_cpus": 3.0, "outside_disk_mb_s": 40.0},
                                {"outside_cpus": 1.5, "outside_disk_mb_s": 10.0}])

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


@unittest.skipUnless(pathlib.Path("/proc/self/stat").exists(), "needs /proc")
class StopTests(unittest.TestCase):
    """A real script process with a stand-in run, stopped the ways a person stops one."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = pathlib.Path(folder.name)
        self.mark = self.out / "mark"

    def driver(self, before_main=""):
        """A script file that measures a stand-in: one child, one temp folder, then a long sleep."""
        stand_in = ("import pathlib, subprocess, sys, tempfile, time\n"
                    # a test that asks the terminal gets an error, never a pause until the timeout
                    "try: open('/dev/tty').read(1)\nexcept OSError: pass\n"
                    "folder = tempfile.mkdtemp()\n"
                    "child = subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(60)'])\n"
                    f"pathlib.Path({str(self.mark)!r}).write_text(folder + '\\n' + str(child.pid) + '\\n')\n"
                    "time.sleep(float(sys.argv[1]) if sys.argv[1:] else 60)\n")
        tests = pathlib.Path(__file__).resolve().parent
        path = self.out / "driver.py"
        path.write_text(f"import os, signal, sys; sys.path[:0] = [{str(tests)!r}, {str(mc.ROOT)!r}]\n"
                        "import test_toolchain_measure_contention as t\n"
                        f"t.mc.Bench = lambda root, out: t.StandIn(out, code={stand_in!r})\n"
                        f"{before_main}"
                        f"sys.exit(t.mc.main(['--out', {str(self.out)!r}]))\n")
        return str(path)

    def started(self):
        deadline = time.monotonic() + 30
        while not (self.mark.is_file() and self.mark.read_text().count("\n") == 2):
            self.assertLess(time.monotonic(), deadline, "the stand-in never started")
            time.sleep(0.05)
        folder, child = self.mark.read_text().split()
        self.addCleanup(subprocess.run, ["kill", "-9", child], capture_output=True)
        return pathlib.Path(folder), int(child)

    def gone(self, pid):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
            except OSError:
                return True
            time.sleep(0.05)
        return False

    def ctrl_c(self, argv):
        """Run `argv` as the foreground job of a new terminal and type Ctrl-C into it."""
        import pty  # POSIX only: the module must still load on Windows

        pid, terminal = pty.fork()
        if pid == 0:
            os.execvp(argv[0], argv)
        self.addCleanup(os.close, terminal)
        said = bytearray()

        def drain():
            with contextlib.suppress(OSError):
                while chunk := os.read(terminal, 1024):
                    said.extend(chunk)

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        folder, child = self.started()
        script = int(pathlib.Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[1])
        script = int(pathlib.Path(f"/proc/{script}/stat").read_text().rsplit(")", 1)[1].split()[1])
        self.addCleanup(subprocess.run, ["kill", "-9", str(script)], capture_output=True)
        os.write(terminal, b"\x03")
        self.assertTrue(self.gone(child), f"child left: {said}")
        self.assertTrue(self.gone(script), f"script left: {said}")
        os.waitpid(pid, 0)
        self.assertFalse(folder.exists(), "temp folder left")

    def test_ctrl_c_stops_a_script_started_directly(self):
        self.ctrl_c([sys.executable, self.driver()])

    def test_ctrl_c_stops_a_script_wrapped_in_a_shell(self):
        self.ctrl_c(["bash", "-c", f"{shlex.quote(sys.executable)} {shlex.quote(self.driver())}; true"])

    def popen(self, **options):
        script = subprocess.Popen([sys.executable, "-u", self.driver(**options)],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, start_new_session=True)
        self.addCleanup(script.stdout.close)
        self.addCleanup(script.wait)
        self.addCleanup(script.kill)
        return script

    def printed_command(self, script):
        for line in script.stdout:
            if found := re.search(r"kill -TERM -- ([-\d ]+)", line):
                return ["kill", "-TERM", "--", *found[1].split()]
        self.fail("no stop command printed")

    def test_the_printed_command_ends_the_run_even_after_the_script_was_killed(self):
        for killed_first in (False, True):
            with self.subTest(killed_first=killed_first):
                self.mark.unlink(missing_ok=True)
                script = self.popen()
                command = self.printed_command(script)
                folder, child = self.started()
                groups = [int(word[1:]) for word in command[3:] if word.startswith("-")]
                self.assertEqual(groups, [os.getpgid(child)])
                self.assertNotEqual(groups, [os.getpgid(script.pid)])
                if killed_first:
                    script.kill()
                    script.wait()
                subprocess.run(command, capture_output=True)
                self.assertTrue(self.gone(child))
                script.wait(timeout=30)
                if not killed_first:
                    self.assertFalse(folder.exists())

    def test_sigterm_leaves_no_temp_folder(self):
        script = self.popen()
        folder, child = self.started()
        script.terminate()
        script.wait(timeout=30)
        self.assertTrue(self.gone(child))
        self.assertFalse(folder.exists())

    def test_a_sigterm_during_the_cleanup_still_removes_the_temp_folder(self):
        # the signal lands between the end of the run and the removal of its folder
        hit = ("end = t.mc.end_descendants\n"
               "def interrupted():\n"
               "    t.mc.end_descendants = end\n"
               "    os.kill(os.getpid(), signal.SIGTERM)\n"
               "    end()\n"
               "t.mc.end_descendants = interrupted\n"
               "stand_in = t.mc.Bench\n"
               "def quick(root, out):\n"
               "    bench = stand_in(root, out)\n"
               "    command = bench.command\n"
               "    bench.command = lambda *a: (command(*a)[0] + ['0'], *command(*a)[1:])\n"
               "    return bench\n"
               "t.mc.Bench = quick\n")
        script = self.popen(before_main=hit)
        folder, child = self.started()
        script.wait(timeout=30)
        self.assertTrue(self.gone(child))
        self.assertFalse(folder.exists(), "temp folder left")


class OutsideTests(unittest.TestCase):
    def test_only_processes_outside_the_tree_are_sampled(self):
        with tempfile.TemporaryDirectory() as folder:
            for pid, parent in ((10, 1), (11, 10), (20, 1)):
                entry = pathlib.Path(folder, str(pid))
                entry.mkdir()
                (entry / "stat").write_text(f"{pid} (a b) S {parent} " + "0 " * 9 + "100 100 " + "0 " * 6 + "5")
                (entry / "cmdline").write_bytes(b"x\0")
            sample = mc.outside_sample(10, pathlib.Path(folder))
        self.assertEqual(sample, {(20, 5): ("a b", 200 / os.sysconf("SC_CLK_TCK"), None)})


class QuoteTests(unittest.TestCase):
    def test_every_median_must_be_quoted(self):
        with tempfile.TemporaryDirectory() as folder:
            report = pathlib.Path(folder, "report.json")
            report.write_text(json.dumps({"complete": True, "conditions": {"A": {"seconds": spread(61)},
                                                         "B": {"seconds": spread(48)}}}))
            doc = pathlib.Path(folder, "doc.md")
            doc.write_text("| A | 61 s |\n| B | 148 s |\n")
            with mock.patch("sys.stderr"):
                self.assertEqual(mc.quoted_in(report, doc), 1)
            doc.write_text("| A | 61 s |\n| B | 48 s |\n")
            self.assertEqual(mc.quoted_in(report, doc), 0)
            report.write_text(json.dumps({"complete": False, "conditions":
                                          {"A": {"seconds": spread(61)}}}))
            with mock.patch("sys.stderr"):
                self.assertEqual(mc.quoted_in(report, doc), 1)


if __name__ == "__main__":
    unittest.main()
