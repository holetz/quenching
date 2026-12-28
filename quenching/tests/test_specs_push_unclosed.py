"""A push the remote accepted and whose pending ref could not be closed says so (spec 2945), and a
ref other writers keep moving is closed and their writes sent too. Local bare remote."""

import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _git_spawns, _sh
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import push as push_mod
from quenching.specs.commands.output import Emitter


class Unclosed(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        self.backend = GitBackend(self.path)
        for title in ("One", "Two"):
            self.backend.create_spec("plans", canonical._case_doc(title))
        self.backend.push()
        for patch in (mock.patch.object(git_mod, "FETCH_TTL_S", 0),
                      mock.patch.object(git_mod.random, "uniform", return_value=0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.said = io.StringIO()
        quiet = contextlib.redirect_stderr(self.said)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.lock = os.path.join(self.path, ".git", *self.backend.pending_ref.split("/")) + ".lock"

    def append(self, spec_id, line, backend=None):
        backend = backend or self.backend
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + f"\n{line}\n")

    def documents(self) -> dict:
        """Every document the remote holds, the activity events aside."""
        paths = _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").splitlines()
        return {p: self.remote_file(p) for p in paths if not p.startswith("specs/events/")}

    def assert_added(self, before: dict, lines: dict):
        """The remote is `before` plus each of `lines`, once, in its spec; nothing else moved."""
        after = self.documents()
        self.assertEqual(sorted(before), sorted(after))
        for path, text in before.items():
            added = lines.get(path, [])
            self.assertEqual(text + "".join(f"\n{line}\n" for line in added), after[path], path)
        ids = [json.loads(row)["id"]
               for p in _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching",
                            "specs/events/").splitlines()
               for row in self.remote_file(p).splitlines()]
        self.assertEqual(len(set(ids)), len(ids), "an event was sent twice")

    def locked_push(self, **kw):
        """`push()` with a `.lock` left on the pending ref before it closes."""
        close = GitBackend._close

        def lock_then_close(this, *args):
            open(self.lock, "w").close()
            return close(this, *args)

        with mock.patch.object(GitBackend, "_close", lock_then_close):
            return self.backend.push(**kw)

    def moving(self, times, spec_id=2):
        """Patches `_close` so another instance writes `spec_id` before it and at each of the
        first `times - 1` retries: the pending ref differs at every try."""
        close, late, other = GitBackend._close, GitBackend._late, GitBackend(self.path)
        written = []

        def write():
            if len(written) < times:
                written.append(f"late {len(written)}")
                self.append(spec_id, written[-1], other)

        def writing_close(this, sent, *args):
            if this is self.backend and sent:
                write()
            return close(this, sent, *args)

        def writing_late(this, *args):
            out = late(this, *args)
            if this is self.backend:
                write()
            return out

        @contextlib.contextmanager
        def patched():
            with mock.patch.object(GitBackend, "_close", writing_close), \
                    mock.patch.object(GitBackend, "_late", writing_late):
                yield written
        return patched()

    def test_a_stale_lock_is_said_and_the_next_push_only_clears_the_ref(self):
        before = self.documents()
        self.append(1, "sent")
        result = self.locked_push()
        self.assertIsNotNone(result["commit"])
        warning = result["unclosed"]
        self.assertEqual("sp-git-pending-unclosed", warning["code"])
        self.assertEqual(self.backend.pending_ref, warning["ref"])
        self.assertIn(".git/refs/quenching/pending/quenching.lock", warning["message"])
        self.assertNotIn(self.tmp, warning["message"])
        self.assertNotIn("may still be unsent", warning["message"])
        self.assertIn(warning["message"], self.said.getvalue())
        self.assert_added(before, {"specs/1.md": ["sent"]})

        tip = self.remote_tip()
        again = self.backend.push(collapse=False)        # the lock still there
        self.assertEqual(None, again["commit"])
        self.assertEqual("sp-git-pending-unclosed", again["unclosed"]["code"])
        self.assertTrue(os.path.exists(self.lock), "cq never removes it")
        os.remove(self.lock)
        cleared = self.backend.push()
        self.assertNotIn("unclosed", cleared)
        self.assertIsNone(self.backend.pending_state())
        self.assertEqual(tip, self.remote_tip())
        self.assert_added(before, {"specs/1.md": ["sent"]})

    def test_a_conflict_beside_the_stuck_ref_refuses_and_touches_nothing(self):
        self.append(1, "sent")
        self.locked_push()
        os.remove(self.lock)
        self.append(2, "mine")
        other = GitBackend(self.clone("b"))
        self.append(2, "theirs", other)
        other.push()
        before = self.documents()
        with self.assertRaises(git_mod.BackendRefusal) as caught:
            self.backend.push()
        self.assertEqual("sp-git-stale-write", caught.exception.err["code"])
        self.assert_added(before, {})
        self.backend.push(drop=(2,))
        self.assertIsNone(self.backend.pending_state())
        self.assert_added(before, {})

    def test_the_cli_says_it_beside_the_success(self):
        self.append(1, "sent")
        out = io.StringIO()
        with mock.patch.object(push_mod, "_git_store", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(out):
            open_lock, close = self.lock, GitBackend._close

            def lock_then_close(this, *args):
                open(open_lock, "w").close()
                return close(this, *args)

            with mock.patch.object(GitBackend, "_close", lock_then_close):
                code = push_mod.cmd_push(argparse.Namespace(json=True, drop=None), self.path,
                                         Emitter())
        payload = json.loads(out.getvalue())
        self.assertEqual((0, True, [1]), (code, payload["ok"], payload["sent"]))
        self.assertEqual("sp-git-pending-unclosed", payload["unclosed"]["code"])
        self.assertIn("warning: ", self.said.getvalue())

    def test_a_ref_that_moved_at_all_five_tries_is_closed_and_what_was_written_goes_too(self):
        before = self.documents()
        self.append(1, "sent")
        with self.moving(git_mod.MAX_ATTEMPTS + 1) as written:
            result = self.backend.push()
        self.assertNotIn("unclosed", result)
        self.assertIsNone(self.backend.pending_state())
        self.assertEqual(git_mod.MAX_ATTEMPTS + 1, len(written))
        self.assert_added(before, {"specs/1.md": ["sent"], "specs/2.md": written})

    def test_late_writes_to_the_sent_spec_are_sent_once_and_in_order(self):
        before = self.documents()
        self.append(1, "sent")
        with self.moving(git_mod.MAX_ATTEMPTS + 1, spec_id=1) as written:
            result = self.backend.push()
        self.assertNotIn("unclosed", result)
        self.assert_added(before, {"specs/1.md": ["sent", *written]})

    def test_a_ref_that_never_stops_moving_warns_and_keeps_every_write(self):
        before = self.documents()
        self.append(1, "sent")
        with self.moving(10_000) as written:
            result = self.backend.push()
        self.assertEqual("sp-git-pending-unclosed", result["unclosed"]["code"])
        self.assertIn("may still be unsent", result["unclosed"]["message"])
        self.assertNotIn(".lock", result["unclosed"]["message"])
        self.assert_added(before, {"specs/1.md": ["sent"]})
        self.assertNotIn("unclosed", self.backend.push())
        self.assert_added(before, {"specs/1.md": ["sent"], "specs/2.md": written})

    def test_a_late_conflict_after_the_push_landed_is_a_warning_not_a_failure(self):
        before = self.documents()
        self.append(1, "sent")
        refusal = git_mod.conflict_refusal([{"id": 2, "localBlob": None, "remoteBlob": None,
                                             "discards": []}])
        store = GitBackend._store

        def refusing(this, apply, message, **kw):
            if this._contended:
                raise refusal
            return store(this, apply, message, **kw)

        with mock.patch.object(GitBackend, "_store", refusing), self.moving(6) as written:
            result = self.backend.push()
        self.assertIsNotNone(result["commit"])
        self.assertEqual("sp-git-stale-write", result["unclosed"]["code"])
        self.assert_added(before, {"specs/1.md": ["sent"]})
        self.backend.push()
        self.assert_added(before, {"specs/1.md": ["sent"], "specs/2.md": written})

    def test_a_push_with_nothing_pending_says_nothing(self):
        before = self.documents()
        self.assertNotIn("unclosed", self.backend.push())
        self.assert_added(before, {})

    def test_a_push_that_closes_at_once_spawns_no_other_git(self):
        self.append(1, "sent")
        with _git_spawns() as spawns:
            self.backend.push()
        # What is sent is written down before the push; then the tracking ref and the pending ref.
        self.assertEqual(["update-ref", "push", "update-ref", "update-ref"],
                         [s for s in spawns if s in ("update-ref", "push")], spawns)
        self.assertEqual(1, spawns.count("push"), spawns)

    def test_two_pushes_at_once_send_the_text_once(self):
        before = self.documents()
        self.append(1, "sent")
        other, push, raced = GitBackend(self.path), GitBackend._push, []

        def race(this, *args, **kw):
            if this is self.backend and not raced:
                raced.append(other.push())
            return push(this, *args, **kw)

        with mock.patch.object(GitBackend, "_push", race):
            result = self.backend.push()
        self.assertNotIn("unclosed", result)
        self.assertNotIn("unclosed", raced[0])
        self.assertIsNone(self.backend.pending_state())
        self.assert_added(before, {"specs/1.md": ["sent"]})

    def test_an_interrupt_between_the_push_and_the_close_repeats_nothing(self):
        before = self.documents()
        self.append(1, "sent")
        with mock.patch.object(GitBackend, "_close", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.backend.push()
        tip = self.remote_tip()
        self.assertNotIn("unclosed", GitBackend(self.path).push())
        self.assertIsNone(self.backend.pending_state())
        self.assertEqual(tip, self.remote_tip())
        self.assert_added(before, {"specs/1.md": ["sent"]})

    def test_a_drop_the_ref_could_not_take_says_to_run_it_again(self):
        before = self.documents()
        self.append(1, "dropped")
        self.append(2, "sent")
        result = self.locked_push(drop=(1,))
        self.assertIn("cq specs push --drop 1", result["unclosed"]["message"])
        self.assertEqual([1], [entry["spec"] for entry in result["discarded"]][:1])
        self.assert_added(before, {"specs/2.md": ["sent"]})
        os.remove(self.lock)
        self.backend.push(drop=(1,))
        self.assertIsNone(self.backend.pending_state())
        self.assert_added(before, {"specs/2.md": ["sent"]})


if __name__ == "__main__":
    unittest.main()
