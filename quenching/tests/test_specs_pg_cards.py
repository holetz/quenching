"""The card of a spec on a Postgres store: written after the transaction by the process that wrote, only
for the card the spec records as its own, and never undoing the write. The real `cq` over a fake `gh`."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import _fake_gh
from _pg_repo import PgRepo
from _tools import fake_tool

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
