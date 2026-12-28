"""The findings in the git store (spec 3122): two folders, the write that moves a finding between
them, and what two clones do to one finding. Offline, against a temporary bare remote."""

import contextlib
import itertools
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _git_spawns
from quenching.specs import elements
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend

F1, F2 = "20261226-00000001", "20261226-00000002"
OPEN, CLOSED = elements.finding_paths(F1)


class Findings(GitStoreFixture):
    """Two clones of one store; every read fetches."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(git_mod, "FETCH_TTL_S", -1),
                      mock.patch.object(git_mod.random, "uniform", return_value=0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.a, self.b = self.clone("a"), self.clone("b")
        self.readers = itertools.count()

    def new(self, path, ident=F1, sync=False):
        GitBackend(path).update_element("finding", ident, lambda current, _: (
            {"id": ident, "title": ident, "status": {"state": "open"}}, None), sync=sync)

    def move(self, path, state, *, closed=False, ident=F1, **kw):
        """A state change that loses to any state but `open`, unless `kw` gives `over`."""
        over = kw.pop("over", "open")

        def change(finding, was_closed, phases, delivered):
            if finding is None or finding["status"]["state"] != over:
                raise BackendRefusal({"code": "sp-finding-moved", "exit": 2, "message": "moved"})
            return {**finding, "status": {"state": state}}, closed
        GitBackend(path).update_finding(ident, change, **kw)

    def state(self, path, ident=F1):
        held = GitBackend(path).list_findings(ident=ident)
        rows = held["open"] + held["closed"]
        return (rows[0]["status"]["state"], bool(held["closed"]), held["both"]) if rows else None

    def remote_paths(self):
        backend = GitBackend(self.clone(f"r{next(self.readers)}"))
        return sorted(p for p in backend._view() if "/_findings" in p)

    @contextlib.contextmanager
    def lost_answer(self):
        """The first push lands, its answer does not come, and the remote stays unreachable."""
        real, state = GitBackend._git, []

        def git(this, *argv, **kw):
            if state and argv[0] in ("fetch", "ls-remote", "push"):
                return 128, b"", "fatal: Could not read from remote repository."
            result = real(this, *argv, **kw)
            if argv[0] == "push":
                self.assertEqual(0, result[0], result)
                state.append(1)
                return 128, b"", "fatal: Could not read from remote repository."
            return result
        with mock.patch.object(GitBackend, "_git", git):
            yield


class Creating(Findings):
    def test_two_creations_with_no_network_are_both_kept(self):
        with _git_spawns() as spawns:
            backend = GitBackend(self.a)
            with mock.patch.dict("os.environ", {git_mod.NO_FETCH_ENV: "1"}):
                backend.update_element("finding", F1, lambda c, _: (
                    {"id": F1, "status": {"state": "open"}}, None), sync=False)
        self.assertFalse({"fetch", "push", "ls-remote"} & set(spawns), spawns)
        self.new(self.b, F2)
        GitBackend(self.a).push()
        GitBackend(self.b).push()
        for path in (self.a, self.b):
            self.assertEqual([F1, F2], GitBackend(path).list_findings()["ids"])
            self.assertIsNone(GitBackend(path).pending_state())

    def test_a_creation_is_read_before_it_is_sent(self):
        self.new(self.a)
        self.assertEqual(("open", False, []), self.state(self.a))
        self.assertEqual("", self.remote_tip())


class Moving(Findings):
    def test_closing_moves_the_file_and_reopening_brings_it_back(self):
        self.new(self.a)
        self.move(self.a, "dismissed", closed=True)
        self.assertEqual([CLOSED], self.remote_paths())
        self.assertEqual([], GitBackend(self.b).list_findings()["open"])
        self.assertEqual(F1, GitBackend(self.b).list_findings(closed=True)["closed"][0]["id"])
        self.move(self.b, "open", over="dismissed")
        self.assertEqual([OPEN], self.remote_paths())

    def test_the_first_of_two_state_changes_stands(self):
        self.new(self.a, sync=True)
        real, seen = GitBackend._push, []

        def push_after_the_other(this, *args, **kw):
            if not seen:
                seen.append(1)
                with mock.patch.object(GitBackend, "_push", real):
                    self.move(self.b, "repair")
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push_after_the_other), \
                self.assertRaises(BackendRefusal) as caught:
            self.move(self.a, "spec")
        self.assertEqual("sp-finding-moved", caught.exception.err["code"])
        for path in (self.a, self.b):
            self.assertEqual(("repair", False, []), self.state(path))

    def test_a_lost_push_runs_the_change_again_over_the_newer_view(self):
        self.new(self.a, sync=True)
        real, seen, titles = GitBackend._push, [], []

        def push_after_the_other(this, *args, **kw):
            if not seen:
                seen.append(1)
                with mock.patch.object(GitBackend, "_push", real):
                    GitBackend(self.b).update_finding(
                        F1, lambda f, *_: ({**f, "title": "newer"}, False))
            return real(this, *args, **kw)

        def change(finding, *_):
            titles.append(finding["title"])
            return {**finding, "status": {"state": "repair"}}, False
        with mock.patch.object(GitBackend, "_push", push_after_the_other):
            GitBackend(self.a).update_finding(F1, change)
        self.assertEqual([F1, "newer"], titles)
        self.assertEqual("newer", GitBackend(self.b).list_findings()["open"][0]["title"])

    def test_a_change_that_answers_none_writes_nothing(self):
        self.new(self.a, sync=True)
        tip = self.remote_tip()
        GitBackend(self.a).update_finding(F1, lambda *_: None)
        self.assertEqual(tip, self.remote_tip())

    def test_an_id_in_both_folders_is_closed_and_the_next_write_leaves_one_file(self):
        for closed in (True, False):
            with self.subTest(closed=closed):
                backend = GitBackend(self.a)
                backend._store(lambda view: ({
                    OPEN: elements.render({"status": {"state": "open"}}),
                    CLOSED: elements.render({"status": {"state": "resolved"}})}, None), "by hand")
                self.assertEqual(("resolved", True, [F1]), self.state(self.b))
                self.assertEqual([], GitBackend(self.b).list_findings()["open"])
                self.move(self.b, "new", closed=closed, over="resolved")
                self.assertEqual([CLOSED if closed else OPEN], self.remote_paths())

    def test_a_missing_finding_and_an_unreadable_one(self):
        seen = []
        GitBackend(self.a).update_finding(F1, lambda *got: seen.append(got[0]))
        self.assertEqual([None], seen)
        self.new(self.a, F2)
        GitBackend(self.a)._store(lambda view: ({OPEN: "[1]\n"}, None), "by hand")
        held = GitBackend(self.b).list_findings()
        self.assertEqual(([F1], [F2]), (held["unreadable"], [r["id"] for r in held["open"]]))
        with self.assertRaises(BackendRefusal) as caught:
            self.move(self.b, "repair")
        self.assertEqual("sp-element-unreadable", caught.exception.err["code"])

    def test_one_file_that_is_no_text_leaves_the_others(self):
        self.new(self.a, F2, sync=True)
        backend = GitBackend(self.a)
        backend._store(lambda view: ({OPEN: git_mod._Blob(
            backend._put("blob", b'{"title": "\xff"}'))}, None), "by hand")
        held = GitBackend(self.b).list_findings()
        self.assertEqual(([F1], [F2]), (held["unreadable"], [r["id"] for r in held["open"]]))


class AfterALostAnswer(Findings):
    """A creation the remote took while its clone was told that it did not."""

    def created(self):
        self.new(self.a)
        with self.lost_answer(), self.assertRaises(BackendRefusal):
            GitBackend(self.a).push()
        self.assertIsNotNone(GitBackend(self.a).pending_state())

    def test_a_repair_and_then_a_dismissal_of_the_other_clone_stand(self):
        self.created()
        self.move(self.b, "repair")
        self.assertEqual(("repair", False, []), self.state(self.a))
        self.move(self.b, "dismissed", closed=True, over="repair")
        self.assertEqual(("dismissed", True, []), self.state(self.a))
        GitBackend(self.a).push()
        self.assertEqual([CLOSED], self.remote_paths())
        self.assertIsNone(GitBackend(self.a).pending_state())
        for path in (self.a, self.b):
            self.assertEqual(("dismissed", True, []), self.state(path))

    def test_a_write_kept_after_it_does_not_bring_the_creation_back(self):
        self.created()
        self.move(self.b, "dismissed", closed=True)
        self.new(self.a, F2)
        GitBackend(self.a).push()
        self.assertEqual(sorted([elements.finding_paths(F2)[0], CLOSED]),
                         self.remote_paths())

    def test_no_conflict_is_said(self):
        self.created()
        self.move(self.b, "repair")
        backend = GitBackend(self.a)
        backend.push()
        self.assertNotIn("elementConflicts", backend.last_sync or {})


class TheSpecsBesideIt(Findings):
    """`change` judges the specs on the view the write lands on."""

    def setUp(self):
        super().setUp()
        backend = GitBackend(self.a)
        for title in ("One", "Two"):
            backend.create_spec("plans", canonical._case_doc(title))
        text = "---\ntitle: Two\noutcome: done\n---\n\n## Problem\n\nx\n"
        backend.write_spec(backend.read_spec(2)[0], text)
        backend.push()
        backend.move_spec(backend.read_spec(2)[0], "archive")
        self.new(self.a, sync=True)

    def asked(self, proof):
        """What `change` was given, and the objects read for it."""
        backend, got, ids = GitBackend(self.b), [], []
        backend.list_findings()             # the fetch and the listing, out of the way
        backend._blob_text.clear()
        real = GitBackend._git

        def git(this, *argv, **kw):
            if argv[0] == "cat-file":
                ids.append(kw["stdin"].decode().split())
            return real(this, *argv, **kw)
        with mock.patch.object(GitBackend, "_git", git):
            backend.update_finding(F1, lambda *a: got.append(a), proof=proof)
        return got[0], ids

    def test_the_folder_of_each_spec_and_the_document_of_an_archived_proof(self):
        (finding, closed, phases, delivered), ids = self.asked(2)
        self.assertEqual((F1, False, {1: "plans", 2: "archive"}, "done"),
                         (finding["id"], closed, phases, delivered["outcome"]))
        self.assertEqual([2], [len(batch) for batch in ids], "both in one cat-file")

    def test_an_open_or_unknown_proof_reads_no_document(self):
        for proof in (1, 9, None):
            with self.subTest(proof=proof):
                (_, _, _, delivered), ids = self.asked(proof)
                self.assertIsNone(delivered)
                self.assertEqual([1], [len(batch) for batch in ids])

    def test_a_proof_nobody_can_read_is_none_and_the_finding_is_still_given(self):
        backend = GitBackend(self.a)
        with mock.patch.object(GitBackend, "_events_for", return_value=[]):
            backend._store(lambda view: ({"specs/archive/2.md": git_mod._Blob(
                backend._put("blob", b"---\ntitle: \xff\n---\n"))}, None), "by hand")
        (finding, _, phases, delivered), _ = self.asked(2)
        self.assertEqual((F1, "archive", None), (finding["id"], phases[2], delivered))


class Elsewhere(Findings):
    def test_a_store_that_is_not_git_refuses(self):
        for call in (lambda b: b.list_findings(), lambda b: b.update_finding(F1, lambda *_: None)):
            with self.assertRaises(BackendRefusal) as caught:
                call(MemoryBackend())
            self.assertEqual("sp-element-unsupported", caught.exception.err["code"])

    def test_a_background_fetch_reads_again_only_the_kinds_that_stand_refused(self):
        backend = GitBackend(self.a)
        backend._element_read("step", {"code": "x", "message": "x"})
        backend._element_read("notes.json", {"code": "x", "message": "x"})
        with mock.patch.object(GitBackend, "read_elements") as read:
            backend.refresh_remote()
        self.assertEqual(["step"], [call.args[0] for call in read.call_args_list])

    def test_a_finding_is_no_handoff(self):
        self.new(self.a, sync=True)
        self.assertEqual([], GitBackend(self.a).list_artifacts())


if __name__ == "__main__":
    unittest.main()
