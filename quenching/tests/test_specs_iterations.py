"""The store's milestones (spec 753) and the removal of the iterations (spec 2613): the read, its
issues, the derived state, the plan of a spec, the verbs that write and read it, the filters, the
native mirror, and what is left of a declared iteration — ignored, with `sp-iterations-removed`.

`read_milestones` never refuses; every state is derived against a given day."""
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
import test_specs_okrs as okrs
from quenching.specs import activity
from quenching.specs import backends as backends_mod
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import plan as plan_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands.doctor import cmd_config, cmd_doctor
from quenching.specs.commands.output import Emitter
from quenching.specs import contract
from quenching.specs.config import load_config
from quenching.specs.iterations import (declared_milestones, github_milestone_numbers, milestone_state,
                                        native_milestone, read_milestones, with_elements,
                                        spec_plan)

CORE = {"id": "core", "name": "Core", "members": []}
DOCS = {"id": "docs", "name": "Docs", "members": []}
S1 = {"id": "s1", "team": "core", "start": "2026-11-16", "end": "2026-11-29",
      "handles": {"azure": "Proj\\Sprint 1"}}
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
        milestones, issues = read_milestones({"milestones": [R1, R0]}, [DOCS])
        self.assertEqual(([], [None, "docs"]), (issues, [m["team"] for m in milestones]))

    def test_nothing_declared_is_empty_and_silent(self):
        self.assertEqual(([], []), read_milestones({}, []))

    def test_malformed_and_duplicate_entries_are_dropped_and_reported(self):
        self.assertEqual(["sp-milestone-malformed"],
                         codes(read_milestones({"milestones": {}}, [])[1]))
        self.assertEqual(["sp-milestone-duplicate-id"],
                         codes(read_milestones({"milestones": [R1, R1]}, [])[1]))

    def test_an_unknown_team_is_kept_and_reported(self):
        self.assertEqual(["sp-milestone-unknown-team"],
                         codes(read_milestones({"milestones": [R0]}, [])[1]))

    def test_a_bad_due_is_dropped_and_reported(self):
        milestones, issues = read_milestones({"milestones": [{**R1, "due": "2026-02-30"}]}, [])
        self.assertEqual((["sp-milestone-bad-date"], None), (codes(issues), milestones[0]["due"]))


class TheOrder(unittest.TestCase):
    def test_a_positive_integer_is_the_order_and_anything_else_is_reported(self):
        items, issues = iterations_mod.read_milestones(
            {"milestones": [{"id": "a", "order": 2}, {"id": "b", "order": "1"},
                            {"id": "c", "order": True}, {"id": "d"}]}, [])
        self.assertEqual([2, None, None, None], [m.get("order") for m in items])
        self.assertEqual(["sp-milestone-bad-order"] * 2, [i["code"] for i in issues])


class TheUnion(unittest.TestCase):
    def test_an_element_wins_over_the_entry_and_both_places_are_reported(self):
        values, issues = with_elements({"milestones": [R1, R0]},
                                       [{"id": "r1", "due": "2027-02-02"}], ["broken"])
        self.assertEqual(["2027-02-02", R0["due"]], [m["due"] for m in values["milestones"]])
        self.assertEqual(["sp-element-unreadable", "sp-milestone-both"], codes(issues))

    def test_no_element_leaves_the_declared_values_as_they_are(self):
        values = {"milestones": {}}
        self.assertEqual((values, []), with_elements(values, [], []))


class TheConfig(unittest.TestCase):
    def test_a_declared_iteration_list_is_ignored_and_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"teams": [CORE], "iterations": [S1, S1],
                                               "milestones": [R1]}))
        self.assertEqual((["r1"], [], True), ([m["id"] for m in cfg["milestones"]],
                                              cfg["planIssues"], cfg["iterationsDeclared"]))
        self.assertNotIn("iterations", cfg)

    def test_the_branch_store_replaces_the_repository_value(self):
        from quenching.specs.backends import git as git_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"milestones": [R1]}, backend="git")
            with mock.patch.object(git_mod, "branch_config",
                                   return_value={"teams": [DOCS], "milestones": [R0]}):
                cfg = load_config(root)
        self.assertEqual((["r0"], [], False), ([m["id"] for m in cfg["milestones"]],
                                               cfg["planIssues"], cfg["iterationsDeclared"]))

    def test_only_the_milestones_stay_registered(self):
        from quenching.config.schema import REGISTRY
        self.assertIn("specs.milestones", REGISTRY)
        self.assertNotIn("specs.iterations", REGISTRY)


