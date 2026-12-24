"""An open block (`- blocked:` in `## Discoveries`, spec 2913): what it holds and what closes it,
over a temporary git store."""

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
                           ("- blocked: a\n- unblocked: b\n- blocked: c", "c"),
                           ("- sweep-blocked: a", None),
                           ("- the worker wrote `- blocked: a`", None),
                           ("  - blocked: a", None),
                           ("```\n- blocked: a\n```", None)):
            self.assertEqual(want, self.open_block(info(body)), body)

    def test_an_archived_spec_is_never_blocked(self):
        self.assertIsNone(self.open_block(info("- blocked: a", "archive")))


class Verbs(steps_test.VerbFixture):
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

    def test_a_task_checked_after_it_closes_it(self):
        with mock.patch("sys.stdin", io.StringIO("- [ ] 1.1 do it\n      files: a.py\n")):
            self.assertEqual(0, self.cli("section", self.story, "Tasks", "--write")[0])
        self.block()
        said = self.fresh("next", "--spec", self.story)[1]
        self.assertEqual("write_section", said["action"], said)     # not ready: still composed
        self.assertEqual(WHY, said["openBlock"])
        self.assertEqual(0, self.cli("task", "--spec", self.story, "--check", "1.1")[0])
        self.assertNotIn("openBlock", self.fresh("status", "--spec", self.story)[1])
        self.assertIn("unblocked: task 1.1", self.fresh("section", self.story, "Discoveries")[1]
                      ["sections"][0]["body"])

    def test_a_human_step_already_listing_it_is_not_listed_twice(self):
        self.block()
        self.step("access", "--name", "Grant the access", "--add", self.story)
        self.assertEqual(["step"], [i["kind"] for i in self.waiting()])


if __name__ == "__main__":
    unittest.main()
