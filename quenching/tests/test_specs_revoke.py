"""An approval revoked before the build starts (spec 3200): the record, the refusals, the race with
the build and what the readers answer afterwards. Over a temporary git store."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_steps as steps_test
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend

ROOT = pathlib.Path(__file__).resolve().parents[2]
REASON = "o desenho mudou depois da conversa"


class RevokeFixture(steps_test.VerbFixture):
    def setUp(self):
        super().setUp()
        self.one = self.spec("um")

    def approve(self, by: str = "human", root=None) -> None:
        code, said = self.cli("record", self.one, "approved", "--set", f"by={by}", root=root)
        self.assertEqual(0, code, said)

    def revoke(self, reason: str = REASON, *argv, root=None):
        return self.cli("record", self.one, "approved", "--revoke", reason, *argv, root=root)

    def document(self, root=None) -> str:
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        info, err = GitBackend(root or self.path).read_spec(int(self.one))
        self.assertFalse(err, err)
        return info["text"]

    def record(self, name: str):
        return self.fresh("record", self.one, name)[1].get("value")

    def assert_refused(self, code: str, result) -> dict:
        status, said = result
        self.assertEqual((2, code), (status, said.get("code")), said)
        return said

    def people(self, *rows: dict) -> None:
        pathlib.Path(self.path, ".agents").mkdir(exist_ok=True)
        pathlib.Path(self.path, ".agents", "quenching.json").write_text(
            json.dumps({"specs": {"people": list(rows)}}))


class TheRevocation(RevokeFixture):
    def test_it_removes_the_approval_keeps_who_and_why_and_adds_one_line(self):
        self.people({"id": "ana", "name": "Ana Souza", "handles": {}, "roles": ["po"]})
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.approve("human-in-context")
            code, said = self.revoke()
        today = datetime.date.today().isoformat()
        held = {"date": today, "by": "human", "person": "ana", "reason": REASON,
                "approvedDate": today, "approvedBy": "human-in-context"}
        self.assertEqual((0, held), (code, said["value"]), said)
        self.assertIsNone(self.record("approved"))
        self.assertEqual(held, self.record("revoked"))
        self.assertIn(f"- approval revoked: {today} by ana — {REASON}", self.document())

    def test_the_feed_keeps_both_events(self):
        self.approve()
        self.assertEqual(0, self.revoke()[0])
        rows = self.fresh("activity", "--spec", self.one)[1]["events"]
        written = [e["fields"] for e in rows if e["kind"] == "record"]
        self.assertEqual([["approved"], ["approved", "revoked"]], written, rows)

    def test_a_second_cycle_keeps_both_lines_and_the_last_record(self):
        self.approve()
        self.assertEqual(0, self.revoke("primeira vez: {a}, \"b\" # c")[0])
        self.approve()
        self.assertEqual(0, self.revoke("segunda vez")[0])
        text = self.document()
        self.assertEqual(2, text.count("- approval revoked: "), text)
        self.assertEqual("segunda vez", self.record("revoked")["reason"])

    def test_it_is_refused_writing_nothing(self):
        self.assert_refused("sp-revoke-not-approved", self.revoke())
        self.approve()
        before = self.document()
        for reason in ("", "  ", "duas\nlinhas", "avise fulano@exemplo.co", "x" * 201):
            self.assert_refused("sp-revoke-reason", self.revoke(reason))
        for by in ("session", "orchestrator-forced"):
            self.assert_refused("sp-revoke-by", self.revoke(REASON, "--set", f"by={by}"))
        self.assert_refused("sp-revoke-by", self.revoke(REASON, "--set", "date=2020-01-01"))
        self.assert_refused("sp-revoke-flags", self.revoke(REASON, "--supersede", "outra"))
        self.assert_refused("sp-revoke-not-approval", self.cli("record", self.one, "branch",
                                                              "--revoke", REASON))
        self.assertEqual(before, self.document())

    def test_an_agent_revokes_only_with_the_persons_yes(self):
        self.approve()
        before = self.document()
        said = self.assert_refused("sp-approved-agent-human",
                                   self.agent("record", self.one, "approved", "--revoke", REASON))
        self.assertIn("human-in-context", said["message"])
        self.assertEqual(before, self.document())
        code, said = self.agent("record", self.one, "approved", "--revoke", REASON,
                                "--by", "human-in-context")
        self.assertEqual((0, "human-in-context"), (code, said["value"]["by"]), said)

    def test_a_role_that_may_not_approve_may_not_revoke(self):
        self.approve()
        self.people({"id": "bia", "name": "Bia Lima", "handles": {}, "roles": ["dev"]})
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "bia"}):
            before = self.document()
            self.assert_refused("sp-role-forbidden", self.revoke())
            self.assertEqual(before, self.document())

    def test_the_revoked_record_has_no_other_writer(self):
        self.approve()
        for argv in (["--set", "reason=outro"], ["--revoke", "outro"]):
            self.assert_refused("sp-record-not-writable",
                                self.cli("record", self.one, "revoked", *argv))


if __name__ == "__main__":
    unittest.main()
