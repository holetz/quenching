"""The monorepo's areas and a spec's scope (spec 752): the read, its issues, the glob, the
inference, the effective scope, the verbs that write it, and the filters that read it.

`read_areas` never refuses; the area of a spec is declared or inferred from its tasks' `files:`;
`team` falls back to the owning team of the area."""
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
from quenching.specs.areas import (area_of_path, glob_match, infer_area, read_areas,
                                   resolve_person, scope_matches, spec_paths, spec_scope)
from quenching.specs.commands.doctor import cmd_config, cmd_doctor
from quenching.specs.commands.output import Emitter
from quenching.specs import activity
from quenching.specs import areas as areas_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs import contract
from quenching.specs.commands import create as create_mod
from quenching.specs.commands import next as next_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands import scope as scope_mod
from quenching.specs.config import load_config

ANA = {"id": "ana", "name": "Ana Souza", "handles": {"github": "ana-gh"}, "roles": ["po"]}
BIA = {"id": "bia", "name": "Bia Lima", "handles": {"github": "bialima"}, "roles": ["dev"]}
CORE = {"id": "core", "name": "Core", "members": ["ana", "bia"], "areas": ["cli"]}
DOCS = {"id": "docs", "name": "Docs", "members": ["ana"]}
CLI = {"id": "cli", "globs": ["pkg/bin/**"]}
SPECS = {"id": "specs", "globs": ["pkg/bin/specs/"], "team": "core"}
KNOW = {"id": "knowledge", "globs": ["site/**/*.md"], "team": "docs"}


def codes(issues: list[dict]) -> list[str]:
    return [i["code"] for i in issues]


def write_repo(tmp: str, specs: dict, backend: str | None = None) -> str:
    os.makedirs(os.path.join(tmp, ".agents"))
    document = {"specs": specs, **({"backend": backend} if backend else {})}
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump(document, fh)
    return tmp


def info_of(files: list[list[str]], fm: dict | None = None, impact: str = "") -> dict:
    return {"frontmatter": fm or {}, "tasks": [{"files": f} for f in files],
            "sections": {"Impact": {"body": impact}} if impact else {}}


class TheRead(unittest.TestCase):
    def test_a_clean_list_reads_as_declared_and_the_listing_team_owns_an_ownerless_area(self):
        areas, issues = read_areas({"areas": [CLI, SPECS]}, [CORE])
        self.assertEqual([], issues)
        self.assertEqual(["core", "core"], [a["team"] for a in areas])

    def test_nothing_declared_is_empty_and_silent_even_with_team_areas(self):
        self.assertEqual(([], []), read_areas({}, [CORE]))

    def test_malformed_and_duplicate_entries_are_dropped_and_reported(self):
        areas, issues = read_areas({"areas": [CLI, {"id": "x"}, "y", {**CLI, "globs": ["z"]}]},
                                   [])
        self.assertEqual(["cli"], [a["id"] for a in areas])
        self.assertEqual(["sp-area-malformed", "sp-area-malformed", "sp-area-duplicate-id"],
                         codes(issues))
        self.assertEqual(["sp-area-malformed"], codes(read_areas({"areas": {}}, [])[1]))

    def test_an_unknown_team_is_kept_and_reported(self):
        areas, issues = read_areas({"areas": [{**CLI, "team": "ghost"}]}, [CORE])
        self.assertEqual("ghost", areas[0]["team"])
        self.assertIn("sp-area-unknown-team", codes(issues))

    def test_a_team_listing_an_undeclared_area_is_reported(self):
        _, issues = read_areas({"areas": [KNOW]}, [CORE, DOCS])
        self.assertEqual(["sp-team-unknown-area"], codes(issues))
        self.assertEqual("cli", issues[0]["area"])

    def test_a_team_listing_an_area_another_team_owns_is_a_conflict(self):
        _, issues = read_areas({"areas": [{**CLI, "team": "docs"}]}, [CORE, DOCS])
        self.assertEqual(["sp-area-team-conflict"], codes(issues))

    def test_two_teams_listing_an_ownerless_area_leave_it_without_a_team(self):
        areas, issues = read_areas({"areas": [CLI]}, [CORE, {**DOCS, "areas": ["cli"]}])
        self.assertIsNone(areas[0]["team"])
        self.assertEqual(["sp-area-team-conflict"], codes(issues))

    def test_an_unknown_key_survives_because_the_entity_is_open(self):
        areas, _ = read_areas({"areas": [{**CLI, "name": "CLI", "wip": 3}]}, [])
        self.assertEqual(("CLI", 3), (areas[0]["name"], areas[0]["wip"]))


