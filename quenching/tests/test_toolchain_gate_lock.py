"""Contract: the gate semaphore counts running gates and suites, one number each, whatever wrapped them."""
from __future__ import annotations

import _paths  # noqa: F401
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))
from scripts.toolchain import gate_lock, test as toolchain_test  # noqa: E402


def dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


class TheSemaphore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name) / "locks"

    def test_count_is_one_per_entry_and_release_drops_it(self):
        self.assertEqual(gate_lock.count(self.root), 0)
        first = gate_lock.acquire(self.root, os.getpid(), "gate")
        second = gate_lock.acquire(self.root, os.getpid(), "suite")
        self.assertNotEqual(first, second)
        self.assertEqual(gate_lock.count(self.root), 2)
        self.assertTrue(gate_lock.release(self.root, first))
        self.assertEqual(gate_lock.count(self.root), 1)

    def test_max_refuses_when_every_slot_is_held(self):
        self.assertIsNotNone(gate_lock.acquire(self.root, os.getpid(), limit=1))
        self.assertIsNone(gate_lock.acquire(self.root, os.getpid(), limit=1))

    @unittest.skipIf(os.name == "nt", "liveness by pid is POSIX only")
    def test_a_dead_owner_is_reaped_and_does_not_count(self):
        gate_lock.acquire(self.root, dead_pid(), "gate")
        self.assertEqual(gate_lock.count(self.root), 0)
        self.assertEqual(gate_lock.acquire(self.root, os.getpid()), "slot-0")

    def test_release_refuses_names_outside_the_root(self):
        self.assertFalse(gate_lock.release(self.root, "../outside"))

    def test_cli_round_trip(self):
        env = {**os.environ, gate_lock.ROOT_ENV: str(self.root)}

        def run(*args):
            return subprocess.run([sys.executable, "-m", "scripts.toolchain.gate_lock", *args],
                                  cwd=REPO_ROOT, env=env, capture_output=True, text=True)

        taken = run("acquire", "--pid", str(os.getpid()))
        self.assertEqual(taken.returncode, 0, taken.stderr)
        self.assertEqual(run("count").stdout.strip(), "1")
        self.assertEqual(run("release", taken.stdout.strip()).returncode, 0)
        self.assertEqual(run("count").stdout.strip(), "0")


class TheWiring(unittest.TestCase):
    def test_the_gate_script_takes_and_releases_an_entry(self):
        text = (REPO_ROOT / "scripts" / "verify_repo.sh").read_text(encoding="utf-8")
        self.assertIn("scripts.toolchain.gate_lock acquire --pid $$", text)
        self.assertIn("scripts.toolchain.gate_lock release", text)

    def test_only_a_whole_suite_run_takes_an_entry(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {gate_lock.ROOT_ENV: tmp}):
            os.environ.pop(gate_lock.HELD_ENV, None)
            root = pathlib.Path(tmp)
            self.assertIsNone(toolchain_test.take_gate_lock(root, ["pkg/other_test.py"]))
            entry = toolchain_test.take_gate_lock(root, [toolchain_test.TESTS])
            self.assertIsNotNone(entry)
            self.assertEqual(gate_lock.count(pathlib.Path(tmp)), 1)
            os.environ[gate_lock.HELD_ENV] = "slot-9"
            self.assertIsNone(toolchain_test.take_gate_lock(root, [toolchain_test.TESTS]))


if __name__ == "__main__":
    unittest.main()
