"""The suite fails a test that writes `os.environ` while a send, a refresh or a lookup is up, or leaves a send
alive (`_environment.watch`). The threads here are invented and start no program."""
import os
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import conftest  # noqa: F401  — installs the watch under unittest too
from quenching.specs import store_loan

NAME = "QUENCHING_TEST_WATCHED"


class Watch(unittest.TestCase):
    def said(self, body) -> str:
        class Case(unittest.TestCase):
            def runTest(case):
                body(case)
        result = unittest.TestResult()
        Case().run(result)
        return "".join(text for _, text in result.errors + result.failures)

    def write(self, case):
        with mock.patch.dict(os.environ, {NAME: "1"}):
            pass

    def test_a_write_while_a_thread_may_start_a_program_fails_the_test(self):
        def body(case):
            release = threading.Event()
            thread = threading.Thread(target=release.wait)
            thread.start()
            case.addCleanup(thread.join)
            case.addCleanup(release.set)
            with mock.patch.dict(store_loan._REFRESHES, {"invented": thread}):
                self.write(case)
        self.assertIn(f"wrote {NAME}", self.said(body))

    def test_a_send_left_alive_fails_the_test_and_is_called_off(self):
        timers = []

        def body(case):
            timers.append(threading.Timer(600, store_loan._Sender("invented")._run))
            timers[0].daemon = True
            timers[0].start()
        self.assertIn("left a send alive", self.said(body))
        self.assertFalse(timers[0].is_alive())

    def test_a_write_with_nothing_up_passes(self):
        self.assertEqual("", self.said(self.write))


if __name__ == "__main__":
    unittest.main()
