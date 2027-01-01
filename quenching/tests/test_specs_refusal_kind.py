"""A refusal of a store says what happened to the call, and who acts on one asks that and no code."""
import argparse
import contextlib
import io
import json
import pathlib
import re
import unittest
from unittest import mock

import _paths  # noqa: F401
from _tools import fake_sleep

from quenching.common.refusal import refusal_kind
from quenching.git import commit, pull
from quenching.portal.panel import kept_reason, shown_reason
from quenching.portal.panels.tarefas import Tarefas
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import findings, promote
from quenching.specs.commands.output import Emitter

STALE = ("sp-git-stale-write", "sp-pg-stale-write")
UNANSWERED = ("sp-git-push-unanswered", "sp-pg-unanswered")
UNREACHABLE = ("sp-git-fetch-failed", "sp-pg-unreachable")
PACKAGE = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "quenching"


def refusal(code: str) -> BackendRefusal:
    return BackendRefusal({"code": code, "message": "said", "exit": 2})


class Kinds(unittest.TestCase):
    def test_every_code_has_a_kind(self):
        for kind, codes in (("stale", STALE), ("unanswered", UNANSWERED), ("unreachable", UNREACHABLE),
                            ("refused", ("sp-git-push-failed", "sp-git-cas-exhausted", "sp-pg-denied", "sp-pg-client",
                                         "sp-pg-nul", "sp-unknown-id"))):
            for code in codes:
                with self.subTest(code):
                    self.assertEqual(kind, refusal(code).kind)
                    self.assertEqual(kind, refusal_kind({"ok": False, "code": code}))
        self.assertEqual("refused", refusal_kind(None))

    def test_no_reader_compares_a_code_that_has_a_kind(self):
        """Only the stores give those codes, and the portal keeps one sentence for each."""
        codes = "|".join((*STALE, *UNANSWERED))
        found = [str(path.relative_to(PACKAGE)) for path in PACKAGE.rglob("*.py")
                 if "backends" not in path.parts and path.name != "refusal.py" and re.search(f"(==|!=|in) *\\(?\"({codes})\"",
                                                               path.read_text(encoding="utf-8"))]
        self.assertEqual([], found)


class Readers(unittest.TestCase):
    def test_a_stamp_of_a_pr_is_made_again_over_a_document_that_moved(self):
        for code, calls in ((STALE[0], 3), (STALE[1], 3), ("sp-pg-denied", 1)):
            with self.subTest(code), fake_sleep(pull), \
                    mock.patch.object(pull, "cmd_record", side_effect=refusal(code)) as record:
                self.assertFalse(pull._stamp("1", 7, "https://github.com/o/r/pull/7")["ok"])
                self.assertEqual(calls, record.call_count)

    def test_the_tick_of_a_commit_too(self):
        for code, calls in ((STALE[0], 3), (STALE[1], 3), ("sp-pg-denied", 1)):
            with self.subTest(code), mock.patch("time.sleep"), \
                    mock.patch("quenching.specs.commands.task.cmd_task", side_effect=refusal(code)) as task:
                self.assertFalse(commit._tick("1", "1.1", "s", "abc")["ok"])
                self.assertEqual(calls, task.call_count)

    def test_a_write_of_the_portal_too(self):
        for code, repeated in ((STALE[0], True), (STALE[1], True), ("sp-pg-denied", False)):
            loan = mock.Mock()
            loan.verb.return_value = (2, {"ok": False, "code": code})
            with self.subTest(code), mock.patch.object(Tarefas, "loan", lambda self: loan):
                Tarefas._retried(Tarefas.__new__(Tarefas), mock.Mock(root="."), ["x"])
                self.assertEqual(repeated, loan.verb.call_count > 1)

    def test_a_screen_says_the_same_of_the_same_kind(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for ours, theirs in (STALE, UNANSWERED, UNREACHABLE):
                self.assertEqual(shown_reason("x", ours), shown_reason("x", theirs))
                self.assertEqual(kept_reason("x", ours), kept_reason("x", theirs))
            self.assertEqual(shown_reason("x", "sp-never-heard-of"), shown_reason("x", "sp-pg-denied"))

    def test_findings_whose_answer_was_lost_are_named(self):
        for code, named in ((UNANSWERED[0], True), (UNANSWERED[1], True), ("sp-pg-denied", False)):
            store = mock.Mock()
            store.update_findings.side_effect = refusal(code)
            with self.subTest(code), self.assertRaises(BackendRefusal) as caught:
                findings._set_several(argparse.Namespace(json=True), Emitter(), store,
                                      [("20270101-00000001", "open")], {}, None)
            self.assertEqual(named, "ids" in caught.exception.err)


DOCUMENT = "---\ntitle: One\ndate: 2027-01-01\n---\n\n# One\n\n## Problem\n\nx\n\n## Outcome\n\ndone\n"


class AnArchiveIsOneWrite(unittest.TestCase):
    def promote(self, store) -> tuple[int, dict]:
        args = argparse.Namespace(spec="1", to="archive", outcome="abandoned", force=False, dry_run=False, json=True,
                                  remote=None, fetch=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = promote.cmd_promote(args, ".", Emitter(), store)
        return code, json.loads(out.getvalue())

    def store(self) -> MemoryBackend:
        store = MemoryBackend()
        store.create_spec("plans", DOCUMENT)
        return store

    def test_the_outcome_and_the_move_are_seen_together(self):
        store = self.store()
        with mock.patch.object(store, "write_spec", side_effect=AssertionError("two writes")):
            code, said = self.promote(store)
        self.assertEqual((0, "abandoned"), (code, said.get("outcome")), said)
        phase, text = store.docs[1]
        self.assertEqual("archive", phase)
        self.assertIn("outcome: abandoned\n", text)
        self.assertEqual(1, [e["kind"] for e in store.list_events()[0]].count("archive"))

    def test_a_move_that_did_not_land_left_no_outcome_and_says_none(self):
        store = self.store()
        with mock.patch.object(store, "_land", side_effect=refusal("sp-pg-unanswered")), \
                self.assertRaises(BackendRefusal) as caught:
            self.promote(store)
        self.assertNotIn("outcomeWritten", caught.exception.err)
        self.assertEqual(("plans", DOCUMENT), store.docs[1])

    def test_where_a_write_waits_for_a_sync_the_outcome_stays_and_is_said(self):
        for code, said in ((UNANSWERED[0], "whether the spec moved is not known"), ("sp-git-push-failed",
                                                                                    "the spec did not move")):
            store = self.store()
            store.commits_at_once = False
            with self.subTest(code), mock.patch.object(store, "move_spec", side_effect=refusal(code)), \
                    self.assertRaises(BackendRefusal) as caught:
                self.promote(store)
            self.assertTrue(caught.exception.err["outcomeWritten"])
            self.assertIn(said, caught.exception.err["message"])
            self.assertIn("outcome: abandoned\n", store.docs[1][1])


if __name__ == "__main__":
    unittest.main()
