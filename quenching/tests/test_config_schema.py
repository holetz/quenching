"""`quenching.config.schema` — one registry of every configuration key, held equal to the code that
reads the keys and to `plugin-configuration.md`'s table."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.config import main as config_main
from quenching.config.effective import DEFAULT_BLOCKS
from quenching.config.schema import (CATEGORIES, REGISTRY, SCOPES, TYPES, near_keys, unknown_leaves,
                                     validate)
from quenching.config.seed import flatten, seed_document
from quenching.git.conventions import GIT_CONVENTION_KEYS
from quenching.ops.config import OPS_CONFIG_KEYS
from quenching.specs.config import BRANCH_CONFIG_KEYS, CONFIG_KEYS
from quenching.specs.selective import load_release_stages, resolve_after_deploy, resolve_window

TABLE = (pathlib.Path(__file__).resolve().parent.parent / "references" / "specs-align"
         / "plugin-configuration.md").read_text()


def covered(key: str) -> bool:
    """`key` is a registry entry, or a leaf inside a catalog the registry holds."""
    parts = key.split(".")
    return any(".".join(parts[:n]) in REGISTRY for n in range(1, len(parts) + 1))


def table_keys() -> list[str]:
    rows = []
    for line in TABLE[TABLE.index("| Key |"):].splitlines()[2:]:
        if not line.startswith("| "):
            break
        rows.append(line)
    keys = []
    for row in rows:
        first = row.split(" | ")[0]
        keys += re.findall(r"`([A-Za-z.]+)`", first)
    return keys


class EveryEntryIsComplete(unittest.TestCase):
    def test_each_entry_has_copy_in_both_languages_a_category_and_a_scope(self):
        categories = {cid for cid, _en, _pt in CATEGORIES}
        for key, entry in REGISTRY.items():
            with self.subTest(key=key):
                self.assertIn(entry["scope"], SCOPES)
                self.assertIn(entry["category"], categories)
                self.assertIn(entry["type"], TYPES)
                for lang in ("en", "pt-BR"):
                    self.assertTrue(entry["copy"][lang]["title"].strip())
                    self.assertTrue(entry["copy"][lang]["summary"].strip())
                if entry["type"] == "enum" and entry["default"] is not None:
                    self.assertIn(entry["default"], entry["choices"])

    def test_every_category_holds_a_key(self):
        used = {e["category"] for e in REGISTRY.values()}
        self.assertEqual(used, {cid for cid, _en, _pt in CATEGORIES})

    def test_the_projections_copy_names_the_setup_workflow_and_the_review_seed(self):
        entry = REGISTRY["shared.projections"]
        for lang in ("en", "pt-BR"):
            summary = entry["copy"][lang]["summary"]
            self.assertIn(".github/workflows/copilot-setup-steps.yml", summary)
            self.assertIn("REVIEW.md", summary)


class TheRegistryCoversTheReaders(unittest.TestCase):
    def test_the_seed_and_the_default_blocks(self):
        for leaf in flatten(seed_document(".")):
            self.assertTrue(covered(leaf), leaf)
        for (ns, key), defaults in DEFAULT_BLOCKS.items():
            for leaf in flatten(defaults, f"{ns}.{key}"):
                self.assertTrue(covered(leaf), leaf)

    def test_the_namespace_adapters(self):
        specs = {k for k in CONFIG_KEYS if k != "backend"} | set(BRANCH_CONFIG_KEYS)
        shared = {"worktreeSetup", "sharedPaths", "hooks", "profiles"}
        for key in specs - shared:
            self.assertTrue(covered(f"specs.{key}"), key)
        for key in shared | {"regenerablePaths", "contextBudgets", "okfValidate", "workHost",
                             "worktreeSlots", "autonomy", "gitConventions"}:
            self.assertTrue(any(k.startswith(f"shared.{key}") for k in REGISTRY), key)
        for key in GIT_CONVENTION_KEYS:
            self.assertIn(f"shared.gitConventions.{key}", REGISTRY)
        for key in OPS_CONFIG_KEYS:
            self.assertIn(f"ops.{key}", REGISTRY)
        self.assertIn("backend", REGISTRY)


class TheTableMatches(unittest.TestCase):
    def test_table_rows_and_registry_name_the_same_keys(self):
        rows = table_keys()
        for key in rows:
            self.assertTrue(key in REGISTRY or any(k.startswith(key + ".") for k in REGISTRY),
                            f"table row {key} has no registry entry")
        for key in REGISTRY:
            self.assertTrue(any(key == row or key.startswith(row + ".") for row in rows),
                            f"registry key {key} has no table row")


class Validation(unittest.TestCase):
    def test_types_ranges_and_catalogs(self):
        self.assertEqual(validate("shared.worktreeSlots.max", 6), (6, None))
        self.assertIsNotNone(validate("shared.worktreeSlots.max", 0)[1])
        self.assertIsNotNone(validate("shared.worktreeSlots.max", True)[1])
        self.assertIsNotNone(validate("shared.autonomy.merge", "sometimes")[1])
        self.assertEqual(validate("specs.subjects", {}), ({}, None))
        self.assertIsNotNone(validate("specs.subjects", [])[1])
        self.assertIsNotNone(validate("nope.key", 1)[1])
        self.assertEqual(validate("shared.sharedPaths", ["a"]), (["a"], None))

    def test_the_portal_accent_is_a_six_digit_hex_color(self):
        key = "shared.portal.brand.accent"
        self.assertEqual(validate(key, "#1A7f5c"), ("#1A7f5c", None))
        for bad in ("1a7f5c", "#fff", "#1a7f5c;}", "red", "url(x)", "#1a7f5c\n", ""):
            with self.subTest(value=bad):
                self.assertIsNotNone(validate(key, bad)[1])

    def test_the_branch_flow_keys_are_project_keys(self):
        for key in ("shared.git.integrationBranch", "shared.git.releaseBranch",
                    "shared.ci.integrationEnforce"):
            with self.subTest(key=key):
                self.assertEqual(REGISTRY[key]["scope"], "project")
                self.assertIsNone(REGISTRY[key]["default"])
        self.assertEqual(validate("shared.git.integrationBranch", "develop"), ("develop", None))
        self.assertIsNotNone(validate("shared.ci.integrationEnforce", "sometimes")[1])
        self.assertEqual([], unknown_leaves({"shared": {
            "git": {"integrationBranch": "develop", "releaseBranch": "main"},
            "ci": {"enforce": "required", "integrationEnforce": "off"}}}))

    def test_the_commit_subject_patterns_key_is_an_opt_in_project_list(self):
        entry = REGISTRY["shared.git.subjectPatterns"]
        self.assertEqual(("strings", "project", None),
                         (entry["type"], entry["scope"], entry["default"]))
        self.assertEqual((["^release: "], None),
                         validate("shared.git.subjectPatterns", ["^release: "]))
        self.assertIsNotNone(validate("shared.git.subjectPatterns", "^release: ")[1])

    def test_the_branch_naming_key_defaults_to_plan(self):
        entry = REGISTRY["shared.git.branchNaming"]
        self.assertEqual(("enum", "project", "plan", ["plan", "semantic"]),
                         (entry["type"], entry["scope"], entry["default"], entry["choices"]))
        self.assertIsNotNone(validate("shared.git.branchNaming", "ticket")[1])

    def test_the_protect_branches_key_is_an_opt_in_project_boolean(self):
        entry = REGISTRY["shared.git.protectBranches"]
        self.assertEqual(("boolean", "project", False),
                         (entry["type"], entry["scope"], entry["default"]))
        self.assertEqual((True, None), validate("shared.git.protectBranches", True))
        self.assertIsNotNone(validate("shared.git.protectBranches", "yes")[1])

    def test_the_leak_check_key_warns_by_default(self):
        entry = REGISTRY["shared.git.leakCheck"]
        self.assertEqual(("enum", "project", "warn", ["warn", "block"]),
                         (entry["type"], entry["scope"], entry["default"], entry["choices"]))
        self.assertIsNotNone(validate("shared.git.leakCheck", "off")[1])

    def test_the_selective_promotion_keys_are_project_keys(self):
        entry = REGISTRY["shared.git.promotion"]
        self.assertEqual(("enum", "project", "merge", ["merge", "selective"]),
                         (entry["type"], entry["scope"], entry["default"], entry["choices"]))
        self.assertEqual(("selective", None), validate("shared.git.promotion", "selective"))
        self.assertIsNotNone(validate("shared.git.promotion", "squash")[1])
        self.assertEqual(("strings", "project", None),
                         tuple(REGISTRY["shared.git.generated"][k]
                               for k in ("type", "scope", "default")))
        self.assertEqual(("string", "project", None),
                         tuple(REGISTRY["shared.git.regenerate"][k]
                               for k in ("type", "scope", "default")))
        self.assertEqual([], unknown_leaves({"shared": {"git": {
            "integrationBranch": "develop", "promotion": "selective",
            "generated": ["gen/**"], "regenerate": "make gen"}}}))

    def test_the_hotfix_key_is_an_opt_in_project_object(self):
        entry = REGISTRY["shared.git.hotfix"]
        self.assertEqual(("object", "project", None),
                         (entry["type"], entry["scope"], entry["default"]))
        self.assertEqual([], unknown_leaves({"shared": {"git": {"hotfix": {
            "preflight": [{"paths": ["jobs/**"], "run": "make preflight"}]}}}}))

    def test_the_test_required_key_is_an_opt_in_project_object(self):
        entry = REGISTRY["shared.git.testRequired"]
        self.assertEqual(("object", "project", None),
                         (entry["type"], entry["scope"], entry["default"]))
        self.assertEqual([], unknown_leaves({"shared": {"git": {"testRequired": {
            "code": ["src/**"], "tests": ["tests/**"], "mode": "block"}}}}))

    def test_the_auto_compact_keys(self):
        self.assertEqual(("integer", "either", 0),
                         tuple(REGISTRY["shared.cache.autoCompactMinutes"][k] for k in ("type", "scope", "default")))
        self.assertEqual(("integer", "either", 100_000),
                         tuple(REGISTRY["shared.cache.autoCompactMinTokens"][k] for k in ("type", "scope", "default")))
        self.assertEqual(validate("shared.cache.autoCompactMinutes", 0), (0, None))
        self.assertIsNotNone(validate("shared.cache.autoCompactMinutes", -1)[1])
        self.assertIsNotNone(validate("shared.cache.autoCompactMinTokens", "big")[1])
        self.assertIn(("shared", "cache"), DEFAULT_BLOCKS)
        self.assertEqual((0, 100_000), (DEFAULT_BLOCKS[("shared", "cache")]["autoCompactMinutes"],
                                        DEFAULT_BLOCKS[("shared", "cache")]["autoCompactMinTokens"]))

    def test_the_quota_band_keys(self):
        self.assertEqual(validate("shared.quota.intervalSeconds", 60), (60, None))
        self.assertIsNotNone(validate("shared.quota.intervalSeconds", 59)[1])
        self.assertIsNotNone(validate("shared.quota.warnPercent", 101)[1])
        self.assertIsNotNone(validate("shared.quota.showSonnet", "yes")[1])
        self.assertEqual(REGISTRY["shared.quota.intervalSeconds"]["scope"], "machine")
        for (ns, key), defaults in DEFAULT_BLOCKS.items():
            if (ns, key) == ("shared", "quota"):
                self.assertEqual(defaults, {"warnPercent": 70, "dangerPercent": 90,
                                            "intervalSeconds": 300, "showSonnet": True})
                break
        else:
            self.fail("shared.quota has no default block")


class Guidance(unittest.TestCase):
    """`shared.guidance.<flow>` is registry-only: the registry refuses an empty directive and names a
    sub-key nothing reads."""

    def test_each_flow_takes_a_non_empty_prose_directive(self):
        for flow in ("autopilot", "improve", "execute", "review"):
            key = f"shared.guidance.{flow}"
            self.assertEqual("x", validate(key, "x")[0])
            self.assertIn("non-empty", validate(key, "  ")[1])
            self.assertEqual("project", REGISTRY[key]["scope"])

    def test_the_flow_that_reads_a_key_names_it(self):
        root = pathlib.Path(__file__).resolve().parents[1] / "skills"
        for flow, body in (
                ("autopilot", "quenching-specs/references/autopilot.md"),
                ("improve", "quenching-specs/references/improve.md"),
                ("execute", "quenching-specs/references/specs-execute/step-2-tree-isolation-state.md"),
                ("review", "quenching-git/references/pr-review.md")):
            with self.subTest(flow=flow):
                self.assertIn(f"`shared.guidance.{flow}`", (root / body).read_text(encoding="utf-8"))

    def test_an_unknown_flow_is_named(self):
        self.assertEqual(["shared.guidance.autopilto"],
                         unknown_leaves({"shared": {"guidance": {"autopilot": "a",
                                                                 "autopilto": "b"}}}))

    def test_the_removed_develop_key_is_dead_and_not_offered_as_a_rename(self):
        unknown = unknown_leaves({"shared": {"guidance": {"develop": "a"}}})
        self.assertEqual(["shared.guidance.develop"], unknown)
        self.assertEqual({}, near_keys(unknown))


def unread_keys(keys) -> list[str]:
    """The `keys` nothing reads. A key is read when a skill, reference or agent body writes its full
    name, or a code file holds its last name as a literal or attribute and names its parent. A
    `shared.guidance.*` key is prose for a flow, so only the body counts. The search is textual: a
    generic name sharing a file with its parent's passes."""
    repo = pathlib.Path(__file__).resolve().parents[2]
    skip = {"schema.py", "seed.py", "plugin-configuration.md"}
    prose, code = [], []
    for base in ("quenching", "integrations", "scripts"):
        for folder, folders, names in os.walk(repo / base):
            folders[:] = [f for f in folders
                          if f not in ("tests", "test", "node_modules", "__pycache__", ".venv", "dist")]
            for name in names:
                path = pathlib.Path(folder) / name
                where = path.relative_to(repo).parts
                if name in skip or ".test." in name:
                    continue
                if path.suffix == ".md":
                    if where[0] == "quenching" and where[1] in ("skills", "references", "agents"):
                        prose.append(path.read_text(encoding="utf-8"))
                elif path.suffix in (".py", ".ts", ".tsx", ".js", ".sh") or "githooks" in where:
                    code.append(path.read_text(encoding="utf-8"))
    out = []
    for key in keys:
        parts = key.split(".")
        if any(re.search(re.escape(key) + r"\b", text) for text in prose):
            continue
        leaf = re.compile(r"""["']%s["']|\.%s\b""" % (parts[-1], parts[-1]))
        parent = re.compile(r"\b%s\b" % parts[-2] if len(parts) > 1 else "", re.IGNORECASE)
        if key.startswith("shared.guidance.") or not any(
                key in text or leaf.search(text) and parent.search(text) for text in code):
            out.append(key)
    return out


