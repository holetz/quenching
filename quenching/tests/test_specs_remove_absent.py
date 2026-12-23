"""`remove` of an id the spec does not hold is said in the answer; all absent refuses."""
from __future__ import annotations

import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.specs.commands import deps, plan

from test_specs_milestone_scope import Store, run_verb


class RemoveAbsent(Store):
    def setUp(self):
        super().setUp()
        for target in (deps, plan):
            patcher = mock.patch.object(target, "open_backend", return_value=(self.backend, None))
            patcher.start()
            self.addCleanup(patcher.stop)

    def milestone(self, *remove: str, add=None) -> dict:
        return run_verb(plan.cmd_plan_field, self.root, spec="1", field="milestone", value=None,
                        clear=False, add=add, remove=list(remove))

    def depends(self, remove: str) -> dict:
        return run_verb(deps.cmd_depends, self.root, spec="1", add=None, remove=remove)

    def test_milestone_names_the_absent_id_and_removes_the_present_one(self):
        out = self.milestone("near", "nope")
        self.assertEqual((out["ok"], out["milestones"], out["notListed"]), (True, ["far"], ["nope"]))

    def test_milestone_refuses_when_none_is_listed_and_writes_nothing(self):
        before = self.backend.read_specs(["1"])["1"]["text"]
        out = self.milestone("nope", add=["near"])
        self.assertEqual((out["code"], out["given"]), ("sp-not-linked", ["nope"]))
        self.assertEqual(self.backend.read_specs(["1"])["1"]["text"], before)

    def test_depends_names_the_absent_id_and_refuses_when_none_is_there(self):
        self.assertEqual(self.depends("99,98")["code"], "sp-not-linked")
        out = self.depends("2,99")
        self.assertEqual((out["ok"], out["dependsOn"], out["notListed"]), (True, [], ["99"]))


if __name__ == "__main__":
    unittest.main()