class TheState(unittest.TestCase):
    def test_a_milestone_is_open_past_or_undated(self):
        self.assertEqual(["open", "past", "undated", "open"],
                         [milestone_state(R1, TODAY), milestone_state(R0, TODAY),
                          milestone_state({"id": "x"}, TODAY),
                          milestone_state(R1, "2026-12-15")])


class TheAgreedDate(unittest.TestCase):
    def test_the_new_fields_are_read_and_a_delivered_one_is_delivered(self):
        [ms], issues = read_milestones({"milestones": [{
            "id": "m", "due": "2026-01-01", "owner": "ana", "delivered": "2026-01-02",
            "doneWhen": ["a", "[x] b", {"text": "c", "done": True}]}]}, [])
        self.assertEqual([], issues)
        self.assertEqual(("ana", "delivered", [("a", False), ("b", True), ("c", True)]),
                         (ms["owner"], milestone_state(ms, TODAY),
                          [(r["text"], r["done"]) for r in ms["doneWhen"]]))

    def test_the_old_key_is_still_read_and_joined_without_repeats(self):
        self.assertEqual(["r1"], declared_milestones({"milestone": "r1"}))
        self.assertEqual(["r0", "r1"],
                         declared_milestones({"milestones": ["r0", "r1"], "milestone": "r1"}))

    def test_the_nearest_open_date_defines_the_plan(self):
        cfg = {"milestones": [{**R1, "delivered": None}, {**R0, "delivered": None}]}
        info = {"id": 1, "frontmatter": {"milestones": ["r1", "r0"]}}
        self.assertEqual(("r0", "2026-11-01"), (spec_plan(info, cfg)["milestone"],
                                                spec_plan(info, cfg)["milestoneDue"]))
        cfg["milestones"][1]["delivered"] = "2026-10-30"
        self.assertEqual("r1", spec_plan(info, cfg)["milestone"])


