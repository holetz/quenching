"""One merge that names several specs (spec 3330): each of them waits for what that merge brought.

The message is the one Azure DevOps wrote on a public repository, `EU-ECDC/episomer` b98de13b3f, with
only the ids changed: the line comes twice."""
from __future__ import annotations

import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.workref import named_specs
from quenching.git import carried
from quenching.git.inventory import identify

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


if __name__ == "__main__":
    unittest.main()