class TheConfig(unittest.TestCase):
    def test_the_repository_file_declares_the_areas(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"teams": [CORE], "areas": [CLI, CLI]}))
        self.assertEqual(["cli"], [a["id"] for a in cfg["areas"]])
        self.assertEqual(["sp-area-duplicate-id"], codes(cfg["areaIssues"]))

    def test_the_branch_store_replaces_the_repository_value(self):
        from quenching.specs import backends as backends_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"areas": [CLI]}, backend="git")
            with mock.patch.object(backends_mod, "branch_config",
                                   return_value={"areas": [KNOW], "teams": [DOCS]}):
                cfg = load_config(root)
        self.assertEqual(["knowledge"], [a["id"] for a in cfg["areas"]])
        self.assertEqual([], cfg["areaIssues"])

    def test_a_subject_may_declare_a_team(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"subjects": {"cli": {
                "name": "CLI", "description": "the cq launcher", "team": "core"}}}))
        self.assertEqual("core", cfg["subjects"]["cli"]["team"])

    def test_the_key_is_registered(self):
        from quenching.config.schema import REGISTRY
        self.assertIn("specs.areas", REGISTRY)


class TheGlob(unittest.TestCase):
    def test_double_star_crosses_segments_and_single_star_does_not(self):
        self.assertTrue(glob_match("src/**", "src/a/b/c.py"))
        self.assertTrue(glob_match("src/**/*.py", "src/c.py"))
        self.assertTrue(glob_match("src/**/*.py", "src/a/b/c.py"))
        self.assertTrue(glob_match("src/*", "src/c.py"))
        self.assertFalse(glob_match("src/*", "src/a/c.py"))
        self.assertTrue(glob_match("src/?.py", "src/c.py"))
        self.assertFalse(glob_match("src/?.py", "src/cc.py"))

    def test_a_trailing_slash_owns_everything_below(self):
        self.assertTrue(glob_match("site/", "site/standards/x.md"))
        self.assertFalse(glob_match("site/", "sitex/y.md"))

    def test_a_path_asked_again_is_not_matched_again(self):
        areas = [{"id": "once", "globs": ["only-here/**", "only-here/deep/*.py"]}]
        with mock.patch.object(areas_mod, "repo_path", side_effect=areas_mod.repo_path) as read:
            for _ in range(3):
                self.assertEqual(["once"], area_of_path(areas, "only-here/deep/a.py"))
            self.assertEqual(1, read.call_count)

    def test_other_areas_or_a_changed_answer_never_reach_the_next_reader(self):
        first = [{"id": "a", "globs": ["shared/**"]}]
        area_of_path(first, "shared/x.py").append("edited")
        self.assertEqual(["a"], area_of_path(first, "shared/x.py"))
        self.assertEqual(["b"], area_of_path([{"id": "b", "globs": ["shared/**"]}], "shared/x.py"))
        first[0]["globs"] = ["elsewhere/**"]
        self.assertEqual([], area_of_path(first, "shared/x.py"))

    def test_the_path_is_normalised_and_the_new_annotation_dropped(self):
        self.assertTrue(glob_match("./site/*.md", "site/a.md (new)"))
        self.assertTrue(glob_match(".github/**", ".github/workflows/ci.yml"))

    def test_the_most_specific_glob_wins_per_path(self):
        areas, _ = read_areas({"areas": [CLI, SPECS]}, [])
        self.assertEqual(["specs"], area_of_path(areas, "pkg/bin/specs/x.py"))
        self.assertEqual(["cli"], area_of_path(areas, "pkg/bin/cq"))
        self.assertEqual([], area_of_path(areas, "README.md"))


