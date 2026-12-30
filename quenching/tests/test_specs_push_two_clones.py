"""Two clones of one store (spec 3135): a push never undoes what the other clone wrote, a push that
landed is never sent again, and two equal texts never conflict. Local bare remote."""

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
from quenching.specs import activity
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import COUNTER_PATH, GitBackend
from quenching.specs.commands import promote as promote_mod
from quenching.specs.commands import push as push_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.fields import set_frontmatter_record

LOST = (128, "fatal: Could not read from remote repository.")


class TwoClones(GitStoreFixture):
    """Specs 1 and 2 sent by clone `a`; clone `b` starts from them. Every instance is new, as in
    one command, and every read fetches."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(git_mod, "FETCH_TTL_S", -1),
                      mock.patch.object(git_mod.random, "uniform", return_value=0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.a, self.b = self.clone("a"), self.clone("b")
        for title in ("One", "Two"):
            GitBackend(self.a).create_spec("plans", canonical._case_doc(title))
        self.start = self.text(self.a)

    def text(self, path, spec_id=1):
        return GitBackend(path).read_spec(spec_id)[0]["text"]

    def write(self, path, text, spec_id=1):
        backend = GitBackend(path)
        backend.write_spec(backend.read_spec(spec_id)[0], text)

    def send(self, path, text, spec_id=1):
        self.write(path, text, spec_id)
        GitBackend(path).push()

    def record(self, path, state):
        text = self.text(path)
        self.write(path, set_frontmatter_record(text, "run", {"state": state}))

    def refused(self, path) -> dict:
        """The push of `path` refuses as a conflict, and the remote stays as it was."""
        before = self.remote_tip()
        with self.assertRaises(BackendRefusal) as caught:
            GitBackend(path).push()
        self.assertEqual("sp-git-stale-write", caught.exception.err["code"])
        self.assertEqual(before, self.remote_tip())
        return caught.exception.err

    @contextlib.contextmanager
    def lost_answer(self, back=False):
        """The first push lands and its answer does not come; the remote stays unreachable until
        the block ends, or answers again at once with `back`."""
        real, state = GitBackend._git, []

        def git(this, *argv, **kw):
            if state and not back and argv[0] in ("fetch", "ls-remote", "push"):
                return 128, b"", LOST[1]
            first = argv[0] == "push" and not state
            seen = real(this, "rev-parse", "--verify", "-q", this.tracking_ref)[1].strip() if first else b""
            result = real(this, *argv, **kw)
            if first:
                self.assertEqual(0, result[0], result)
                # git moves the tracking ref on the answer, so here it stays.
                real(this, "update-ref", *([this.tracking_ref, seen.decode()] if seen
                                           else ["-d", this.tracking_ref]))
                state.append(argv)
                return LOST[0], b"", LOST[1]
            return result
        with mock.patch.object(GitBackend, "_git", git):
            yield

    def lose(self, path):
        with self.lost_answer(), self.assertRaises(BackendRefusal) as caught:
            GitBackend(path).push()
        return caught.exception.err

    def events(self) -> list[str]:
        paths = _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching",
                    "specs/events/").splitlines()
        ids = [json.loads(row)["id"] for p in paths for row in self.remote_file(p).splitlines()]
        self.assertEqual(len(set(ids)), len(ids), "an event was sent twice")
        return ids


class WhatTheOtherCloneWrote(TwoClones):
    """No answer is lost here: `a` holds an unsent write while `b` pushes."""

    def test_different_specs_both_land(self):
        self.write(self.a, self.start + "\nA\n")
        self.send(self.b, self.text(self.b, 2) + "\nB\n", 2)
        self.assertTrue(self.text(self.a).endswith("A\n"))
        self.assertTrue(self.text(self.a, 2).endswith("B\n"))
        GitBackend(self.a).push()
        for path in (self.a, self.b):
            self.assertTrue(self.text(path).endswith("A\n"))
            self.assertTrue(self.text(path, 2).endswith("B\n"))
        self.assertIsNone(GitBackend(self.a).pending_state())
        self.events()

    def test_the_same_spec_with_two_texts_is_refused(self):
        self.write(self.a, self.start + "\nA\n")
        self.send(self.b, self.start + "\nB\n")
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertTrue(self.text(self.a).endswith("A\n"))
        self.assertTrue(self.text(self.b).endswith("B\n"))
        self.assertTrue(self.remote_file("specs/1.md").endswith("B\n"))

    def test_a_document_put_back_to_the_text_the_write_started_from_is_refused(self):
        self.write(self.a, self.start + "\nA\n")
        self.send(self.b, self.start + "\nB\n")
        self.send(self.b, self.start)
        err = self.refused(self.a)
        self.assertEqual([1], err["ids"])
        self.assertIn("spec 1: specs/1.md", err["message"])
        self.assertTrue(self.text(self.a).endswith("A\n"))
        self.assertEqual(self.start, self.remote_file("specs/1.md"))
        GitBackend(self.a).push(drop=(1,))
        self.assertEqual(self.start, self.text(self.a))

    def test_a_record_put_back_is_refused(self):
        self.record(self.a, "continue")
        GitBackend(self.a).push()
        self.record(self.a, "blocked")
        self.record(self.b, "failed")
        GitBackend(self.b).push()
        self.record(self.b, "continue")
        GitBackend(self.b).push()
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertIn("continue", self.remote_file("specs/1.md"))

    def test_an_artifact_put_back_is_refused(self):
        GitBackend(self.a).write_artifact(1, "h.md", "start\n")
        GitBackend(self.a).push()
        GitBackend(self.a).write_artifact(1, "h.md", "A\n")
        for text in ("B\n", "start\n"):
            GitBackend(self.b).write_artifact(1, "h.md", text)
            GitBackend(self.b).push()
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertEqual("start\n", self.remote_file("specs/artifacts/1/h.md"))

    def test_a_later_local_write_does_not_hide_what_the_other_clone_put_back(self):
        self.write(self.a, self.start + "\nA\n")
        self.send(self.b, self.start + "\nB\n")
        self.send(self.b, self.start)
        self.write(self.a, self.text(self.a, 2) + "\nother\n", 2)
        self.write(self.a, self.start + "\nA again\n")
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertEqual(self.start, self.remote_file("specs/1.md"))

    def test_the_same_text_on_both_sides_never_conflicts(self):
        for path in (self.a, self.b):
            self.write(path, self.start + "\nsame\n")
        GitBackend(self.b).push()
        self.assertEqual("unchanged", GitBackend(self.a).push()["history"])
        self.assertIsNone(GitBackend(self.a).pending_state())
        self.assertTrue(self.remote_file("specs/1.md").endswith("same\n"))

    def test_an_edit_against_an_archive_move_is_refused(self):
        self.write(self.a, self.start + "\nA\n")
        backend = GitBackend(self.b)
        backend.move_spec(backend.read_spec(1)[0], "archive")
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertEqual("plans", GitBackend(self.a).read_spec(1)[0]["phase"])
        self.assertEqual("archive", GitBackend(self.b).read_spec(1)[0]["phase"])

    def test_an_edit_against_a_move_there_and_back_is_refused(self):
        self.write(self.a, self.start + "\nA\n")
        for phase in ("archive", "plans"):
            backend = GitBackend(self.b)
            backend.move_spec(backend.read_spec(1)[0], phase)
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertEqual(self.start, self.remote_file("specs/1.md"))

    def test_the_counter_keeps_the_larger_value(self):
        GitBackend(self.a).create_spec("plans", canonical._case_doc("A"), spec_id=7, push=False)
        GitBackend(self.b).create_spec("plans", canonical._case_doc("B"), spec_id=9)
        GitBackend(self.a).push()
        self.assertEqual("10\n", self.remote_file(COUNTER_PATH))
        for path in (self.a, self.b):
            self.assertEqual({1, 2, 7, 9}, {r["id"] for r in GitBackend(path).list_specs()})

    def test_a_write_that_lands_during_a_push_does_not_hide_it_either(self):
        self.write(self.a, self.text(self.a, 2) + "\nsent\n", 2)
        self.send(self.b, self.start + "\nB\n")
        self.send(self.b, self.start)
        real, path = GitBackend._push, self.a

        def write_then_push(this, *args, **kw):
            with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
                # Based on the tip `a` had before `b` wrote, as a process that read earlier.
                _sh(path, "update-ref", this.tracking_ref, stale)
                self.write(path, self.start + "\nlate\n")
                _sh(path, "update-ref", this.tracking_ref, seen)
            return real(this, *args, **kw)
        stale = _sh(path, "rev-parse", "refs/remotes/origin/quenching").strip()
        backend = GitBackend(path)
        backend.fetch_now()
        seen = _sh(path, "rev-parse", "refs/remotes/origin/quenching").strip()
        self.assertNotEqual(stale, seen)
        with mock.patch.object(GitBackend, "_push", write_then_push):
            backend.push()
        self.assertTrue(self.remote_file("specs/2.md").endswith("sent\n"))
        self.assertEqual([1], self.refused(path)["ids"])
        self.assertTrue(self.text(path).endswith("late\n"))
        self.assertEqual(self.start, self.remote_file("specs/1.md"))


class AfterALostAnswer(TwoClones):
    """`a` pushed, the remote took it, and `a` was told that it failed."""

    def test_the_next_push_settles_it_and_sends_nothing_twice(self):
        self.write(self.a, self.start + "\nA\n")
        err = self.lose(self.a)
        self.assertEqual("sp-git-push-unanswered", err["code"])
        self.assertNotIn("nothing was written", err["message"])
        self.assertIn("what was unsent is kept", err["message"])
        landed, ids = self.remote_tip(), self.events()
        self.assertEqual([1], GitBackend(self.a).pending_state()["specs"])
        self.assertEqual("unchanged", GitBackend(self.a).push()["history"])
        self.assertEqual((landed, ids), (self.remote_tip(), self.events()))
        self.assertIsNone(GitBackend(self.a).pending_state())

    def test_what_the_other_clone_wrote_after_it_stands(self):
        for theirs in (self.start, self.start + "\nB\n"):
            with self.subTest(put_back=theirs == self.start):
                self.write(self.a, self.text(self.a) + "\nA\n")
                self.lose(self.a)
                self.send(self.b, theirs)
                GitBackend(self.a).push()
                self.assertIsNone(GitBackend(self.a).pending_state())
                for path in (self.a, self.b):
                    self.assertEqual(theirs, self.text(path))

    def test_a_record_the_other_clone_put_back_stands(self):
        self.record(self.a, "continue")
        GitBackend(self.a).push()
        self.record(self.a, "blocked")
        self.lose(self.a)
        self.record(self.b, "continue")
        GitBackend(self.b).push()
        GitBackend(self.a).push()
        self.assertIn("continue", self.remote_file("specs/1.md"))

    def test_an_artifact_removed_by_the_other_clone_stays_removed(self):
        GitBackend(self.a).write_artifact(1, "h.md", "A\n")
        self.lose(self.a)
        GitBackend(self.b).remove_artifact(1, "h.md")
        GitBackend(self.b).push()
        GitBackend(self.a).push()
        self.assertEqual([], GitBackend(self.a).list_artifacts(1))
        self.assertIsNone(GitBackend(self.a).pending_state())

    def test_a_write_made_after_it_is_sent_when_nobody_else_wrote(self):
        self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            self.write(self.a, self.start + "\nA\n\nmore\n")
        GitBackend(self.a).push()
        self.assertTrue(self.remote_file("specs/1.md").endswith("A\n\nmore\n"))
        self.events()

    def test_a_write_made_after_it_conflicts_with_what_the_other_clone_wrote(self):
        self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        self.send(self.b, self.start + "\nA\n\nB\n")
        self.send(self.b, self.start + "\nA\n")         # back to the text that landed
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            self.write(self.a, self.start + "\nA\n\nmore\n")
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertTrue(self.remote_file("specs/1.md").endswith("\nA\n"))

    def test_an_archive_move_does_not_conflict_with_its_own_text(self):
        self.write(self.a, self.start + "\nlast\n")
        backend = GitBackend(self.a)
        info = backend.read_spec(1)[0]
        with self.lost_answer(), self.assertRaises(BackendRefusal):
            backend.move_spec(info, "archive")
        self.assertEqual("unchanged", GitBackend(self.a).push()["history"])
        for path in (self.a, self.b):
            read = GitBackend(path).read_spec(1)[0]
            self.assertEqual("archive", read["phase"])
            self.assertTrue(read["text"].endswith("last\n"))
        self.events()

    def test_an_archive_move_against_an_edit_of_the_other_clone(self):
        backend = GitBackend(self.a)
        info = backend.read_spec(1)[0]
        with self.lost_answer(), self.assertRaises(BackendRefusal):
            backend.move_spec(info, "archive")
        self.send(self.b, self.start + "\nB\n")
        GitBackend(self.a).push()
        read = GitBackend(self.a).read_spec(1)[0]
        self.assertEqual(("archive", True), (read["phase"], read["text"].endswith("B\n")))

    def test_notes_are_sent_once_and_none_is_lost(self):
        def note(path, ident):
            GitBackend(path).append_log("notes", "2026-12-26T10:00:00Z", lambda _: [
                {"id": ident, "at": "2026-12-26T10:00:00Z", "text": ident}])
        note(self.a, "n1")
        self.lose(self.a)
        note(self.b, "n2")
        GitBackend(self.b).push()
        note(self.a, "n3")
        GitBackend(self.a).push()
        for path in (self.a, self.b):
            rows = "".join(GitBackend(path).read_log("notes")).splitlines()
            self.assertEqual(["n1", "n2", "n3"], sorted(json.loads(r)["id"] for r in rows))

    def test_a_creation_and_its_counter_are_not_sent_again(self):
        GitBackend(self.a).create_spec("plans", canonical._case_doc("Three"), push=False)
        self.lose(self.a)
        GitBackend(self.b).create_spec("plans", canonical._case_doc("Four"))
        self.send(self.b, "---\ntitle: Three, by b\n---\n\n## Problem\n\nx\n", 3)
        GitBackend(self.a).push()
        self.assertEqual("5\n", self.remote_file(COUNTER_PATH))
        self.assertIn("by b", self.text(self.a, 3))
        self.assertIsNone(GitBackend(self.a).pending_state())

    def test_a_write_refused_over_it_reads_the_other_clones_text_the_second_time(self):
        self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        self.send(self.b, self.start)
        with self.assertRaises(BackendRefusal) as caught:
            self.write(self.a, self.start + "\nA\n\nmore\n")
        self.assertEqual("sp-git-stale-write", caught.exception.err["code"])
        self.assertEqual(self.start, self.text(self.a))
        self.send(self.a, self.start + "\nmore\n")
        self.assertTrue(self.remote_file("specs/1.md").endswith("\nmore\n"))

    def test_a_line_of_an_older_cq_settles_nothing_and_undoes_nothing(self):
        with mock.patch.object(activity, "path_key", side_effect=lambda path: "none"):
            self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        self.send(self.b, self.start)
        self.assertEqual([1], self.refused(self.a)["ids"])
        self.assertEqual(self.start, self.remote_file("specs/1.md"))


class ThePushAsks(TwoClones):
    """The remote answers right after the answer that was lost."""

    def test_a_push_that_landed_is_a_success(self):
        self.write(self.a, self.start + "\nA\n")
        with self.lost_answer(back=True):
            result = GitBackend(self.a).push()
        self.assertEqual((self.remote_tip(), "collapsed"), (result["commit"], result["history"]))
        self.assertIsNone(GitBackend(self.a).pending_state())
        self.assertTrue(self.text(self.a).endswith("A\n"))
        self.events()

    def test_the_first_push_of_a_store_too(self):
        _sh(self.remote, "update-ref", "-d", "refs/heads/quenching")
        with self.lost_answer(back=True):
            GitBackend(self.clone("c")).create_spec("plans", canonical._case_doc("First"))
        self.assertIn("First", self.remote_file("specs/1.md"))

    def test_an_archive_move_and_an_element_are_a_success_and_written_once(self):
        backend = GitBackend(self.a)
        with self.lost_answer(back=True):
            backend.move_spec(backend.read_spec(1)[0], "archive")
        self.assertEqual("archive", GitBackend(self.b).read_spec(1)[0]["phase"])
        calls = []

        def change(element, specs):
            calls.append(element)
            return {"id": "r1", "name": "R1", "due": "2027-03-01"}, specs
        with self.lost_answer(back=True):
            GitBackend(self.a).update_element("milestone", "r1", change)
        self.assertEqual([None], calls)
        self.assertEqual(["r1"], [e["id"] for e in GitBackend(self.b).list_elements("milestone")[0]])

    def test_a_push_that_landed_under_another_one_is_a_success_and_undoes_nothing(self):
        self.write(self.a, self.start + "\nA\n")
        real = GitBackend._push

        def push_and_be_followed(this, *args, **kw):
            with mock.patch.object(GitBackend, "_push", real):
                self.assertEqual(0, real(this, *args, **kw)[0])
                self.send(self.b, self.start)
            return LOST
        with mock.patch.object(GitBackend, "_push", push_and_be_followed):
            GitBackend(self.a).push()
        self.assertIsNone(GitBackend(self.a).pending_state())
        for path in (self.a, self.b):
            self.assertEqual(self.start, self.text(path))

    def test_the_second_try_refused_as_stale_after_the_first_landed_is_a_success(self):
        real, calls, changes = GitBackend._git, [], []

        def git(this, *argv, **kw):
            result = real(this, *argv, **kw)
            if this.repo_root == self.a and "push" in argv:
                calls.append(result[0])
                if len(calls) == 1:             # git repeats it with a larger buffer
                    self.send(self.b, self.text(self.b, 2) + "\nB\n", 2)
                    return 1, b"", "error: RPC failed; the remote end hung up unexpectedly"
            return result

        def change(element, specs):
            changes.append(element)
            return {"id": "r1", "name": "R1", "due": "2027-03-01"}, specs
        with mock.patch.object(GitBackend, "_git", git):
            GitBackend(self.a).update_element("milestone", "r1", change)
        self.assertEqual(([0, 1], [None]), (calls, changes))
        self.assertTrue(self.text(self.a, 2).endswith("B\n"))

    def test_a_push_that_did_not_land_still_says_that_nothing_was_written(self):
        self.write(self.a, self.start + "\nA\n")
        before = self.remote_tip()
        with mock.patch.object(GitBackend, "_push", return_value=LOST), \
                self.assertRaises(BackendRefusal) as caught:
            GitBackend(self.a).push()
        self.assertEqual("sp-git-push-failed", caught.exception.err["code"])
        self.assertIn("nothing was written", caught.exception.err["message"])
        self.assertEqual(before, self.remote_tip())
        self.assertEqual([1], GitBackend(self.a).pending_state()["specs"])

    def test_an_element_with_no_answer_is_not_told_as_unsaved(self):
        with self.lost_answer(), self.assertRaises(BackendRefusal) as caught:
            GitBackend(self.a).update_element("milestone", "r1", lambda _, specs: (
                {"id": "r1", "name": "R1", "due": "2027-03-01"}, specs))
        message = caught.exception.err["message"]
        self.assertNotIn("nothing was written", message)
        self.assertIn("whether it was written is not known", message)
        self.assertIn("read the store before you run the command again", message)

    def test_a_promote_with_no_answer_does_not_say_that_the_spec_stayed(self):
        self.write(self.a, "---\ntitle: One\n---\n\n## Problem\n\nx\n\n## Outcome\n\nStopped.\n")
        args = argparse.Namespace(json=True, spec="1", to="archive", outcome="abandoned",
                                  dry_run=False, force=False)
        with mock.patch.object(promote_mod, "open_backend", return_value=(GitBackend(self.a), {})), \
                self.lost_answer(), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(BackendRefusal) as caught:
            promote_mod.cmd_promote(args, self.a, Emitter())
        self.assertIn("whether the spec moved is not known", caught.exception.err["message"])
        self.assertNotIn("did not move", caught.exception.err["message"])


class PutBackWhileUnanswered(TwoClones):
    """`a` pushed, the remote took it with no answer, and `a` wrote the start text back while the
    remote was still unreachable: that is a change over what landed."""

    @contextlib.contextmanager
    def offline(self):
        real = GitBackend._git

        def git(this, *argv, **kw):
            if argv[0] in ("fetch", "ls-remote", "push"):
                return 128, b"", LOST[1]
            return real(this, *argv, **kw)
        with mock.patch.object(GitBackend, "_git", git), \
                mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            yield

    def put_back(self, undo, spec=(1,)):
        """Lose the answer of the pending push, `undo` offline, and push offline."""
        self.assertEqual("sp-git-push-unanswered", self.lose(self.a)["code"])
        with self.offline():
            undo()
            self.assertEqual(list(spec), GitBackend(self.a).pending_state()["specs"])
            with self.assertRaises(BackendRefusal):
                GitBackend(self.a).push()
            self.assertEqual(list(spec), GitBackend(self.a).pending_state()["specs"])

    def settled(self):
        self.assertTrue(GitBackend(self.a).push()["commit"])
        self.assertIsNone(GitBackend(self.a).pending_state())
        self.assertNotIn(".sent", _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching"))
        self.events()

    def test_a_section_is_sent(self):
        self.write(self.a, self.start + "\nA\n")
        self.put_back(lambda: self.write(self.a, self.start))
        self.assertTrue(self.remote_file("specs/1.md").endswith("A\n"))
        self.assertEqual(self.start, self.text(self.a))         # a read that fetched
        self.settled()
        for path in (self.a, self.b):
            self.assertEqual(self.start, self.text(path))
        self.assertIsNone(GitBackend(self.a).push()["commit"])

    def test_a_record_is_sent(self):
        self.record(self.a, "continue")
        GitBackend(self.a).push()
        self.record(self.a, "blocked")
        self.put_back(lambda: self.record(self.a, "continue"))
        self.settled()
        self.assertIn("continue", self.remote_file("specs/1.md"))

    def test_an_artifact_and_a_loose_one_are_sent(self):
        for spec in (1, None):
            for start in ("start\n", None):
                with self.subTest(spec=spec, start=start):
                    name = "h.md" if start else "new.md"
                    if start:
                        GitBackend(self.a).write_artifact(spec, name, start)
                        GitBackend(self.a).push()
                    GitBackend(self.a).write_artifact(spec, name, "A\n")
                    self.put_back(lambda: GitBackend(self.a).write_artifact(spec, name, start) if start
                                  else GitBackend(self.a).remove_artifact(spec, name),
                                  (spec,) if spec else ())
                    self.settled()
                    names = [a["name"] for a in GitBackend(self.b).list_artifacts(spec)]
                    self.assertEqual(bool(start), name in names)
                    if start:
                        self.assertEqual(start, GitBackend(self.b).read_artifact(spec, name))

    def test_only_one_of_two_specs_is_put_back(self):
        two = self.text(self.a, 2)
        self.write(self.a, self.start + "\nA\n")
        self.write(self.a, two + "\nA2\n", 2)
        self.put_back(lambda: self.write(self.a, self.start), (1, 2))
        self.settled()
        self.assertEqual(self.start, self.text(self.b))
        self.assertTrue(self.text(self.b, 2).endswith("A2\n"))

    def test_the_other_clone_wrote_meanwhile(self):
        for theirs in ("B", "A"):               # A: another text and back to the one that landed
            with self.subTest(theirs=theirs):
                start = self.text(self.a)
                self.write(self.a, start + "\nA\n")
                self.put_back(lambda: self.write(self.a, start))
                self.send(self.b, start + "\nB\n")
                if theirs == "A":
                    self.send(self.b, start + "\nA\n")
                err = self.refused(self.a)
                self.assertEqual([1], err["ids"])
                self.assertIn("spec 1: specs/1.md", err["message"])
                self.assertNotIn("No other clone wrote", err["message"])
                GitBackend(self.a).push(drop=(1,))
                self.assertTrue(self.text(self.a).endswith(theirs + "\n"))

    def test_the_outcome_an_archive_move_took_along_is_refused_by_name(self):
        self.write(self.a, self.start + "\nlast\n")
        backend = GitBackend(self.a)
        info = backend.read_spec(1)[0]
        with self.lost_answer(), self.assertRaises(BackendRefusal):
            backend.move_spec(info, "archive")
        with self.offline():
            self.write(self.a, self.start)
        err = self.refused(self.a)
        self.assertEqual([1], err["ids"])
        self.assertIn("No other clone wrote spec 1", err["message"])
        self.assertIn("holds specs/archive/1.md", err["message"])

    def test_a_note_and_its_spec(self):
        self.write(self.a, self.start + "\nA\n")
        GitBackend(self.a).append_log("notes", "2026-12-26T10:00:00Z", lambda _: [
            {"id": "n1", "at": "2026-12-26T10:00:00Z", "text": "n1"}])
        self.put_back(lambda: self.write(self.a, self.start))
        self.settled()
        rows = "".join(GitBackend(self.b).read_log("notes")).splitlines()
        self.assertEqual(["n1"], [json.loads(r)["id"] for r in rows])
        self.assertEqual(self.start, self.text(self.b))

    def test_a_push_that_did_not_land_owes_nothing(self):
        self.write(self.a, self.start + "\nA\n")
        with self.offline(), mock.patch.object(GitBackend, "_push", return_value=LOST), \
                mock.patch.object(GitBackend, "_fetch", side_effect=BackendRefusal(
                    {"code": "x", "message": "x"})), self.assertRaises(BackendRefusal) as caught:
            GitBackend(self.a).push()
        self.assertEqual("sp-git-push-unanswered", caught.exception.err["code"])
        with self.offline():
            self.write(self.a, self.start)
        before = self.remote_tip()
        self.assertIsNone(GitBackend(self.a).push()["commit"])
        self.assertEqual(before, self.remote_tip())
        self.assertIsNone(GitBackend(self.a).pending_state())

    def test_the_put_back_loses_its_answer_too(self):
        self.write(self.a, self.start + "\nA\n")
        self.put_back(lambda: self.write(self.a, self.start))
        self.lose(self.a)                       # the start text landed
        with self.offline():
            self.write(self.a, self.start + "\nA\n")
        self.settled()
        self.assertTrue(self.text(self.b).endswith("A\n"))

    def test_the_put_back_does_not_land_the_first_time(self):
        self.write(self.a, self.start + "\nA\n")
        self.put_back(lambda: self.write(self.a, self.start))
        with mock.patch.object(GitBackend, "_push", return_value=LOST), \
                self.assertRaises(BackendRefusal):
            GitBackend(self.a).push()
        self.assertEqual(self.start, self.text(self.a))
        self.settled()
        self.assertEqual(self.start, self.text(self.b))

    def test_a_process_killed_during_the_push(self):
        self.write(self.a, self.start + "\nA\n")
        real = GitBackend._push

        def killed(this, *args, **kw):
            seen = _sh(self.a, "rev-parse", this.tracking_ref).strip()
            real(this, *args, **kw)
            _sh(self.a, "update-ref", this.tracking_ref, seen)
            raise KeyboardInterrupt
        with mock.patch.object(GitBackend, "_push", killed), self.assertRaises(KeyboardInterrupt):
            GitBackend(self.a).push()
        with self.offline():
            self.write(self.a, self.start)
        self.settled()
        self.assertEqual(self.start, self.text(self.b))

    def test_a_write_between_the_replay_and_the_push(self):
        self.write(self.a, self.start + "\nA\n")
        real, state = GitBackend._mark_sent, []

        def late(this, *args):
            if not state:
                state.append(1)
                self.write(self.a, self.start)
            return real(this, *args)
        with mock.patch.object(GitBackend, "_mark_sent", late):
            self.lose(self.a)
        self.assertEqual([1], GitBackend(self.a).pending_state()["specs"])
        self.settled()
        self.assertEqual(self.start, self.text(self.b))

    def test_a_dropped_spec_keeps_its_writes_when_the_push_gets_no_answer(self):
        self.write(self.a, self.start + "\nA\n")
        self.write(self.a, self.text(self.a, 2) + "\nA2\n", 2)
        with self.lost_answer(), self.assertRaises(BackendRefusal) as caught:
            GitBackend(self.a).push(drop=(1,))
        self.assertIn("drop them again", caught.exception.err["message"])
        self.assertEqual([1, 2], GitBackend(self.a).pending_state()["specs"])
        GitBackend(self.a).push(drop=(1,))
        self.assertEqual(self.start, self.text(self.b))
        self.assertTrue(self.text(self.b, 2).endswith("A2\n"))


class WhatARefusalExplains(TwoClones):
    """The three explanations of spec 3143: nothing sent, kept or refused differs."""

    offline = PutBackWhileUnanswered.offline

    def promote(self, to=None) -> tuple[int, dict]:
        args = argparse.Namespace(json=True, spec="1", to=to, outcome=None, dry_run=False,
                                  force=False)
        out = io.StringIO()
        with mock.patch.object(promote_mod, "open_backend",
                               return_value=(GitBackend(self.a), {})), \
                contextlib.redirect_stdout(out):
            code = promote_mod.cmd_promote(args, self.a, Emitter())
        return code, json.loads(out.getvalue())

    def move_unanswered(self, dest):
        backend = GitBackend(self.a)
        info = backend.read_spec(1)[0]
        with self.lost_answer(), self.assertRaises(BackendRefusal):
            backend.move_spec(info, dest)

    def test_an_unanswered_archive_move_says_why_it_cannot_be_taken_back_yet(self):
        self.write(self.a, self.start + "\nlast\n")
        self.move_unanswered("archive")
        with self.offline():
            code, said = self.promote(to="plans")
        self.assertEqual((2, "sp-same-phase", True),
                         (code, said["code"], said.get("unconfirmed")))
        self.assertIn("cq specs push", said["message"])
        GitBackend(self.a).push()
        self.assertEqual(0, self.promote(to="plans")[0])
        self.assertEqual("plans", GitBackend(self.b).read_spec(1)[0]["phase"])

    def test_an_unanswered_restore_says_the_same(self):
        backend = GitBackend(self.a)
        backend.move_spec(backend.read_spec(1)[0], "archive")
        self.write(self.a, self.start + "\nlast\n")
        self.move_unanswered("plans")
        with self.offline():
            code, said = self.promote()
        self.assertEqual((2, "sp-terminal-phase", True),
                         (code, said["code"], said.get("unconfirmed")))
        self.assertIn("cq specs push", said["message"])

    def test_with_nothing_unconfirmed_the_refusal_is_the_same_as_before(self):
        self.write(self.a, self.start + "\nunsent\n")
        code, said = self.promote(to="plans")
        self.assertEqual((2, "'1' is already in phase plans"), (code, said["message"]))
        self.assertNotIn("unconfirmed", said)

    def test_a_drop_says_what_the_branch_keeps(self):
        self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            self.write(self.a, self.start)
        args = argparse.Namespace(json=False, drop=[1])
        out = io.StringIO()
        with mock.patch.object(push_mod, "_git_store",
                               return_value=(GitBackend(self.a), None)), \
                contextlib.redirect_stdout(out):
            push_mod.cmd_push(args, self.a, Emitter())
        blob = _sh(self.remote, "rev-parse", "quenching:specs/1.md").strip()
        self.assertIn("still holds", out.getvalue())
        self.assertIn(f"specs/1.md — `git cat-file -p {blob}`", out.getvalue())
        self.assertTrue(_sh(self.a, "cat-file", "-p", blob).endswith("A\n"))
        self.write(self.a, self.start)
        kept = GitBackend(self.a).push(drop=(1,))["kept"]
        self.assertEqual([(1, "specs/1.md")], [(e["spec"], e["path"]) for e in kept])


class TheCostOfARead(TwoClones):
    """A read asks git nothing more than `develop` did before this rule; over a write that landed
    unanswered it reads one blob set less, since the pending commit says what was sent."""

    # The listing with requests reads no document: without them it loads the open ones (spec 3361).
    HEADS = ["rev-parse", "fetch", "for-each-ref", "ls-tree", "ls-tree", "ls-tree"]

    def asked(self, read) -> list[str]:
        with _git_spawns() as spawns:
            read(GitBackend(self.a))
        return list(spawns)

    def test_over_a_write_that_landed_and_a_remote_that_moved(self):
        self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        self.send(self.b, self.start)
        self.assertEqual(self.HEADS + ["cat-file"], self.asked(lambda b: b.read_spec(1)))
        self.assertEqual(self.HEADS, self.asked(lambda b: b.list_specs(requests=True)))
        self.assertEqual(self.HEADS, self.asked(lambda b: b.list_artifacts()))

    def test_over_an_unsent_write_and_a_text_put_back(self):
        self.write(self.a, self.start + "\nA\n")
        self.send(self.b, self.start + "\nB\n")
        self.send(self.b, self.start)
        self.assertEqual(self.HEADS + ["cat-file"], self.asked(lambda b: b.read_spec(1)))
        self.assertEqual(self.HEADS, self.asked(lambda b: b.list_specs(requests=True)))
        self.assertEqual(["rev-parse", *self.HEADS, "cat-file", "cat-file"],     # `doctor`
                         self.asked(lambda b: b.stuck_queue()))

    def test_over_a_text_put_back_after_a_push_with_no_answer(self):
        self.write(self.a, self.start + "\nA\n")
        self.lose(self.a)
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            self.write(self.a, self.start)
        self.assertEqual(self.HEADS + ["cat-file"], self.asked(lambda b: b.read_spec(1)))
        self.assertEqual(self.HEADS, self.asked(lambda b: b.list_specs(requests=True)))
        self.assertEqual(self.HEADS, self.asked(lambda b: b.list_artifacts()))


if __name__ == "__main__":
    unittest.main()
