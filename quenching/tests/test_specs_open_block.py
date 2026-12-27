"""An open block (`- blocked:` in `## Discoveries`, spec 2913): what it holds and what closes it,
over a temporary git store."""

import contextlib
import io
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_steps as steps_test
from quenching.specs.commands.cli import main
from quenching.specs.parse import derive_info

WHY = "the request would delete the production database; a person must decide"


def info(discoveries: str, phase: str = "plans") -> dict:
    return derive_info({"id": 1, "phase": phase},
                       f"---\ntitle: t\ndate: 2027-01-01\n---\n\n## Discoveries\n\n{discoveries}\n")


class Rule(unittest.TestCase):
    def setUp(self):
        from quenching.specs.parse.epics import open_block
        self.open_block = open_block

    def test_the_last_line_decides_and_a_quoted_one_holds_nothing(self):
        for body, want in (("- blocked: a", "a"),
                           ("- blocked: a\n- unblocked: b", None),
                           ("- blocked: a\n- unblocked:", "a"),
                           ("- blocked: a\n- unblocked:   ", "a"),
                           ("- blocked: a\n- unblocked: b\n- blocked: c", "c"),
                           ("- sweep-blocked: a", None),
                           ("- the worker wrote `- blocked: a`", None),
                           ("  - blocked: a", None),
                           ("```\n- blocked: a\n```", None)):
            self.assertEqual(want, self.open_block(info(body)), body)

    def test_an_archived_spec_is_never_blocked(self):
        self.assertIsNone(self.open_block(info("- blocked: a", "archive")))


class Fixture(steps_test.VerbFixture):
    def setUp(self):
        super().setUp()
        self.epic, self.story = self.spec("epico"), self.spec("historia")
        for argv in (["level", self.epic, "epic"], ["link", "add", self.epic, self.story]):
            self.assertEqual(0, self.cli(*argv)[0], argv)

    def block(self):
        self.assertEqual(0, self.cli("discover", self.story, f"blocked: {WHY}")[0])

    def waiting(self) -> list[dict]:
        return [i for g in self.fresh("waiting")[1]["groups"] for i in g["items"]]

    def run_set(self) -> dict:
        return self.fresh("next", "--epic", self.epic, "--autonomous")[1]