class TheInference(unittest.TestCase):
    def setUp(self):
        self.areas, _ = read_areas({"areas": [CLI, SPECS, KNOW]}, [CORE, DOCS])

    def test_the_most_voted_area_wins(self):
        paths = ["pkg/bin/specs/a.py",
                 "pkg/bin/specs/b.py", "site/standards/x.md"]
        self.assertEqual({"area": "specs", "candidates": [], "matched": 3},
                         infer_area(self.areas, paths))

    def test_a_tie_names_the_candidates_and_no_area(self):
        found = infer_area(self.areas, ["pkg/bin/cq", "site/x.md"])
        self.assertIsNone(found["area"])
        self.assertEqual(["cli", "knowledge"], found["candidates"])

    def test_no_matching_path_infers_nothing(self):
        self.assertEqual({"area": None, "candidates": [], "matched": 0},
                         infer_area(self.areas, ["README.md"]))

    def test_the_paths_come_from_the_tasks_else_from_impact(self):
        self.assertEqual(["a/b.py", "c/d.md"],
                         spec_paths(info_of([["a/b.py (new)", "c/d.md"], ["a/b.py"]])))
        self.assertEqual(["site/x.md", "src/y.py"],
                         spec_paths(info_of([], impact="- `site/x.md` — x\n- `src/y.py`, `cq`")))


class TheScope(unittest.TestCase):
    def setUp(self):
        areas, _ = read_areas({"areas": [CLI, SPECS, KNOW]}, [CORE, DOCS])
        self.cfg = {"areas": areas, "people": [ANA, BIA],
                    "subjects": {"guide": {"name": "g", "description": "d", "team": "docs"}}}

    def test_an_inferred_area_lends_its_team(self):
        scope = spec_scope(info_of([["site/standards/a.md"]]), self.cfg)
        self.assertEqual(("knowledge", "inferred", "docs", "area"),
                         (scope["area"], scope["areaVia"], scope["team"], scope["teamVia"]))

    def test_declared_values_win(self):
        scope = spec_scope(info_of([["site/a.md"]], {"area": "specs", "team": "web"}), self.cfg)
        self.assertEqual(("specs", "declared", "web", "declared"),
                         (scope["area"], scope["areaVia"], scope["team"], scope["teamVia"]))

    def test_the_subject_team_is_the_last_fallback(self):
        scope = spec_scope(info_of([], {"subject": "guide"}), self.cfg)
        self.assertEqual(("docs", "subject", None), (scope["team"], scope["teamVia"],
                                                     scope["area"]))

    def test_the_singular_assignee_joins_the_assignees_when_it_is_a_person(self):
        scope = spec_scope(info_of([], {"assignees": ["ana"], "assignee": "bialima",
                                        "owner": "ana"}), self.cfg)
        self.assertEqual((["ana", "bia"], "ana"), (scope["assignees"], scope["owner"]))
        self.assertEqual([], spec_scope(info_of([], {"assignee": "stranger"}),
                                        self.cfg)["assignees"])

    def test_the_filter_rule(self):
        scope = spec_scope(info_of([["site/a.md"]], {"owner": "ana", "assignees": ["bia"]}),
                           self.cfg)
        self.assertTrue(scope_matches(scope))
        self.assertTrue(scope_matches(scope, team="docs", area="knowledge", owner="ana",
                                      assignee="bia"))
        self.assertFalse(scope_matches(scope, team="core"))
        self.assertFalse(scope_matches(scope, assignee="ana"))

    def test_a_person_argument_resolves_a_handle_and_me(self):
        people = self.cfg["people"]
        self.assertEqual("ana", resolve_person("ana-gh", people))
        self.assertEqual("bia", resolve_person("@me", people, actor=BIA))
        self.assertEqual("zé", resolve_person("zé", people))
        self.assertIsNone(resolve_person("@me", people, actor=None))


