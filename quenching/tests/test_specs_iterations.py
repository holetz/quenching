"""A team's iterations and the store's milestones (spec 753): the read, its issues, the derived
state, the plan of a spec, the verbs that write and read it, the filters, and the native mirror.

`read_iterations`/`read_milestones` never refuse; every state is derived against a given day."""
from __future__ import annotations

import argparse
import contextlib
import io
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
from quenching.specs import activity
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import plan as plan_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands.doctor import cmd_config, cmd_doctor
from quenching.specs.commands.output import Emitter
from quenching.specs import contract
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


def run_verb(func, root: str, as_json: bool = False, **flags) -> tuple[int, str]:
    """One `cmd_*` against `root`: its exit and its stdout."""
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": as_json, "contract": None, **flags})
    with contextlib.redirect_stdout(buf):
        code = func(args, root, Emitter())
    return code, buf.getvalue()


class TheConfigAndDoctorVerbs(unittest.TestCase):
    def test_config_shows_both_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"teams": [CORE], "iterations": [S1, {"id": "x"}],
                                    "milestones": [R1, {"id": "y"}]})
            code, text = run_verb(cmd_config, root)
            _, raw = run_verb(cmd_config, root, as_json=True)
        self.assertEqual(0, code)
        self.assertIn("iterations: s1 (core, 2026-11-16..2026-11-29), x (shared)", text)
        self.assertIn("milestones: r1 (due 2026-12-15), y", text)
        self.assertEqual(["s1", "x"], [i["id"] for i in json.loads(raw)["iterations"]])

    def test_config_says_none_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, text = run_verb(cmd_config, write_repo(tmp, {}))
        self.assertIn("iterations: (none declared)", text)
        self.assertIn("milestones: (none declared)", text)

    def test_doctor_turns_every_plan_issue_into_a_warning(self):
        declared = {"teams": [CORE],
                    "iterations": [S1, S1, {"name": "x"}, {**S2, "team": "web"},
                                   {**D1, "team": "core", "end": "2026-01-01"},
                                   {"id": "o", "team": "core", "start": "2026-11-20",
                                    "end": "2026-11-21"}],
                    "milestones": [R1, R1, {"due": "x"}, {**R0, "due": "soon"}]}
        with tempfile.TemporaryDirectory() as tmp:
            code, raw = run_verb(cmd_doctor, write_repo(tmp, declared), as_json=True)
        found = [f for f in json.loads(raw)["findings"]
                 if f["code"].startswith(("sp-iteration-", "sp-milestone-"))]
        self.assertEqual(0, code)
        self.assertEqual({"sp-iteration-duplicate-id", "sp-iteration-malformed",
                          "sp-iteration-unknown-team", "sp-iteration-bad-dates",
                          "sp-iteration-overlap", "sp-milestone-duplicate-id",
                          "sp-milestone-malformed", "sp-milestone-unknown-team",
                          "sp-milestone-bad-date"}, {f["code"] for f in found})
        self.assertEqual({"warn"}, {f["severity"] for f in found})
        self.assertEqual({"specs.iterations", "specs.milestones"},
                         {f["remedy"].split("`")[1] for f in found})

    def test_doctor_is_silent_on_clean_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, raw = run_verb(cmd_doctor, write_repo(tmp, {"teams": [CORE, DOCS],
                                                           "iterations": [S1, S2, D1],
                                                           "milestones": [R1, R0]}),
                              as_json=True)
        self.assertFalse([f for f in json.loads(raw)["findings"]
                          if f["code"].startswith(("sp-iteration-", "sp-milestone-"))])


DOC = ("---\ntitle: Plan\ndate: 2026-11-29\nteam: core\n---\n\n# Plan\n\n## Problem\n\nP.\n\n"
       "## Tasks\n\n- [ ] 1.1 T\n      files: pkg/a.py\n")
DIRECTORY = {"teams": [CORE, DOCS], "iterations": [S1, S2, D1], "milestones": [R1, R0]}


