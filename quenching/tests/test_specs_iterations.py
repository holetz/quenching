"""A team's iterations and the store's milestones (spec 753): the read, its issues, the derived
state, the plan of a spec, the verbs that write and read it, the filters, and the native mirror.

`read_iterations`/`read_milestones` never refuse; every state is derived against a given day."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.config import load_config
from quenching.specs.iterations import (azure_iteration_paths, current_iterations,
                                        github_milestone_numbers, iteration_state,
                                        milestone_state, native_iteration_path, native_milestone,
                                        plan_matches, read_iterations, read_milestones,
                                        spec_plan)

CORE = {"id": "core", "name": "Core", "members": []}
DOCS = {"id": "docs", "name": "Docs", "members": []}
S1 = {"id": "s1", "team": "core", "start": "2026-11-16", "end": "2026-11-29",
      "handles": {"azure": "Proj\\Sprint 1"}}
S2 = {"id": "s2", "team": "core", "start": "2026-11-30", "end": "2026-12-13"}
D1 = {"id": "d1", "team": "docs", "start": "2026-11-23", "end": "2026-12-06"}
R1 = {"id": "r1", "name": "Release 1", "due": "2026-12-15", "handles": {"github": 4}}
R0 = {"id": "r0", "due": "2026-11-01", "team": "docs"}
TODAY = "2026-11-29"


def codes(issues: list[dict]) -> list[str]:
    return [i["code"] for i in issues]


def write_repo(tmp: str, specs: dict, backend: str | None = None) -> str:
    os.makedirs(os.path.join(tmp, ".agents"))
    document = {"specs": specs, **({"backend": backend} if backend else {})}
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump(document, fh)
    return tmp


class TheRead(unittest.TestCase):
    def test_clean_lists_read_as_declared(self):
        iterations, issues = read_iterations({"iterations": [S1, S2, D1]}, [CORE, DOCS])
        self.assertEqual([], issues)
        self.assertEqual(["s1", "s2", "d1"], [i["id"] for i in iterations])
        milestones, issues = read_milestones({"milestones": [R1, R0]}, [DOCS])
        self.assertEqual(([], [None, "docs"]), (issues, [m["team"] for m in milestones]))

    def test_nothing_declared_is_empty_and_silent(self):
        self.assertEqual(([], []), read_iterations({}, []))
        self.assertEqual(([], []), read_milestones({}, []))

    def test_malformed_and_duplicate_entries_are_dropped_and_reported(self):
        iterations, issues = read_iterations({"iterations": [S1, {"name": "x"}, "y", S1]},
                                             [CORE])
        self.assertEqual(["s1"], [i["id"] for i in iterations])
        self.assertEqual(["sp-iteration-malformed", "sp-iteration-malformed",
                          "sp-iteration-duplicate-id"], codes(issues))
        self.assertEqual(["sp-milestone-malformed"],
                         codes(read_milestones({"milestones": {}}, [])[1]))
        self.assertEqual(["sp-milestone-duplicate-id"],
                         codes(read_milestones({"milestones": [R1, R1]}, [])[1]))

    def test_an_unknown_team_is_kept_and_reported(self):
        iterations, issues = read_iterations({"iterations": [S1]}, [DOCS])
        self.assertEqual("core", iterations[0]["team"])
        self.assertEqual(["sp-iteration-unknown-team"], codes(issues))
        self.assertEqual(["sp-milestone-unknown-team"],
                         codes(read_milestones({"milestones": [R0]}, [])[1]))

    def test_bad_dates_are_dropped_and_reported(self):
        iterations, issues = read_iterations({"iterations": [
            {**S1, "end": "2026-11-01"}, {**S2, "start": "30/11/2026"}]}, [CORE])
        self.assertEqual(["sp-iteration-bad-dates"] * 2, codes(issues))
        self.assertEqual([(None, None)] * 2, [(i["start"], i["end"]) for i in iterations])
        milestones, issues = read_milestones({"milestones": [{**R1, "due": "2026-02-30"}]}, [])
        self.assertEqual((["sp-milestone-bad-date"], None), (codes(issues), milestones[0]["due"]))

    def test_overlapping_iterations_of_one_team_are_reported(self):
        _, issues = read_iterations({"iterations": [S1, {**S2, "start": "2026-11-29"}, D1]},
                                    [CORE, DOCS])
        self.assertEqual(["sp-iteration-overlap"], codes(issues))
        self.assertEqual(["s1", "s2"], issues[0]["ids"])

    def test_an_unknown_key_survives_because_the_entity_is_open(self):
        iterations, _ = read_iterations({"iterations": [{**S1, "goal": "ship"}]}, [CORE])
        self.assertEqual("ship", iterations[0]["goal"])


class TheConfig(unittest.TestCase):
    def test_the_repository_file_declares_both_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"teams": [CORE], "iterations": [S1, S1],
                                               "milestones": [R1]}))
        self.assertEqual((["s1"], ["r1"]), ([i["id"] for i in cfg["iterations"]],
                                            [m["id"] for m in cfg["milestones"]]))
        self.assertEqual(["sp-iteration-duplicate-id"], codes(cfg["planIssues"]))

    def test_the_branch_store_replaces_the_repository_value(self):
        from quenching.specs.backends import git as git_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"iterations": [S1]}, backend="git")
            with mock.patch.object(git_mod, "branch_config",
                                   return_value={"iterations": [D1], "teams": [DOCS],
                                                 "milestones": [R0]}):
                cfg = load_config(root)
        self.assertEqual((["d1"], ["r0"], []), ([i["id"] for i in cfg["iterations"]],
                                                [m["id"] for m in cfg["milestones"]],
                                                cfg["planIssues"]))

    def test_the_keys_are_registered(self):
        from quenching.config.schema import REGISTRY
        self.assertTrue({"specs.iterations", "specs.milestones"} <= set(REGISTRY))


class TheState(unittest.TestCase):
    def test_an_iteration_is_future_current_past_or_undated(self):
        self.assertEqual(["current", "future", "past", "undated"],
                         [iteration_state(S1, TODAY), iteration_state(S2, TODAY),
                          iteration_state(S1, "2026-11-30"), iteration_state({"id": "x"}, TODAY)])
        self.assertEqual("current", iteration_state(S1, "2026-11-16"))

    def test_a_milestone_is_open_past_or_undated(self):
        self.assertEqual(["open", "past", "undated", "open"],
                         [milestone_state(R1, TODAY), milestone_state(R0, TODAY),
                          milestone_state({"id": "x"}, TODAY),
                          milestone_state(R1, "2026-12-15")])

    def test_the_current_iteration_of_a_team(self):
        iterations = [S1, S2, D1, {"id": "all", "start": "2026-11-01", "end": "2026-12-31"}]
        self.assertEqual(["s1"], [i["id"] for i in current_iterations(iterations, TODAY,
                                                                      team="core")])
        self.assertEqual(["all"], [i["id"] for i in current_iterations(iterations, TODAY)])
        self.assertEqual(["s1", "d1", "all"],
                         [i["id"] for i in current_iterations(iterations, TODAY, any_team=True)])


class ThePlan(unittest.TestCase):
    CFG = {"iterations": [S1, S2], "milestones": [R1]}

    def test_the_plan_joins_what_the_config_knows(self):
        plan = spec_plan({"frontmatter": {"iteration": "s1", "milestone": "r1"}}, self.CFG, TODAY)
        self.assertEqual({"iteration": "s1", "iterationStart": "2026-11-16",
                          "iterationEnd": "2026-11-29", "iterationState": "current",
                          "iterationTeam": "core", "milestone": "r1",
                          "milestoneDue": "2026-12-15"}, plan)

    def test_an_unknown_or_absent_key_keeps_the_id_and_nothing_else(self):
        plan = spec_plan({"frontmatter": {"iteration": "ghost"}}, self.CFG, TODAY)
        self.assertEqual(("ghost", None, None, None),
                         (plan["iteration"], plan["iterationState"], plan["milestone"],
                          plan["milestoneDue"]))

    def test_the_filter_rule(self):
        plan = spec_plan({"frontmatter": {"iteration": "s1", "milestone": "r1"}}, self.CFG, TODAY)
        self.assertTrue(plan_matches(plan))
        self.assertTrue(plan_matches(plan, iteration="s1", milestone="r1"))
        self.assertFalse(plan_matches(plan, iteration="s2"))
        self.assertFalse(plan_matches(plan, milestone="r2"))
        self.assertTrue(plan_matches(plan, iteration="@current", current_ids={"s1"}))
        self.assertFalse(plan_matches(plan, iteration="@current", current_ids={"s2"}))

    def test_the_native_handles(self):
        paths = azure_iteration_paths([S1, S2, {"id": "x", "handles": {"azure": " "}}])
        numbers = github_milestone_numbers([R1, {"id": "y", "handles": {"github": "4"}},
                                            {"id": "z", "handles": {"github": True}}])
        self.assertEqual(({"s1": "Proj\\Sprint 1"}, {"r1": 4}), (paths, numbers))
        self.assertEqual("Proj\\Sprint 1", native_iteration_path({"iteration": "s1"}, paths))
        self.assertIsNone(native_iteration_path({"iteration": "s2"}, paths))
        self.assertEqual(4, native_milestone({"milestone": "r1"}, numbers))
        self.assertIsNone(native_milestone({}, numbers))


if __name__ == "__main__":
    unittest.main()