class EveryKeyIsRead(unittest.TestCase):
    def test_no_registered_key_is_unread(self):
        self.assertEqual([], unread_keys(REGISTRY))

    def test_a_key_nothing_reads_is_refused(self):
        made_up = ["shared.guidance.develop", "shared.autonomy." + "nobody" + "Reads"]
        self.assertEqual(made_up, unread_keys(made_up))


class UnknownLeaves(unittest.TestCase):
    """A leaf nothing reads is named, so a typo never yields a default in silence."""

    def test_the_seed_and_this_repository_declare_nothing_unknown(self):
        self.assertEqual([], unknown_leaves(seed_document(".")))
        repo = pathlib.Path(__file__).resolve().parents[2] / ".agents" / "quenching.json"
        self.assertEqual([], unknown_leaves(json.loads(repo.read_text())))

    def test_a_typo_inside_a_known_namespace_is_named(self):
        self.assertEqual(["shared.autonomy.maxWorker"],
                         unknown_leaves({"backend": "git",
                                         "shared": {"autonomy": {"maxWorker": 8}}}))
        self.assertEqual(["specs.backend"], unknown_leaves({"specs": {"backend": "git"}}))

    def test_what_the_code_reads_stays_silent(self):
        self.assertEqual([], unknown_leaves({
            "shared": {"subjects": {"x": {"name": "X"}}, "hooks": {"e": []},
                       "autonomy": {}},
            "specs": {"worktreeSetup": "make", "store": {"anything": 1},
                      "subjects": {"y": {}}, "card": {"provider": "none"}},
            "proof": {"layers": {"unit": {"x": 1}}},
            "unrelated": {"top": 1}}))

    def test_the_release_test_cost_block_is_read(self):
        """Spec 2697: `specs.release.testCost` (object) and `testIndex` are project keys the
        registry knows, so a target declaring them gets no unknown-leaf finding."""
        self.assertEqual([], unknown_leaves({"specs": {"release": {
            "testCost": {"threshold": 100, "currency": "BRL", "estimate": "python3 est.py",
                         "actual": "python3 act.py", "timeoutSeconds": 60},
            "testIndex": "tests/specs/{id}/tests.txt"}}}))
        for key in ("specs.release.testCost", "specs.release.testIndex"):
            self.assertEqual("project", REGISTRY[key]["scope"])
        self.assertEqual("object", REGISTRY["specs.release.testCost"]["type"])
        self.assertEqual(["specs.release.testCst"],
                         unknown_leaves({"specs": {"release": {"testCst": {}}}}))

    def test_the_release_window_commands_are_read_and_a_bad_shape_refuses(self):
        """Spec 2698: `specs.release.window` is a project key; both commands are optional."""
        self.assertEqual([], unknown_leaves({"specs": {"release": {
            "window": {"open": "make shadow", "close": "make unshadow"}}}}))
        self.assertEqual(("object", "project"), (REGISTRY["specs.release.window"]["type"],
                                                 REGISTRY["specs.release.window"]["scope"]))
        self.assertEqual((None, {}), resolve_window(None))
        self.assertEqual(({"open": "make shadow", "close": None, "ignore": []}, {}),
                         resolve_window({"open": " make shadow "}))
        for raw in ("make shadow", {"opens": "x"}, {"open": ""}, {"close": ["x"]}):
            value, error = resolve_window(raw)
            self.assertIsNone(value)
            self.assertEqual(("sp-selective-config-invalid", 2), (error["code"], error["exit"]))

    def test_the_release_window_ignore_is_a_list_of_globs(self):
        """Spec 2739: `ignore` sits beside the commands and is judged apart from them."""
        self.assertEqual([], unknown_leaves({"specs": {"release": {
            "window": {"ignore": ["docs/**"]}}}}))
        self.assertEqual(({"open": None, "close": None, "ignore": ["docs/**", "a.yml"]}, {}),
                         resolve_window({"ignore": [" docs/** ", "a.yml"]}))
        for ignore in ("docs/**", {"a": 1}, None, [1], [""], ["ok", ["x"]]):
            value, error = resolve_window({"ignore": ignore})
            self.assertIsNone(value)
            self.assertEqual("sp-selective-config-invalid", error["code"])
            self.assertIn("specs.release.window.ignore", error["message"])

    def test_the_release_stage_keys_are_read_and_a_bad_shape_refuses(self):
        """Spec 2701: what turns the stages of a release on; `publish: false` stays distinct from
        undeclared."""
        declared = {"executorRoot": "tests/releases/{id}/", "run": "make release-tests",
                    "publish": False, "workItemType": "Release"}
        self.assertEqual([], unknown_leaves({"specs": {"release": declared}}))
        for key in declared:
            self.assertEqual(("project", None), (REGISTRY[f"specs.release.{key}"]["scope"],
                                                 REGISTRY[f"specs.release.{key}"]["default"]))

        def load(block):
            with mock.patch("quenching.specs.selective.repository_document",
                            return_value=({"specs": {"release": block}}, {}, None)):
                return load_release_stages(".")

        nothing = {"testCost": None, "testIndex": None}
        self.assertEqual(({**nothing, **declared}, {}), load(declared))
        self.assertEqual(({**nothing, **dict.fromkeys(declared)}, {}), load({}))
        for bad in ({"executorRoot": "tests/releases/"}, {"executorRoot": "/abs/{id}"},
                    {"executorRoot": "a/../../{id}"}, {"executorRoot": "C:\\x\\{id}"},
                    {"run": " "}, {"run": ["make"]}, {"publish": "false"}, {"workItemType": 3},
                    {"testCost": {"threshold": -1}}):
            value, error = load(bad)
            self.assertIsNone(value, bad)
            self.assertEqual(("sp-selective-config-invalid", 2), (error["code"], error["exit"]))

    def test_the_steps_after_a_deploy_are_read_and_a_bad_shape_refuses(self):
        """Spec 3306: `specs.release.afterDeploy` is a project key; nothing runs with no `confirm`."""
        step = {"name": "announce", "preview": "a --dry-run", "apply": "a"}
        declared = {"confirm": "deployed {sha}", "steps": [step], "specSteps": "ops/{id}.json"}
        self.assertEqual([], unknown_leaves({"specs": {"release": {"afterDeploy": declared}}}))
        self.assertEqual(("object", "project"), (REGISTRY["specs.release.afterDeploy"]["type"],
                                                 REGISTRY["specs.release.afterDeploy"]["scope"]))
        self.assertEqual((None, {}), resolve_after_deploy(None))
        self.assertEqual(({**declared, "steps": [{**step, "on": ["release", "hotfix"]}], "runner": "flow",
                           "results": None, "timeoutSeconds": 600}, {}), resolve_after_deploy(declared))
        piped = {"confirm": "c", "runner": "pipeline", "results": "r", "steps": [{"name": "announce"}]}
        self.assertEqual({}, resolve_after_deploy(piped)[1])
        for bad in ("make", {"steps": [step]}, {**declared, "confirm": " "}, {**declared, "step": []},
                    {**declared, "steps": step}, {**declared, "steps": [{"name": "x", "apply": "a"}]},
                    {**declared, "steps": [step, step]}, {**declared, "steps": [{**step, "name": "A b"}]},
                    {**declared, "steps": [{**step, "on": ["promote"]}]}, {**declared, "steps": [{**step, "on": []}]},
                    {**declared, "specSteps": "ops/x.json"}, {**declared, "specSteps": "../{id}"},
                    {**declared, "runner": "robot"}, {**declared, "runner": "pipeline"},
                    {**declared, "results": "r"}, {**declared, "timeoutSeconds": 0}):
            value, error = resolve_after_deploy(bad)
            self.assertIsNone(value, bad)
            self.assertEqual(("sp-selective-config-invalid", 2), (error["code"], error["exit"]))

    def test_the_release_calendar_is_read(self):
        """Spec 2700: `maxAgeDays` and `cadence` are project keys the registry knows."""
        self.assertEqual([], unknown_leaves({"specs": {"release": {
            "maxAgeDays": 45, "cadence": {"days": 14, "anchor": "2026-12-01"}}}}))
        for key, kind in (("specs.release.maxAgeDays", "integer"),
                          ("specs.release.cadence", "object")):
            self.assertEqual(("project", kind, None),
                             (REGISTRY[key]["scope"], REGISTRY[key]["type"],
                              REGISTRY[key]["default"]))


