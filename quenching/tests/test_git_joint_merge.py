"""One merge that names several specs (spec 3330): each of them waits for what that merge brought.

The message is the one Azure DevOps wrote on a public repository, `EU-ECDC/episomer` b98de13b3f, with
only the ids changed: the line comes twice."""
from __future__ import annotations

import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.workref import named_specs
from quenching.git import carried
from quenching.git.inventory import _human, build_inventory, identify, named_in
from test_git_inventory import FLOW, SELECTIVE, Flow, git, ids

SUBJECT = "Merged PR 24537: Merged PR 24536: Move pipeline files to dev branch"


def azure(*ids: str) -> str:
    line = "Related work items: " + ", ".join(f"#{i}" for i in ids)
    return f"Merged PR 24536: Move pipeline files to dev branch\n\n\n\n{line}\n\n{line}"


class WhatAMergeNames(unittest.TestCase):
    def test_every_id_of_the_line_once_and_the_branch_first(self):
        body = azure("104", "105", "105", "106")
        self.assertEqual(named_specs(SUBJECT, body), ["104", "105", "106"])
        self.assertEqual(named_specs("Merge pull request #1 from o/plan/106-x", body),
                         ["106", "104", "105"])
        self.assertEqual(named_specs(SUBJECT, ""), [])

    def test_the_owner_is_the_one_of_today(self):
        for body, owner in ((azure("104", "105"), "104"), ("Related work items:\n#104", "104"),
                            ("see Related work items: #104", "104"), ("Related work items:\n\nsee #9", None)):
            with self.subTest(body=body):
                self.assertEqual(identify(SUBJECT, body, []), (owner, owner and "workItem"))

    def test_a_proof_needs_the_line(self):
        self.assertTrue(carried.names(SUBJECT, azure("104", "105"), "105"))
        self.assertFalse(carried.names(SUBJECT, "see Related work items: #104, #105", "105"))


class Joint(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)

    def joint(self, *names: str, branch: str = "users/someone/work", path: str = "joint.txt",
              subject: str = SUBJECT) -> dict:
        return self.flow.spec(branch, {path: "x\n"}, subject=subject, body=azure(*names), task="tweak")


class Rows(Joint):
    def test_the_owner_keeps_the_row_and_says_who_else_waits(self):
        made = self.joint("104", "105", "105", "106")
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["104"])
        self.assertEqual(out["specs"][0]["alsoNames"],
                         [{"id": "105", "merges": [made["merge"]]}, {"id": "106", "merges": [made["merge"]]}])
        self.assertEqual(named_in(out["specs"][0]), ["104", "105", "106"])
        self.assertIn("also named by its merges: #105, #106", _human(out))
        self.flow.copy(made["commit"])
        self.assertEqual(ids(self.flow.inventory()), [])

    def test_only_a_merge_with_something_pending_is_named(self):
        first = self.joint("104", "105")
        self.joint("104", "106", branch="users/someone/more", path="more.txt")
        self.flow.copy(first["commit"])
        self.assertEqual(named_in(self.flow.inventory()["specs"][0]), ["104", "106"])

    def test_the_branch_owns_the_merge_and_the_line_names_the_others(self):
        self.joint("105", "107", branch="plan/107-x", subject="Merge pull request #1 from o/plan/107-x")
        self.assertEqual(named_in(self.flow.inventory()["specs"][0]), ["107", "105"])

    def test_a_doubt_and_a_revert_keep_the_other_waiting(self):
        made = self.joint("104", "105")
        self.flow.hotfix({"h.txt": "h\n"})   # else the copy is the commit itself, same parent and date
        self.flow.copy(made["commit"], trailer=False)
        self.assertEqual([named_in(r) for r in self.flow.inventory()["doubtful"]], [["104", "105"]])
        self.flow.copy(self.joint("108", "109", branch="b2", path="b2.txt")["commit"])
        git(self.flow.repo, "checkout", "-q", "main")
        git(self.flow.repo, "revert", "--no-edit", "HEAD")
        self.flow.push()
        self.assertEqual([named_in(r) for r in self.flow.inventory()["reverted"]], [["108", "109"]])

    def undone(self, promotion: dict) -> dict:
        """The joint merge promoted whole, then its commit reverted on the primary."""
        made = self.joint("104", "105")
        git(self.flow.repo, "checkout", "-q", "main")
        git(self.flow.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        git(self.flow.repo, "revert", "--no-edit", made["commit"])
        self.flow.push()
        return build_inventory(self.flow.repo, promotion, FLOW)

    def test_an_undone_promote_names_the_other_too(self):
        self.assertEqual([named_in(r) for r in self.undone(SELECTIVE)["undone"]], [["104", "105"]])

    def test_merge_mode_answers_as_before(self):
        self.assertEqual([named_in(r) for r in self.undone({})["undone"]], [["104"]])
        self.joint("108", "109", branch="b2", path="b2.txt")
        self.assertNotIn("alsoNames", build_inventory(self.flow.repo, {}, FLOW)["specs"][0])


if __name__ == "__main__":
    unittest.main()
