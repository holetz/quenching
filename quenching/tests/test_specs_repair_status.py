"""The `repair` block of `status`: what the verifier and the flows read of a repair, and nothing read
for a spec that is none. Every finding and spec here is invented."""

import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_repair as repair_test
import test_specs_repair_rules as rules
from test_specs_git_backend import _git_spawns
from quenching.specs import repair as model
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend


class Status(repair_test.Repair):
    def block(self, spec="2"):
        return self.ok("status", spec).get("repair")

    def text(self, change):
        """The stored artifact written by hand, as no verb would."""
        with mock.patch.dict("quenching.specs.commands.artifacts.RESERVED", clear=True):
            _, doc = self.held()
            self.ok("artifact", "write", "2", "--name", model.ARTIFACT, "--from",
                    self.file(change(doc)))
        self.ok("push")

    def test_a_repair_says_its_state_its_cases_and_the_reviewed_commit(self):
        self.opened()
        self.review()
        self.assertEqual({
            "review": "1@9817bd5", "findings": [self.finding], "state": "clean", "round": 0,
            "cases": {self.finding: {"refuse": 2, "pass": 1}},
            "tests": sorted(c["test"] for c in rules.whole(self.finding)["cases"]),
            "reviewed": self.head, "problems": []}, self.block())
        self.assertEqual({"id": 2, "repair.state": "clean"},
                         self.ok("status", "2", "--fields", "repair.state"))

    def test_a_missing_or_unreadable_artifact_is_a_problem(self):
        self.ok("repair-set", "2", "--open", self.finding)
        self.assertIn("no case was written", self.block()["problems"][0])
        self.with_cases()
        self.text(lambda doc: "{")
        block = self.block()
        self.assertIn("cannot be read", block["problems"][0])
        self.assertEqual((None, {self.finding: {"refuse": 0, "pass": 0}}),
                         (block["reviewed"], block["cases"]))

    def test_a_list_that_lacks_a_side_and_a_record_that_differs_are_problems(self):
        self.opened()
        self.review()
        self.text(lambda doc: {**doc, "cases": doc["cases"][:2]})
        said = " ".join(self.block()["problems"])
        self.assertIn(f"{self.finding}: no sibling on the pass side", said)
        self.assertIn("the record says clean", said)

    def test_a_spec_that_is_no_repair_has_no_block_and_reads_no_artifact(self):
        with mock.patch.object(GitBackend, "read_artifact", side_effect=AssertionError):
            self.assertIsNone(self.block("1"))
        # Every read asks git for the heads and none fetches, however long a loaded machine takes between them.
        steady = mock.patch.multiple(git_mod, TIP_MEMO_S=-1, FETCH_TTL_S=float("inf"))
        with steady, _git_spawns() as before:
            self.block("1")
        self.opened()
        with steady, _git_spawns() as after:
            self.block("1")
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
