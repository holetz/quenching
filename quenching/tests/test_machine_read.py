"""The machine guard: `quenching.common.machine` over fixture files for `/proc` and `/sys`, and the
`cq config machine` verb's exit codes."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest
from collections import namedtuple
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import machine
from quenching.config import main as config_main
from quenching.mcp import server

Usage = namedtuple("Usage", "total used free")
GB = 2**30


class Fixture(unittest.TestCase):
    """A healthy 32 GB Linux machine, in files."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = self.tmp / "repo"
        (self.root / ".git").mkdir(parents=True)
        self.proc, self.sys, self.shm = self.tmp / "proc", self.tmp / "sys", self.tmp / "shm"
        for resource in ("io", "memory", "cpu"):
            self.pressure(resource, 0)
        self.meminfo(16)
        self.write("proc/sys/kernel/osrelease", "6.8.0-generic\n")
        self.write("sys/class/hwmon/hwmon0/name", "nvme\n")
        self.write("sys/class/hwmon/hwmon0/temp1_input", "40000\n")
        self.shm.mkdir()
        self.disk = {"repo": 100 * GB, "shm": 8 * GB}
        self.user = self.tmp / "user.json"
        self.patch(machine, "PROC", str(self.proc))
        self.patch(machine, "SYS", str(self.sys))
        self.patch(machine, "SHM", str(self.shm))
        self.patch(machine, "PLATFORM", "linux")
        self.patch(machine.shutil, "disk_usage", self.disk_usage)
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CI", None)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def disk_usage(self, path):
        key = "shm" if path == str(self.shm) else "repo"
        total = 16 * GB if key == "shm" else 500 * GB
        return Usage(total, total - self.disk[key], self.disk[key])

    def write(self, name, text):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def pressure(self, resource, avg10):
        self.write(f"proc/pressure/{resource}",
                   f"some avg10={avg10:.2f} avg60=0.00 avg300=0.00 total=1\n"
                   "full avg10=0.00 avg60=0.00 avg300=0.00 total=1\n")

    def meminfo(self, available_gb):
        self.write("proc/meminfo", f"MemTotal: {32 * 2**20} kB\n"
                                   f"MemAvailable: {int(available_gb * 2**20)} kB\n")

    def read(self, **kwargs):
        return machine.read(str(self.root), **kwargs)

    def states(self, reading):
        return {name: signal["state"] for name, signal in reading.signals.items()}


