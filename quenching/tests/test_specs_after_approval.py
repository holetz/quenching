"""A decision added after the approval: `status` names it and says whether an agent wrote it
(spec 3179), and the build and the verifier are told to show it."""
from __future__ import annotations

import io
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import _ready
import test_specs_steps as steps_test
from quenching.specs import contract, forecast, store_loan
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend

ROOT = pathlib.Path(__file__).resolve().parents[2]


class AfterApproval(steps_test.VerbFixture):
    """Over a temporary git store, so the feed exists."""

    def setUp(self):
        super().setUp()
        self.one = self.spec("um")
        with mock.patch("sys.stdin", io.StringIO(_ready.markdown(Design="The design."))):
            self.assertEqual(0, self.cli("section", self.one, ",".join(_ready.headings()),
                                         "--write")[0])
        self.cli("discover", self.one, "decision: settled before the approval")

    def write(self, heading: str, body: str) -> None:
        with mock.patch("sys.stdin", io.StringIO(body)):
            self.assertEqual(0, self.cli("section", self.one, heading, "--write")[0])

    def approve(self) -> None:
        code, said = self.cli("record", self.one, "approved", "--by", "human-in-context")
        self.assertEqual(0, code, said)

    def status(self) -> dict:
        code, said = self.fresh("status", self.one, "--contract", "management/v1")
        self.assertEqual((0, []), (code, contract.validate(said, "specStatus")), said)
        return said

    def test_with_nothing_added_there_is_no_key(self):
        self.assertNotIn("afterApproval", self.status())     # not approved
        self.approve()
        self.assertNotIn("afterApproval", self.status())

    def test_a_decision_of_the_same_day_is_counted_and_by_says_an_agent_wrote_it(self):
        self.approve()
        with mock.patch.dict(os.environ, steps_test.AGENT):
            self.assertEqual(0, self.cli("discover", self.one, "decision: B is now in scope")[0])
        self.cli("discover", self.one, "decision: A is dropped")
        added = self.status()["afterApproval"]
        self.assertEqual(2, added["count"])
        self.assertEqual([("B is now in scope", True), ("A is dropped", False)],
                         [(d["text"], d["by"]["agent"]) for d in added["decisions"]])
        self.assertTrue(all(len(d["date"]) == 10 for d in added["decisions"]), added)

    def test_the_writer_of_the_directory_is_named(self):
        pathlib.Path(self.path, ".agents").mkdir(exist_ok=True)
        pathlib.Path(self.path, ".agents", "quenching.json").write_text(json.dumps(
            {"specs": {"people": [{"id": "ana", "name": "Ana Souza", "handles": {}}]}}))
        self.approve()
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.cli("discover", self.one, "decision: B is now in scope")
        self.assertEqual({"agent": False, "person": "ana"},
                         self.status()["afterApproval"]["decisions"][0]["by"])

    def test_a_write_that_only_moves_or_keeps_a_decision_adds_nothing(self):
        self.approve()
        held = GitBackend(self.path).read_spec(int(self.one))[0]["sections"]["Design"]["body"]
        self.write("Design", "A rewritten design.\n\n" + held.strip() + "\n")
        self.assertNotIn("afterApproval", self.status())


    def lent(self) -> dict | None:
        """`status` over the portal's loan, a reader that lives on."""
        code, said = store_loan.verb(self.path, ["status", self.one])
        self.assertEqual(0, code, said)
        return said.get("afterApproval")

    def test_a_reader_that_lives_on_parses_the_feed_once_and_sees_a_new_write_at_once(self):
        self.approve()
        self.cli("discover", self.one, "decision: B is now in scope")
        self.addCleanup(store_loan._ANSWERS.clear)
        read, whole = GitBackend.list_events, []

        def counted(backend, since=None, until=None):
            whole.append(since)
            return read(backend, since, until)

        with mock.patch.object(GitBackend, "list_events", counted):
            first = self.lent()
            store_loan._ANSWERS.clear()
            self.assertEqual(first, self.lent())
            self.assertEqual([None], whole)
            self.assertEqual(self.status()["afterApproval"], first)       # a single run agrees
            self.cli("discover", self.one, "decision: A is dropped")
            self.assertEqual(2, self.lent()["count"])

    def test_a_refused_read_of_the_whole_feed_still_answers_from_the_asked_days(self):
        self.approve()
        self.cli("discover", self.one, "decision: B is now in scope")
        self.addCleanup(store_loan._ANSWERS.clear)
        store_loan._ANSWERS.clear()
        refused = BackendRefusal({"code": "sp-git-failed", "message": "an old day", "exit": 2})
        with mock.patch.object(forecast, "feed_events", side_effect=refused):
            self.assertEqual(1, self.lent()["count"])


class WhoBuildsAndReviews(unittest.TestCase):
    def test_the_build_and_the_verifier_read_the_additions_and_say_an_agent_wrote_one(self):
        for path in ("quenching/skills/quenching-specs/references/specs-execute/step-2-tree-isolation-state.md",
                     "quenching/agents/spec-verifier.md"):
            text = (ROOT / path).read_text(encoding="utf-8")
            for said in ("afterApproval", "added after the approval", "by.agent", "written by an agent"):
                self.assertIn(said, " ".join(text.split()), f"{path}: {said}")


if __name__ == "__main__":
    unittest.main()
