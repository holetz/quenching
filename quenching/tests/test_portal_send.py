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
from quenching.portal.panel import shown_reason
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
        self.record_sends()
        self.addCleanup(self.settle)

    def record_sends(self):
        """Keep what each send returned and what each of its pushes answered, for `report`."""
        self.sends, self.pushes = [], []
        send, push = store_loan._send, GitBackend._push

        def sent(root):
            out = send(root)
            self.sends.append(out)
            return out

        def pushed(backend, *args, **kw):
            out = push(backend, *args, **kw)
            if isinstance(threading.current_thread(), threading.Timer):     # the sender's, not the test's
                self.pushes.append(out)
            return out

        for target, name, fake in ((store_loan, "_send", sent), (GitBackend, "_push", pushed)):
            patch = mock.patch.object(target, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def settle(self, remote=None):
        """Wait until no send is scheduled or running. With `remote`, the texts the test expects there,
        nothing may be left to send either."""
        limit = time.monotonic() + 30
        while any(s.busy for s in store_loan._SENDERS.values()):
            if time.monotonic() >= limit:       # `report` runs git: built only for a failure
                self.fail("the send never ended" + self.report())
            time.sleep(0.02)
        if remote is None:
            return
        found, unsent = self.remote_texts(), store_loan.send_state(self.a)
        if found != remote or unsent is not None:
            missing = [text for text in remote if text not in found]
            self.fail(f"missing on the remote: {missing}; it holds {found}; unsent: {unsent}" + self.report())

    def report(self):
        """Why the remote may lack a text, as far as this process and both repositories can tell."""
        def refs(repo, ref):
            return _sh(repo, "for-each-ref", "--format=%(refname) %(objectname)", ref).strip() or "none"

        sender = store_loan._SENDERS.get(self.a)
        code, message = (sender and sender.failure) or ("", "")
        pending = GitBackend(self.a).pending_ref
        return (f"\nsender: busy={sender and sender.busy} code={code!r} message={message!r}"
                f"\nsends returned: {self.sends}\nsender pushes: {self.pushes}"
                f"\npending {pending}: {refs(self.a, pending)}"
                f"\nremote: {refs(self.remote, 'refs/heads/quenching')}")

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
        self.settle(["sent alone"])
        self.assertNotIn("unsent", self.shell())

    def test_writes_close_together_are_one_push(self):
        # a wide window: on a slow runner three writes must still fall inside it
        with mock.patch.object(store_loan, "SEND_DELAY", 10), \
                mock.patch.object(GitBackend, "push", autospec=True, side_effect=GitBackend.push) as push:
            for text in ("one", "two", "three"):
                self.say(text)
            self.settle(["one", "three", "two"])
        self.assertEqual(1, push.call_count)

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
            self.settle(["waiting"])
        self.assertEqual(["waiting"], self.remote_texts())
        self.assertEqual((200, {"unsent": None}), self.call("GET", "/api/send"))

    def test_a_write_made_while_a_push_runs_reaches_the_remote_too(self):
        reached, gate, real = threading.Event(), threading.Event(), GitBackend._push

        def held(backend, *args, **kw):
            # Only the sender's first push, whose commit is already made.
            if isinstance(threading.current_thread(), threading.Timer) and not reached.is_set():
                reached.set()
                self.assertTrue(gate.wait(30))
            return real(backend, *args, **kw)

        with mock.patch.object(GitBackend, "_push", held):
            self.say("first")
            self.assertTrue(reached.wait(30))
            self.say("while pushing")
            gate.set()
            self.settle(["first", "while pushing"])

    def test_a_refused_push_keeps_the_write_says_why_and_is_tried_again(self):
        hook = self.refuse_pushes()
        self.say("kept here")
        self.settle()
        with self.assertRaisesRegex(AssertionError, "code='sp-portal-refused'"):
            self.settle(["kept here"])
        unsent = self.shell()["unsent"]
        self.assertEqual((False, "sp-portal-refused"), (unsent["sending"], unsent["code"]))
        self.assertNotIn("\n", unsent["message"])
        self.assertTrue(unsent["message"].startswith("gravado neste clone e ainda não enviado ao remoto: "), unsent)
        self.assertEqual(["kept here"], self.texts(self.a))
        self.assertEqual([], self.remote_texts())
        store_loan._SENDERS.clear()     # a restarted server reads what is pending from the store
        unsent = self.shell()["unsent"]
        self.assertEqual((False, ""), (unsent["sending"], unsent["code"]))
        os.remove(hook)
        status, data = self.call("POST", "/api/send", {})
        self.assertEqual(200, status, data)
        self.settle(["kept here"])
        self.assertNotIn("unsent", self.shell())

    def test_a_remote_that_does_not_answer_is_not_said_to_have_lost_the_write(self):
        for code in ("sp-git-fetch-failed", "sp-role-policy-unread"):
            with self.subTest(code=code), mock.patch.object(store_loan, "_send", return_value=(code, "gone")):
                self.say(f"kept {code}")
                self.settle()
                for said in (self.shell()["unsent"], self.call("GET", "/api/send")[1]["unsent"]):
                    self.assertIn("ainda não enviado ao remoto", said["message"])
                    self.assertNotIn("nada foi gravado", said["message"])

    def test_a_ref_the_push_could_not_close_says_why_until_it_is_cleared(self):
        lock = os.path.join(self.a, ".git", *GitBackend(self.a).pending_ref.split("/")) + ".lock"
        close = GitBackend._close

        def lock_then_close(backend, *args):
            open(lock, "w").close()
            return close(backend, *args)

        with mock.patch.object(GitBackend, "_close", lock_then_close):
            self.say("sent, not closed")
            self.settle()
        self.assertEqual(["sent, not closed"], self.remote_texts())
        unsent = self.shell()["unsent"]
        self.assertEqual((False, "sp-git-pending-unclosed"), (unsent["sending"], unsent["code"]))
        self.assertEqual(shown_reason(""), unsent["message"])    # the file is named in the terminal only
        os.remove(lock)
        status, data = self.call("POST", "/api/send", {})
        self.assertEqual(200, status, data)
        self.settle(["sent, not closed"])
        self.assertNotIn("unsent", self.shell())

    def test_a_concurrent_push_of_another_clone_does_not_conflict(self):
        other = self.repo("b", PEOPLE)
        with mock.patch.object(store_loan, "SEND_DELAY", 3):
            self.say("from the portal")
            self.note(other, "2", "from another clone")
            self.push(other)
        self.settle(["from another clone", "from the portal"])
        self.assertNotIn("unsent", self.shell())

    def test_a_send_that_leaves_the_write_behind_fails_the_wait_and_says_what_is_pending(self):
        with mock.patch.object(store_loan, "_send", return_value=None):
            self.say("left")
            with self.assertRaisesRegex(AssertionError, "pending refs/.*: refs/.* [0-9a-f]{40}"):
                self.settle(["left"])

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
