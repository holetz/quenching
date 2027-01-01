"""The portal tests' helpers beside a thread that starts git (spec 3406, finding 20270101-37793abf). git started
with no `env`, as the portal's sender starts it, reads the C environment while it starts: a write to `os.environ`
meanwhile makes the start fail with EFAULT."""
import os
import subprocess
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_revisao import Portal
from quenching.specs import store_loan

STARTS = 200


def scheduled():
    """The portal's sends that are waiting or running."""
    return [thread for thread in threading.enumerate() if isinstance(thread, threading.Timer)
            and isinstance(getattr(thread.function, "__self__", None), store_loan._Sender)]


class BesideAThreadThatStartsGit(Portal):
    def failed_while(self, call):
        """What each of `STARTS` starts of git on another thread said, while `call` ran over and over."""
        failed = []

        def start():
            for _ in range(STARTS):
                try:
                    subprocess.run(["git", "--version"], capture_output=True)
                except OSError as error:
                    failed.append(str(error))

        thread = threading.Thread(target=start)
        thread.start()
        while thread.is_alive():
            call()
        thread.join()
        return failed

    def test_git_starts_while_the_request_helper_is_called(self):
        self.assertEqual([], self.failed_while(lambda: self.call("GET", "/api/nothing")))


class Writes(Portal):
    def setUp(self):
        super().setUp()
        delay = mock.patch.object(store_loan, "SEND_DELAY", 0.5)
        delay.start()
        self.addCleanup(delay.stop)

    def written_during(self, block):
        """One entry per write to the environment made inside `block`: whether a send was alive then."""
        seen = []

        def watched(real):
            def write(*args):
                seen.append(bool(scheduled()))
                return real(*args)
            return write

        with mock.patch.object(os, "putenv", watched(os.putenv)), \
                mock.patch.object(os, "unsetenv", watched(os.unsetenv)):
            block()
        return seen

    def send_one(self):
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "risk", "text": "one"})
        self.assertEqual(200, status, data)
        self.assertTrue(scheduled())

    def test_the_helper_writes_nothing_where_the_environment_holds_already(self):
        self.assertEqual([], self.written_during(lambda: self.call("GET", "/api/send")))

    def test_the_command_helper_writes_nothing_where_the_environment_holds_already(self):
        self.assertEqual([], self.written_during(lambda: self.run_cli(self.a, "roles", "--json")))

    def test_a_call_as_another_person_writes_only_once_the_send_ended(self):
        self.send_one()
        seen = self.written_during(lambda: self.call("GET", "/api/send", actor="bruno"))
        self.assertTrue(seen)
        self.assertNotIn(True, seen)

    def test_the_environment_is_as_it_was_after_a_call_as_another_person(self):
        before = dict(os.environ)
        self.call("GET", "/api/send", actor="bruno")
        self.assertEqual(before, dict(os.environ))


class ATestOfAnotherFileThatSends(unittest.TestCase):
    """The case the repair review found: a real portal that sends, in a file that had its own writes."""

    CASE = ("test_specs_lost_config.AStoreNobodyDeclared"
            ".test_beside_the_store_branch_every_write_goes_to_the_branch")

    def test_it_never_writes_the_environment_beside_a_send(self):
        beside = []

        def watched(real):
            def write(*args):
                if scheduled():
                    beside.append(args[0])
                return real(*args)
            return write

        result = unittest.TestResult()
        with mock.patch.object(os, "putenv", watched(os.putenv)), \
                mock.patch.object(os, "unsetenv", watched(os.unsetenv)):
            unittest.defaultTestLoader.loadTestsFromName(self.CASE).run(result)     # its cleanups included
        self.assertEqual((1, [], []), (result.testsRun, result.errors, result.failures))
        self.assertEqual(0, len(beside))


if __name__ == "__main__":
    unittest.main()