class Verbs(Fixture):
    def test_it_waits_for_a_person_and_leaves_the_run_until_answered(self):
        self.block()
        (item,) = self.waiting()
        self.assertEqual((self.story, "blocked"), (str(item["spec"]), item["kind"]), item)
        self.assertIn(WHY, item["reason"])
        self.assertIn("unblocked:", item["reason"])
        said = self.fresh("status", "--spec", self.story)[1]
        self.assertEqual(WHY, said["openBlock"]["reason"], said)
        self.assertIn("unblocked:", said["openBlock"]["close"])
        got = self.run_set()
        self.assertEqual([], got["order"], got)
        (row,) = got["leftOut"]
        self.assertEqual("blocked", row["reason"], row)
        self.assertIn(WHY, row["why"])
        self.assertEqual("blocked", self.fresh("next", "--spec", self.epic)[1]["action"])
        front = self.fresh("next", "--front")[1]
        self.assertNotEqual(self.story, str(front["top"]), front)

        self.assertEqual(0, self.cli("discover", self.story, "unblocked: keep the data")[0])
        self.assertEqual([], [i for i in self.waiting() if i["kind"] == "blocked"])
        self.assertNotIn("openBlock", self.fresh("status", "--spec", self.story)[1])
        self.assertEqual([self.story], [str(i) for i in self.run_set()["order"]])

    def test_checking_a_task_answers_nothing_and_says_the_block_still_holds(self):
        tasks = "- [ ] 1.1 do it\n      files: a.py\n- [ ] 1.2 more\n      files: b.py\n"
        with mock.patch("sys.stdin", io.StringIO(tasks)):
            self.assertEqual(0, self.cli("section", self.story, "Tasks", "--write")[0])
        self.block()
        said = self.fresh("next", "--spec", self.story)[1]
        self.assertEqual("write_section", said["action"], said)     # not ready: still composed
        self.assertEqual(WHY, said["openBlock"])
        for _ in ("first", "again"):
            code, said = self.cli("task", "--spec", self.story, "--check", "1.1")
            self.assertEqual(0, code, said)
            (warning,) = [w for w in said["warnings"] if w["code"] == "sp-open-block"]
            self.assertIn(WHY, warning["message"])
            self.assertIn("unblocked:", warning["remedy"])
        self.assertEqual(WHY, self.fresh("status", "--spec", self.story)[1]["openBlock"]["reason"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--root", self.path, "task", "--spec", self.story, "--check", "1.2"])
        self.assertIn("unblocked:", out.getvalue())

    def test_an_answer_with_no_text_is_refused_with_the_form_to_use(self):
        self.block()
        for text in ("unblocked:", "unblocked:   "):
            code, said = self.cli("discover", self.story, text)
            self.assertEqual((2, "sp-discover-unblock-empty"), (code, said["code"]), said)
            self.assertIn("unblocked: <what was decided>", said["message"])
        self.assertIn("openBlock", self.fresh("status", "--spec", self.story)[1])

    def test_a_human_step_never_hides_it(self):
        self.block()
        self.step("access", "--name", "Grant the access", "--add", self.story)
        self.step("budget", "--name", "Approve the budget", "--add", self.epic)
        self.assertEqual(0, self.agent("step-set", "asked", "--name", "Ask", "--add", self.story)[0])
        items = self.waiting()
        (held,) = [i for i in items if i["kind"] == "blocked"]
        self.assertIn(WHY, held["reason"])
        self.assertEqual(3, len([i for i in items if i["kind"] == "step"]), items)

    def test_a_blocked_task_beside_it_does_not_hide_it(self):
        with mock.patch("sys.stdin", io.StringIO("- [!] 1.1 do it — blocked: no vendor\n")):
            self.assertEqual(0, self.cli("section", self.story, "Tasks", "--write")[0])
        self.block()
        (held,) = [i for i in self.waiting() if i["kind"] == "blocked"]
        self.assertIn("no vendor", held["reason"])
        self.assertIn(WHY, held["reason"])

    def test_a_plain_composites_own_block_holds_its_members_too(self):
        holder, member = self.spec("frente"), self.spec("parte")
        self.assertEqual(0, self.cli("link", "add", holder, member)[0])
        self.assertEqual(0, self.cli("discover", holder, f"blocked: {WHY}")[0])
        got = self.fresh("next", "--epic", holder, "--autonomous")[1]
        self.assertEqual([], got["ready"], got)
        self.assertEqual([("blocked", True)],
                         [(r["reason"], WHY in r["why"]) for r in got["leftOut"]], got)

    def test_an_epics_own_block_holds_its_members(self):
        self.assertEqual(0, self.cli("discover", self.epic, f"blocked: {WHY}")[0])
        got = self.run_set()
        self.assertEqual([], got["order"], got)
        (row,) = got["leftOut"]
        self.assertEqual("blocked", row["reason"], row)
        self.assertIn(WHY, row["why"])
        self.assertIn(f"discover {self.epic}", row["why"])
        self.assertEqual(0, self.cli("discover", self.epic, "unblocked: go")[0])
        self.assertEqual([self.story], [str(i) for i in self.run_set()["order"]])

class Inherited(Fixture):
    """Every reading gives the set listings' answer for a story a blocked composite holds (spec 3224)."""

    def setUp(self):
        super().setUp()
        self.feature = self.spec("feature")
        self.assertEqual(0, self.cli("link", "remove", self.epic, self.story)[0])
        for holder, member in ((self.epic, self.feature), (self.feature, self.story)):
            self.assertEqual(0, self.cli("link", "add", holder, member)[0])
        with mock.patch.object(self, "story", self.story):
            for heading in ("Problem", "Proposal", "Out of Scope", "Impact", "Validation", "Design",
                            "Alternatives Considered", "Open Decisions", "Risks"):
                self.write(heading, "- x")
            self.write("Tasks", "- [ ] 1.1 do it\n      files: a.py\n      verify: true\n")

    def write(self, heading: str, body: str):
        with mock.patch("sys.stdin", io.StringIO(body)):
            self.assertEqual(0, self.cli("section", self.story, heading, "--write")[0], heading)

    def readings(self) -> dict:
        front = self.fresh("next", "--front")[1]
        (row,) = [c for c in front["candidates"] if str(c["id"]) == self.story]
        listed = self.fresh("list", "--full")[1]["specs"]
        (listed,) = [r for r in listed if str(r["id"]) == self.story]
        return {
            "front": "openBlock" in row and str(front["top"]) != self.story,
            "next": self.fresh("next", "--spec", self.story)[1]["action"] == "blocked",
            "status": "openBlock" in self.fresh("status", "--spec", self.story)[1],
            "list": "openBlock" in listed,
            "waiting": [i["kind"] for i in self.waiting() if str(i.get("spec")) == self.story] == ["blocked"],
            "status of its feature":
                self.fresh("status", "--spec", self.feature)[1]["composition"]["progress"]["ready"] == 0,
            "status --epic":
                self.fresh("status", "--epic", self.feature)[1]["progress"]["blocked"] == 1,
            "next of its feature":     # not ready, so still `write_section`: the block rides along
                "openBlock" in self.fresh("next", "--spec", self.feature)[1],
        }

    def test_a_blocked_epic_or_feature_holds_the_story_in_every_reading_until_answered(self):
        free = self.readings()
        self.assertEqual({}, {k: v for k, v in free.items() if v}, free)
        for holder in (self.epic, self.feature):
            self.assertEqual(0, self.cli("discover", holder, f"blocked: {WHY}")[0])
            held = self.readings()
            self.assertEqual([], [k for k, v in held.items() if not v], holder)
            said = self.fresh("status", "--spec", self.story)[1]["openBlock"]
            self.assertIn(f"discover {holder}", said["close"])
            self.assertEqual(0, self.cli("discover", holder, "unblocked: go")[0])
        self.assertEqual(free, self.readings())


def archivable(case, ident: str):
    """The sections the archive's gate asks of a spec made by `new`."""
    for heading, body in (("Problem", "x"), ("Outcome", "Delivered.")):
        with mock.patch("sys.stdin", io.StringIO(body)):
            case.assertEqual(0, case.cli("section", ident, heading, "--write")[0])


class Composites(Fixture):
    """A composite's open block holds what it reaches, in the run's scope or not (spec 2927)."""

    def setUp(self):
        super().setUp()
        self.feature, self.a, self.b, self.other = (self.spec(n) for n in ("feature", "um", "dois", "outra"))
        for holder, member in ((self.epic, self.feature), (self.feature, self.a), (self.feature, self.b),
                               (self.other, self.b)):
            self.assertEqual(0, self.cli("link", "add", holder, member)[0])
        self.assertEqual(0, self.cli("milestone-set", "m1", "--name", "Marco")[0])
        for ident in (self.a, self.b):
            self.assertEqual(0, self.cli("milestone", ident, "m1")[0])

    def left(self, *argv) -> dict:
        got = self.fresh("next", *argv, "--autonomous")[1]
        return {str(r["spec"]): r.get("why", "") for r in got["leftOut"] if r["reason"] == "blocked"}

    def hold(self, ident: str):
        self.assertEqual(0, self.cli("discover", ident, f"blocked: {WHY}")[0])

    def test_the_run_of_a_milestone_holds_the_stories_of_a_blocked_composite_outside_it(self):
        for holder in (self.feature, self.epic):
            self.hold(holder)
            held = self.left("--milestone", "m1")
            self.assertEqual({self.a, self.b}, set(held), held)
            self.assertIn(f"discover {holder}", held[self.a])
            self.assertEqual(0, self.cli("discover", holder, "unblocked: go")[0])
        self.assertEqual({}, self.left("--milestone", "m1"))

    def test_one_blocked_composite_of_two_holds_the_story_in_either_run(self):
        self.hold(self.feature)
        self.assertEqual({self.b}, set(self.left("--epic", self.other)))

    def test_a_block_above_a_plain_composite_holds_its_members(self):
        self.hold(self.epic)
        self.assertEqual({self.a, self.b}, set(self.left("--epic", self.feature)))

    def test_an_abandoned_composite_holds_nothing(self):
        self.hold(self.feature)
        archivable(self, self.feature)
        self.assertEqual(0, self.cli("promote", self.feature, "--outcome", "abandoned")[0])
        self.assertEqual({}, self.left("--milestone", "m1"))


class Archiving(Fixture):
    """An open block is not archived away as done (spec 2927)."""

    def setUp(self):
        super().setUp()
        archivable(self, self.story)
        self.block()

    def test_done_is_refused_even_forced_and_status_says_so(self):
        gates = self.fresh("status", "--spec", self.story)[1]["promote"]
        self.assertEqual((False, WHY), (gates["ok"], gates.get("openBlock")), gates)
        for extra in ((), ("--force",), ("--dry-run",)):
            code, said = self.fresh("promote", self.story, "--outcome", "done", *extra)
            self.assertEqual((2, "sp-open-block"), (code, said["code"]), said)
            self.assertIn(f"discover {self.story}", said["message"])
        self.assertEqual(0, self.cli("discover", self.story, "unblocked: go")[0])
        self.assertEqual(0, self.fresh("promote", self.story, "--outcome", "done")[0])

    def test_abandoning_stays_free(self):
        self.assertEqual(0, self.fresh("promote", self.story, "--outcome", "abandoned")[0])


if __name__ == "__main__":
    unittest.main()
