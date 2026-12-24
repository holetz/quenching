"""A portal write reaches the remote on its own (spec 2876): pending writes are sent in the background, several
close together as one push, and a send that fails leaves them in the clone, said on `/api/shell`.

Local store, local bare remote: nothing here leaves the machine."""
import os
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import _sh
from test_portal_revisao import Portal
from test_specs_notes import PEOPLE
from quenching.specs import store_loan
from quenching.specs.backends.git import GitBackend


class SendCase(Portal):
    """A portal over a git store whose pushes the test waits for."""

    def setUp(self):
        super().setUp()
        store_loan._SENDERS.clear()
        self.addCleanup(store_loan._SENDERS.clear)
        delay = mock.patch.object(store_loan, "SEND_DELAY", 0.2)
        delay.start()
        self.addCleanup(delay.stop)
        self.addCleanup(self.settle)

    def settle(self):
        limit = time.monotonic() + 30
        while any(s.busy for s in store_loan._SENDERS.values()):
            self.assertLess(time.monotonic(), limit, "the send never ended")
            time.sleep(0.02)

    def say(self, text, **kw):
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "risk", "text": text}, **kw)
        self.assertEqual(200, status, data)

    def shell(self):
        status, data = self.call("GET", "/api/shell")
        self.assertEqual(200, status, data)
        return data

    def refuse_pushes(self):
        hook = os.path.join(self.remote, "hooks", "pre-receive")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        with open(hook, "w") as handle:
            handle.write("#!/bin/sh\necho refused by the test >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        return hook

class Sending(SendCase):
    def test_a_write_reaches_the_remote_without_a_push(self):
        self.say("sent alone")
        self.settle()
        self.assertEqual(["sent alone"], self.remote_texts())
        self.assertNotIn("unsent", self.shell())

    def test_writes_close_together_are_one_push(self):
        # a wide window: on a slow runner three writes must still fall inside it
        with mock.patch.object(store_loan, "SEND_DELAY", 10), \
                mock.patch.object(GitBackend, "push", autospec=True, side_effect=GitBackend.push) as push:
            for text in ("one", "two", "three"):
                self.say(text)
            self.settle()
        self.assertEqual(1, push.call_count)
        self.assertEqual(["one", "three", "two"], self.remote_texts())

    def test_the_click_is_answered_before_the_push(self):
        gate, real = threading.Event(), GitBackend.push

        def held(backend, *args, **kw):
            self.assertTrue(gate.wait(30))
            return real(backend, *args, **kw)

        with mock.patch.object(GitBackend, "push", held):
            self.say("waiting")
            self.assertTrue(self.shell()["unsent"]["sending"])
            self.assertTrue(self.call("GET", "/api/send")[1]["unsent"]["sending"])
            self.assertEqual([], self.remote_texts())
            gate.set()
            self.settle()
        self.assertEqual(["waiting"], self.remote_texts())
        self.assertEqual((200, {"unsent": None}), self.call("GET", "/api/send"))

    def test_a_refused_push_keeps_the_write_says_why_and_is_tried_again(self):
        hook = self.refuse_pushes()
        self.say("kept here")
        self.settle()
        unsent = self.shell()["unsent"]
        self.assertEqual((False, "sp-portal-refused"), (unsent["sending"], unsent["code"]))
        self.assertNotIn("\n", unsent["message"])
        self.assertEqual(["kept here"], self.texts(self.a))
        self.assertEqual([], self.remote_texts())
        store_loan._SENDERS.clear()     # a restarted server reads what is pending from the store
        unsent = self.shell()["unsent"]
        self.assertEqual((False, ""), (unsent["sending"], unsent["code"]))
        os.remove(hook)
        status, data = self.call("POST", "/api/send", {})
        self.assertEqual(200, status, data)
        self.settle()
        self.assertEqual(["kept here"], self.remote_texts())
        self.assertNotIn("unsent", self.shell())

    def test_a_concurrent_push_of_another_clone_does_not_conflict(self):
        other = self.repo("b", PEOPLE)
        with mock.patch.object(store_loan, "SEND_DELAY", 3):
            self.say("from the portal")
            self.note(other, "2", "from another clone")
            self.push(other)
        self.settle()
        self.assertEqual(["from another clone", "from the portal"], self.remote_texts())
        self.assertNotIn("unsent", self.shell())

    def test_without_a_remote_it_is_silent(self):
        _sh(self.a, "remote", "remove", "origin")
        self.assertIsNone(store_loan.send_state(self.a))
        store_loan.send_soon(self.a, 0)
        self.settle()
        self.assertIsNone(store_loan.send_state(self.a))

    def test_a_read_only_portal_sends_nothing(self):
        with mock.patch.object(store_loan, "SEND_DELAY", 30), mock.patch.object(store_loan, "send_soon"):
            self.say("left behind")
        self.portal.read_only = True
        status, data = self.call("POST", "/api/send", {})
        self.assertEqual(403, status, data)
        self.assertNotIn("unsent", self.shell())
        self.assertEqual([], self.remote_texts())


if __name__ == "__main__":
    unittest.main()