class Fixture(unittest.TestCase):
    """A memory store holding spec 1 (team core), a repository declaring the plan, and today
    pinned to 2026-11-29 (s1 and d1 current)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = write_repo(self.tmp.name, DIRECTORY)
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", DOC)
        for target, value in self.patches():
            patcher = mock.patch.object(*target, **value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def patches(self):
        yield (plan_mod, "open_backend"), {"return_value": (self.backend, None)}
        yield (read_mod, "open_backend"), {"return_value": (self.backend, None)}
        yield (iterations_mod, "today"), {"return_value": TODAY}

    def run_field(self, field: str, value=None, spec="1", **flags) -> tuple[int, dict]:
        code, raw = run_verb(plan_mod.cmd_plan_field, self.root, as_json=True, field=field,
                             spec=spec, value=value, **{"clear": False, **flags})
        return code, json.loads(raw)

    def fm(self, spec=1) -> dict:
        return self.backend.read_spec(spec)[0]["frontmatter"]


class TheSetters(Fixture):
    def test_a_read_carries_the_declared_value_and_the_plan(self):
        self.run_field("iteration", "s1")
        code, obj = self.run_field("iteration")
        self.assertEqual((0, "s1", "current", "2026-11-29"),
                         (code, obj["iteration"], obj["plan"]["iterationState"],
                          obj["plan"]["iterationEnd"]))
        _, text = run_verb(plan_mod.cmd_plan_field, self.root, field="iteration", spec="1",
                           value=None, clear=False)
        self.assertIn("iteration: s1  (2026-11-16..2026-11-29, current)", text)

    def test_each_field_writes_and_clears(self):
        self.assertEqual(0, self.run_field("iteration", "s2")[0])
        self.assertEqual(0, self.run_field("milestone", "r1")[0])
        self.assertEqual(("s2", "r1"), (self.fm()["iteration"], self.fm()["milestone"]))
        code, obj = self.run_field("milestone", clear=True)
        self.assertEqual((0, "r1"), (code, obj["previous"]))
        self.assertNotIn("milestone", self.fm())

    def test_current_is_the_current_iteration_of_the_spec_team(self):
        code, obj = self.run_field("iteration", "@current")
        self.assertEqual((0, "s1"), (code, obj["iteration"]))
        self.assertEqual("s1", self.fm()["iteration"])

    def test_current_refuses_without_exactly_one(self):
        self.backend.create_spec("plans", DOC.replace("team: core", "team: web"))
        code, obj = self.run_field("iteration", "@current", spec="2")
        self.assertEqual((2, "sp-iteration-not-current", []),
                         (code, obj["code"], obj["candidates"]))
        self.assertNotIn("iteration", self.fm(2))

    def test_a_value_outside_the_config_refuses(self):
        for field, code in (("iteration", "sp-unknown-iteration"),
                            ("milestone", "sp-unknown-milestone")):
            with self.subTest(field=field):
                exit_code, obj = self.run_field(field, "ghost")
                self.assertEqual((2, code, "ghost"), (exit_code, obj["code"], obj["given"]))
        self.assertNotIn("iteration", self.fm())

    def test_another_team_iteration_is_written_with_a_warning(self):
        code, obj = self.run_field("iteration", "d1")
        self.assertEqual((0, True, "docs"), (code, obj["teamMismatch"], obj["iterationTeam"]))
        self.assertEqual("d1", self.fm()["iteration"])
        self.assertNotIn("teamMismatch", self.run_field("iteration", "s2")[1])

    def test_value_and_clear_together_refuse(self):
        self.assertEqual("sp-scope-conflict",
                         self.run_field("iteration", "s1", clear=True)[1]["code"])

    def test_the_write_is_a_field_event(self):
        before = self.backend.docs[1][1]
        self.run_field("iteration", "s1")
        [(kind, fields, scope)] = activity.diff_events(before, self.backend.docs[1][1],
                                                        "plans", "plans")
        self.assertEqual(("field", ["iteration"], {"team": "core"}), (kind, fields, scope))

    def test_the_verbs_are_published_as_writes(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual({"write"}, {CATALOG[f"specs_{f}"].cls for f in ("iteration",
                                                                           "milestone")})


def _with(doc: str, line: str) -> str:
    head, rest = doc.split("\n---\n", 1)
    return f"{head}\n{line}\n---\n{rest}"


class ThreeSpecs(Fixture):
    """Spec 1 (core) has no plan; 2 (core) sits in s1 and delivers r1; 3 (docs) sits in d1."""

    def setUp(self):
        super().setUp()
        self.backend.create_spec("plans", _with(DOC, "iteration: s1\nmilestone: r1"))
        self.backend.create_spec("plans", _with(DOC.replace("team: core", "team: docs"),
                                                "iteration: d1"))


class TheReadVerbs(ThreeSpecs):
    def view(self, func, **flags) -> tuple[int, str]:
        return run_verb(func, self.root, **{"iteration": None, "milestone": None, "team": None,
                                            "state": None, **flags})

    def test_iterations_lists_with_the_state_and_narrows(self):
        code, raw = self.view(plan_mod.cmd_iterations, as_json=True, contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual((0, []), (code, contract.validate(payload, "iterationList")))
        self.assertEqual([("s1", "current"), ("s2", "future"), ("d1", "current")],
                         [(i["id"], i["state"]) for i in payload["iterations"]])
        _, raw = self.view(plan_mod.cmd_iterations, as_json=True, team="core", state="current")
        self.assertEqual(["s1"], [i["id"] for i in json.loads(raw)["iterations"]])
        _, text = self.view(plan_mod.cmd_iterations)
        self.assertIn("s2  team: core  2026-11-30..2026-12-13  [future]", text)

    def test_one_iteration_shows_its_committed_specs(self):
        code, raw = self.view(plan_mod.cmd_iterations, as_json=True, iteration="s1",
                              contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual((0, []), (code, contract.validate(payload, "iterationDetail")))
        self.assertEqual(([2], "core", "r1"), ([r["id"] for r in payload["specs"]],
                                               payload["specs"][0]["team"],
                                               payload["specs"][0]["milestone"]))
        _, text = self.view(plan_mod.cmd_iterations, iteration="s2")
        self.assertIn("no spec names iteration s2", text)

    def test_milestones_list_and_show(self):
        _, raw = self.view(plan_mod.cmd_milestones, as_json=True, contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual([], contract.validate(payload, "milestoneList"))
        self.assertEqual([("r1", "open"), ("r0", "past")],
                         [(m["id"], m["state"]) for m in payload["milestones"]])
        _, raw = self.view(plan_mod.cmd_milestones, as_json=True, milestone="r1",
                           contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual(([], [2]), (contract.validate(payload, "milestoneDetail"),
                                     [r["id"] for r in payload["specs"]]))

    def test_an_unknown_id_refuses(self):
        code, raw = self.view(plan_mod.cmd_iterations, as_json=True, iteration="ghost")
        self.assertEqual((2, "sp-unknown-iteration"), (code, json.loads(raw)["code"]))
        code, raw = self.view(plan_mod.cmd_milestones, as_json=True, milestone="ghost")
        self.assertEqual((2, "sp-unknown-milestone"), (code, json.loads(raw)["code"]))

    def test_nothing_declared_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, text = run_verb(plan_mod.cmd_iterations, write_repo(tmp, {}), iteration=None,
                               team=None, state=None)
        self.assertIn("no iterations declared", text)

    def test_the_verbs_are_published_reads(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual({"read"}, {CATALOG[f"specs_{v}"].cls for v in ("iterations",
                                                                         "milestones")})


class TheFilters(ThreeSpecs):
    def listing(self, **flags) -> dict:
        args = {"phase": None, "lean": False, "full": False, "limit": None, "offset": None,
                "contract": None, "team": None, "area": None, "owner": None, "assignee": None,
                "iteration": None, "milestone": None, **flags}
        code, raw = run_verb(read_mod.cmd_list, self.root, as_json=True, **args)
        self.assertEqual(0, code)
        return json.loads(raw)

    def ids(self, **flags) -> list:
        return [r["id"] for r in self.listing(**flags)["specs"]]

    def test_each_filter_narrows_the_lean_and_the_full_listing(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.assertEqual([1, 2, 3], self.ids(full=full))
                self.assertEqual([2], self.ids(full=full, iteration="s1"))
                self.assertEqual([2], self.ids(full=full, milestone="r1"))
                self.assertEqual([2, 3], self.ids(full=full, iteration="@current"))
                self.assertEqual([3], self.ids(full=full, iteration="@current", team="docs"))
                self.assertEqual([], self.ids(full=full, iteration="s2"))

    def test_the_rows_carry_the_plan_and_the_count_is_the_filtered_total(self):
        full = self.listing(full=True)
        self.assertEqual([(None, None), ("s1", "r1"), ("d1", None)],
                         [(r["iteration"], r["milestone"]) for r in full["specs"]])
        lean = self.listing(iteration="@current", limit=1)
        self.assertEqual((2, [2], "s1", "core"), (lean["count"], [r["id"] for r in lean["specs"]],
                                                  lean["specs"][0]["iteration"],
                                                  lean["specs"][0]["team"]))
        self.assertNotIn("iteration", self.listing()["specs"][0])

    def test_the_contract_validates_every_listing(self):
        for flags in ({}, {"full": True}, {"iteration": "s1"}):
            with self.subTest(**flags):
                payload = self.listing(contract="management/v1", **flags)
                self.assertEqual([], contract.validate(payload, "specList"))

    def test_status_carries_the_plan_in_the_contract(self):
        code, raw = run_verb(read_mod.cmd_status, self.root, as_json=True, spec="2", epic=None,
                             no_fetch=False, contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual((0, []), (code, contract.validate(payload, "specStatus")))
        self.assertEqual(("s1", "2026-11-16", "2026-11-29", "current", "core", "r1",
                          "2026-12-15"),
                         tuple(payload[k] for k in ("iteration", "iterationStart",
                                                    "iterationEnd", "iterationState",
                                                    "iterationTeam", "milestone",
                                                    "milestoneDue")))
        _, text = run_verb(read_mod.cmd_status, self.root, spec="2", epic=None, no_fetch=False)
        self.assertIn("plan: iteration s1 (2026-11-16..2026-11-29, current) · milestone r1 "
                      "(due 2026-12-15)", text)

    def test_the_mcp_list_tool_takes_the_filters(self):
        from quenching.specs.mcp import TOOLS
        _, schema, build, _ = TOOLS["specs_list"]
        self.assertTrue({"iteration", "milestone"} <= set(schema["properties"]))
        self.assertEqual(["list", "--lean", "--team", "core", "--iteration", "@current",
                          "--milestone", "r1"],
                         build({"team": "core", "iteration": "@current", "milestone": "r1"}))


class TheNativeMirror(unittest.TestCase):
    """Store -> provider, on every write: the iteration path on Azure, the milestone on GitHub."""

    DOC = _with(DOC, "iteration: s1\nmilestone: r1")

    def azure(self, iterations):
        from quenching.specs.backends.azure import AzureBoardsBackend
        az = AzureBoardsBackend("https://example.invalid/org", "proj",
                                {"plans": "Active", "archive": "Closed"}, ".",
                                area_path="Proj\\Area", iteration_path="Proj\\Default",
                                iterations=iterations)
        patches = []
        az._az = lambda action, *argv, expect="object": {"id": 7}
        az._az_patch = lambda action, item_id, ops, rev=None: patches.append(ops)
        return az, patches

    def iteration_ops(self, patches) -> list:
        return [op["value"] for ops in patches for op in ops
                if op["path"] == "/fields/System.IterationPath"]

    def info(self, doc: str, number: str) -> dict:
        return {"id": number, "phase": "plans", "text": doc, "frontmatter": {}, "tasks": [],
                "sections": []}

    def test_azure_writes_the_iteration_path_of_the_spec_iteration(self):
        az, patches = self.azure(azure_iteration_paths([S1]))
        az.write_spec(self.info(self.DOC, "7"), self.DOC)
        self.assertEqual(["Proj\\Sprint 1"], self.iteration_ops(patches))

    def test_azure_keeps_the_placement_path_without_a_mapped_iteration(self):
        az, patches = self.azure({})
        az.write_spec(self.info(self.DOC, "7"), self.DOC)
        self.assertEqual(["Proj\\Default"], self.iteration_ops(patches))

    def github(self, milestones):
        from quenching.specs.backends.github import GitHubBackend
        gh = GitHubBackend("owner/repo", ".", open_issues=0, milestones=milestones)
        sent = []
        gh._write_api = lambda action, method, path, payload: sent.append(payload)
        gh._sync_parts = lambda *a, **k: None
        gh._ensure_label_colors = lambda names: None
        return gh, sent

    def test_github_sends_the_milestone_number_in_the_same_patch(self):
        gh, sent = self.github(github_milestone_numbers([R1]))
        gh.write_spec(self.info(self.DOC, "12"), self.DOC)
        self.assertEqual([4], [p.get("milestone") for p in sent])

    def test_github_sends_no_milestone_when_none_maps(self):
        gh, sent = self.github({})
        gh.write_spec(self.info(self.DOC, "12"), self.DOC)
        self.assertEqual([False], ["milestone" in p for p in sent])

    def test_the_open_backends_hand_the_maps_over(self):
        from quenching.specs.backends import github as gh_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"milestones": [R1]})
            with mock.patch.object(gh_mod, "resolve_github_repo",
                                   return_value=("owner/repo", 0, {})), \
                    mock.patch.object(gh_mod, "find_repo_root", return_value=root):
                gh, err = gh_mod.open_github_backend(root)
        self.assertEqual(({}, {"r1": 4}), (err, gh.milestones))


if __name__ == "__main__":
    unittest.main()
