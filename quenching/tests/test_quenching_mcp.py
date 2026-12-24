"""`quenching-mcp` — the catalog of CLI verbs served as MCP tools over the common core.

The schemas are derived from each pillar's own parser, so these tests read the parser back and
compare; the calls dispatch in-process through the `cq` router against a throwaway git repo.
"""
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import catalog, cli, server

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
CQ = PLUGIN / "assets" / "bin" / "cq"


def rpc(request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def git_repo(tmp: str) -> str:
    subprocess.run(["git", "init", "-q", "-b", "main", tmp], check=True)
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid")):
        subprocess.run(["git", "-C", tmp, "config", key, value], check=True)
    pathlib.Path(tmp, "a.txt").write_text("a\n", encoding="utf-8")
    subprocess.run(["git", "-C", tmp, "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", tmp, "commit", "-qm", "one"], check=True)
    return tmp


class Catalog(unittest.TestCase):
    def test_every_row_resolves_to_a_verb_of_its_pillar(self):
        for name, row in catalog.CATALOG.items():
            with self.subTest(name):
                self.assertIn(row.cls, catalog.CLASSES)
                self.assertIn(row.pillar, catalog.router().PILLARS)
                self.assertTrue(name.startswith(row.pillar + "_"))
                catalog.resolve(row)

    def test_every_catalogued_verb_carries_a_help_summary(self):
        for name, row in catalog.CATALOG.items():
            with self.subTest(name):
                self.assertTrue(catalog.resolve(row).help, f"{name}: add_parser without help=")

    def test_the_long_running_verbs_are_not_catalogued(self):
        paths = {(row.pillar, row.path) for row in catalog.CATALOG.values()}
        for verb in (("specs", ("serve",)), ("portal", ("serve",)), ("specs", ("mcp",))):
            self.assertNotIn(verb, paths)

    def test_the_external_class_names_the_moves_that_leave_the_machine(self):
        external = {n for n, r in catalog.CATALOG.items() if r.cls == "external"}
        self.assertTrue({"git_push", "git_pr_create", "git_pr_merge", "git_pr_record"} <= external)
        self.assertTrue(catalog.annotations(catalog.CATALOG["git_pr_merge"])["destructiveHint"])


class ToolNames(unittest.TestCase):
    def test_a_verb_prefix_names_every_logical_tool_under_it(self):
        self.assertEqual(catalog.verb_names(("specs", "status")),
                         ["specs_epic_progress", "specs_status"])
        self.assertEqual(catalog.verb_names(("git", "history")),
                         ["git_history_diff", "git_history_log", "git_history_show"])
        self.assertEqual(catalog.verb_names(("components", "read")), ["components_read"])

    def test_a_grant_names_the_published_groups_of_its_verbs(self):
        self.assertEqual(catalog.tool_names(("specs", "status")), ["specs_read"])
        self.assertEqual(catalog.tool_names(("git", "pr")), ["git_external", "git_read"])
        self.assertEqual(catalog.tool_names(("components", "read")), ["components_read"])

    def test_no_prefix_is_the_whole_server_and_an_unknown_verb_is_nothing(self):
        every = catalog.verb_names()
        self.assertTrue(set(catalog.CATALOG) <= set(every))
        self.assertIn("specs_section_write", every)
        self.assertEqual(catalog.verb_names(("specs", "scrub")), [])
        self.assertEqual(catalog.tool_names(("specs", "scrub")), [])
        self.assertIn("specs_write", catalog.tool_names())
        self.assertLessEqual(len(catalog.tool_names()), 24)

    def test_a_published_name_resolves_to_its_pillar(self):
        self.assertEqual("git", catalog.pillar_of("git_external"))
        self.assertEqual("specs", catalog.pillar_of("specs_read"))
        self.assertIsNone(catalog.pillar_of("nope_read"))

    def test_the_verbs_references_cite_are_catalogued(self):
        for name, cls in (("specs_doctor", "read"), ("specs_schedule", "read"),
                          ("specs_title", "write"), ("specs_depends", "write"),
                          ("config_schema", "read"), ("config_set", "write")):
            with self.subTest(name):
                self.assertEqual(catalog.CATALOG[name].cls, cls)


class Schema(unittest.TestCase):
    def test_the_schema_is_the_parser_read_back(self):
        verb = catalog.resolve(catalog.CATALOG["components_read"])
        shape = catalog.schema(verb)
        self.assertFalse(shape["additionalProperties"])
        self.assertEqual(shape["required"], ["path"])
        props = shape["properties"]
        self.assertEqual(props["rules_only"]["type"], "boolean")
        self.assertEqual(props["sections"]["type"], "array")
        self.assertEqual(props["root"], server.ROOT)  # the one call's tree, never the verb's flag
        self.assertNotIn("json", props)

    def test_choices_become_an_enum_and_int_an_integer(self):
        props = catalog.schema(catalog.resolve(catalog.CATALOG["git_history_log"]))["properties"]
        self.assertEqual(props["max_count"]["type"], "integer")
        self.assertNotIn("kind", props)  # filled by the verb path
        self.assertEqual(props["revs"]["type"], "array")

    def test_a_flag_added_to_the_parser_reaches_the_tool_unedited(self):
        verb = catalog.resolve(catalog.CATALOG["git_base"])
        verb.parser.add_argument("--fresh-flag", choices=["a", "b"], help="new")
        props = catalog.schema(verb)["properties"]
        self.assertEqual(props["fresh_flag"], {"type": "string", "enum": ["a", "b"],
                                               "description": "new"})

    def test_every_option_of_every_tool_is_typed(self):
        for name, row in catalog.CATALOG.items():
            for prop in catalog.schema(catalog.resolve(row))["properties"].values():
                kind = ["string"] if prop["type"] == ["string", "integer"] else [prop["type"]]
                self.assertIn(kind[0], ("boolean", "string", "integer", "number", "array"), name)


class Argv(unittest.TestCase):
    def test_an_integer_handed_over_as_decimal_text_is_the_same_call(self):
        row = catalog.CATALOG["git_history_log"]
        base = {"revs": ["HEAD"]}
        as_int, _ = catalog.argv(row, {**base, "max_count": 5}, "/repo")
        self.assertEqual(as_int, catalog.argv(row, {**base, "max_count": "5"}, "/repo")[0])
        for bad in ("x", "5.5", "", True, 5.5):
            with self.assertRaises(server.ToolArgs, msg=repr(bad)):
                catalog.argv(row, {**base, "max_count": bad}, "/repo")

    def test_an_unknown_argument_suggests_the_only_free_one_and_never_applies_it(self):
        def refusal(name, args):
            with self.assertRaises(server.ToolArgs) as raised:
                catalog.argv(catalog.CATALOG[name], args, "/repo")
            return str(raised.exception)

        for name, free in (("specs_title", "title"), ("specs_verification", "policy"),
                           ("specs_tags", "value")):
            self.assertEqual(refusal(name, {"spec": 1, "wrong": "x"}),
                             f"unknown argument(s): wrong; did you mean `{free}`?")
        for name, args in (("specs_title", {"spec": 1, "value": "x", "other": "y"}),
                           ("specs_title", {"spec": 1, "title": "t", "value": "x"}),
                           ("specs_milestone", {"spec": 1, "wrong": "x"})):
            self.assertNotIn("did you mean", refusal(name, args), (name, args))
        # A boolean or a call missing its required `spec` would get a suggestion worse than none.
        for name, args in (("config_init", {"dry_run": True}), ("specs_title", {"sepc": 1}),
                           ("specs_title", {"id": 1})):
            self.assertNotIn("did you mean", refusal(name, args), (name, args))

    def test_options_go_as_flag_equals_value_and_the_server_adds_json(self):
        cmd, as_json = catalog.argv(catalog.CATALOG["components_read"],
                                    {"path": "x.md", "sections": ["A", "B"], "rules_only": True},
                                    "/repo")
        self.assertTrue(as_json)
        self.assertEqual(cmd, ["components", "read", "--sections=A",
                               "--sections=B", "--rules-only", "--json", "x.md"])

    def test_a_pillar_with_router_root_gets_the_workspace_as_root(self):
        cmd, as_json = catalog.argv(catalog.CATALOG["ops_doctor"], {}, "/repo")
        self.assertEqual(cmd[:3], ["--root", "/repo", "ops"])
        self.assertTrue(as_json)
        self.assertEqual(cmd[-1], "--json")

    def test_components_never_receives_the_workspace_as_its_surface_root(self):
        # `cq components --root` is the surface root holding commands/, not the workspace: the
        # workspace reaches it as the cwd, where its nearest-.claude/ discovery starts.
        for name, row in catalog.CATALOG.items():
            if row.pillar == "components":
                args = {"path": "x.md"} if name == "components_read" else {}
                try:
                    cmd, _ = catalog.argv(row, args, "/repo")
                except server.ToolArgs:
                    continue
                self.assertNotIn("/repo", " ".join(cmd), name)

    def test_an_option_value_may_span_lines_but_a_positional_may_not(self):
        cmd, _ = catalog.argv(catalog.CATALOG["git_pr_create"],
                              {"base": "main", "head": "b", "title": "t",
                               "body": "## Summary\n\nline"}, "/repo")
        self.assertIn("--body=## Summary\n\nline", cmd)
        with self.assertRaises(server.ToolArgs):
            catalog.argv(catalog.CATALOG["components_read"], {"path": "a\nb.md"}, "/repo")
        with self.assertRaises(server.ToolArgs):
            catalog.argv(catalog.CATALOG["git_pr_create"],
                         {"base": "main", "head": "b", "title": "t", "body": "a\0b"}, "/repo")

    def test_pr_merge_stamps_the_merge_record_as_the_cli_does(self):
        # `--spec` stamps `merge` once the PR merged; the record is no gated decision.
        row = catalog.CATALOG["git_pr_merge"]
        self.assertTrue(catalog.annotations(row)["destructiveHint"])
        self.assertIn("spec", catalog.schema(catalog.resolve(row))["properties"])
        cmd, _ = catalog.argv(row, {"url": "https://github.com/o/r/pull/1", "spec": "1"},
                              "/repo")
        self.assertIn("--spec=1", cmd)

    def test_worktree_retire_is_announced_destructive(self):
        notes = catalog.annotations(catalog.CATALOG["git_worktree_retire"])
        self.assertTrue(notes["destructiveHint"])
        self.assertFalse(notes["readOnlyHint"])

    def test_the_verbs_the_bodies_cite_carry_their_class(self):
        expected = {
            "read": {"specs_config", "specs_validate", "specs_parallel", "specs_estimate",
                     "specs_handoff_facts", "specs_artifact_list", "specs_artifact_read",
                     "components_status", "git_worktree_slots", "security_leak",
                     "ops_inventory", "proof_inventory"},
            "write": {"specs_reconcile", "specs_tags", "specs_verification",
                      "specs_handoff_write", "specs_artifact_write", "specs_artifact_rm",
                      "components_bridge", "components_migrate", "proof_readme",
                      "git_worktree_acquire", "git_worktree_release", "git_refresh",
                      "design_render", "design_import", "design_align", "design_genre_new"},
        }
        for cls, names in expected.items():
            for name in names:
                with self.subTest(name):
                    self.assertEqual(catalog.CATALOG[name].cls, cls)
        for name in ("specs_artifact_rm", "git_worktree_release"):
            self.assertTrue(catalog.annotations(catalog.CATALOG[name])["destructiveHint"], name)

    def test_a_read_or_write_tool_never_publishes_a_file_or_a_push(self):
        hidden = {"specs_artifact_read": "out", "specs_handoff_write": "push"}
        for name, dest in hidden.items():
            props = catalog.schema(catalog.resolve(catalog.CATALOG[name]))["properties"]
            self.assertNotIn(dest, props, name)
            with self.assertRaises(server.ToolArgs):
                catalog.argv(catalog.CATALOG[name], {dest: "x"}, "/r")

    def test_no_read_tool_reaches_a_write_to_a_remote(self):
        reaching = {"push", "probe_claims", "force", "delete"}
        for name, row in catalog.CATALOG.items():
            if row.cls != "read":
                continue
            with self.subTest(name):
                props = catalog.schema(catalog.resolve(row))["properties"]
                self.assertFalse(reaching & set(props), props)
        with self.assertRaises(server.ToolArgs):
            catalog.argv(catalog.CATALOG["git_preflight"], {"probe_claims": True}, "/r")

    def test_an_option_that_only_reads_stdin_is_not_published(self):
        props = catalog.schema(catalog.resolve(catalog.CATALOG["security_leak"]))["properties"]
        self.assertNotIn("pre_push", props)
        self.assertIn("staged", props)

    def test_a_specs_row_runs_under_the_router_root(self):
        cmd, as_json = catalog.argv(catalog.CATALOG["specs_validate"], {"spec": "3"}, "/repo")
        self.assertEqual(cmd, ["--root", "/repo", "specs", "validate", "--spec=3", "--json"])
        self.assertTrue(as_json)

    def test_a_pillar_without_router_root_gets_the_verbs_own_root(self):
        cmd, _ = catalog.argv(catalog.CATALOG["git_base"], {}, "/repo")
        self.assertEqual(cmd, ["git", "base", "--root=/repo", "--json"])

    def test_pr_view_takes_a_url_or_a_number_and_requires_neither(self):
        schema = catalog.describe("git_pr_view", catalog.CATALOG["git_pr_view"])["inputSchema"]
        self.assertIn("url", schema["properties"])
        self.assertNotIn("number", schema.get("required", []))
        cmd, _ = catalog.argv(catalog.CATALOG["git_pr_view"], {"url": "u"}, "/r")
        self.assertIn("--url=u", cmd)

    def test_the_verb_path_fills_a_positional_with_choices(self):
        cmd, _ = catalog.argv(catalog.CATALOG["git_worktree_add"], {"branch": "b"}, "/r")
        self.assertEqual(cmd[:3], ["git", "worktree", "add"])

    def test_an_argument_outside_the_schema_is_refused(self):
        for args in ({"nope": 1}, {"root": "/elsewhere"}, {"json": False}):
            with self.assertRaises(server.ToolArgs):
                catalog.argv(catalog.CATALOG["git_base"], args, "/r")

    def test_a_wrong_type_or_a_dash_positional_is_refused(self):
        with self.assertRaises(server.ToolArgs):
            catalog.argv(catalog.CATALOG["git_pr_view"], {"number": "one"}, "/r")
        with self.assertRaises(server.ToolArgs):
            catalog.argv(catalog.CATALOG["git_specs"], {"branch": "--add=x"}, "/r")
        with self.assertRaises(server.ToolArgs):
            catalog.argv(catalog.CATALOG["git_specs"], {}, "/r")


class Synonyms(unittest.TestCase):
    def built(self, name, args):
        return catalog.argv(catalog.CATALOG[name], args, "/r")[0]

    def test_a_synonym_reaches_the_verb_as_its_canonical_name(self):
        for verb in ("acquire", "renew", "release"):
            name = f"specs_claim_{verb}"
            self.assertEqual(self.built(name, {"claim_id": 7}), self.built(name, {"spec": 7}), name)
        self.assertEqual(self.built("git_history_diff", {"revs": ["a..b"]}),
                         self.built("git_history_diff", {"range": "a..b"}))
        self.assertEqual(self.built("git_history_log", {"revs": ["a", "b"]}),
                         self.built("git_history_log", {"range": ["a", "b"]}))

    def test_both_names_pass_when_equal_and_are_refused_when_they_differ(self):
        self.assertEqual(self.built("specs_claim_renew", {"claim_id": "7"}),
                         self.built("specs_claim_renew", {"claim_id": "7", "spec": 7}))
        with self.assertRaises(server.ToolArgs):
            self.built("specs_claim_renew", {"claim_id": 7, "spec": 8})
        with self.assertRaises(server.ToolArgs):
            self.built("git_history_diff", {"revs": ["a"], "range": "b"})

    def test_the_published_schema_names_only_the_canonical_argument(self):
        tools = {t["name"]: t for t in catalog.surface(present=lambda name: True).list_tools()}
        for name, synonyms in catalog.SYNONYMS.items():
            self.assertFalse(set(synonyms) & set(tools[name]["inputSchema"]["properties"]), name)

    def test_history_log_without_revisions_reads_head_and_the_others_still_require_them(self):
        self.assertEqual(self.built("git_history_log", {"revs": ["HEAD"]}),
                         self.built("git_history_log", {}))
        tools = {t["name"]: t for t in catalog.surface(present=lambda name: True).list_tools()}
        self.assertNotIn("revs", tools["git_history_log"]["inputSchema"].get("required", []))
        self.assertIn("revs", tools["git_history_diff"]["inputSchema"]["required"])
        with self.assertRaises(server.ToolArgs):
            self.built("git_history_diff", {})

    def test_the_branch_marking_takes_an_integer_id(self):
        for flag in ("add", "remove"):
            self.assertEqual(self.built("git_specs", {"branch": "b", flag: "7"}),
                             self.built("git_specs", {"branch": "b", flag: 7}))


# Options every verb may carry: they cost a new verb nothing of its own.
COMMON_PROPERTIES = ("root", "as_role", "reason")
VERB_DESCRIPTION_LIMIT = 900


def over_the_verb_budget(tools) -> dict[str, int]:
    """The verbs whose own option descriptions add up to more than the limit, with the sum."""
    sums = {t["name"]: sum(len(p.get("description", ""))
                           for k, p in t["inputSchema"]["properties"].items()
                           if k not in COMMON_PROPERTIES)
            for t in tools}
    return {name: total for name, total in sums.items() if total > VERB_DESCRIPTION_LIMIT}


class Surface(unittest.TestCase):
    def test_initialize_names_the_quenching_server(self):
        reply = server.handle(rpc(1, "initialize", {"protocolVersion": "2025-06-18"}), "/x",
                              None, catalog.surface())
        self.assertEqual(reply["result"]["serverInfo"]["name"], "quenching")

    def test_root_is_explained_once_in_the_initialize_instructions(self):
        surface = catalog.surface()
        reply = server.handle(rpc(1, "initialize", {"protocolVersion": "2025-06-18"}), "/x",
                              None, surface)
        self.assertEqual(reply["result"]["instructions"], server.INSTRUCTIONS)
        tools = server.handle(rpc(2, "tools/list"), "/x", None, surface)["result"]["tools"]
        text = json.dumps(tools)
        self.assertEqual(text.count(server.INSTRUCTIONS), 0)
        self.assertLessEqual(len(server.ROOT["description"]), 30)
        # the long explanation lives once, in `instructions`, never per tool
        self.assertNotIn("another repository", text)
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["properties"]["root"], server.ROOT, tool["name"])

    def test_worktree_verbs_publish_only_their_own_flags_and_description(self):
        tools = {t["name"]: t for t in catalog.surface(present=lambda name: True).list_tools()
                 if t["name"].startswith("git_worktree_")}
        flags = {name.removeprefix("git_worktree_"): set(t["inputSchema"]["properties"]) - {"root"}
                 for name, t in tools.items()}
        self.assertEqual(flags["acquire"], {"branch", "base", "wait", "timeout_minutes",
                                            "session", "no_setup", "spec",
                                            "allow_open_deps", "reason"})
        self.assertEqual(flags["add"], {"path", "branch", "base", "remote", "spec", "no_setup"})
        self.assertEqual(flags["retire"], {"path", "branch", "base", "remote", "discard_ignored"})
        self.assertEqual(flags["release"], {"path", "branch", "base", "spec", "session",
                                            "force"})
        self.assertEqual(flags["slots"], set())
        self.assertEqual(flags["link"], set())
        described = [t["description"] for t in tools.values()]
        self.assertEqual(len(set(described)), len(described))
        for name, t in tools.items():
            self.assertNotIn("; ", t["description"].split(" — ", 1)[1].split(" [class")[0]
                             if name.endswith(("slots", "link")) else "", name)
            for prop in t["inputSchema"]["properties"].values():
                self.assertNotRegex(prop.get("description", ""), r"^[a-z]+(/[a-z]+)*(?: --\w+)?: ")

    def test_the_forecast_tool_takes_the_what_if_as_a_list(self):
        forecast = catalog.describe("specs_forecast", catalog.CATALOG["specs_forecast"])
        self.assertEqual("read", catalog.CATALOG["specs_forecast"].cls)
        self.assertEqual("array", forecast["inputSchema"]["properties"]["what_if"]["type"])

    def test_the_commit_tool_stages_and_ticks_but_never_renews(self):
        tools = {t["name"]: t for t in catalog.surface(present=lambda name: True).list_tools()}
        properties = tools["git_commit"]["inputSchema"]["properties"]
        self.assertTrue({"paths", "spec", "task"} <= set(properties))
        self.assertNotIn("renew", properties)
        self.assertEqual(properties["paths"]["type"], "array")

    def test_property_descriptions_keep_the_first_clause_and_stay_under_a_ceiling(self):
        self.assertEqual(catalog.first_sentence("a b. c d"), "a b.")
        self.assertEqual(catalog.first_sentence("keep e.g. this; drop that"), "keep e.g. this")
        self.assertEqual(catalog.first_sentence("no stop"), "no stop")
        tools = catalog.surface(present=lambda name: True).list_tools()
        texts = [p["description"] for t in tools
                 for k, p in t["inputSchema"]["properties"].items()
                 if k != "root" and "description" in p]
        self.assertTrue(texts)
        self.assertTrue(all("refused before any write" not in x for x in texts))
        self.assertLessEqual(max(map(len, texts)), 200)
        self.assertEqual({}, over_the_verb_budget(tools))

    def test_the_budget_is_per_verb_and_names_the_one_over_it(self):
        def verb(name, chars):
            own = {f"o{i}": {"description": "x" * 100} for i in range(chars // 100)}
            common = {k: {"description": "x" * 200} for k in COMMON_PROPERTIES}
            return {"name": name, "inputSchema": {"properties": {**own, **common}}}

        self.assertEqual({}, over_the_verb_budget([verb("specs_a", 400), verb("specs_b", 400)]))
        self.assertEqual({"specs_fat": 1000},
                         over_the_verb_budget([verb("specs_a", 400), verb("specs_fat", 1000)]))

    def test_tools_list_carries_the_catalog_and_the_specs_tools(self):
        tools = server.handle(rpc(2, "tools/list"), "/x", None,
                              catalog.surface())["result"]["tools"]
        by_name = {t["name"]: t for t in tools}
        self.assertTrue(set(catalog.CATALOG) <= set(by_name))
        self.assertIn("specs_status", by_name)
        for name, row in catalog.CATALOG.items():
            self.assertEqual(by_name[name]["annotations"], catalog.annotations(row), name)
            self.assertEqual(by_name[name]["inputSchema"]["type"], "object")
        self.assertTrue(by_name["git_base"]["annotations"]["readOnlyHint"])
        self.assertTrue(by_name["git_push"]["annotations"]["openWorldHint"])
        listed = by_name["specs_claim_list"]["annotations"]
        self.assertEqual((True, True), (listed["readOnlyHint"], listed["openWorldHint"]))
        self.assertFalse(by_name["git_base"]["annotations"]["openWorldHint"])

    def test_an_absent_pillar_publishes_no_tool(self):
        surface = catalog.surface(present=lambda pillar: pillar not in ("ops", "specs"))
        names = {t["name"] for t in surface.list_tools()}
        self.assertFalse({n for n in names if n.startswith(("ops_", "specs_"))})
        self.assertIn("proof_doctor", names)
        self.assertFalse(surface.has_tool("ops_doctor"))


    def test_a_package_left_with_only_bytecode_is_not_present(self):
        """A module a newer deploy removed can leave `__pycache__` behind; Python imports that
        directory as an empty namespace, so it must not count as a deployed pillar."""
        router = catalog.router()
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = pathlib.Path(tmp, "bin")
            cache = bin_dir / "quenching" / "gonepkg" / "__pycache__"
            cache.mkdir(parents=True)
            (cache / "cli.cpython-312.pyc").write_bytes(b"")
            live = bin_dir / "quenching" / "livepkg"
            live.mkdir()
            (live / "cli.py").write_text("", encoding="utf-8")
            with mock.patch.object(sys, "path", [str(bin_dir), *sys.path]):
                self.assertFalse(router.present("gonepkg"))
                self.assertTrue(router.present("livepkg"))

    def test_a_pillar_that_does_not_import_is_skipped_and_named(self):
        """One broken pillar leaves the rest of `tools/list` whole and says which one failed."""
        real = catalog._pillar_parser

        def parser(pillar):
            if pillar == "ops":
                raise ModuleNotFoundError("No module named 'quenching.ops.cli'")
            return real(pillar)

        with mock.patch.dict(catalog._described, clear=True), \
                mock.patch.object(catalog, "_pillar_parser", side_effect=parser), \
                mock.patch.object(sys, "stderr", io.StringIO()) as err:
            reply = server.handle(rpc(3, "tools/list"), "/x", None,
                                  catalog.surface(present=lambda pillar: True))
        names = {t["name"] for t in reply["result"]["tools"]}
        self.assertIn("proof_doctor", names)
        self.assertFalse({n for n in names if n.startswith("ops_")})
        self.assertIn("pillar ops skipped — ModuleNotFoundError", err.getvalue())

    def test_a_part_that_raises_leaves_the_other_parts_listed(self):
        class Broken:
            def list_tools(self):
                raise ModuleNotFoundError("No module named 'quenching.gone'")

        class Fine:
            def list_tools(self):
                return [{"name": "kept"}]

        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            tools = server.Composite("t", [Broken(), Fine()]).list_tools()
        self.assertEqual(tools, [{"name": "kept"}])
        self.assertIn("part Broken skipped — ModuleNotFoundError", err.getvalue())

class Calls(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = git_repo(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def call(self, name, args):
        reply = server.handle(rpc(9, "tools/call", {"name": name, "arguments": args}),
                              self.root, None, catalog.surface())
        return reply["result"]

    def test_a_read_tool_returns_the_verbs_json(self):
        result = self.call("git_base", {})
        payload = json.loads(result["content"][0]["text"])
        self.assertFalse(result["isError"])
        self.assertEqual(payload["base"], "main")

    def test_a_write_tool_runs_the_verb_and_returns_its_json(self):
        result = self.call("git_specs", {"branch": "main", "add": "7"})
        self.assertFalse(result["isError"], result)
        self.assertTrue(json.loads(result["content"][0]["text"])["ok"])
        described = subprocess.run(["git", "-C", self.root, "config", "branch.main.description"],
                                   capture_output=True, text=True).stdout
        self.assertIn("quenching-specs: 7", described)

    def test_a_list_of_spec_ids_is_refused_and_writes_nothing(self):
        # A client facing a string field sends a list as its JSON text.
        result = self.call("git_specs", {"branch": "main", "add": '["2980"]'})
        self.assertTrue(result["isError"], result)
        self.assertEqual(json.loads(result["content"][0]["text"])["code"], "git-specs-bad-id")
        described = subprocess.run(["git", "-C", self.root, "config", "branch.main.description"],
                                   capture_output=True, text=True).stdout
        self.assertEqual(described, "")

    def test_a_bad_argument_is_a_tool_error_and_the_cwd_stays(self):
        held = os.getcwd()
        result = self.call("git_base", {"nope": True})
        self.assertTrue(result["isError"])
        self.assertEqual(json.loads(result["content"][0]["text"])["code"], "mcp-bad-arguments")
        self.assertEqual(os.getcwd(), held)


class ErrorRule(unittest.TestCase):
    """A read's findings and a pending merge are answers; every other `ok: false` is an error."""

    def failed(self, name, code, payload, args=None):
        answer = (code, json.dumps(payload), "")
        with mock.patch.object(server, "dispatch", return_value=answer):
            got, failed = catalog.call(name, args or {}, str(PLUGIN))
        self.assertEqual(got, payload)
        return failed

    def test_a_read_is_an_error_only_above_findings(self):
        self.assertFalse(self.failed("knowledge_validate", 1, {"ok": False, "findings": [1]}))
        self.assertTrue(self.failed("knowledge_validate", 2, {"ok": False}))

    def test_a_pending_merge_is_an_answer_and_any_other_reason_is_not(self):
        args = {"url": "https://github.com/o/r/pull/1"}
        for reason, expected in (("pending", False), ("failed", True), ("base-moved", True),
                                 ("window-open", True), ("merge-refused", True),
                                 ("merge-state", True)):
            with self.subTest(reason):
                self.assertIs(self.failed("git_pr_merge", 1, {"ok": False, "reason": reason}, args),
                              expected)
        self.assertTrue(self.failed("git_pr_merge", 2, {"ok": False, "reason": "pending"}, args))

    def test_a_write_with_findings_stays_an_error(self):
        self.assertTrue(self.failed("git_commit", 1, {"ok": False, "reason": "pending"},
                                    {"subject": "x"}))


class CallRoot(unittest.TestCase):
    """`root` names the tree one call acts on: the verb's `--root` and the dispatch's cwd."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = git_repo(os.path.join(self._tmp.name, "a"))
        self.other = git_repo(os.path.join(self._tmp.name, "b"))
        subprocess.run(["git", "-C", self.other, "branch", "-m", "trunk"], check=True)

    def test_every_tool_publishes_root(self):
        for name, row in catalog.CATALOG.items():
            with self.subTest(name):
                self.assertIn("root", catalog.schema(catalog.resolve(row))["properties"])

    def test_a_read_and_a_write_tool_act_on_the_named_root(self):
        payload, failed = catalog.call("git_state", {"root": self.other}, self.root)
        self.assertFalse(failed, payload)
        self.assertEqual(os.path.realpath(payload["root"]), os.path.realpath(self.other))
        payload, failed = catalog.call("git_specs", {"branch": "trunk", "add": "7",
                                                     "root": "../b"}, self.root)
        self.assertFalse(failed, payload)
        described = subprocess.run(["git", "-C", self.other, "config", "branch.trunk.description"],
                                   capture_output=True, text=True).stdout
        self.assertIn("quenching-specs: 7", described)

    def test_the_commit_leak_gate_judges_the_index_of_each_call(self):
        # Spec 2306: the staged scan never repeats a finding the index no longer holds, across two
        # calls of the same server process on a linked worktree. The BOM is built at run time.
        hooks = pathlib.Path(self._tmp.name, "hooks")
        hooks.mkdir()
        hook = hooks / "pre-commit"
        hook.write_text('#!/usr/bin/env bash\nset -e\nROOT="$(git rev-parse --show-toplevel)"\n'
                        f'"{sys.executable}" "{CQ}" security leak --staged --generic-only '
                        '--root "$ROOT"\n', encoding="utf-8")
        hook.chmod(0o755)
        subprocess.run(["git", "-C", self.root, "config", "core.hooksPath", str(hooks)], check=True)
        tree = os.path.join(self._tmp.name, "wt")
        subprocess.run(["git", "-C", self.root, "worktree", "add", "-q", "-b", "work", tree],
                       check=True)
        source = pathlib.Path(tree, "rules.ts")
        source.write_text("const a = 1\nconst b = \"x\ufeffy\"\n", encoding="utf-8")
        subprocess.run(["git", "-C", tree, "add", "rules.ts"], check=True)
        payload, failed = catalog.call("git_commit", {"subject": "first", "root": tree}, self.root)
        self.assertTrue(failed, payload)
        self.assertIn("rules.ts:2: [hidden-unicode]", payload["message"])
        source.write_text("const a = 1\nconst b = \"xy\"\n", encoding="utf-8")
        subprocess.run(["git", "-C", tree, "add", "rules.ts"], check=True)
        payload, failed = catalog.call("git_commit", {"subject": "second", "root": tree}, self.root)
        self.assertFalse(failed, payload)
        self.assertEqual(payload["subject"], "second")

    def test_a_root_that_names_no_directory_is_refused_before_the_verb_runs(self):
        held = os.getcwd()
        for bad in ("missing", "-x", "a\nb", "", 3):
            payload, failed = catalog.call("git_state", {"root": bad}, self.root)
            self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"), bad)
        self.assertEqual(os.getcwd(), held)


class Hostile(unittest.TestCase):
    """Every catalogued tool, fed arguments it does not admit: a tool error each time, the cwd
    where it was, and a server that still answers afterwards."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = git_repo(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.surface = catalog.surface()

    def bad_calls(self):
        for name, row in catalog.CATALOG.items():
            yield name, {"not_an_argument": True}
            for prop in catalog.schema(catalog.resolve(row))["properties"]:
                yield name, {prop: {"an": "object"}}

    def test_every_tool_refuses_every_ill_typed_argument_and_the_loop_survives(self):
        held = os.getcwd()
        calls = list(self.bad_calls())
        lines = [json.dumps(rpc(i, "tools/call", {"name": name, "arguments": args}))
                 for i, (name, args) in enumerate(calls)] + [json.dumps(rpc("last", "ping"))]
        out = io.StringIO()
        self.assertEqual(server.serve(self.root, self.surface,
                                      io.StringIO("\n".join(lines) + "\n"), out), 0)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(replies), len(calls) + 1)
        for (name, args), reply in zip(calls, replies):
            with self.subTest(name=name, args=args):
                self.assertTrue(reply["result"]["isError"])
                payload = json.loads(reply["result"]["content"][0]["text"])
                self.assertEqual(payload["code"], "mcp-bad-arguments")
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": "last", "result": {}})
        self.assertEqual(os.getcwd(), held)

    def test_a_missing_required_argument_is_refused_for_every_tool_that_has_one(self):
        for name, row in catalog.CATALOG.items():
            if catalog.describe(name, row)["inputSchema"].get("required"):
                payload, failed = catalog.call(name, {}, self.root)
                self.assertTrue(failed, name)
                self.assertEqual(payload["code"], "mcp-bad-arguments", name)

    def test_a_verb_that_exits_or_crashes_after_moving_the_cwd_is_contained(self):
        held = os.getcwd()
        router = catalog.router()
        real = router.main

        def exits(argv):
            os.chdir(tempfile.gettempdir())
            raise SystemExit(3)

        def crashes(argv):
            os.chdir(tempfile.gettempdir())
            raise RuntimeError("boom")

        try:
            for fake, code in ((exits, "mcp-core-failure"), (crashes, "mcp-core-failure")):
                router.main = fake
                payload, failed = catalog.call("git_base", {}, self.root)
                self.assertTrue(failed)
                self.assertEqual(payload["code"], code)
                self.assertEqual(os.getcwd(), held)
        finally:
            router.main = real
        payload, failed = catalog.call("git_base", {}, self.root)
        self.assertFalse(failed)

    def test_a_root_that_does_not_exist_is_a_tool_error(self):
        payload, failed = catalog.call("git_history_log", {"revs": ["HEAD"], "max_count": 1},
                                       os.path.join(self.root, "missing"))
        self.assertTrue(failed)
        self.assertEqual(payload["code"], "mcp-core-failure")


class Malformed(unittest.TestCase):
    """A request whose `params` or `capabilities` is not an object is refused with -32602, and
    whatever still escapes `handle` is -32603: the stdio session keeps serving either way."""

    def serve(self, messages, surface=None) -> list:
        lines = [json.dumps(m) for m in messages] + [json.dumps(rpc("last", "ping"))]
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(server.serve(tmp, surface or cli.surface(),
                                          io.StringIO("\n".join(lines) + "\n"), out), 0)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": "last", "result": {}})
        return replies[:-1]

    def test_params_that_is_not_an_object_is_bad_params_and_the_loop_survives(self):
        cases = [rpc(1, "tools/call", [1]), rpc(2, "resources/read", "x"),
                 rpc(3, "tools/list", 7), rpc(4, "ping", True)]
        replies = self.serve(cases)
        self.assertEqual(len(replies), len(cases))
        for case, reply in zip(cases, replies):
            with self.subTest(method=case["method"]):
                self.assertEqual(reply["id"], case["id"])
                self.assertEqual(reply["error"]["code"], server.BAD_PARAMS)

    def test_capabilities_that_is_not_an_object_is_bad_params(self):
        (reply,) = self.serve([rpc(1, "initialize", {"capabilities": [1]})])
        self.assertEqual(reply["id"], 1)
        self.assertEqual(reply["error"]["code"], server.BAD_PARAMS)

    def test_absent_or_null_params_and_capabilities_still_read_as_empty(self):
        replies = self.serve([rpc(1, "initialize", {"capabilities": None}),
                              {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": None}])
        self.assertIn("serverInfo", replies[0]["result"])
        self.assertEqual(replies[1]["result"], {})

    def test_an_exception_escaping_handle_is_an_internal_error_for_that_request(self):
        class Broken(server.Composite):
            def list_tools(self):
                raise RuntimeError("boom\n  on two lines")

        (reply,) = self.serve([rpc(9, "tools/list")], Broken("broken", []))
        self.assertEqual(reply["id"], 9)
        self.assertEqual(reply["error"]["code"], -32603)
        self.assertEqual(reply["error"]["message"], "internal error: RuntimeError: boom on two lines")
        self.assertNotIn("Traceback", reply["error"]["message"])


class EntryPoint(unittest.TestCase):
    def test_the_router_carries_the_mcp_pillar_with_its_own_root(self):
        pillar = catalog.router().PILLARS["mcp"]
        self.assertEqual(pillar.module, "quenching.mcp.cli")
        self.assertTrue(pillar.takes_root)
        self.assertFalse({row.pillar for row in catalog.CATALOG.values()} & {"mcp"})

    def test_the_server_is_the_references_then_the_catalog(self):
        surface = cli.surface()
        self.assertEqual(surface.name, "quenching")
        tools = {t["name"] for t in surface.list_tools()}
        self.assertEqual(set(catalog.tool_names()), tools)
        self.assertIn("specs_read", tools)
        uris = {r["uri"] for r in surface.list_resources("/x")}
        self.assertIn("quenching://references", uris)

    def test_cq_mcp_answers_initialize_and_tools_list_over_stdio(self):
        requests = "".join(json.dumps(m) + "\n" for m in (
            rpc(1, "initialize", {"protocolVersion": "2025-06-18"}),
            rpc(2, "tools/list")))
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run([sys.executable, str(CQ), "--root", tmp, "mcp"], input=requests,
                                  capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        replies = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2])
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "quenching")
        self.assertIn("git_read", {t["name"] for t in replies[1]["result"]["tools"]})

    def test_specs_owns_the_mcp_package(self):
        modules = {m["name"]: m for m in json.loads(
            (PLUGIN / "assets" / "modules.json").read_text(encoding="utf-8"))["modules"]}
        self.assertIn("mcp", modules["quenching-specs"]["owned"]["packages"])


if __name__ == "__main__":
    unittest.main()
