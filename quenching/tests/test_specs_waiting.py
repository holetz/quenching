"""What waits for each person (spec 2802): the rule, the grouping and the minutes."""
from __future__ import annotations

import io
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_okrs as okrs
from quenching.specs import waiting
from quenching.specs.roles import read_role_policy

PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po"], "handles": {"github": "anagh"}},
          {"id": "bia", "name": "Bia", "roles": ["dev"], "handles": {}},
          {"id": "caio", "name": "Caio", "roles": ["dev"], "handles": {}}]


def cfg(people=PEOPLE) -> dict:
    return {"people": people, "rolePolicy": read_role_policy({})[0],
            "milestones": [{"id": "m1", "owner": "caio"}], "areas": []}


def spec(fm: dict | None = None, stage: str = "designed", blocked: bool = False,
         phase: str = "plans") -> dict:
    tasks = [{"id": "1.1", "blocked": blocked, "reason": "espera a chave"}]
    return {"frontmatter": {"title": "Uma", **(fm or {})}, "stage": stage, "tasks": tasks,
            "phase": phase, "date": "2026-11-01", "text": "", "sections": {}}


def note(ident: str, target: str, subject: str = "question", **extra) -> dict:
    return {"id": ident, "target": {"kind": "spec", "id": target}, "subject": subject,
            "text": "qual?", "at": "2026-11-02T10:00:00Z", "agent": True, **extra}


def attention(minutes: int) -> dict:
    return {"humanEffort": {"decide": minutes, "review": 0, "act": 0, "via": "human"}}


class TheRule(unittest.TestCase):
    def test_who_each_thing_waits_for_and_each_spec_counted_once(self):
        infos = {"1": spec({"owner": "bia", **attention(15)}, stage="ready"),
                 "2": spec({"assignees": "bia, caio"}, blocked=True),
                 "3": spec()}
        found = waiting.groups(waiting.entries(infos, [note("n1", "1"), note("n2", "1", "decision")],
                                               cfg()), cfg())
        by = {g["person"]: g for g in found}
        self.assertEqual(["ana", "bia", "caio"], [g["person"] for g in found])
        self.assertEqual(["approval"], [i["kind"] for i in by["ana"]["items"]])
        self.assertEqual((2, 15, 1), (by["bia"]["specs"], by["bia"]["minutes"], by["bia"]["noBasis"]))
        self.assertEqual({"question", "decision", "blocked"},
                         {i["kind"] for i in by["bia"]["items"]})
        self.assertEqual((1, None, 1), (by["caio"]["specs"], by["caio"]["minutes"],
                                        by["caio"]["noBasis"]))

    def test_no_directory_is_one_group_and_no_address_leaves(self):
        address = "x@" + "example.com"
        infos = {"1": spec({"owner": address}, stage="ready"), "2": spec(blocked=True)}
        found = waiting.groups(waiting.entries(infos, [note("n1", "1", text=f"fale com {address}")],
                                               cfg([])), cfg([]))
        self.assertEqual([(None, waiting.UNASSIGNED, 2)],
                         [(g["person"], g["name"], g["specs"]) for g in found])
        self.assertNotIn(address, str(found))

    def test_a_persons_reply_closes_a_question_and_an_abandoned_spec_waits_for_nobody(self):
        notes = [note("n1", "1"), note("n2", "1", "risk", replyTo="n1", agent=False),
                 note("n3", "2")]
        infos = {"1": spec(), "2": spec({"outcome": "abandoned"}, phase="archive")}
        self.assertEqual([], waiting.entries(infos, notes, cfg()))


class TheVerb(okrs.VerbFixture):
    def test_a_question_waits_until_answered_and_person_narrows(self):
        def new(name):
            with mock.patch("sys.stdin", io.StringIO("")):
                return str(self.cli("new", name)[1]["id"])
        one = new("um")
        code, said = self.cli("note", one, "qual dos dois?", "--subject", "question")
        self.assertEqual(0, code, said)
        code, got = self.cli("waiting")
        self.assertEqual((0, 0, [waiting.UNASSIGNED]),
                         (code, got["people"], [g["name"] for g in got["groups"]]), got)
        self.assertIn("hint", got)
        self.assertEqual(("question", "qual dos dois?"),
                         (got["groups"][0]["items"][0]["kind"],
                          got["groups"][0]["items"][0]["reason"]))
        code, got = self.cli("waiting", "--person", "ana")
        self.assertEqual((2, "sp-unknown-person"), (code, got["code"]))
        failed, grouped = self.mcp("specs_read", "waiting")
        self.assertFalse(failed, grouped)


if __name__ == "__main__":
    unittest.main()
