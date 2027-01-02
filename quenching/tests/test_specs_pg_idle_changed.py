"""A store kept in memory takes a changed `idleSeconds` at the next time it is asked for (no server)."""
import tempfile
import time
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.specs import store as store_mod
from quenching.specs.backends import postgres
from quenching.specs.backends.pg_transport import Address


class Child:
    stdin = stdout = stderr = mock.Mock()

    def __init__(self):
        self.killed = False

    def kill(self):
        self.killed = True

    def wait(self):
        pass


class IdleChanged(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.idle = 0.0
        for patcher in (mock.patch.dict(postgres._OPENED, clear=True),
                        mock.patch.object(postgres.PostgresBackend, "opens"),
                        mock.patch.object(postgres, "_remember"),
                        mock.patch.object(store_mod, "postgres_address", side_effect=lambda _root: (
                            Address("h", "d", "u", idle=self.idle), "a/b", {}))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def open(self, idle: float):
        self.idle = idle
        store, refusal = postgres.open_postgres_backend(self.root)
        self.assertEqual({}, refusal)
        self.addCleanup(store.psql.close)
        return store

    def test_from_keeping_to_closing_the_open_connection_goes(self):
        store = self.open(0)
        child = store.psql._child = Child()
        self.assertIs(store, self.open(0.2))
        self.assertEqual(0.2, store.psql.address.idle)
        until = time.monotonic() + 30
        while not child.killed and time.monotonic() < until:
            time.sleep(0.02)
        self.assertTrue(child.killed)

    def test_from_closing_to_keeping_the_armed_time_is_dropped(self):
        store = self.open(0.5)
        child = store.psql._child = Child()
        store.psql._rest()
        armed = store.psql._timer
        self.assertIs(store, self.open(0))
        armed.join(10)
        self.assertIsNone(store.psql._timer)
        self.assertFalse(child.killed)


if __name__ == "__main__":
    unittest.main()
