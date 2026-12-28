"""The git timeout: `$QUENCHING_GIT_TIMEOUT_S` overrides the 60 s default, and a timed-out git
says how to raise it."""
from __future__ import annotations

import contextlib
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from _timing import limit_counts_from
from quenching.common import git as common_git

ENV = "QUENCHING_GIT_TIMEOUT_S"


class GitTimeoutValue(unittest.TestCase):
    def test_absent_is_the_default(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ENV, None)
            self.assertEqual(common_git.git_timeout_s(), common_git.COMMAND_TIMEOUT_S)
            self.assertEqual(common_git.COMMAND_TIMEOUT_S, 60)

    def test_positive_number_wins(self):
        for raw, want in (("7", 7.0), (" 150 ", 150.0), ("2.5", 2.5)):
            with self.subTest(raw=raw), unittest.mock.patch.dict(os.environ, {ENV: raw}):
                self.assertEqual(common_git.git_timeout_s(), want)

    def test_invalid_falls_back_to_the_default(self):
        for raw in ("", "0", "-5", "abc", "inf", "nan"):
            with self.subTest(raw=raw), unittest.mock.patch.dict(os.environ, {ENV: raw}):
                self.assertEqual(common_git.git_timeout_s(), 60)


class GitTimeoutMessage(unittest.TestCase):
    def test_message_names_the_verb_the_limit_and_the_variable(self):
        argv = ("--no-optional-locks", "-c", "core.fsmonitor=false", "-C", "/x", "fetch", "origin")
        message = common_git.timeout_message(argv, 35)
        self.assertIn("git fetch timed out after 35s", message)
        self.assertIn(f"{ENV}=<seconds>", message)

    def test_git_run_timeout_returns_124_with_the_hint(self):
        expired = subprocess.TimeoutExpired(["git", "fetch"], 3)
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.dict(os.environ, {ENV: "3"}), \
                unittest.mock.patch.object(common_git, "run_network", side_effect=expired) as run:
            code, out, err = common_git._git_run(tmp, "fetch", "origin", "refs/heads/main")
        self.assertEqual(run.call_args.kwargs["timeout"], 3.0)
        self.assertEqual((code, out), (124, ""))
        self.assertIn("git fetch timed out after 3s", err)
        self.assertIn(ENV, err)

    def test_git_reads_the_configured_limit(self):
        done = subprocess.CompletedProcess(["git"], 0, "ok\n", "")
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.dict(os.environ, {ENV: "9"}), \
                unittest.mock.patch("subprocess.run", return_value=done) as run:
            self.assertEqual(common_git._git(tmp, "status"), "ok\n")
        self.assertEqual(run.call_args.kwargs["timeout"], 9.0)



def _alive(pid: int) -> bool:
    """A zombie waiting for its new parent to reap it is not alive."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            return handle.read().rpartition(b")")[2].split()[0] != b"Z"
    except OSError:
        return False


def _end(pid: int) -> None:
    """Kill what a test left running; one that ends by itself between a check and the signal is already gone."""
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, 9)


@unittest.skipUnless(os.path.isdir("/proc/self"), "reads /proc to tell which processes live")
class NetworkProcessTree(unittest.TestCase):
    """The parent starts a child (the hanging ssh's own child) and waits; `detached` also leaves a
    grandchild that left the tree and holds the pipes, as a ControlMaster does."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pids = os.path.join(tmp.name, "pids")

    def script(self, detached: str = "") -> list[str]:
        return ["sh", "-c", f'{detached}sleep 90 & echo "child $!" >> "{self.pids}"; wait']

    def started(self) -> dict[str, int]:
        with open(self.pids, encoding="utf-8") as handle:
            found = {name: int(pid) for name, pid in (line.split() for line in handle)}
        self.addCleanup(lambda: [_end(p) for p in found.values()])
        return found

    def reported(self, count: int) -> bool:
        if not os.path.exists(self.pids):
            return False
        with open(self.pids, encoding="utf-8") as handle:
            return handle.read().count("\n") >= count

    def gone(self, pid: int) -> bool:
        for _ in range(6000):
            if not _alive(pid):
                return True
            time.sleep(0.01)
        return False

    def test_a_timeout_ends_the_children_and_spares_a_detached_process(self):
        detached = f'( sleep 90 & echo "master $!" >> "{self.pids}" ); '
        script = self.script(detached)
        with limit_counts_from(lambda _process: self.reported(2), lambda argv: argv == script), \
                self.assertRaises(subprocess.TimeoutExpired):
            common_git.run_network(script, timeout=0.5)
        # A call that waited on the detached process's pipe returns only once that process is gone.
        found = self.started()
        self.assertTrue(self.gone(found["child"]))
        self.assertTrue(_alive(found["master"]))

    def test_an_interrupt_ends_the_children_and_rises(self):
        def interrupted(process, *_args, **_kwargs):
            for _ in range(6000):
                if os.path.exists(self.pids) and os.path.getsize(self.pids):
                    break
                time.sleep(0.01)
            raise KeyboardInterrupt

        script, real, raised = self.script(), subprocess.Popen.communicate, []

        def communicate(process, *args, **kwargs):
            # Only this test's process: threads other tests left running keep the real one.
            if process.args == script and not raised:
                raised.append(True)
                return interrupted(process)
            return real(process, *args, **kwargs)

        with unittest.mock.patch.object(subprocess.Popen, "communicate", communicate), \
                self.assertRaises(KeyboardInterrupt):
            common_git.run_network(script, timeout=20)
        self.assertTrue(self.gone(self.started()["child"]))


class WindowsProcessTree(unittest.TestCase):
    def test_the_tree_is_ended_by_taskkill(self):
        process = unittest.mock.Mock(pid=41)
        process.poll.return_value = None
        with unittest.mock.patch("subprocess.run") as run, \
                unittest.mock.patch.object(common_git, "os") as fake:
            fake.name = "nt"
            common_git._kill_tree(process)
        self.assertIn(["taskkill", "/T", "/F", "/PID", "41"],
                      [call.args[0] for call in run.call_args_list])
        process.kill.assert_called_once_with()


class Deadline(unittest.TestCase):
    def test_the_sooner_limit_stands_and_ends_with_its_block(self):
        self.assertIsNone(common_git.time_left())
        with common_git.deadline(5):
            with common_git.deadline(50):
                self.assertLessEqual(common_git.time_left(), 5)
            with common_git.deadline(0):
                self.assertEqual(0, common_git.time_left())
            self.assertGreater(common_git.time_left(), 0)
        self.assertIsNone(common_git.time_left())


class PreflightTimeout(unittest.TestCase):
    def test_probe_timeout_carries_the_hint_and_stays_unreachable(self):
        from quenching.git import preflight
        expired = subprocess.TimeoutExpired(["git", "ls-remote"], 4)
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.dict(os.environ, {ENV: "4"}), \
                unittest.mock.patch("subprocess.run", side_effect=expired) as run:
            code, out, err = preflight._tool(tmp, "git", "ls-remote", "origin")
            gh_code, _gh_out, gh_err = preflight._tool(tmp, "/usr/bin/gh", "auth", "status")
        self.assertEqual(run.call_args.kwargs["timeout"], 4.0)
        self.assertEqual((code, out), (124, ""))
        self.assertIn("git ls-remote timed out after 4s", err)
        self.assertIn(ENV, err)
        self.assertEqual(gh_code, 124)
        self.assertIn("gh auth timed out after 4s", gh_err)
        self.assertEqual(preflight._push_reason(code, err), "unreachable")


if __name__ == "__main__":
    unittest.main()