class SchemaVerb(unittest.TestCase):
    def test_schema_json_lists_categories_and_keys(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(config_main(["schema", "--json"]), 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(len(payload["categories"]), len(CATEGORIES))
        self.assertEqual({k["key"] for k in payload["keys"]}, set(REGISTRY))



class SetAndUnset(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        os.makedirs(os.path.join(self.repo, ".agents"))
        self.project = os.path.join(self.repo, ".agents", "quenching.json")
        self.local = os.path.join(self.repo, ".agents", "quenching.local.json")
        with open(self.project, "w") as fh:
            json.dump({"backend": "git", "shared": {"zeta": 1, "autonomy": {"merge": "never"},
                                                    "alpha": 2}}, fh)
        patch = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG":
                                             os.path.join(self.repo, "no-user.json")})
        patch.start()
        self.addCleanup(patch.stop)

    def cq(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = config_main(["--root", self.repo, *argv, "--json"])
        return code, json.loads(buf.getvalue())

    def test_set_validates_the_type_and_keeps_every_other_key_in_order(self):
        code, out = self.cq("set", "shared.autonomy.maxWorkers", "5", "--layer", "project")
        self.assertEqual(code, 0, out)
        with open(self.project) as fh:
            doc = json.load(fh)
        self.assertEqual(list(doc["shared"]), ["zeta", "autonomy", "alpha"])
        self.assertEqual(doc["shared"]["autonomy"], {"merge": "never", "maxWorkers": 5})
        code, out = self.cq("set", "shared.autonomy.maxWorkers", "nine", "--layer", "project")
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "cq-config-value-invalid")

    def test_set_refuses_a_mount_that_names_no_routed_pillar(self):
        code, out = self.cq("set", "shared.mcp", '{"mount": "specs,nobody"}', "--layer", "project")
        self.assertEqual((2, "cq-config-value-invalid"), (code, out["code"]), out)
        self.assertIn("nobody", out["message"])
        with open(self.project) as fh:
            self.assertNotIn("mcp", json.load(fh)["shared"])
        for mount in ("all", "core", "specs,git"):
            code, out = self.cq("set", "shared.mcp", json.dumps({"mount": mount}), "--layer", "project")
            self.assertEqual(0, code, out)

    def test_set_refuses_unknown_keys_and_project_keys_in_the_local_layer(self):
        self.assertEqual(self.cq("set", "shared.nope", "1", "--layer", "local")[1]["code"],
                         "cq-config-key-unknown")
        self.assertEqual(self.cq("set", "shared.worktreeSetup", "make",
                                 "--layer", "local")[1]["code"], "cq-config-scope-project")
        self.assertFalse(os.path.exists(self.local))

    def test_the_first_local_write_excludes_the_file_from_git_once(self):
        code, out = self.cq("set", "shared.worktreeSlots.max", "6", "--layer", "local")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["excluded"])
        self.cq("set", "shared.worktreeSlots.min", "2", "--layer", "local")
        with open(os.path.join(self.repo, ".git", "info", "exclude")) as fh:
            self.assertEqual(fh.read().count("/.agents/quenching.local.json"), 1)
        status = subprocess.run(["git", "-C", self.repo, "status", "--porcelain",
                                 "--untracked-files=all"], capture_output=True, text=True).stdout
        self.assertNotIn("quenching.local.json", status)
        with open(self.local) as fh:
            self.assertEqual(json.load(fh), {"shared": {"worktreeSlots": {"max": 6, "min": 2}}})

    def test_unset_removes_the_key_and_the_blocks_it_empties(self):
        self.cq("set", "shared.worktreeSlots.max", "6", "--layer", "local")
        code, out = self.cq("unset", "shared.worktreeSlots.max", "--layer", "local")
        self.assertEqual((code, out["changed"], out["previous"]), (0, True, 6))
        with open(self.local) as fh:
            self.assertEqual(json.load(fh), {})

    def test_schema_values_show_the_layer(self):
        self.cq("set", "shared.worktreeSlots.max", "6", "--layer", "local")
        _code, out = self.cq("schema", "--values")
        got = out["values"]["shared.worktreeSlots.max"]
        self.assertEqual((got["value"], got["source"]), (6, "local"))
        self.assertEqual(out["values"]["shared.autonomy.merge"]["source"], "repository")

    def test_schema_filters_by_category_and_prefix(self):
        _code, out = self.cq("schema", "--category", "autonomy", "--key", "shared.autonomy.max")
        self.assertEqual([k["key"] for k in out["keys"]],
                         ["shared.autonomy.maxWorkers", "shared.autonomy.maxLaunches"])
        self.assertEqual([c["id"] for c in out["categories"]], ["autonomy"])
        _code, out = self.cq("schema", "--key", "proof.")
        self.assertTrue(out["keys"] and all(k["key"].startswith("proof.") for k in out["keys"]))

    def test_an_unknown_category_is_refused(self):
        code, out = self.cq("schema", "--category", "nope")
        self.assertEqual((code, out["code"]), (2, "cq-config-category-unknown"))

    def test_a_key_prefix_matching_nothing_is_refused_with_the_closest_keys(self):
        code, out = self.cq("schema", "--key", "shared.autonomy.maxWorker")
        self.assertEqual(code, 0)
        code, out = self.cq("schema", "--key", "shared.autonomy.maxWorkerz")
        self.assertEqual((code, out["code"]), (2, "cq-config-key-unknown"))
        self.assertIn("shared.autonomy.maxWorkers", out["remedy"])
        code, out = self.cq("schema", "--key", "zzzzzz")
        self.assertEqual((code, out["code"]), (2, "cq-config-key-unknown"))

    def test_schema_values_carry_the_file_each_value_came_from(self):
        self.cq("set", "shared.worktreeSlots.max", "6", "--layer", "local")
        _code, out = self.cq("schema", "--values", "--key", "shared.")
        self.assertTrue(out["values"]["shared.worktreeSlots.max"]["path"].endswith(
            ".agents/quenching.local.json"))
        self.assertTrue(out["values"]["shared.autonomy.merge"]["path"].endswith(
            ".agents/quenching.json"))
        self.assertIsNone(out["values"]["shared.worktreeSlots.min"]["path"])
        self.assertNotIn("proof.proofRoot", out["values"])


if __name__ == "__main__":
    unittest.main()
