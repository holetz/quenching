"""What waits for each person (spec 2802): the rule, the grouping and the minutes."""
from __future__ import annotations

import io
import json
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

    def test_a_finding_waits_for_who_answers_for_its_spec_while_that_is_open(self):
        infos = {"1": spec({"owner": "bia"}), "2": spec({"owner": "bia"}, phase="archive")}

        def row(ident, source, state="waiting", overdue=False):
            return {"id": ident, "severity": "high", "theme": None, "about": None,
                    "source": {"stage": "review", "spec": source, "commit": None, "key": None},
                    "status": {"state": state, "at": "2026-11-02T10:00:00Z"}, "from": state,
                    "ageDays": 40, "overdue": overdue, "settle": False, "next": "cq",
                    "reported": {"title": "## Do it", "effect": "e", "recommendation": "r",
                                 "question": {"text": "Which?", "options": ["a", "b"]}}}
        rows = [row("f1", 1), row("f2", 2), row("f3", None, "open", True), row("f4", 1, "open"),
                row("f5", 9, "repair", True)]
        found = waiting.entries(infos, [], cfg(), findings=rows)
        self.assertEqual([("f1", ["bia"]), ("f2", []), ("f3", []), ("f5", [])],
                         [(e["finding"], e["people"]) for e in found])
        self.assertNotIn("Do it", str([{**e, "reported": 0} for e in found]))
        self.assertEqual({"title", "recommendation", "question"}, set(found[0]["reported"]))
        by = {g["person"]: g for g in waiting.groups(found, cfg())}
        self.assertEqual((0, None, 0), tuple(by["bia"][k] for k in ("specs", "minutes", "noBasis")))
        self.assertEqual(3, len(by[None]["items"]))

    def test_no_directory_is_one_group_and_no_address_leaves(self):
        address = "x@" + "example.com"
        infos = {"1": spec({"owner": address}, stage="ready"), "2": spec(blocked=True)}
        found = waiting.groups(waiting.entries(infos, [note("n1", "1", text=f"fale com {address}")],
                                               cfg([])), cfg([]))
        self.assertEqual([(None, waiting.UNASSIGNED, 2)],
                         [(g["person"], g["name"], g["specs"]) for g in found])
        self.assertNotIn(address, str(found))

    def test_a_persons_reply_closes_a_question_and_an_abandoned_spec_keeps_the_other(self):
        notes = [note("n1", "1"), note("n2", "1", "risk", replyTo="n1", agent=False),
                 note("n3", "2")]
        infos = {"1": spec(), "2": spec({"outcome": "abandoned"}, phase="archive")}
        self.assertEqual([("2", "n3")], [(e["spec"], e["note"]) for e in
                                         waiting.entries(infos, notes, cfg())])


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

    def test_an_abandoned_spec_counts_the_same_in_waiting_notes_and_context(self):
        stream = "## Problem\n\np\n\n## Outcome\n\ndropped\n"
        with mock.patch("sys.stdin", io.StringIO(stream)):
            one = str(self.cli("new", "um")[1]["id"])
        for argv in (("note", one, "qual?", "--subject", "question"),
                     ("promote", one, "--to", "archive", "--outcome", "abandoned")):
            code, said = self.cli(*argv)
            self.assertEqual(0, code, (argv, said))
        listed = sum(len(g["items"]) for g in self.cli("waiting")[1]["groups"])
        opened = len(self.cli("notes", "--open")[1]["notes"])
        counted = self.cli("context")[1]["news"]["open"]
        self.assertEqual((1, 1, 1), (listed, opened, counted))


class Revoked(unittest.TestCase):
    def test_a_revoked_spec_waits_for_approval_and_says_why(self):
        info = {"id": 1, "stage": "ready", "text": "", "tasks": [],
                "frontmatter": {"revoked": {"date": "2027-01-10", "reason": "o desenho mudou"}}}
        self.assertEqual([("approval", "ready and not approved: the approval was revoked on "
                                       "2027-01-10: o desenho mudou", {})], waiting.spec_waits(info))
        info["frontmatter"]["approved"] = {"date": "2027-01-11", "by": "human"}
        self.assertEqual([], waiting.spec_waits(info))


class TheDirectory(okrs.VerbFixture):
    """The verb against a store that declares people."""

    def setUp(self):
        super().setUp()
        self.path = self._repo("d", {"people": PEOPLE})

    def new(self, *argv):
        with mock.patch("sys.stdin", io.StringIO("")):
            return str(self.cli(*argv)[1]["id"])

    def test_owner_then_every_assignee_and_the_role_that_approves(self):
        owned, shared = self.new("new", "dono"), self.new("new", "juntos")
        for argv in (["owner", owned, "bia"], ["assignees", owned, "caio"],
                     ["assignees", shared, "bia,caio"],
                     ["note", owned, "qual?", "--subject", "question"],
                     ["note", shared, "qual?", "--subject", "question"]):
            code, said = self.cli(*argv)
            self.assertEqual(0, code, (argv, said))
        code, got = self.cli("waiting")
        self.assertEqual(0, code, got)
        held = {g["person"]: sorted(str(i["spec"]) for i in g["items"]) for g in got["groups"]}
        self.assertEqual({"bia": sorted([owned, shared]), "caio": [shared]}, held)
        code, got = self.cli("waiting", "--person", "caio")
        self.assertEqual((0, ["caio"], 1), (code, [g["person"] for g in got["groups"]],
                                            got["groups"][0]["specs"]))
        ready = {"1": spec({"owner": "bia"}, stage="ready")}
        self.assertEqual(["ana"], [g["person"] for g in waiting.groups(
            waiting.entries(ready, [], cfg()), cfg())])


class Contract(unittest.TestCase):
    def test_the_row_of_a_scope_describes_its_effort(self):
        schema = json.loads((pathlib.Path(__file__).resolve().parents[1]
                             / "assets" / "specs" / "management" / "v1" / "schema.json").read_text("utf-8"))
        effort = schema["$defs"]["specRow"]["properties"]["effort"]
        self.assertEqual({"agent", "human"}, set(effort["properties"]))
        self.assertEqual("1.30.0", schema["x-version"])


if __name__ == "__main__":
    unittest.main()