class TheRead(Fixture):
    def test_a_healthy_machine_is_ok(self):
        reading = self.read()
        self.assertEqual((reading.state, reading.reasons, reading.free), ("ok", (), ()))
        self.assertEqual(set(self.states(reading).values()), {"ok"})
        self.assertNotIn("gpu", reading.signals)

    def test_each_limit_holds_on_its_own_signal(self):
        cases = [("ioPressure", lambda: self.pressure("io", 31)),
                 ("freeMemory", lambda: self.meminfo(2)),
                 ("ramDiskRoom", lambda: self.disk.update(shm=GB)),
                 ("temperature", lambda: self.write("sys/class/hwmon/hwmon0/temp1_input", "74000"))]
        for name, make in cases:
            with self.subTest(name):
                self.setUp()
                make()
                reading = self.read()
                self.assertEqual(reading.state, "hold")
                self.assertEqual([n for n, s in self.states(reading).items() if s == "hold"], [name])
                self.assertEqual(reading.free, ())

    def test_the_disk_reason_names_the_figures(self):
        self.pressure("io", 31)
        self.assertEqual(self.read().reasons, ("disk pressure 31 % over 25 %",))

    def test_a_short_disk_names_what_to_free(self):
        self.disk["repo"] = GB
        reading = self.read()
        self.assertEqual(reading.state, "hold")
        self.assertEqual(reading.free, (f"1024 MB or more on the disk of {self.root}",))

    def test_memory_and_cpu_pressure_are_shown_and_never_hold(self):
        self.pressure("memory", 99)
        self.pressure("cpu", 99)
        reading = self.read()
        self.assertEqual(reading.state, "ok")
        for name in ("memoryPressure", "cpuPressure"):
            self.assertEqual(reading.signals[name],
                             {"state": "ok", "value": 99.0, "limit": None, "unit": "%"})

    def test_a_limit_the_person_set_makes_cpu_pressure_hold(self):
        self.user.write_text(json.dumps({"shared": {"machineGuard": {"cpuPressurePercent": 60}}}))
        self.pressure("cpu", 99)
        self.assertEqual(self.read().state, "hold")

    def test_a_failed_reading_is_unknown_and_the_others_keep_theirs(self):
        (self.proc / "meminfo").write_text("garbage\n")
        reading = self.read()
        self.assertEqual(reading.state, "unknown")
        self.assertEqual([n for n, s in self.states(reading).items() if s != "ok"], ["freeMemory"])
        self.pressure("io", 90)
        held = self.read()
        self.assertEqual((held.state, self.states(held)["freeMemory"]), ("hold", "unknown"))

    def test_a_probe_that_raises_anything_marks_only_its_signal(self):
        self.pressure("io", 90)
        self.patch(machine, "_temperature", mock.Mock(side_effect=RuntimeError("boom")))
        reading = self.read()
        self.assertEqual((reading.state, self.states(reading)["temperature"]), ("hold", "unknown"))

    def test_an_absent_source_never_raises_and_is_never_ok(self):
        shutil.rmtree(self.proc)
        shutil.rmtree(self.sys)
        reading = self.read()
        self.assertEqual(reading.state, "unknown")
        self.assertEqual(self.states(reading)["temperature"], "unknown")

    def sensors(self, cpu_c, nvme_c):
        self.write("sys/class/hwmon/hwmon0/temp1_input", f"{nvme_c * 1000}\n")
        self.write("sys/class/hwmon/hwmon1/name", "coretemp\n")
        self.write("sys/class/hwmon/hwmon1/temp1_input", f"{cpu_c * 1000}\n")
        self.write("sys/class/hwmon/hwmon1/temp1_crit", "100000\n")

    def test_only_the_nvme_sensor_holds_by_default_and_neither_hides_the_other(self):
        self.sensors(99, 50)
        reading = self.read()
        self.assertEqual(reading.state, "ok")
        self.assertEqual((reading.signals["temperature"]["value"], reading.signals["temperature"]["limit"]),
                         (50, 74))
        self.assertEqual((reading.signals["otherTemperature"]["value"],
                          reading.signals["otherTemperature"]["limit"]), (99, None))
        self.sensors(99, 75)
        self.assertEqual(self.read().reasons, ("temperature 75 C at 74 C",))

    def test_a_limit_the_person_set_makes_every_sensor_hold(self):
        self.user.write_text(json.dumps({"shared": {"machineGuard": {"maxTemperatureC": 90}}}))
        self.sensors(95, 50)
        reading = self.read()
        self.assertEqual((reading.state, reading.reasons), ("hold", ("temperature 95 C at 90 C",)))

    def test_with_no_limited_sensor_the_hottest_is_shown(self):
        self.write("sys/class/hwmon/hwmon0/name", "acpitz\n")
        reading = self.read()
        self.assertEqual(reading.signals["temperature"],
                         {"state": "ok", "value": 40.0, "limit": None, "unit": "C"})
        self.assertNotIn("otherTemperature", reading.signals)

    def test_other_platforms_report_what_they_do_not_read_as_unknown(self):
        self.write("proc/sys/kernel/osrelease", "5.15.0-microsoft-standard-WSL2\n")
        self.assertEqual(self.states(self.read())["temperature"], "unknown")
        for platform in ("darwin", "win32"):
            with self.subTest(platform):
                self.patch(machine, "PLATFORM", platform)
                self.patch(machine, "PROC", str(self.tmp / "none"))
                self.patch(machine, "_memory_mb", lambda: (16000, 32000))
                states = self.states(self.read())
                for name in ("ioPressure", "memoryPressure", "ramDiskRoom", "temperature"):
                    self.assertEqual(states[name], "unknown", name)
                self.assertEqual(states["diskRoom"], "ok")

    def test_the_gpu_counts_only_when_asked(self):
        self.write("sys/class/drm/card0/device/gpu_busy_percent", "95\n")
        self.write("sys/class/drm/card0/device/mem_info_vram_used", "1\n")
        self.write("sys/class/drm/card0/device/mem_info_vram_total", "10\n")
        self.assertEqual(self.read().state, "ok")
        self.assertEqual(self.read(gpu=True).state, "hold")

    def test_the_versioned_file_is_ignored_and_the_local_layer_counts(self):
        self.pressure("io", 50)
        block = json.dumps({"shared": {"machineGuard": {"ioPressurePercent": 60}}})
        self.write("repo/.agents/quenching.json", block)
        self.assertEqual(self.read().state, "hold")
        self.write("repo/.agents/quenching.local.json", block)
        self.assertEqual(self.read().state, "ok")

    def test_a_bad_value_falls_back_with_a_warning(self):
        self.user.write_text(json.dumps({"shared": {"machineGuard": {"ioPressurePercent": "no"}}}))
        values, warnings = machine.settings(str(self.root))
        self.assertEqual(values["ioPressurePercent"], 25)
        self.assertEqual(len(warnings), 1)

    def test_the_guard_can_be_turned_off(self):
        self.user.write_text(json.dumps({"shared": {"machineGuard": {"enabled": False}}}))
        self.pressure("io", 90)
        self.assertEqual(self.read(), machine.Reading("unknown", ("guard off",)))

    def test_the_linux_read_starts_no_process_and_is_quick(self):
        refuse = mock.Mock(side_effect=AssertionError("a process was started"))
        self.patch(subprocess, "Popen", refuse)
        self.patch(os, "system", refuse)
        spent = []
        for _ in range(5):
            start = time.perf_counter()
            reading = self.read()
            spent.append(time.perf_counter() - start)
        self.assertEqual(reading.state, "ok")
        self.assertLess(min(spent), 0.05)