class ThePlan(unittest.TestCase):
    CFG = {"milestones": [R1]}

    def test_the_plan_joins_what_the_config_knows(self):
        plan = spec_plan({"frontmatter": {"iteration": "s1", "milestone": "r1"}}, self.CFG, TODAY)
        self.assertEqual({"milestones": ["r1"], "milestone": "r1", "milestoneDue": "2026-12-15"}, plan)

    def test_an_unknown_or_absent_key_keeps_the_id_and_nothing_else(self):
        plan = spec_plan({"frontmatter": {"milestone": "ghost"}}, self.CFG, TODAY)
        self.assertEqual(("ghost", None), (plan["milestone"], plan["milestoneDue"]))
        self.assertEqual(([], None, None), tuple(spec_plan({}, self.CFG).values()))

    def test_the_native_handles(self):
        numbers = github_milestone_numbers([R1, {"id": "y", "handles": {"github": "4"}},
                                            {"id": "z", "handles": {"github": True}}])
        self.assertEqual({"r1": 4}, numbers)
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
    def test_config_shows_the_milestones_and_no_iterations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"teams": [CORE], "iterations": [S1],
                                    "milestones": [R1, {"id": "y"}]})
            code, text = run_verb(cmd_config, root)
            _, raw = run_verb(cmd_config, root, as_json=True)
        self.assertEqual(0, code)
        self.assertIn("milestones: r1 (due 2026-12-15), y", text)
        self.assertNotIn("iterations:", text)
        self.assertNotIn("iterations", json.loads(raw))

    def test_config_says_none_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, text = run_verb(cmd_config, write_repo(tmp, {}))
        self.assertIn("milestones: (none declared)", text)

    def test_doctor_turns_every_milestone_issue_into_a_warning(self):
        declared = {"teams": [CORE], "milestones": [R1, R1, {"due": "x"}, {**R0, "due": "soon"}]}
        with tempfile.TemporaryDirectory() as tmp:
            code, raw = run_verb(cmd_doctor, write_repo(tmp, declared), as_json=True)
        found = [f for f in json.loads(raw)["findings"] if f["code"].startswith("sp-milestone-")]
        self.assertEqual(0, code)
        self.assertEqual({"sp-milestone-duplicate-id", "sp-milestone-malformed",
                          "sp-milestone-unknown-team", "sp-milestone-bad-date"},
                         {f["code"] for f in found})
        self.assertEqual({"warn"}, {f["severity"] for f in found})
        self.assertEqual({"specs.milestones"}, {f["remedy"].split("`")[1] for f in found})

    def test_doctor_warns_a_leftover_iteration_list_and_nothing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, raw = run_verb(cmd_doctor, write_repo(tmp, {"iterations": [S1, {"x": 1}]}),
                                 as_json=True)
        found = [f for f in json.loads(raw)["findings"] if f["code"] == "sp-iterations-removed"]
        self.assertEqual((0, ["warn"]), (code, [f["severity"] for f in found]))
        self.assertIn("delete the `iterations` key", found[0]["remedy"])
        self.assertFalse([f for f in json.loads(raw)["findings"]
                          if f["code"].startswith("sp-iteration-")])

    def test_doctor_is_silent_on_clean_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, raw = run_verb(cmd_doctor, write_repo(tmp, {"teams": [CORE, DOCS],
                                                           "milestones": [R1, R0]}),
                              as_json=True)
        self.assertFalse([f for f in json.loads(raw)["findings"]
                          if f["code"].startswith(("sp-iteration", "sp-milestone-"))])


DOC = ("---\ntitle: Plan\ndate: 2026-11-29\nteam: core\n---\n\n# Plan\n\n## Problem\n\nP.\n\n"
       "## Tasks\n\n- [ ] 1.1 T\n      files: pkg/a.py\n")
DIRECTORY = {"teams": [CORE, DOCS], "milestones": [R1, R0]}


