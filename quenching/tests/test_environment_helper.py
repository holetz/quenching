"""`_environment` reads private things of the product: after a rename it would wait for nothing and stay green.
One real send, one real store refresh and one real PR lookup, each scheduled through the product and counted."""
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _environment import end_senders, settle, working
from test_specs_notes import Store
from quenching.specs import members, store_loan
from quenching.specs.commands import epic


class WhatTheHelperCounts(Store):
    def setUp(self):
        super().setUp()
        self.addCleanup(end_senders)
        settle()
        self.assertFalse(working())
        self.gate, self.reached = threading.Event(), threading.Event()
        self.addCleanup(self.gate.set)      # runs first: nothing stays held

    def held(self, *_):
        self.reached.set()
        self.gate.wait(30)

    def test_a_send_that_is_scheduled(self):
        store_loan.send_soon(self.a, 30)
        self.assertTrue(working())
        end_senders()
        self.assertFalse(working())

    def test_a_store_refresh_that_is_running(self):
        with mock.patch.object(members, "renew", self.held):
            thread = threading.Thread(target=store_loan.refresh, args=(self.a,))
            thread.start()
            self.assertTrue(self.reached.wait(30))
            self.assertTrue(working())
            self.gate.set()
            thread.join(30)
        settle()
        self.assertFalse(working())

    def test_a_pr_lookup_that_is_running(self):
        with mock.patch.object(epic, "_DEFERRED", epic.DeferredLookups()):
            epic.defer_lookups().get("one", self.held)
            self.assertTrue(self.reached.wait(30))
            self.assertTrue(working())
            self.gate.set()
            settle()
            self.assertFalse(working())


if __name__ == "__main__":
    unittest.main()