class Clock:
    """`time` for `wait`: sleeping moves it, and runs what is scheduled for that moment."""

    def __init__(self):
        self.now, self.events = 0.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        while self.events and self.events[0][0] <= self.now:
            self.events.pop(0)[1]()


class TheWait(Fixture):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.patch(machine, "time", self.clock)

    def wait(self, **kwargs):
        out = io.StringIO()
        reading = machine.wait(str(self.root), stream=out, **kwargs)
        return reading, out.getvalue().splitlines()

    def test_not_held_says_nothing_and_does_not_sleep(self):
        reading, lines = self.wait()
        self.assertEqual((reading.state, lines, self.clock.now), ("ok", [], 0))

    def test_unknown_proceeds(self):
        shutil.rmtree(self.sys)
        reading, lines = self.wait()
        self.assertEqual((reading.state, lines, self.clock.now), ("unknown", [], 0))

    def test_it_returns_once_clear_for_twenty_seconds_and_says_once_what_it_waits_for(self):
        self.pressure("io", 90)
        self.clock.events = [(10, lambda: self.pressure("io", 0))]
        reading, lines = self.wait()
        self.assertEqual((reading.state, self.clock.now), ("ok", 30))
        self.assertEqual(lines, ["machine-hold: waiting up to 300 s for: disk pressure 90 % over 25 %"])

    def test_the_time_ends_with_one_more_line(self):
        self.pressure("io", 90)
        reading, lines = self.wait(timeout=60)
        self.assertEqual((reading.state, self.clock.now, len(lines)), ("hold", 60, 2))
        self.assertIn("still held after 60 s", lines[1])

    def test_a_short_disk_answers_at_once(self):
        self.disk["repo"] = GB
        reading, lines = self.wait()
        self.assertEqual((reading.state, self.clock.now, len(lines)), ("hold", 0, 1))
        self.assertIn("free 1024 MB or more on the disk of", lines[0])

    def test_a_disk_that_fills_up_during_the_wait_ends_it(self):
        self.pressure("io", 90)
        self.clock.events = [(10, lambda: self.disk.update(repo=GB))]
        self.wait()
        self.assertEqual(self.clock.now, 10)

    def test_ci_never_holds(self):
        os.environ["CI"] = "true"
        self.pressure("io", 90)
        reading, lines = self.wait()
        self.assertEqual((reading.state, lines, self.clock.now), ("hold", [], 0))


class TheVerb(TheWait):
    def run_verb(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = config_main(["--root", str(self.root), "machine", *args])
        return code, out.getvalue(), err.getvalue()

    def test_the_read_exits_one_on_hold_and_zero_otherwise(self):
        self.assertEqual(self.run_verb()[0], 0)
        self.pressure("io", 90)
        code, out, _ = self.run_verb("--json")
        payload = json.loads(out)
        self.assertEqual((code, payload["state"]), (1, "hold"))
        self.assertEqual(set(payload), {"ok", "state", "reasons", "free", "signals"})

    def test_inside_a_tool_call_wait_is_refused_without_sleeping_and_the_read_answers(self):
        self.pressure("io", 90)
        token = server._TOOL_CALL.set(True)
        self.addCleanup(server._TOOL_CALL.reset, token)
        code, out, _ = self.run_verb("--wait", "--json")
        payload = json.loads(out)
        self.assertEqual((code, payload["code"], self.clock.now),
                         (2, "cf-machine-wait-in-tool-call", 0))
        self.assertIn("cq config machine --wait", payload["message"])
        self.assertEqual(self.run_verb()[0], 1)

    def test_wait_is_silent_when_not_held(self):
        self.assertEqual(self.run_verb("--wait"), (0, "", ""))

    def test_a_wait_that_ends_held_exits_75(self):
        self.pressure("io", 90)
        code, out, err = self.run_verb("--wait", "10")
        self.assertEqual((code, out), (75, ""))
        self.assertIn("machine-hold:", err)

    def test_wait_in_ci_exits_zero_without_output(self):
        os.environ["CI"] = "1"
        self.disk["repo"] = GB
        self.assertEqual(self.run_verb("--wait"), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