class Fixture(unittest.TestCase):
    """A memory store holding spec 1 (team core), a repository declaring the milestones, and
    today pinned to 2026-11-29."""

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
        self.run_field("milestone", "r1")
        code, obj = self.run_field("milestone")
        self.assertEqual((0, "r1", "2026-12-15"),
                         (code, obj["milestone"], obj["plan"]["milestoneDue"]))
        _, text = run_verb(plan_mod.cmd_plan_field, self.root, field="milestone", spec="1",
                           value=None, clear=False)
        self.assertIn("milestone: r1  (due 2026-12-15)", text)

    def test_the_field_writes_and_clears(self):
        self.assertEqual(0, self.run_field("milestone", "r1")[0])
        self.assertEqual(["r1"], self.fm()["milestones"])
        code, obj = self.run_field("milestone", clear=True)
        self.assertEqual((0, "r1"), (code, obj["previous"]))
        self.assertNotIn("milestone", self.fm())

    def test_a_value_outside_the_config_refuses(self):
        exit_code, obj = self.run_field("milestone", "ghost")
        self.assertEqual((2, "sp-unknown-milestone", "ghost"),
                         (exit_code, obj["code"], obj["given"]))
        self.assertNotIn("milestone", self.fm())

    def test_value_and_clear_together_refuse(self):
        self.assertEqual("sp-scope-conflict",
                         self.run_field("milestone", "r1", clear=True)[1]["code"])

    def test_the_write_is_a_field_event(self):
        before = self.backend.docs[1][1]
        self.run_field("milestone", "r1")
        [(kind, fields, scope)] = activity.diff_events(before, self.backend.docs[1][1],
                                                        "plans", "plans")
        self.assertEqual(("field", ["milestones"], {"team": "core"}), (kind, fields, scope))

    def test_only_the_milestone_verbs_are_published(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual("write", CATALOG["specs_milestone"].cls)
        self.assertEqual("read", CATALOG["specs_milestones"].cls)
        for gone in ("specs_iteration", "specs_iterations", "specs_capacity"):
            self.assertNotIn(gone, CATALOG)

    def test_the_iteration_verbs_are_gone_from_the_cli(self):
        from quenching.specs.commands.cli import main
        for argv in (["iterations"], ["iteration", "1"], ["capacity"],
                     ["list", "--iteration", "s1"], ["rank", "--iteration", "s1"],
                     ["forecast", "--by-iteration", "s1"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as raised:
                main(argv)
            self.assertEqual(3, raised.exception.code)   # the CLI's usage exit


def _with(doc: str, line: str) -> str:
    head, rest = doc.split("\n---\n", 1)
    return f"{head}\n{line}\n---\n{rest}"


class ThreeSpecs(Fixture):
    """Spec 1 (core) has no plan; 2 (core) delivers r1 and keeps a leftover `iteration: s1`;
    3 (docs) keeps only a leftover `iteration: d1`."""

    def setUp(self):
        super().setUp()
        self.backend.create_spec("plans", _with(DOC, "iteration: s1\nmilestone: r1"))
        self.backend.create_spec("plans", _with(DOC.replace("team: core", "team: docs"),
                                                "iteration: d1"))


class TheReadVerbs(ThreeSpecs):
    def view(self, func, **flags) -> tuple[int, str]:
        return run_verb(func, self.root, **{"milestone": None, "team": None, **flags})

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
        self.assertNotIn("iteration", payload["specs"][0])

    def test_an_unknown_id_refuses(self):
        code, raw = self.view(plan_mod.cmd_milestones, as_json=True, milestone="ghost")
        self.assertEqual((2, "sp-unknown-milestone"), (code, json.loads(raw)["code"]))

    def test_nothing_declared_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, text = run_verb(plan_mod.cmd_milestones, write_repo(tmp, {}), milestone=None,
                               team=None)
        self.assertIn("no milestones declared", text)

    def test_doctor_names_the_open_specs_with_a_leftover_iteration(self):
        from quenching.specs.commands import doctor as doctor_mod
        with mock.patch.object(doctor_mod, "open_backend", return_value=(self.backend, None)), \
                mock.patch.object(self.backend, "read_elements", lambda kind: ([], []), create=True), \
                mock.patch.object(self.backend, "list_findings", lambda: {"ids": []}, create=True):
            _, raw = run_verb(cmd_doctor, self.root, as_json=True)
        found = [f for f in json.loads(raw)["findings"] if f["code"] == "sp-iterations-removed"]
        self.assertEqual([[2, 3]], [f["specs"] for f in found])


class TheFilters(ThreeSpecs):
    def listing(self, **flags) -> dict:
        args = {"phase": None, "lean": False, "full": False, "limit": None, "offset": None,
                "contract": None, "team": None, "area": None, "owner": None, "assignee": None,
                "milestone": None, **flags}
        code, raw = run_verb(read_mod.cmd_list, self.root, as_json=True, **args)
        self.assertEqual(0, code)
        return json.loads(raw)

    def ids(self, **flags) -> list:
        return [r["id"] for r in self.listing(**flags)["specs"]]

    def test_the_milestone_filter_narrows_the_lean_and_the_full_listing(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.assertEqual([1, 2, 3], self.ids(full=full))
                self.assertEqual([2], self.ids(full=full, milestone="r1"))
                self.assertEqual([], self.ids(full=full, milestone="r0"))

    def test_the_rows_carry_the_milestone_and_no_iteration(self):
        full = self.listing(full=True)
        self.assertEqual([None, "r1", None], [r["milestone"] for r in full["specs"]])
        self.assertFalse([r for r in full["specs"] if "iteration" in r])
        lean = self.listing(milestone="r1", limit=1)
        self.assertEqual((1, [2], "r1", "core"), (lean["count"], [r["id"] for r in lean["specs"]],
                                                  lean["specs"][0]["milestone"],
                                                  lean["specs"][0]["team"]))
        self.assertNotIn("milestone", self.listing()["specs"][0])

    def test_the_contract_validates_every_listing(self):
        for flags in ({}, {"full": True}, {"milestone": "r1"}):
            with self.subTest(**flags):
                payload = self.listing(contract="management/v1", **flags)
                self.assertEqual([], contract.validate(payload, "specList"))

    def test_status_carries_the_plan_in_the_contract(self):
        code, raw = run_verb(read_mod.cmd_status, self.root, as_json=True, spec="2", epic=None,
                             no_fetch=False, contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual((0, []), (code, contract.validate(payload, "specStatus")))
        self.assertEqual(("r1", "2026-12-15"), (payload["milestone"], payload["milestoneDue"]))
        self.assertFalse([k for k in payload if k.startswith("iteration")])
        _, text = run_verb(read_mod.cmd_status, self.root, spec="2", epic=None, no_fetch=False)
        self.assertIn("plan: milestone r1 (due 2026-12-15)", text)

    def test_the_mcp_list_tool_takes_only_the_milestone(self):
        from quenching.specs.mcp import TOOLS
        _, schema, build, _ = TOOLS["specs_list"]
        self.assertIn("milestone", schema["properties"])
        self.assertNotIn("iteration", schema["properties"])
        self.assertEqual(["list", "--lean", "--team", "core", "--milestone", "r1"],
                         build({"team": "core", "milestone": "r1"}))


class TheUnplaced(okrs.VerbFixture):
    """`list --unplaced`: the open specs with no milestone, project or due, inherited ones
    included (spec 2794)."""

    def setUp(self):
        super().setUp()
        backends_mod._BACKEND_CACHE.clear()     # another test may have cached a memory store

    def make(self, name: str) -> str:
        with mock.patch("sys.stdin", io.StringIO("")):     # `new` reads a body from stdin
            code, said = self.cli("new", name)
        self.assertEqual(0, code, said)
        return str(said["id"])

    def ok(self, *argv) -> dict:
        code, said = self.cli(*argv)
        self.assertEqual(0, code, said)
        return said

    def test_only_the_open_specs_with_nothing_direct_or_inherited(self):
        names = ("epic", "inside", "dated", "loose", "due", "free", "closed", "linked",
                 "member")
        epic, inside, dated, loose, due, free, closed, linked, member = (
            self.make(n) for n in names)
        for argv in (["level", epic, "epic"], ["link", "add", epic, inside],
                     ["milestone-set", "m1", "--name", "Marco"], ["milestone", epic, "m1"],
                     ["milestone", dated, "m1"], ["due", due, "2027-01-01"],
                     ["level", linked, "epic"], ["link", "add", linked, member],
                     ["project-set", "p1", "--name", "Portal", "--add", f"{loose},{linked}"]):
            self.ok(*argv)
        backend = GitBackend(self.path)
        backend.move_spec(backend.read_spec(int(closed))[0], "archive")
        said = self.ok("list", "--unplaced")
        self.assertEqual([free], [str(s["id"]) for s in said["specs"]], said)
        self.assertEqual(1, said["count"])
        said = self.ok("list", "--unplaced", "--phase", "all", "--full")
        self.assertEqual([free], [str(s["id"]) for s in said["specs"]], said)
        failed, said = self.mcp("specs_read", "list", unplaced=True)
        self.assertFalse(failed, said)
        self.assertEqual([free], [str(s["id"]) for s in said["specs"]], said)


class TheNativeMirror(unittest.TestCase):
    """Store -> provider, on every write: the static iteration path on Azure (a leftover
    `iteration:` maps to nothing), the milestone on GitHub."""

    DOC = _with(DOC, "iteration: s1\nmilestone: r1")

    def azure(self):
        from quenching.specs.backends.azure import AzureBoardsBackend
        az = AzureBoardsBackend("https://example.invalid/org", "proj",
                                {"plans": "Active", "archive": "Closed"}, ".",
                                area_path="Proj\\Area", iteration_path="Proj\\Default")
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

    def test_azure_keeps_the_placement_path_whatever_the_spec_iteration(self):
        az, patches = self.azure()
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
