"""The shared worker budget: what a gate takes, what a peer gets, and what a dead gate leaves.

The two properties that matter cannot be proven inside one process: another gate's slots are only
invisible to us because the kernel holds a lock, and a killed holder only stops holding because the
kernel closes its descriptors. Both cases therefore run a real child process; the rest of the file
exercises the pure decisions (platform paths, core count, share) and the pytest hook surface.
"""

from __future__ import annotations

import importlib.util
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import slots  # noqa: E402
from _tools import fake_sleep  # noqa: E402

CHILD = """
import pathlib, sys, time
sys.path.insert(0, {root!r})
from scripts.toolchain import slots
held = slots.acquire(root=pathlib.Path({slot_root!r}), total={total}, timeout={timeout})
print("held", [slot.index for slot in held.slots], flush=True)
time.sleep({sleep})
"""


def child(slot_root: pathlib.Path, total: int = 6, timeout: float = 5, sleep: float = 30):
    script = CHILD.format(root=str(REPO_ROOT), slot_root=str(slot_root), total=total,
                          timeout=timeout, sleep=sleep)
    return subprocess.Popen([sys.executable, "-c", script], cwd=REPO_ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class Paths(unittest.TestCase):
    def test_linux_follows_xdg_then_home(self):
        self.assertEqual(pathlib.Path("/cache"), slots.cache_root({"XDG_CACHE_HOME": "/cache"}, platform="linux"))
        self.assertEqual(pathlib.Path("/home/u/.cache"), slots.cache_root({"HOME": "/home/u"},
                                                                          platform="linux"))

    def test_windows_uses_local_appdata_then_the_temp_dir(self):
        self.assertEqual(pathlib.Path("C:/Users/u/AppData/Local"),
                         slots.cache_root({"LOCALAPPDATA": "C:/Users/u/AppData/Local"},
                                          platform="win32"))
        fallback = slots.cache_root({}, platform="win32")
        self.assertEqual(pathlib.Path(tempfile.gettempdir()), fallback)

    def test_the_slot_root_override_wins_and_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "nested"
            got = slots.slot_root({slots.ROOT_ENV: str(target)})
            self.assertEqual(target, got)
            self.assertTrue(target.is_dir())


class Cores(unittest.TestCase):
    CPUINFO = (
        "processor\t: 0\nphysical id\t: 0\ncpu cores\t: 4\n\n"
        "processor\t: 1\nphysical id\t: 0\ncpu cores\t: 4\n\n"
        "processor\t: 8\nphysical id\t: 1\ncpu cores\t: 4\n\n"
    )

    def test_physical_cores_sums_each_package_once(self):
        self.assertEqual(8, slots.physical_cores(self.CPUINFO, available=16))

    def test_an_unparseable_cpuinfo_falls_back_to_the_available_cpus(self):
        self.assertEqual(12, slots.physical_cores("nonsense\n\n", available=12))

    def test_the_total_slot_count_can_be_overridden(self):
        self.assertEqual(3, slots.total_slots({slots.SLOTS_ENV: "3"}))
        self.assertGreaterEqual(slots.total_slots({slots.SLOTS_ENV: "nonsense"}), 1)

    def test_a_lone_gate_reserves_half_and_three_gates_split_in_three(self):
        self.assertEqual(5, slots.share(10, 1))
        self.assertEqual(3, slots.share(10, 3))
        self.assertEqual(1, slots.share(1, 4))

    def test_a_lone_gate_may_take_a_declared_budget_whole_and_peers_split_it(self):
        self.assertEqual(10, slots.share(10, 1, declared=True))
        self.assertEqual(5, slots.share(10, 2, declared=True))
        self.assertTrue(slots.declared_total({slots.SLOTS_ENV: "4"}))
        self.assertFalse(slots.declared_total({slots.SLOTS_ENV: "nonsense"}))
        self.assertFalse(slots.declared_total({}))


class Acquisition(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        saved = os.environ.pop(slots.HELD_ENV, None)
        self.addCleanup(lambda: os.environ.__setitem__(slots.HELD_ENV, saved)
                        if saved is not None else os.environ.pop(slots.HELD_ENV, None))

    def test_a_second_process_takes_the_complement_not_the_same_slots(self):
        mine = slots.acquire(root=self.root, total=6, timeout=1)
        self.addCleanup(mine.release)
        self.assertEqual([0, 1, 2], [slot.index for slot in mine.slots])
        peer = child(self.root, total=6, sleep=1)
        out, err = peer.communicate(timeout=30)
        self.assertEqual(0, peer.returncode, err)
        self.assertIn("held [3, 4, 5]", out)

    def test_a_killed_holder_releases_its_slots(self):
        peer = child(self.root, total=6, sleep=60)
        self.assertTrue(peer.stdout.readline().startswith("held"))
        peer.kill()
        peer.wait(timeout=30)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            got = slots.acquire(root=self.root, total=6, limit=6, timeout=0.2)
            if len(got) == 6:
                got.release()
                break
            got.release()
            time.sleep(0.1)
        else:
            self.fail("a killed gate kept its slots")

    def test_no_free_slot_waits_the_timeout_then_runs_serially(self):
        mine = slots.acquire(root=self.root, total=2, limit=2, timeout=1)
        self.assertEqual(2, len(mine))
        self.addCleanup(mine.release)
        with mock.patch.dict(os.environ, {slots.TIMEOUT_ENV: "0.2"}):
            out = io.StringIO()
            got = slots.acquire(root=self.root, total=2, timeout=0.2, stream=out)
            self.addCleanup(got.release)
        self.assertEqual(0, len(got))
        self.assertIn("no free slot", out.getvalue())
        if os.name != "nt":
            # Windows locks are per process: a second handle in this same process can re-lock the
            # region, so `_holders` sees no peer even though the slot is held. Two real gates are
            # two processes, where the conflict does happen.
            self.assertIn("pid", out.getvalue())

    def test_a_partial_share_does_not_hold_a_slot_while_waiting(self):
        first = slots.acquire(root=self.root, total=2, limit=1, timeout=1)
        self.addCleanup(first.release)
        # Counted, not timed: a waiter sleeps between tries, so no sleep means it did not wait.
        with fake_sleep(slots, wraps=time.sleep) as slept:
            rest = slots.acquire(root=self.root, total=2, limit=2, timeout=5, stream=io.StringIO())
        self.addCleanup(rest.release)
        self.assertEqual(1, len(rest))
        self.assertEqual(0, slept.call_count, "a partial acquisition waited with a slot in hand")

    def test_empty_retries_leave_no_orphan_gate_registrations(self):
        peer = slots.acquire(root=self.root, total=2, limit=2, timeout=1)
        self.addCleanup(peer.release)
        before = slots.live_gates(self.root)
        for _ in range(3):
            empty = slots.acquire(root=self.root, total=2, limit=1, timeout=0.1,
                                  stream=io.StringIO())
            self.assertEqual(0, len(empty))
        self.assertEqual(before, slots.live_gates(self.root))

    def test_releasing_the_last_hold_clears_the_exported_count(self):
        held = slots.acquire(root=self.root, total=2, limit=1, timeout=1)
        self.assertEqual("1", os.environ.get(slots.HELD_ENV))
        held.release()
        self.assertIsNone(os.environ.get(slots.HELD_ENV))


@unittest.skipUnless(slots.HAS_XDIST and importlib.util.find_spec("pytest"), "needs pytest-xdist")
class RealRun(unittest.TestCase):
    """What a real pytest gets: only there does xdist compete for the `auto` answer."""

    def taken(self, workers: str, declared: str | None = None) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
            env = {key: value for key, value in os.environ.items()
                   if key not in (slots.HELD_ENV, slots.SLOTS_ENV, "PYTEST_ADDOPTS",
                                  "PYTEST_XDIST_AUTO_NUM_WORKERS")}
            env[slots.ROOT_ENV] = str(pathlib.Path(tmp) / "slots")
            env["CI"] = "1"  # a busy machine does not hold the test
            env["PYTHONPATH"] = str(REPO_ROOT)
            if declared:
                env[slots.SLOTS_ENV] = declared
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "scripts.toolchain.slots",
                 "-p", "no:cacheprovider", "-n", workers, "test_x.py"],
                cwd=tmp, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        line = next(line for line in done.stderr.splitlines() if "slot(s) under" in line)
        return line.split(" slot(s)")[0].removeprefix("[slots] ")

    def test_auto_and_an_explicit_count_stay_within_half_the_machine(self):
        total = slots.total_slots({})
        expected = f"{max(1, total // 2)} of {total}"
        self.assertEqual(expected, self.taken("auto"))
        self.assertEqual(expected, self.taken(str(total)))

    def test_auto_takes_the_whole_of_a_declared_budget(self):
        self.assertEqual("3 of 3", self.taken("auto", declared="3"))


@unittest.skipUnless(importlib.util.find_spec("pytest"), "needs pytest")
class FromTheRepository(unittest.TestCase):
    """A bare pytest from the repository root, loaded by `pyproject.toml` alone."""

    CASE = ("quenching/tests/test_toolchain_slots.py", "-k", "test_linux_follows_xdg_then_home")

    def run_pytest(self, *argv, reading_of=None, extra_env=None, command=None):
        with tempfile.TemporaryDirectory() as tmp:
            env = {key: value for key, value in os.environ.items()
                   if key not in (slots.HELD_ENV, slots.SLOTS_ENV, slots.TIMEOUT_ENV, "PYTEST_ADDOPTS",
                                  "PYTEST_XDIST_AUTO_NUM_WORKERS", "PYTHONPATH", "CI")}
            env[slots.ROOT_ENV] = str(pathlib.Path(tmp) / "slots")
            if reading_of is None:
                env["CI"] = "1"
                command = command or [sys.executable, "-m", "pytest"]
            else:
                # The guard itself is faked inside the child, so no real machine is read.
                fake = ("import sys, pytest; sys.path.insert(0, 'quenching/assets/bin'); "
                        "from quenching.common import machine; "
                        f"machine.read = lambda **kw: machine.Reading(*{reading_of!r}); "
                        "sys.path.insert(0, '.'); sys.exit(pytest.main(sys.argv[1:]))")
                command = [sys.executable, "-c", fake]
            env.update(extra_env or {})
            return subprocess.run(
                [*command, "-p", "no:cacheprovider", "-p", "no:randomly", *argv, *self.CASE],
                cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120)

    def test_a_bare_run_holds_one_slot(self):
        done = self.run_pytest()
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("[slots] 1 of ", done.stderr)

    def test_the_pytest_script_loads_the_plugin_too(self):
        script = pathlib.Path(sys.executable).with_name("pytest.exe" if os.name == "nt" else "pytest")
        if not script.is_file():
            self.skipTest("no pytest script beside this interpreter")
        done = self.run_pytest(command=[str(script)])
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertIn("[slots] 1 of ", done.stderr)

    def test_a_collect_only_run_takes_none(self):
        done = self.run_pytest("--collect-only")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertNotIn("[slots]", done.stderr)

    def test_a_hold_ends_the_run_with_exit_75(self):
        incurable = ("hold", ("disk room",), {}, ("10 MB or more",))
        for workers in ([], ["-n", "auto"] if slots.HAS_XDIST else []):
            with self.subTest(workers=workers):
                done = self.run_pytest(*workers, reading_of=incurable)
                self.assertEqual(75, done.returncode, done.stdout + done.stderr)
                self.assertIn("machine-hold: waiting cannot cure it, free 10 MB or more", done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    def test_a_hold_still_there_at_the_end_of_the_wait_exits_75(self):
        done = self.run_pytest(reading_of=("hold", ("disk pressure",)),
                               extra_env={slots.TIMEOUT_ENV: "0.3"})
        self.assertEqual(75, done.returncode, done.stdout + done.stderr)
        self.assertIn("machine-hold: waiting up to 0 s for: disk pressure", done.stderr)
        self.assertIn("machine-hold: still held after 0 s: disk pressure", done.stderr)


class Queue(unittest.TestCase):
    """One slot, held here, so every other gate has to wait its turn."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        saved = os.environ.pop(slots.HELD_ENV, None)
        self.addCleanup(lambda: os.environ.__setitem__(slots.HELD_ENV, saved)
                        if saved is not None else os.environ.pop(slots.HELD_ENV, None))
        self.holder = self.take(timeout=1)
        self.assertEqual(1, len(self.holder))

    def take(self, **kwargs):
        got = slots.acquire(root=self.root, total=1, stream=io.StringIO(), **kwargs)
        self.addCleanup(got.release)
        return got

    def waiter(self, queued: int):
        """A child that waits for the slot, returned once `queued` tickets are in the queue."""
        peer = child(self.root, total=1, timeout=30, sleep=60)
        self.addCleanup(peer.communicate)
        self.addCleanup(peer.kill)
        deadline = time.monotonic() + 20
        while len(self.tickets()) < queued:
            self.assertLess(time.monotonic(), deadline, "the waiter never queued")
            time.sleep(0.02)
        return peer

    def tickets(self):
        return sorted(self.root.glob("wait-*.lock"))

    def test_waiters_are_served_in_arrival_order_and_a_newcomer_does_not_jump_them(self):
        first = self.waiter(1)
        second = self.waiter(2)
        self.holder.release()
        self.assertEqual(0, len(self.take(timeout=0)))
        self.assertEqual("held [0]", first.stdout.readline().strip())
        self.assertIsNone(second.poll())
        first.kill()
        self.assertEqual("held [0]", second.stdout.readline().strip())
        self.assertEqual([], self.tickets())

    def test_a_dead_waiter_never_blocks_the_queue(self):
        peer = self.waiter(1)
        peer.kill()
        peer.wait(timeout=30)
        self.holder.release()
        self.assertEqual(1, len(self.take(timeout=5)))
        self.assertEqual([], self.tickets())

    def test_a_place_kept_across_retries_stays_ahead(self):
        place = slots.Place()
        self.addCleanup(place.release)
        self.assertEqual(0, len(self.take(timeout=0.1, place=place)))
        self.assertEqual([place.path], self.tickets())
        self.holder.release()
        self.assertEqual(0, len(self.take(timeout=0)))
        self.assertEqual(1, len(self.take(timeout=1, place=place)))
        self.assertEqual([], self.tickets())


def reading(state: str, reasons=(), free=()):
    return SimpleNamespace(state=state, reasons=tuple(reasons), free=tuple(free))


class Hold(unittest.TestCase):
    """What the machine guard answers, faked: the budget never reads the real machine here."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(slots.HELD_ENV, None)
        patch = mock.patch.object(slots, "_HOLD_POLL", 0)
        patch.start()
        self.addCleanup(patch.stop)

    def take(self, read, timeout=5.0, **kwargs):
        out = io.StringIO()
        got = slots.acquire(root=self.root, total=2, limit=1, timeout=timeout, stream=out, read=read,
                            **kwargs)
        self.addCleanup(got.release)
        return got, out.getvalue()

    def test_a_hold_takes_no_slot_and_is_said_once_over_all_the_cycles(self):
        read = mock.Mock(return_value=reading("hold", ["disk pressure 30 % over 25 %"]))
        place = slots.Place()
        self.addCleanup(place.release)
        said = ""
        with mock.patch.object(slots, "_POLL", 0.01):
            for _ in range(2):
                got, out = self.take(read, timeout=0.1, place=place)
                said += out
                self.assertEqual(0, len(got))
        self.assertEqual("hold", got.hold.state)
        self.assertGreater(read.call_count, 2)
        self.assertEqual(1, said.count("machine-hold:"))
        self.assertEqual(1, len(said.splitlines()))
        self.assertIn("disk pressure 30 % over 25 %", said)
        self.assertIn("shared.machineGuard.enabled false", said)
        self.assertNotIn(slots.HELD_ENV, os.environ)

    def behind_busy_slots(self, read, *steps, **kwargs):
        """A wait that starts with both slots busy; each sleep of the waiter runs the next step."""
        busy = slots._take(self.root, 2, 2)
        self.addCleanup(lambda: [slot.release() for slot in busy])
        queue = [lambda: [slot.release() for slot in busy], *steps]
        with fake_sleep(slots, wraps=lambda _: queue.pop(0)() if queue else None) as slept:
            got, out = self.take(read, **kwargs)
        return got, out.splitlines(), slept

    def test_a_wait_on_busy_slots_that_turns_into_a_hold_says_each_new_reason_once(self):
        read = mock.Mock(side_effect=[reading("hold", ["disk pressure 30 % over 25 %"]),
                                      reading("hold", ["disk pressure 31.5 % over 25 %"]),
                                      reading("hold", ["temperature 75 C at 74 C"]),
                                      reading("hold", ["temperature 76 C at 74 C"]),
                                      reading("ok")])
        got, lines, _ = self.behind_busy_slots(read)
        self.assertEqual(1, len(got))
        self.assertEqual(4, len(lines), lines)
        self.assertIn("no free slot", lines[0])
        for line, reason in zip(lines[1:3], ("disk pressure 30 %", "temperature 75 C")):
            self.assertIn(reason, line)
            self.assertIn("machine-hold:", line)
            self.assertIn("shared.machineGuard.enabled false", line)
        self.assertIn("slot(s) under", lines[3])

    def test_an_incurable_hold_after_busy_slots_ends_the_wait_at_once(self):
        read = mock.Mock(return_value=reading("hold", ["disk room"], ["10 MB or more"]))
        got, lines, slept = self.behind_busy_slots(read, timeout=60)
        self.assertEqual(0, len(got))
        self.assertEqual(["10 MB or more"], list(got.hold.free))
        self.assertEqual(1, slept.call_count)
        self.assertEqual(1, len(lines), lines)

    def test_a_hold_is_read_again_when_the_slots_were_busy_in_between(self):
        read = mock.Mock(return_value=reading("hold", ["disk pressure"]))
        busy = []
        steps = [lambda: busy.extend(slots._take(self.root, 2, 2)),
                 lambda: [slot.release() for slot in busy]]
        clock = [0.0]  # the test's own: a slow machine must not spend the deadline

        def step(_):
            clock[0] += 1
            if steps:
                steps.pop(0)()

        with mock.patch.object(slots, "_HOLD_POLL", 100), fake_sleep(slots, wraps=step), \
                mock.patch.object(slots.time, "monotonic", lambda: clock[0]):
            got, _ = self.take(read, timeout=5)
        self.assertEqual(0, len(got), "a run started while the machine held")
        self.assertEqual(2, read.call_count)

    def test_ok_and_unknown_let_the_slot_be_taken(self):
        for state in ("ok", "unknown"):
            with self.subTest(state=state):
                got, _ = self.take(mock.Mock(return_value=reading(state)))
                self.assertEqual(1, len(got))
                got.release()

    def test_a_hold_that_clears_lets_the_slot_be_taken(self):
        read = mock.Mock(side_effect=[reading("hold", ["x"]), reading("ok")])
        got, _ = self.take(read)
        self.assertEqual(1, len(got))
        self.assertIsNone(got.hold)

    def test_a_hold_waiting_cannot_cure_ends_the_wait_at_once(self):
        read = mock.Mock(return_value=reading("hold", ["disk room"], ["10 MB or more"]))
        with fake_sleep(slots, wraps=time.sleep) as slept:
            got, out = self.take(read, timeout=60)
        self.assertEqual(0, len(got))
        self.assertEqual(1, read.call_count)
        self.assertEqual(0, slept.call_count)
        self.assertEqual("", out)

    def test_a_run_with_no_free_slot_reads_nothing(self):
        mine = slots.acquire(root=self.root, total=2, limit=2, timeout=1, stream=io.StringIO())
        self.addCleanup(mine.release)
        read = mock.Mock()
        self.take(read, timeout=0.1)
        read.assert_not_called()

    def test_a_serial_waiter_leaves_no_gate_registration(self):
        got, _ = self.take(None, register=False)
        self.assertEqual(1, len(got))
        self.assertEqual([], list(self.root.glob("gate-*.lock")))


class Plugin(unittest.TestCase):
    def test_auto_workers_are_the_held_slots(self):
        config = SimpleNamespace(_quenching_held=slots.Held([slots.Slot(i, -1) for i in range(3)]))
        self.assertEqual(3, slots.xdist_auto_num_workers(config))

    def test_the_budget_is_acquired_once_per_process(self):
        config = SimpleNamespace()
        os.environ.pop(slots.HELD_ENV, None)
        held = slots.Held([slots.Slot(0, -1), slots.Slot(1, -1)])
        with mock.patch.object(slots, "acquire", return_value=held) as budget:
            self.assertEqual(2, slots._budget(config))
            self.assertEqual(2, slots._budget(config))
        self.assertEqual(1, budget.call_count)

    def test_the_budget_waits_more_cycles_then_takes_the_slot(self):
        got = slots.Held([slots.Slot(0, -1)])
        with mock.patch.dict(os.environ), mock.patch.object(
                slots, "acquire", side_effect=[slots.Held([]), got]) as budget:
            os.environ.pop(slots.HELD_ENV, None)
            self.assertEqual(1, slots._budget(SimpleNamespace()))
        self.assertEqual(2, budget.call_count)

    def test_the_budget_fails_clearly_instead_of_running_serially(self):
        with mock.patch.dict(os.environ), mock.patch.object(
                slots, "acquire", return_value=slots.Held([])) as budget:
            os.environ.pop(slots.HELD_ENV, None)
            with self.assertRaises(Exception) as caught:
                slots._budget(SimpleNamespace())
        if importlib.util.find_spec("pytest") is not None:
            self.assertEqual("UsageError", type(caught.exception).__name__)
        self.assertEqual(slots.EXTRA_CYCLES + 1, budget.call_count)
        self.assertIn(slots.TIMEOUT_ENV, str(caught.exception))

    @unittest.skipUnless(slots.HAS_XDIST, "xdist owns the worker count")
    def test_an_explicit_worker_count_is_clamped_and_the_worker_list_rebuilt(self):
        config = SimpleNamespace(
            _quenching_held=slots.Held([slots.Slot(0, -1), slots.Slot(1, -1)]),
            option=SimpleNamespace(numprocesses=8, tx=["popen"] * 8))
        slots.pytest_configure(config)
        self.assertEqual(2, config.option.numprocesses)
        self.assertEqual(["popen", "popen"], config.option.tx)

    @unittest.skipUnless(slots.HAS_XDIST, "xdist owns the worker count")
    def test_one_explicit_worker_reserves_one_slot_not_the_whole_share(self):
        config = SimpleNamespace(option=SimpleNamespace(numprocesses=1, tx=["popen"]))
        with mock.patch.dict(os.environ, {slots.HELD_ENV: ""}), \
                mock.patch.object(slots, "acquire",
                                  return_value=slots.Held([slots.Slot(0, -1)])) as budget:
            slots.pytest_configure(config)
        self.assertEqual(1, budget.call_args.kwargs["limit"])

    def test_a_nested_run_goes_serial_without_acquiring(self):
        config = SimpleNamespace()
        with mock.patch.dict(os.environ, {slots.HELD_ENV: "3"}), \
                mock.patch.object(slots, "acquire") as budget:
            self.assertEqual(0, slots._budget(config))
        budget.assert_not_called()

    def test_a_serial_run_takes_one_slot_with_and_without_xdist(self):
        for has_xdist in (True, False):
            config = SimpleNamespace(option=SimpleNamespace(numprocesses=None, tx=None))
            with self.subTest(xdist=has_xdist), mock.patch.object(slots, "HAS_XDIST", has_xdist), \
                    mock.patch.dict(os.environ, {slots.HELD_ENV: ""}), \
                    mock.patch.object(slots, "acquire",
                                      return_value=slots.Held([slots.Slot(0, -1)])) as budget:
                os.environ.pop(slots.TIMEOUT_ENV, None)
                slots.pytest_configure(config)
            self.assertEqual(1, budget.call_count)
            self.assertEqual(1, budget.call_args.kwargs["limit"])
            self.assertIs(False, budget.call_args.kwargs["register"])
            self.assertEqual(480, budget.call_args.kwargs["timeout"])

    def test_a_serial_run_waits_once_and_a_gate_keeps_its_cycles(self):
        for serial, calls, seconds in ((True, 1, 480), (False, 4, 300)):
            with self.subTest(serial=serial), mock.patch.dict(os.environ, {slots.HELD_ENV: ""}), \
                    mock.patch.object(slots, "acquire", return_value=slots.Held([])) as budget:
                os.environ.pop(slots.TIMEOUT_ENV, None)
                with self.assertRaises(Exception):
                    slots._budget(SimpleNamespace(), serial=serial)
            self.assertEqual(calls, budget.call_count)
            self.assertEqual(seconds, budget.call_args.kwargs["timeout"])
            self.assertEqual(seconds * calls, budget.call_args.kwargs["announced_wait"])

    def test_a_run_that_only_lists_takes_no_slot_and_reads_nothing(self):
        for name in slots._LISTINGS:
            option = SimpleNamespace(numprocesses=None, tx=None, **{name: True})
            with self.subTest(option=name), mock.patch.object(slots, "acquire") as budget, \
                    mock.patch.object(slots, "_machine_reader") as reader:
                slots.pytest_configure(SimpleNamespace(option=option))
            budget.assert_not_called()
            reader.assert_not_called()

    def test_with_ci_set_the_machine_is_not_read(self):
        with mock.patch.dict(os.environ, {"CI": "true"}):
            self.assertIsNone(slots._machine_reader())

    def test_an_incurable_hold_ends_the_gate_after_one_wait(self):
        hold = SimpleNamespace(state="hold", reasons=("disk room",), free=("10 MB",))
        config = SimpleNamespace()
        with mock.patch.dict(os.environ, {slots.HELD_ENV: ""}), \
                mock.patch.object(slots, "acquire",
                                  return_value=slots.Held([], hold=hold)) as budget:
            self.assertEqual(0, slots._budget(config))
            self.assertEqual(0, slots._budget(config))
        self.assertEqual(1, budget.call_count)
        self.assertIs(hold, config._quenching_hold)

    def test_a_worker_never_takes_a_budget(self):
        config = SimpleNamespace(workerinput={"workerid": "gw0"})
        self.assertEqual(0, slots.xdist_auto_num_workers(config))
        self.assertFalse(hasattr(config, "_quenching_held"))


if __name__ == "__main__":
    unittest.main()
