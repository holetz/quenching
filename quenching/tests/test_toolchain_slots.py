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

    def test_a_serial_run_never_acquires_even_with_xdist(self):
        config = SimpleNamespace(option=SimpleNamespace(numprocesses=None, tx=None))
        with mock.patch.object(slots, "HAS_XDIST", True), \
                mock.patch.object(slots, "acquire") as budget:
            slots.pytest_configure(config)
        budget.assert_not_called()


    def test_a_serial_run_takes_no_budget(self):
        config = SimpleNamespace(option=SimpleNamespace(numprocesses=None, tx=None))
        with mock.patch.object(slots, "HAS_XDIST", False), \
                mock.patch.object(slots, "acquire") as budget:
            slots.pytest_configure(config)
        budget.assert_not_called()

    def test_a_worker_never_takes_a_budget(self):
        config = SimpleNamespace(workerinput={"workerid": "gw0"})
        self.assertEqual(0, slots.xdist_auto_num_workers(config))
        self.assertFalse(hasattr(config, "_quenching_held"))


if __name__ == "__main__":
    unittest.main()
