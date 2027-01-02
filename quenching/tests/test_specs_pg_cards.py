"""The card of a spec on a Postgres store: written after the transaction by the process that wrote, only
for the card the spec records as its own, and never undoing the write. The real `cq` over a fake `gh`."""
from __future__ import annotations

import json
import os
import re
import unittest
from unittest import mock

import _paths  # noqa: F401
import _fake_gh
from _pg_repo import PgRepo, forget
from _tools import fake_tool

from quenching.specs.backends import open_backend
from quenching.specs.cards import AzureCard, GitHubCard, render_card_body

BODIES = {"Problem": "The greeting is missing.", "Proposal": "Q.", "Out of Scope": "O.", "Impact": "I.",
          "Validation": "`true`", "Design": "D.", "Alternatives Considered": "None.", "Open Decisions": "None.",
          "Risks": "None.", "Tasks": "- [ ] 1.1 Work\n      files: a.txt\n      verify: true"}


class Cards(PgRepo):
    def setUp(self):
        super().setUp()
        self.state = self.top / "github.json"
        self.state.write_text(json.dumps(_fake_gh.new_state()), encoding="utf-8")
        tests = os.path.dirname(os.path.abspath(__file__))
        fake_tool(self.top / "bin", "gh", "import sys\n"
                  f"sys.path.insert(0, {tests!r})\nimport _fake_gh\n"
                  "given = sys.stdin.read() if '--input' in sys.argv else ''\n"
                  f"code, out, err = _fake_gh.run({str(self.state)!r}, sys.argv[1:], given)\n"
                  "sys.stdout.write(out)\nsys.stderr.write(err)\nsys.exit(code)\n")
        env = mock.patch.dict(os.environ, {"PATH": str(self.top / "bin") + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        self.card("github")

    def card(self, provider: str) -> None:
        document = self.declaration()
        document["specs"]["card"] = provider
        self.declare(document)

    def issues(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))["issues"]

    def calls(self) -> list[str]:
        return [kind for kind in json.loads(self.state.read_text(encoding="utf-8"))["log"]
                if kind in _fake_gh.WRITES]

    def fault(self, kind: str) -> None:
        held = json.loads(self.state.read_text(encoding="utf-8"))
        held["faults"] = {kind: "gh: HTTP 403 refused"}
        self.state.write_text(json.dumps(held), encoding="utf-8")

    def spec(self, title: str = "Greet") -> int:
        return self.ok("specs", "new", title, "--complexity", "low")["id"]

    def test_a_new_spec_gets_a_card_that_says_how_to_read_it(self):
        spec = self.spec()
        (number, issue), = self.issues().items()
        self.assertNotEqual(str(spec), number)
        self.assertIn(f"`cq specs show {spec}`", issue["body"])
        self.assertNotIn("/blob/", issue["body"])
        self.assertNotIn("branch `quenching`", issue["body"])
        self.assertEqual({"number": int(number), "provider": "github"}, self.ok("specs", "status", str(spec))["item"])

    def test_a_transition_updates_the_card_and_a_plain_edit_does_not(self):
        spec = str(self.spec())
        before = self.calls()
        self.ok("specs", "section", spec, "Problem", "--write", stdin="Other words.\n")
        stage = self.calls()
        self.assertEqual(before, [kind for kind in stage if kind == "create"])
        for heading, body in BODIES.items():
            self.ok("specs", "section", spec, heading, "--write", stdin=body + "\n")
        self.ok("specs", "section", spec, "Problem", "--write", stdin="Words again.\n")
        written = self.calls()
        self.ok("specs", "section", spec, "Problem", "--write", stdin="And again.\n")
        self.assertEqual(written, self.calls())
        self.ok("specs", "record", spec, "approved", "--set", "by=orchestrator-forced", "--set", "date=2027-01-01")
        self.assertEqual(written + ["update"], self.calls())
        (issue,) = self.issues().values()
        self.assertIn("stage approved", issue["body"])

    def test_a_card_that_fails_is_said_beside_the_write_that_stands(self):
        spec = str(self.spec())
        self.fault("update")
        code, said = self.cq("specs", "tags", spec, "front:specs")
        self.assertEqual(0, code, said)
        self.assertEqual(["sp-card-failed"], [f["code"] for f in said["cardFailures"]], said)
        self.assertIn("front:specs", self.ok("specs", "status", spec)["tags"])
        done = self.raw("specs", "record", spec, "priority", "--set", "complexity=high")
        self.assertEqual(0, done.returncode, done.stderr)
        self.fault("create")
        code, said = self.cq("specs", "new", "Another")
        self.assertEqual(0, code, said)
        self.assertEqual(["sp-card-failed"], [f["code"] for f in said["cardFailures"]], said)
        self.assertIsNone(self.ok("specs", "status", str(said["id"]))["item"], "a card was recorded")

    def test_a_spec_with_no_card_of_its_own_writes_no_issue(self):
        self.card("none")
        spec = self.spec()
        held = json.loads(self.state.read_text(encoding="utf-8"))
        _fake_gh.add_issue(held, spec, "Somebody else's", "Not ours.")
        self.state.write_text(json.dumps(held), encoding="utf-8")
        self.card("github")
        self.ok("specs", "tags", str(spec), "front:specs")
        self.assertEqual([], self.calls())
        self.assertEqual("Somebody else's", self.issues()[str(spec)]["title"])

    def test_an_adopted_item_becomes_the_card(self):
        held = json.loads(self.state.read_text(encoding="utf-8"))
        _fake_gh.add_issue(held, 7, "A bug", "It breaks.")
        self.state.write_text(json.dumps(held), encoding="utf-8")
        said = self.ok("specs", "new", "Fix it", "--card", "7")
        self.assertIn(f"`cq specs show {said['id']}`", self.issues()["7"]["body"])
        self.assertEqual(7, self.ok("specs", "status", str(said["id"]))["item"]["number"])

    def point_at(self, spec: str, number: int) -> None:
        """Write the card number of `spec`, as whoever writes the database can."""
        forget()
        open_backend(self.root)[0].write_spec_now(int(spec), lambda info: re.sub(
            r"(card:[^\n]*?number:\s*)['\"]?\d+['\"]?", rf"\g<1>{number}", info["text"]))
        forget()

    def test_an_item_that_is_not_a_card_is_never_rewritten(self):
        spec = str(self.spec())
        held = json.loads(self.state.read_text(encoding="utf-8"))
        _fake_gh.add_issue(held, 7, "A bug", "It breaks. <!-- quenching-card -->")
        self.state.write_text(json.dumps(held), encoding="utf-8")
        self.point_at(spec, 7)
        self.assertEqual(7, self.ok("specs", "status", spec)["item"]["number"])
        before = self.calls()
        code, said = self.cq("specs", "tags", spec, "front:specs")
        self.assertEqual(0, code, said)
        self.assertEqual(before, self.calls())
        self.assertEqual("A bug", self.issues()["7"]["title"])
        (failure,) = said["cardFailures"]
        self.assertEqual("sp-card-not-a-card", failure["cause"], said)
        self.assertIn("#7", failure["message"])

    def test_the_mark_is_read_as_each_tracker_gives_the_body_back(self):
        state = {"id": 1, "title": "T", "summary": "", "total": 0, "checked": 0, "phase": "plans",
                 "stage": "captured"}
        html = render_card_body(state, None, "here", fmt="html", in_database=True)
        for body, said in ((html, True), ("<div>A bug quoting quenching-card</div>", False), ("", False)):
            client = AzureCard("o", "p", ".")
            client._az = lambda *argv, body=body: {"fields": {"System.Description": body, "System.Title": "T"}}
            self.assertEqual(said, client.marked(1), body)
        for body, said in ((render_card_body(state, None, "here"), True), ("It breaks.", False)):
            client = GitHubCard("o/r", ".")
            client.read = lambda number, body=body: {"body": body}
            self.assertEqual(said, client.marked(1), body)

    def test_a_failed_adoption_and_the_refusal_after_it_name_the_mark_that_mends_it(self):
        held = json.loads(self.state.read_text(encoding="utf-8"))
        _fake_gh.add_issue(held, 7, "A bug", "It breaks.")
        self.state.write_text(json.dumps(held), encoding="utf-8")
        before = held["issues"]["7"]
        way = "write `<!-- quenching-card -->` as the very first thing of the body of issue #7"
        self.fault("update")
        code, said = self.cq("specs", "new", "Fix it", "--card", "7")
        (failure,) = said["cardFailures"]
        self.assertIn(way, failure["message"])
        spec = str(said["id"])
        held = json.loads(self.state.read_text(encoding="utf-8"))
        held["faults"], held["issues"]["7"] = {}, before      # the fake applies a write it then refuses
        self.state.write_text(json.dumps(held), encoding="utf-8")
        (failure,) = self.cq("specs", "tags", spec, "front:specs")[1]["cardFailures"]
        self.assertEqual("sp-card-not-a-card", failure["cause"])
        self.assertIn(way, failure["message"])
        held = json.loads(self.state.read_text(encoding="utf-8"))
        held["issues"]["7"]["body"] = "<!-- quenching-card -->\n" + held["issues"]["7"]["body"]
        self.state.write_text(json.dumps(held), encoding="utf-8")
        self.ok("specs", "tags", spec, "front:plugin")
        self.assertIn(f"`cq specs show {spec}`", self.issues()["7"]["body"])
        azure = AzureCard("o", "p", ".")
        self.assertIn("`<div>quenching-card</div>`", azure.mark_way(7))
        azure._az = lambda *argv: {"fields": {"System.Description": "<div>quenching-card</div><p>It breaks.</p>"}}
        self.assertTrue(azure.marked(7))

    def test_a_composite_moves_with_the_member_its_tasks_list(self):
        member, epic = self.spec("Member"), self.ok("specs", "new", "Whole", "--level", "epic")["id"]
        self.ok("specs", "section", str(epic), "Tasks", "--write",
                stdin=f"- [ ] A Member — spec: {member}\n")
        number = self.ok("specs", "status", str(epic))["item"]["number"]
        before = self.issues()[str(number)]["body"]
        self.assertNotIn(f"spec {member} —", before, "a list of members alone moves no card, as on git")
        for heading, body in BODIES.items():
            self.ok("specs", "section", str(member), heading, "--write", stdin=body + "\n")
        self.ok("specs", "record", str(member), "approved", "--set", "by=orchestrator-forced",
                "--set", "date=2027-01-01")
        after = self.issues()[str(number)]["body"]
        self.assertIn(f"spec {member} —", after)

if __name__ == "__main__":
    unittest.main()
