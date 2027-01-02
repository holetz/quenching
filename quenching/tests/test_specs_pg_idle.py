"""A connection with no request for `Address.idle` seconds is closed, and the next request opens another."""
import subprocess
import sys
import textwrap
import threading
import time
import unittest
from dataclasses import replace
from unittest import mock

import _paths  # noqa: F401
import _postgres

from quenching.specs.backends.pg_transport import Address, Psql

PID = "select to_jsonb(pg_backend_pid())"


def address(server: _postgres.Server, **more) -> Address:
    return Address(server.host, server.database, server.user, server.port, server.password, psql=server.psql,
                   **more)


def wait_until(condition, seconds: float = 60) -> None:
    until = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > until:
            raise AssertionError("the condition did not come")
        time.sleep(0.05)


def connected(server: _postgres.Server, pid: int) -> bool:
    return server.ask(f"select count(*) from pg_stat_activity where pid = {int(pid)}") == "1"


class Idle(unittest.TestCase):
    def setUp(self):
        self.server = _postgres.server()

    def open(self, idle: float, **more) -> Psql:
        psql = Psql(address(self.server, idle=idle, **more))
        self.addCleanup(psql.close)
        return psql

    def test_the_connection_goes_after_the_time_and_comes_back_at_the_next_request(self):
        psql = self.open(2)
        first = psql.ask(PID)
        self.assertTrue(connected(self.server, first))
        wait_until(lambda: not connected(self.server, first))
        self.assertIsNone(psql._child)
        second = psql.ask(PID)
        self.assertNotEqual(first, second)
        self.assertTrue(connected(self.server, second))
        wait_until(lambda: not connected(self.server, second))

    def test_a_statement_longer_than_the_time_is_not_cut(self):
        psql = self.open(0.5)
        first = psql.ask(PID)
        self.assertEqual(first, psql.send("select to_jsonb(pg_backend_pid()) from pg_sleep(1.5)"))
        wait_until(lambda: not connected(self.server, first))

    def test_a_timer_that_fired_late_closes_nothing_that_a_request_just_used(self):
        psql = self.open(0.5)
        first = psql.ask(PID)
        timer = psql._timer
        with psql._lock:                        # the timer fires and waits, as behind a request
            time.sleep(1)                       # the time itself is what has to pass
            self.assertEqual(first, psql.ask(PID))
        timer.join(30)
        self.assertIsNotNone(psql._child, "the late timer closed the connection")
        wait_until(lambda: not connected(self.server, first))

    def test_a_login_longer_than_the_time_is_not_cut(self):
        def login():
            if psql.statements:                 # the second login, with the timer of the first answer armed
                time.sleep(1.5)
            return {}

        psql = self.open(0.5, login=login)
        psql.ask(PID)
        psql._child.kill()
        psql._child.wait()
        self.assertEqual(1, psql.send("select to_jsonb(1)"))

    def test_with_no_time_no_thread_is_started(self):
        psql = self.open(0)
        with mock.patch.object(threading, "Timer", side_effect=AssertionError("a timer")):
            psql.ask(PID)
        self.assertIsNone(psql._timer)

    def test_a_closing_that_fails_is_not_heard(self):
        psql = self.open(0.2)
        psql.ask(PID)
        heard = []
        with mock.patch.object(threading, "excepthook", heard.append), \
                mock.patch.object(psql, "close", side_effect=OSError("no")) as close:
            timer = psql._timer
            wait_until(lambda: close.called)
            timer.join(30)
        self.assertEqual([], heard)

    def test_the_process_ends_without_waiting_for_the_time(self):
        at = address(self.server)
        script = textwrap.dedent(f"""
            import sys
            sys.path[:0] = {sys.path!r}
            from quenching.specs.backends.pg_transport import Address, Psql
            at = Address({at.host!r}, {at.database!r}, {at.user!r}, {at.port}, sys.stdin.read(), psql={at.psql!r},
                         idle=3600)
            print(Psql(at).ask("select to_jsonb(1)"))
        """)
        done = subprocess.run([sys.executable, "-c", script], input=at.password, capture_output=True, text=True,
                              timeout=120)
        self.assertEqual((0, "1\n", ""), (done.returncode, done.stdout, done.stderr))


if __name__ == "__main__":
    unittest.main()
