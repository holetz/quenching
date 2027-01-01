"""Every `cq <pillar> <verb>` a skill, agent or reference body cites has an MCP tool, or a declared exception."""
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import catalog, coverage
from quenching.specs import mcp as specs_mcp

PLUGIN = pathlib.Path(__file__).resolve().parents[1]


class Coverage(unittest.TestCase):
    def test_the_two_checks_of_the_upgrade_actions_are_reads(self):
        for name in ("specs_tracker_store", "specs_card_choice"):
            self.assertEqual("read", catalog.CATALOG[name].cls, name)

    def test_every_verb_the_skill_agent_and_reference_bodies_cite_has_a_tool(self):
        bodies = coverage.bodies(str(PLUGIN))
        self.assertTrue(any(label.startswith("agents") for label, _ in bodies))
        self.assertTrue(any(label.startswith("skills") for label, _ in bodies))
        self.assertTrue(any(label.startswith("references") for label, _ in bodies))
        missing = [f"{label}: cq {' '.join(path)}" for label, path in coverage.uncovered(bodies)]
        self.assertEqual(missing, [], "add a catalog row (quenching/mcp/catalog.py) or an "
                                      "EXCEPTIONS entry with its reason (quenching/mcp/coverage.py)")

    def test_every_option_and_parameter_the_bodies_cite_exists_on_the_tool(self):
        bad = [f"{label}: {tool} {opt}"
               for label, tool, opt in coverage.uncited_options(coverage.bodies(str(PLUGIN)))]
        self.assertEqual(bad, [], "add the parameter to the tool's inputSchema "
                                  "(quenching/specs/mcp.py) or an OPTION_PARAM entry with its reason")

    def test_a_cited_option_or_parameter_the_tool_lacks_is_reported(self):
        found = coverage.uncited_options([
            ("a.md", "run `cq specs show --spec 3 --bogus`"),
            ("b.md", "call `specs_show(spec=3, bogus=true)`"),
            ("c.md", 'call `specs_read(verb="show", spec=3, bogus=true)`')])
        self.assertEqual(found, [("a.md", "specs_show", "bogus"), ("b.md", "specs_show", "bogus"),
                                 ("c.md", "specs_show", "bogus")])

    def test_an_option_is_checked_against_the_tool_that_runs_it(self):
        self.assertEqual(coverage.uncited_options([
            ("a.md", "`cq specs status 3 --fields stage`; `cq specs status --specs 3,4`; "
                     "`cq specs status --epic 3 --contract management/v1`; "
                     "`cq specs section 3 Tasks --write --scope global`; "
                     "`cq specs section 3 --moment build`")]), [])
        self.assertEqual(coverage.uncited_options([
            ("a.md", "`cq specs status --epic 3 --fields stage`"),
            ("b.md", "`cq specs section 3 Tasks --write --moment build`"),
            ("c.md", "`cq git commit --subject s --bogus`")]),
            [("a.md", "specs_epic_progress", "fields"), ("b.md", "specs_section_write", "moment"),
             ("c.md", "git_commit", "bogus")])

    def test_a_write_call_cited_in_tool_form_is_checked_too(self):
        self.assertEqual(coverage.uncited_options([
            ("a.md", '`specs_write(verb="promote", spec=3, bogus=true)`'),
            ("b.md", '`git_write(verb="commit", subject="s", renew=true)`'),
            ("c.md", '`specs_write(verb="discover", spec=3, text="decision: a=b")`')]),
            [("a.md", "specs_promote", "bogus"), ("b.md", "git_commit", "renew")])

    def test_a_loose_apostrophe_hides_no_parameter(self):
        self.assertEqual(coverage.uncited_options([
            ("a.md", "`specs_write(verb=\"discover\", spec=<the task's id>, bogus=true, text=<the spec's>)`"),
            ("b.md", "`specs_write(verb=\"discover\", spec=3, text='x bogus=1')`"),
            ("c.md", "`specs_write(verb=\"discover\", spec=3, text=f'x bogus=1')`"),
            ("d.md", "`specs_write(verb=\"discover\", spec=3, text=Rb'x bogus=1')`")]),
            [("a.md", "specs_discover", "bogus")])

    def test_a_refused_option_is_reported_though_omitted(self):
        self.assertEqual(coverage.uncited_options([
            ("a.md", "`cq specs list --no-fetch`; `cq specs status 3 --no-fetch`")]),
            [("a.md", "specs_list", "no-fetch"), ("a.md", "specs_status", "no-fetch")])

    def test_a_positional_dropped_from_one_tool_is_reported(self):
        text, schema, *rest = specs_mcp.WRITES["specs_section_write"]
        props = {k: v for k, v in schema["properties"].items() if k != "heading"}
        with mock.patch.dict(specs_mcp.WRITES, {"specs_section_write": (
                text, {**schema, "properties": props}, *rest)}):
            self.assertIn((("specs", "section"), "heading"), coverage.unpublished_options())

    def test_an_option_the_verb_reads_is_not_hidden_by_its_help_scope(self):
        serves = catalog._serves
        slots = (("git", "worktree", "acquire"), ("git", "worktree", "release"))
        rows = {name: row._replace(hidden=frozenset()) for name, row in catalog.CATALOG.items()
                if (row.pillar, *row.path) in slots}
        omitted = {k: v for k, v in coverage.OMITTED.items() if k[:-1] not in slots}
        with mock.patch.object(catalog, "_serves", lambda action, fixed: (
                "--remote" not in action.option_strings and serves(action, fixed))), \
                mock.patch.dict(catalog.CATALOG, rows), \
                mock.patch.dict(catalog._described, clear=True), \
                mock.patch.object(coverage, "OMITTED", omitted):
            found = coverage.unpublished_options()
        self.assertIn((("git", "worktree", "acquire"), "remote"), found)
        self.assertIn((("git", "worktree", "release"), "remote"), found)

    def test_a_patched_schema_does_not_outlive_its_test(self):
        # `described` keeps schemas for the life of the process: one built under a patch
        # would fail whichever test of the same worker reads it next.
        with mock.patch.dict(catalog._described, clear=True):
            self.test_an_option_the_verb_reads_is_not_hidden_by_its_help_scope()
            self.assertIn("remote", coverage._tool_params()["git_stale"])

    def test_every_hand_written_tool_runs_the_verb_and_option_it_is_paired_with(self):
        calls = {"specs_list": {}, "specs_status": {"spec": 3}, "specs_show": {"spec": 3},
                 "specs_section": {"spec": 3, "heading": "Tasks"}, "specs_next": {},
                 "specs_epic_progress": {"epic": 3}, "specs_create": {"name": "n"},
                 "specs_section_write": {"spec": 3, "heading": "Tasks"},
                 "specs_record": {"spec": 3, "name": "run", "fields": {"state": "done"}},
                 "specs_task": {"spec": 3, "action": "check", "task": "1.1"},
                 "specs_epic_add": {"epic": 3, "spec": 4}, "specs_link_add": {"epic": 3, "spec": 4},
                 "specs_link_remove": {"epic": 3, "spec": 4},
                 "specs_link_move": {"specs": [4], "from": 3},
                 "specs_discover": {"spec": 3, "text": "t"}, "specs_promote": {"spec": 3},
                 "specs_push": {}}
        builders = {name: row[2] for name, row in (*specs_mcp.TOOLS.items(),
                                                   *specs_mcp.WRITES.items())}
        self.assertEqual(set(calls), set(builders))
        for path, names in coverage.serving().items():
            names = [n for n in names if n in builders]
            if not names:
                continue
            with self.subTest(path):
                defaults = [n for n in names if n not in specs_mcp.SELECTS]
                self.assertEqual(len(defaults), 1, "one default per verb path; SELECTS the rest")
                selectors = {f"--{specs_mcp.SELECTS[n]}" for n in names if n in specs_mcp.SELECTS}
                for name in names:
                    argv = builders[name](calls[name])
                    self.assertEqual(tuple(argv[:len(path) - 1]), path[1:], name)
                    own = specs_mcp.SELECTS.get(name)
                    self.assertEqual(selectors & set(argv), {f"--{own}"} if own else set(), name)

    def test_every_cli_option_of_a_covered_verb_has_a_parameter_or_a_reason(self):
        self.assertEqual(coverage.unpublished_options(), [], "publish it on the tool, or add it "
                         "to OMITTED (quenching/mcp/coverage.py) with its reason")

    def test_every_omitted_option_exists_and_stays_unpublished(self):
        params, serving = coverage._tool_params(), coverage.serving()
        for key, reason in coverage.OMITTED.items():
            path, opt = key[:-1], key[-1]
            with self.subTest(key):
                self.assertTrue(reason.strip())
                options = {}
                for name in serving[path]:
                    options.update(coverage._options(path, name))
                    self.assertNotIn(options.get(opt), params[name])
                self.assertIn(opt, options)

    def test_the_front_options_reach_the_cli_and_only_the_front(self):
        self.assertEqual(specs_mcp.TOOLS["specs_next"][2]({"order": "priority",
                                                           "include_claimed": True}),
                         ["next", "--front", "--order", "priority", "--include-claimed"])
        for args in ({"epic": 3, "include_claimed": True}, {"spec": 3, "order": "rank"}):
            with self.subTest(args), self.assertRaises(specs_mcp.ToolArgs):
                specs_mcp.TOOLS["specs_next"][2](args)

    def test_specs_show_full_is_cited_and_served(self):
        self.assertEqual(coverage.uncited_options([
            ("a.md", "`cq specs show --spec 3 --full --json`; `specs_read(verb=\"show\", spec=3, full=true)`")]), [])

    def test_an_uncatalogued_verb_is_reported_with_its_body(self):
        found = coverage.uncovered([("skills/x.md", "run `.agents/quenching/bin/cq specs scrub 3`")])
        self.assertEqual(found, [("skills/x.md", ("specs", "scrub"))])

    def test_an_exception_a_catalog_row_and_a_hand_written_tool_are_covered(self):
        text = ("cq specs serve --port 1; cq deploy --target .; cq specs validate --spec 3; "
                "cq specs section 3 Tasks --write; cq git worktree acquire --branch b")
        self.assertEqual(coverage.uncovered([("a.md", text)]), [])

    def test_prose_that_names_no_verb_is_not_counted(self):
        for text in ("the cq specs write operations", "cq git pr", "cq components session",
                     "cq security", "cq is the launcher", "cq knowledge all-docs docs"):
            with self.subTest(text):
                self.assertEqual(coverage.uncovered([("a.md", text)]), [])

    def test_a_launch_root_before_the_pillar_is_skipped_not_read_as_the_verb(self):
        for text in ('cq --root "$TARGET_ROOT" delivery status --json',
                     "cq --root '/tmp/x' ops doctor", "cq --root=. proof status",
                     ".agents/quenching/bin/cq --root <worktree> security audit"):
            with self.subTest(text):
                match = coverage.CITE.search(text)
                self.assertIsNotNone(match)
                path = coverage.verb_path(match.group(1).split())
                self.assertIn(path[0], ("delivery", "ops", "proof", "security"))
        self.assertIsNone(coverage.CITE.search("`cq --root <worktree>` is the form"))

    def test_a_choices_positional_is_part_of_the_verb(self):
        self.assertEqual(coverage.verb_path(["git", "worktree", "release", "--path"]),
                         ("git", "worktree", "release"))
        self.assertEqual(coverage.verb_path(["security", "leak"]), ("security", "leak"))
        self.assertIsNone(coverage.verb_path(["git", "worktree"]))

    def test_every_hand_written_specs_tool_names_its_verb(self):
        self.assertEqual(set(specs_mcp.COVERS), set(specs_mcp.TOOLS) | set(specs_mcp.WRITES))
        for name, path in specs_mcp.COVERS.items():
            with self.subTest(name):
                self.assertEqual(coverage.verb_path(["specs", *path]), ("specs", *path))

    def test_no_exception_is_also_a_tool(self):
        rows = {(row.pillar, *row.path) for row in catalog.CATALOG.values()}
        self.assertFalse(rows & set(coverage.EXCEPTIONS))
        for path, reason in coverage.EXCEPTIONS.items():
            self.assertTrue(reason.strip(), path)
            self.assertEqual(coverage.verb_path(list(path)), path)

    def test_a_verb_a_tool_covers_leaves_no_shell_residue(self):
        for prefix in (("specs", "status"), ("components", "read"), ("security", "leak"),
                       ("specs", "claim"), ("git", "worktree", "slots"),
                       ("git", "worktree", "acquire")):
            with self.subTest(prefix):
                self.assertEqual(coverage.cli_residue(prefix), [])
        self.assertEqual(coverage.cli_residue(("git", "worktree")),
                         [("git", "worktree", "workspace"), ("git", "worktree", "migrate"),
                          ("git", "worktree", "adopt")])

    def test_the_residue_keeps_the_exceptions_and_the_verbs_with_no_tool(self):
        specs = coverage.cli_residue(("specs",))
        for path in (("specs", "serve"), ("specs", "migrate"), ("specs", "move-store"), ("specs", "export")):
            self.assertIn(path, specs)
        self.assertNotIn(("specs", "status"), specs)
        self.assertEqual(coverage.cli_residue(("git",)),
                         [("git", "worktree", "workspace"), ("git", "worktree", "migrate"),
                          ("git", "worktree", "adopt"), ("git", "identity"), ("git", "hooks")])
        self.assertEqual(coverage.cli_residue(("deploy",)), [("deploy",)])

    def test_a_verb_only_the_hooks_run_adds_no_grant_and_splits_none(self):
        self.assertIn(("git", "leak"), coverage.HOOK_ONLY)
        self.assertEqual([], coverage.cli_residue(("git", "leak")))
        self.assertNotIn(("git", "leak"), coverage.cli_residue(()))
        self.assertEqual([("git",)], coverage.cli_residue(("git",), frozenset({"specs"})))

    def test_a_pillar_with_no_tool_below_collapses_to_one_path(self):
        self.assertEqual(coverage.cli_residue(("portal",)), [("portal",)])
        self.assertEqual(coverage.cli_residue(("specs", "serve")), [("specs", "serve")])

    def test_the_whole_router_residue_has_each_path_once_and_never_the_lease_take(self):
        whole = coverage.cli_residue(())
        self.assertEqual(len(whole), len(set(whole)))
        for path in (("deploy",), ("modules",), ("mcp",), ("portal",), ("specs", "serve")):
            self.assertIn(path, whole)
        self.assertFalse(any(path[:3] == ("specs", "claim", "take") or path == ("specs",)
                             or path == ("specs", "claim") for path in whole))
        self.assertEqual(coverage.cli_residue(("specs", "claim", "take")), [])

    def test_running_the_gate_reaches_only_the_grant_that_names_it(self):
        self.assertEqual([("proof", "run")], coverage.cli_residue(("proof", "run")))
        self.assertEqual([], coverage.cli_residue(("proof",)))
        self.assertNotIn(("proof", "run"), coverage.cli_residue(()))
        self.assertEqual([("proof",)], coverage.cli_residue(("proof",), frozenset({"specs"})))
        self.assertEqual([], catalog.verb_names(("proof", "run")))

    def test_a_prefix_that_names_no_verb_is_left_to_the_caller(self):
        self.assertIsNone(coverage.cli_residue(("specs", "bogus")))
        self.assertIsNone(coverage.cli_residue(("nopillar",)))

    def test_taking_a_live_lease_reaches_no_agent_grant(self):
        from quenching.deploy import translate
        self.assertNotIn("specs_claim_take", catalog.tool_names())
        self.assertIn(("specs", "claim", "take"), coverage.EXCEPTIONS)
        for name in ("spec-orchestrator", "spec-runner"):
            with self.subTest(name):
                fields, _ = translate.split_frontmatter((PLUGIN / "agents" / f"{name}.md").read_text())
                tools = fields["tools"]
                self.assertNotIn("Bash(cq specs claim:*)", tools)
                for verb in ("acquire", "renew", "release", "list"):
                    self.assertIn(f"Bash(cq specs claim {verb}:*)", tools)
                self.assertNotIn("take", translate.transform_tools(tools, True))
                permissions = translate.opencode_permissions(tools)
                self.assertFalse(any("take" in key for key in permissions))

    def test_the_return_of_findings_reaches_no_tool_and_no_generated_grant(self):
        path = ("specs", "finding-return")
        self.assertIn(path, coverage.EXCEPTIONS)
        self.assertIn(path, coverage.DENIED)
        self.assertFalse([name for name in catalog.tool_names() if "finding_return" in name])
        for prefix in ((), ("specs",), path):
            with self.subTest(prefix):
                self.assertNotIn(path, coverage.cli_residue(prefix))
                self.assertNotIn(("specs",), coverage.cli_residue(prefix))

    def test_the_per_user_setup_reaches_no_tool_and_no_generated_grant(self):
        path = ("bootstrap",)
        self.assertIn(path, coverage.EXCEPTIONS)
        self.assertFalse([name for name in catalog.tool_names() if "bootstrap" in name])
        self.assertEqual([], coverage.cli_residue(path))
        self.assertNotIn(path, coverage.cli_residue(()))
        self.assertEqual([], coverage.uncovered([("a.md", "run `cq bootstrap --check`")]))


if __name__ == "__main__":
    unittest.main()