def run_verb(func, root: str, as_json: bool = False, **flags) -> tuple[int, str]:
    """One `cmd_*` against `root`: its exit and its stdout."""
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": as_json, "contract": None, **flags})
    with contextlib.redirect_stdout(buf):
        code = func(args, root, Emitter())
    return code, buf.getvalue()


class TheConfigAndDoctorVerbs(unittest.TestCase):
    def test_config_shows_the_areas_and_their_team(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"teams": [CORE], "areas": [CLI, KNOW]})
            code, text = run_verb(cmd_config, root)
            _, raw = run_verb(cmd_config, root, as_json=True)
        self.assertEqual(0, code)
        self.assertIn("areas: cli (core), knowledge (docs)", text)
        self.assertEqual(["cli", "knowledge"], [a["id"] for a in json.loads(raw)["areas"]])

    def test_config_says_none_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, text = run_verb(cmd_config, write_repo(tmp, {}))
        self.assertIn("areas: (none declared)", text)

    def test_doctor_turns_every_area_issue_into_a_warning(self):
        declared = {"teams": [CORE, {**DOCS, "areas": ["specs", "ghost"]}],
                    "areas": [CLI, CLI, {"id": "x"}, SPECS, {**KNOW, "team": "nobody"}]}
        with tempfile.TemporaryDirectory() as tmp:
            code, raw = run_verb(cmd_doctor, write_repo(tmp, declared), as_json=True)
        found = [f for f in json.loads(raw)["findings"]
                 if f["code"].startswith(("sp-area-", "sp-team-"))]
        self.assertEqual(0, code)
        self.assertEqual({"sp-area-duplicate-id", "sp-area-malformed", "sp-area-unknown-team",
                          "sp-area-team-conflict", "sp-team-unknown-area"},
                         {f["code"] for f in found})
        self.assertEqual({"warn"}, {f["severity"] for f in found})
        self.assertEqual({"specs.areas"}, {f["remedy"].split("`")[1] for f in found
                                           if f["code"] != "sp-team-unknown-area"})
        self.assertIn("specs.teams", next(f["remedy"] for f in found
                                          if f["code"] == "sp-team-unknown-area"))

    def test_doctor_is_silent_on_clean_areas(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, raw = run_verb(cmd_doctor, write_repo(tmp, {"teams": [CORE, DOCS],
                                                           "areas": [CLI, SPECS, KNOW]}),
                              as_json=True)
        self.assertFalse([f for f in json.loads(raw)["findings"]
                          if f["code"].startswith(("sp-area-", "sp-team-"))])


DOC = ("---\ntitle: Scope\ndate: 2026-11-29\n---\n\n# Scope\n\n## Problem\n\nP.\n\n"
       "## Tasks\n\n- [ ] 1.1 T\n      files: site/standards/a.md, site/b.md\n")
DIRECTORY = {"people": [ANA, BIA], "teams": [CORE, DOCS], "areas": [CLI, SPECS, KNOW]}


class Fixture(unittest.TestCase):
    """A memory store holding spec 1, and a repository whose config declares the directory."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = write_repo(self.tmp.name, DIRECTORY)
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", DOC)
        for module in (scope_mod, create_mod, read_mod, next_mod):
            patcher = mock.patch.object(module, "open_backend",
                                        return_value=(self.backend, None))
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_field(self, field: str, value=None, **flags) -> tuple[int, dict]:
        code, raw = run_verb(scope_mod.cmd_scope_field, self.root, as_json=True, field=field,
                             spec="1", value=value, **{"clear": False, "infer": False, **flags})
        return code, json.loads(raw)

    def fm(self) -> dict:
        return self.backend.read_spec(1)[0]["frontmatter"]


class TheSetters(Fixture):
    def test_a_read_carries_the_declared_and_the_effective_value(self):
        code, obj = self.run_field("team")
        self.assertEqual((0, None, "docs", "area"),
                         (code, obj["team"], obj["effective"], obj["via"]))
        _, obj = self.run_field("area")
        self.assertEqual(("knowledge", "inferred"), (obj["effective"], obj["via"]))

    def test_each_field_writes_and_clears(self):
        self.assertEqual(0, self.run_field("team", "core")[0])
        self.assertEqual(0, self.run_field("area", "cli")[0])
        self.assertEqual(0, self.run_field("owner", "ana-gh")[0])
        self.assertEqual(0, self.run_field("assignees", "bia, ana, bialima")[0])
        fm = self.fm()
        self.assertEqual(("core", "cli", "ana", ["bia", "ana"]),
                         (fm["team"], fm["area"], fm["owner"], fm["assignees"]))
        code, obj = self.run_field("team", clear=True)
        self.assertEqual((0, "core"), (code, obj["previous"]))
        self.assertNotIn("team", self.fm())

    def test_owner_me_is_the_resolved_actor(self):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "bia"}):
            self.assertEqual(0, self.run_field("owner", "@me")[0])
        self.assertEqual("bia", self.fm()["owner"])

    def test_a_value_outside_the_directory_refuses(self):
        for field, value, code in (("team", "web", "sp-unknown-team"),
                                   ("area", "ghost", "sp-unknown-area"),
                                   ("owner", "zé", "sp-unknown-person"),
                                   ("assignees", "ana, zé", "sp-unknown-person")):
            with self.subTest(field=field):
                exit_code, obj = self.run_field(field, value)
                self.assertEqual((2, code), (exit_code, obj["code"]))
        self.assertEqual(["zé"], obj["given"])
        self.assertNotIn("assignees", self.fm())

    def test_infer_writes_the_inferred_area_or_refuses_a_tie(self):
        code, obj = self.run_field("area", infer=True)
        self.assertEqual((0, "knowledge"), (code, obj["area"]))
        tie = DOC.replace("site/b.md", "pkg/bin/cq")
        self.backend.docs[1] = ("plans", tie.replace("site/standards/a.md", "site/a.md"))
        code, obj = self.run_field("area", infer=True)
        self.assertEqual((2, "sp-area-not-inferred", ["cli", "knowledge"]),
                         (code, obj["code"], obj["candidates"]))

    def test_value_and_clear_together_refuse(self):
        self.assertEqual("sp-scope-conflict", self.run_field("team", "core", clear=True)[1]["code"])

    def test_the_written_keys_are_the_ones_the_activity_feed_reads(self):
        before = self.backend.docs[1][1]
        self.run_field("team", "core")
        self.run_field("area", "cli")
        [(kind, fields, scope)] = activity.diff_events(before, self.backend.docs[1][1],
                                                        "plans", "plans")
        self.assertEqual(("field", ["area", "team"], {"team": "core", "area": "cli"}),
                         (kind, fields, scope))

    def test_the_verbs_are_published_as_writes(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual({"write"}, {CATALOG[f"specs_{f}"].cls for f in
                                     ("team", "area", "owner", "assignees")})


class TheCapture(Fixture):
    SUBJECTS = {"guide": {"name": "Guide", "description": "the manual", "team": "docs"}}

    def setUp(self):
        super().setUp()
        self.root = write_repo(tempfile.mkdtemp(dir=self.tmp.name),
                               {**DIRECTORY, "subjects": self.SUBJECTS})
        patcher = mock.patch.object(sys, "stdin", io.StringIO(""))
        patcher.start()
        self.addCleanup(patcher.stop)

    def new(self, **flags) -> tuple[int, dict]:
        args = {"name": "capture", "title": None, "verification": None, "subject": None,
                "type": None, "tags": None, "complexity": None, "card": None, "team": None,
                "area": None, **flags}
        code, raw = run_verb(create_mod.cmd_new, self.root, as_json=True, **args)
        return code, json.loads(raw)

    def test_the_subject_and_the_scope_are_persisted(self):
        code, obj = self.new(subject="guide", area="knowledge")
        fm = self.backend.read_spec(obj["id"])[0]["frontmatter"]
        self.assertEqual((0, "guide", "docs", "knowledge"),
                         (code, fm["subject"], fm["team"], fm["area"]))

    def test_an_explicit_team_wins_over_the_subject(self):
        _, obj = self.new(subject="guide", team="core")
        self.assertEqual("core", self.backend.read_spec(obj["id"])[0]["frontmatter"]["team"])

    def test_an_unknown_team_or_area_refuses_and_writes_nothing(self):
        before = len(self.backend.docs)
        self.assertEqual("sp-unknown-team", self.new(subject="guide", team="web")[1]["code"])
        self.assertEqual("sp-unknown-area", self.new(subject="guide", area="ghost")[1]["code"])
        self.assertEqual(before, len(self.backend.docs))

    def test_the_mcp_create_tool_carries_team_and_area(self):
        from quenching.specs.mcp import WRITES
        _, schema, build, *_ = WRITES["specs_create"]
        self.assertTrue({"team", "area"} <= set(schema["properties"]))
        self.assertEqual(["new", "x", "--team", "core", "--area", "cli"],
                         build({"name": "x", "team": "core", "area": "cli"}))


def _with(doc: str, line: str) -> str:
    head, rest = doc.split("\n---\n", 1)
    return f"{head}\n{line}\n---\n{rest}"


class ThreeSpecs(Fixture):
    """Spec 1 infers `knowledge` (team docs); 2 declares team core and owner ana; 3 sits in
    `specs` (team core) with bia assigned."""

    def setUp(self):
        super().setUp()
        self.backend.create_spec("plans", _with(DOC.replace("site/standards/a.md, site/b.md",
                                                            "README.md"),
                                                "team: core\nowner: ana"))
        self.backend.create_spec("plans", _with(DOC.replace(
            "site/standards/a.md, site/b.md", "pkg/bin/specs/x.py"),
            'assignees: ["bia"]'))

    def listing(self, **flags) -> dict:
        args = {"phase": None, "lean": False, "full": False, "limit": None, "offset": None,
                "contract": None, "team": None, "area": None, "owner": None, "assignee": None,
                **flags}
        code, raw = run_verb(read_mod.cmd_list, self.root, as_json=True, **args)
        self.assertEqual(0, code)
        return json.loads(raw)

    def ids(self, **flags) -> list:
        return [r["id"] for r in self.listing(**flags)["specs"]]


class TheReads(ThreeSpecs):
    def test_each_filter_narrows_the_lean_and_the_full_listing(self):
        for full in (False, True):
            with self.subTest(full=full):
                self.assertEqual([1, 2, 3], self.ids(full=full))
                self.assertEqual([2, 3], self.ids(full=full, team="core"))
                self.assertEqual([1], self.ids(full=full, area="knowledge"))
                self.assertEqual([2], self.ids(full=full, owner="ana-gh"))
                self.assertEqual([3], self.ids(full=full, assignee="bia"))
                self.assertEqual([], self.ids(full=full, team="core", area="knowledge"))

    def test_the_me_filter_is_the_actor(self):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.assertEqual([2], self.ids(owner="@me"))

    def test_the_rows_carry_the_scope_and_the_count_is_the_filtered_total(self):
        full = self.listing(full=True)
        self.assertEqual(("docs", "area", "knowledge", "inferred"),
                         tuple(full["specs"][0][k] for k in ("team", "teamVia", "area",
                                                             "areaVia")))
        lean = self.listing(team="core", limit=1)
        self.assertEqual((2, [2], 1), (lean["count"], [r["id"] for r in lean["specs"]],
                                       lean["nextOffset"]))
        self.assertEqual("core", lean["specs"][0]["team"])
        self.assertNotIn("team", self.listing()["specs"][0])

    def test_the_contract_validates_every_listing(self):
        for flags in ({}, {"full": True}, {"team": "core"}):
            with self.subTest(**flags):
                payload = self.listing(contract="management/v1", **flags)
                self.assertEqual([], contract.validate(payload, "specList"))

    def test_status_carries_the_scope_in_the_contract(self):
        code, raw = run_verb(read_mod.cmd_status, self.root, as_json=True, spec="3", epic=None,
                             no_fetch=False, contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual(0, code)
        self.assertEqual([], contract.validate(payload, "specStatus"))
        self.assertEqual(("core", "area", "specs", "inferred", ["bia"], []),
                         tuple(payload[k] for k in ("team", "teamVia", "area", "areaVia",
                                                    "assignees", "areaCandidates")))
        _, text = run_verb(read_mod.cmd_status, self.root, spec="3", epic=None, no_fetch=False)
        self.assertIn("scope: team core (area) · area specs (inferred) · assignees bia", text)

    def test_the_mcp_list_tool_takes_the_filters(self):
        from quenching.specs.mcp import TOOLS
        _, schema, build, _ = TOOLS["specs_list"]
        self.assertTrue({"team", "area", "owner", "assignee"} <= set(schema["properties"]))
        self.assertEqual(["list", "--lean", "--team", "core", "--owner", "@me"],
                         build({"team": "core", "owner": "@me"}))


class TheFrontAndTheAreasVerb(ThreeSpecs):
    def front(self, **flags) -> dict:
        args = {"front": True, "spec": None, "epic": None, "table": False, "columns": None,
                "order": "rank", "include_claimed": False, "limit": None, "autonomous": False,
                "team": None, "area": None, "owner": None, "assignee": None, **flags}
        code, raw = run_verb(next_mod.cmd_next, self.root, as_json=True, **args)
        self.assertEqual(0, code)
        return json.loads(raw)

    def test_the_front_is_narrowed_by_each_filter(self):
        self.assertEqual({1, 2, 3}, {c["id"] for c in self.front()["candidates"]})
        narrowed = self.front(team="core")
        self.assertEqual(({2, 3}, {"team": "core"}),
                         ({c["id"] for c in narrowed["candidates"]}, narrowed["scope"]))
        self.assertEqual([3], [c["id"] for c in self.front(assignee="bialima")["candidates"]])

    def test_the_mcp_next_tool_takes_the_filters_on_the_front_only(self):
        from quenching.specs.mcp import TOOLS, ToolArgs
        _, schema, build, _ = TOOLS["specs_next"]
        self.assertTrue({"team", "area", "owner", "assignee"} <= set(schema["properties"]))
        self.assertEqual(["next", "--front", "--area", "cli"], build({"area": "cli"}))
        with self.assertRaises(ToolArgs):
            build({"spec": "1", "team": "core"})

    def areas(self, **flags) -> tuple[int, str]:
        return run_verb(scope_mod.cmd_areas, self.root, **{"contract": None, "path": None,
                                                           **flags})

    def test_the_areas_verb_lists_and_answers_a_path(self):
        _, raw = self.areas(as_json=True, contract="management/v1")
        payload = json.loads(raw)
        self.assertEqual([], contract.validate(payload, "areaList"))
        self.assertEqual((3, ["core", "core", "docs"]),
                         (payload["count"], [a["team"] for a in payload["areas"]]))
        _, raw = self.areas(as_json=True, path="pkg/bin/specs/x.py")
        self.assertEqual(["specs"], [a["id"] for a in json.loads(raw)["areas"]])
        _, text = self.areas(path="README.md")
        self.assertIn("no area owns README.md", text)
        _, text = self.areas()
        self.assertIn("knowledge  team: docs  globs: site/**/*.md", text)

    def test_the_areas_verb_is_a_published_read(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual("read", CATALOG["specs_areas"].cls)


if __name__ == "__main__":
    unittest.main()
