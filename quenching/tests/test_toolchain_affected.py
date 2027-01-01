"""The affected-test selector: what a diff reaches, and every road back to the whole suite.

The rules are exercised against the real tree (a rule that names a test which stopped existing is
the failure mode worth catching), the git side against a throwaway repository, and the fail-open
answers one by one. Each case asserts `complete`, because "ran the whole suite" and "ran nothing"
must never be confused for each other.
"""

from __future__ import annotations

import ast
import atexit
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
# Shaped like a suite path but never exists; assembled so the citation check does not read the
# fixture as a claim about a file in this checkout.
MISSING_TEST = "quenching/" + "tests/test_that_was_removed.py"
TESTS = "quenching/" + "tests"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import affected  # noqa: E402


class Selection(unittest.TestCase):
    def selected(self, *paths: str) -> affected.Selection:
        return affected.select(REPO_ROOT, files=list(paths))

    def test_the_portal_screens_select_the_tests_that_read_them_without_failing_open(self):
        for path in ("quenching/assets/portal/shell/portal.css",
                     "quenching/assets/portal/shell/screens/tarefas.js"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertFalse(got.complete)
                self.assertIn("quenching/tests/test_portal_tarefas.py", got.tests)
                self.assertIn("quenching/tests/test_specs_task_marker_readers.py", got.tests)
                self.assertNotIn("quenching/tests/test_deploy.py", got.tests)

    def test_the_project_portal_shell_selects_its_own_tests(self):
        for path in ("quenching/assets/portal/shell/js/shell.js",
                     "quenching/assets/portal/shell/vendor/manifest.json"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertFalse(got.complete)
                self.assertIn("quenching/tests/test_portal_shell.py", got.tests)
                self.assertIn("quenching/tests/test_portal_server.py", got.tests)

    def test_the_spec_schema_selects_what_its_reader_does_and_the_traced_readers(self):
        got = self.selected("quenching/assets/specs/schema.json")
        self.assertFalse(got.complete, got.reasons)
        reader = self.selected("quenching/assets/bin/quenching/specs/schema.py")
        # The reader also triggers the scans of the bin tree, which never read the JSON.
        sweeps = {name for sweep in affected.SWEEPS
                  for name in affected._resolve_tests(REPO_ROOT, sweep.tests)[0]}
        self.assertEqual(set(reader.tests) - set(got.tests) - sweeps, set())
        for name in ("test_git_recipes", "test_portal_narrow", "test_run_evals",
                     "test_orchestrate_resume", "test_citation_check_half3"):
            self.assertIn(f"quenching/tests/{name}.py", got.tests)

    def test_each_global_file_runs_the_whole_suite(self):
        for path in ("pyproject.toml", "uv.lock", "scripts/toolchain/tmproot.py",
                     "quenching/tests/_paths.py", "quenching/assets/bin/quenching/common/io.py"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertTrue(got.complete)
                self.assertIn("fail-open", got.reasons[0])

    def test_a_changed_test_selects_itself_and_the_scans_of_the_test_folder(self):
        got = self.selected(f"{TESTS}/test_deploy.py")
        names = ("test_deploy", "test_no_global_sleep_patch", "test_run_as_script", "test_suite",
                 "test_toolchain_affected", "test_toolchain_affected_tree",
                 "test_toolchain_check_tmp", "test_toolchain_layers", "test_toolchain_shard")
        self.assertEqual(tuple(f"{TESTS}/{name}.py" for name in names), got.tests)
        self.assertFalse(got.complete)

    def test_a_change_under_bin_or_hooks_selects_the_scan_of_suggested_commands(self):
        for path in ("quenching/assets/bin/quenching/knowledge/cli.py",
                     "quenching/assets/hooks/guard-shell.py"):
            with self.subTest(path=path):
                self.assertIn(f"{TESTS}/test_suggested_commands.py", self.selected(path).tests)

    def test_a_path_no_rule_covers_fails_open(self):
        got = self.selected("mystery/thing.txt")
        self.assertTrue(got.complete)
        self.assertIn("no rule covers", got.reasons[0])

    def test_a_changelog_only_diff_selects_every_test_that_reads_the_real_files(self):
        def reads_the_real_changelog(test: pathlib.Path) -> bool:
            for node in ast.walk(ast.parse(test.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.BinOp) and isinstance(node.right, ast.Constant)
                        and str(node.right.value).split("/")[0] in ("CHANGELOG.md", "changelog.d")
                        and ast.unparse(node.left) in ("ROOT", "REPO_ROOT", "REPO", "REPOSITORY")):
                    return True
            return False

        readers = {f"{TESTS}/{test.name}" for test in (REPO_ROOT / TESTS).glob("test_*.py")
                   if reads_the_real_changelog(test)}
        self.assertTrue(readers)
        for path in ("CHANGELOG.md", "changelog.d/1.md", "changelog.d/1-slug.md"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertFalse(got.complete)
                self.assertLessEqual(readers, set(got.tests))

    def test_the_harness_config_files_the_deploy_writes_select_the_deploy_tests(self):
        for path in ("opencode.json", ".mcp.json", ".claude/settings.json"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertFalse(got.complete)
                self.assertIn("quenching/tests/test_deploy.py", got.tests)

    def test_a_generated_tree_alone_selects_nothing_and_is_not_a_failure(self):
        got = self.selected(".quenching/out/index.html")
        self.assertEqual((), got.tests)
        self.assertFalse(got.complete)

    def test_a_rule_naming_a_test_that_disappeared_fails_open(self):
        broken = (affected.Rule(("mystery/",), ("test_that_never_existed",)),)
        with mock.patch.object(affected, "RULES", broken):
            got = self.selected("mystery/thing.py")
        self.assertTrue(got.complete)
        self.assertIn("does not exist", got.reasons[0])

    def test_a_deleted_test_fails_open_instead_of_selecting_a_missing_path(self):
        got = self.selected(MISSING_TEST)
        self.assertTrue(got.complete)
        self.assertIn("deleted or moved", got.reasons[0])

    def test_reference_prose_runs_the_whole_suite(self):
        got = self.selected("quenching/references/git/merge.md")
        self.assertTrue(got.complete)
        self.assertIn("is global", got.reasons[0])

    def _fixture(self, files: dict[str, str]) -> pathlib.Path:
        """A throwaway tree, so a case asserts on its own files and not on another test's text."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        for name, body in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
        return root

    def test_an_agent_body_selects_the_tests_that_cite_it(self):
        # Assembled so the citation check does not read the fixture paths as claims about this checkout.
        agents = "quenching/" + "agents"
        root = self._fixture({f"{TESTS}/test_base.py": "", f"{agents}/one.md": "", f"{agents}/two.md": "",
                              f"{TESTS}/test_cites_one.py": f'P = "{agents}/one.md"\n',
                              f"{TESTS}/test_cites_two.py": f'P = "{agents}/two.md"\n'})
        with mock.patch.object(affected, "RULES", (affected.Rule((f"{agents}/",), ("test_base",)),)):
            got = affected.select(root, files=[f"{agents}/one.md"])
            other = affected.select(root, files=[f"{agents}/two.md"])
        self.assertFalse(got.complete)
        # Read by name, not by import: only the citation scan reaches it.
        self.assertIn(f"{TESTS}/test_cites_one.py", got.tests)
        self.assertNotIn(f"{TESTS}/test_cites_two.py", got.tests)
        self.assertIn(f"{TESTS}/test_cites_two.py", other.tests)

    def test_a_skill_reference_selects_the_tests_that_cite_it(self):
        ref = "quenching/" + "skills/quenching-specs/references/conclude.md"
        root = self._fixture({ref: "", f"{TESTS}/test_base.py": "",
                              f"{TESTS}/test_cites_ref.py": f'P = "{ref}"\n'})
        with mock.patch.object(affected, "RULES", (affected.Rule(("quenching/" + "skills/",), ("test_base",)),)):
            got = affected.select(root, files=[ref])
        self.assertIn(f"{TESTS}/test_cites_ref.py", got.tests)

    def test_a_test_that_joins_folder_and_name_is_selected_by_the_name_alone(self):
        references = "quenching/skills/quenching-specs/" + "references/"
        got = self.selected(references + "po/playbooks.md")
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_po_triage_prose.py", got.tests)

    def test_a_bare_reference_name_is_cited_only_between_quotes(self):
        ref = "quenching/" + "skills/quenching-specs/references/po/one.md"
        root = self._fixture({ref: "", f"{TESTS}/test_base.py": "",
                              f"{TESTS}/test_joins.py": 'P = ROOT / "po/one.md"\n',
                              f"{TESTS}/test_single.py": "P = ROOT / 'po/one.md'\n",
                              f"{TESTS}/test_prose.py": "# see po/one.md\n"})
        with mock.patch.object(affected, "RULES", (affected.Rule(("quenching/" + "skills/",), ("test_base",)),)):
            got = affected.select(root, files=[ref])
        self.assertIn(f"{TESTS}/test_joins.py", got.tests)
        self.assertIn(f"{TESTS}/test_single.py", got.tests)
        self.assertNotIn(f"{TESTS}/test_prose.py", got.tests)

    def test_an_unreadable_test_makes_the_citation_scan_fail_open(self):
        with mock.patch.object(affected, "_tests_citing", side_effect=affected._TestUnreadable("t.py")):
            got = self.selected("quenching/agents/spec-runner.md")
        self.assertTrue(got.complete)

    def test_a_changed_test_selects_the_tests_that_import_it(self):
        root = self._fixture({f"{TESTS}/test_base_case.py": "",
                              f"{TESTS}/test_importer.py": "import test_base_case\n",
                              f"{TESTS}/test_loner.py": "import unittest\n",
                              f"{TESTS}/test_run_as_script.py": "",
                              f"{TESTS}/test_no_global_sleep_patch.py": "",
                              f"{TESTS}/test_suite.py": "",
                              f"{TESTS}/test_toolchain_check_tmp.py": "",
                              f"{TESTS}/test_toolchain_affected.py": "",
                              f"{TESTS}/test_toolchain_affected_tree.py": "",
                              f"{TESTS}/test_toolchain_layers.py": "",
                              f"{TESTS}/test_toolchain_shard.py": ""})
        got = affected.select(root, files=[f"{TESTS}/test_base_case.py"])
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_importer.py", got.tests)
        self.assertNotIn(f"{TESTS}/test_loner.py", got.tests)

    def test_a_glob_that_matches_nothing_fails_open(self):
        broken = (affected.Rule(("mystery/",), ("test_git", "test_vanished_*")),)
        with mock.patch.object(affected, "RULES", broken):
            got = self.selected("mystery/thing.py")
        self.assertTrue(got.complete)
        self.assertIn("matches nothing", got.reasons[0])

    def test_a_docs_page_change_reaches_the_surface_listing(self):
        got = self.selected("docs/standards/ci-cd/index.md")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_surface_listings.py", got.tests)

    def test_a_workflow_change_reaches_the_proof_tests(self):
        got = self.selected(".github/workflows/ci.yml")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_proof.py", got.tests)

    def test_no_change_is_an_empty_selection(self):
        got = affected.select(REPO_ROOT, files=[])
        self.assertEqual((), got.tests)
        self.assertFalse(got.complete)

    def test_a_bin_change_selects_the_tests_that_sweep_the_bin_tree(self):
        got = self.selected("quenching/assets/bin/quenching/deploy/cli.py")
        self.assertFalse(got.complete)
        for name in ("test_subprocess_text_encoding", "test_output", "test_suite"):
            self.assertIn(f"{TESTS}/{name}.py", got.tests)

    def test_a_change_outside_the_bin_tree_does_not_trigger_the_sweep(self):
        got = self.selected(".github/workflows/ci.yml")
        self.assertNotIn(f"{TESTS}/test_subprocess_text_encoding.py", got.tests)

    def test_a_sweep_naming_a_test_that_disappeared_fails_open(self):
        broken = (affected.Rule(("quenching/assets/bin/",), ("test_that_was_removed",)),)
        with mock.patch.object(affected, "SWEEPS", broken):
            got = self.selected("quenching/assets/bin/quenching/git/audit.py")
        self.assertTrue(got.complete)

    def test_every_rule_names_a_test_that_exists(self):
        for rule in (*affected.RULES, *affected.SWEEPS):
            tests, problem = affected._resolve_tests(REPO_ROOT, rule.tests)
            with self.subTest(prefix=rule.prefixes[0]):
                self.assertIsNone(problem)
                self.assertTrue(tests, rule.prefixes[0])

    def test_the_cli_prints_the_selection_as_json(self):
        proc = subprocess.run([sys.executable, "-m", "scripts.toolchain.affected", "--json",
                               "quenching/assets/bin/quenching/git/audit.py"],
                              cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIn("quenching/tests/test_git.py", payload["tests"])


class IndirectImports(unittest.TestCase):
    """A module reached by a test only through another module still selects that test."""

    PKG = "quenching/assets/bin/quenching"

    def _tree(self, files: dict[str, str]) -> pathlib.Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        for name, body in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        return root

    def select(self, root: pathlib.Path, path: str) -> affected.Selection:
        rules = (affected.Rule((self.PKG + "/",), ("test_base",)),)
        with mock.patch.object(affected, "RULES", rules), mock.patch.object(affected, "SWEEPS", ()):
            return affected.select(root, files=[path])

    def test_relative_imports_and_submodule_imports_form_a_chain(self):
        root = self._tree({
            f"{self.PKG}/__init__.py": "",
            f"{self.PKG}/leaf/__init__.py": "",
            f"{self.PKG}/leaf/core.py": "X = 1\n",
            f"{self.PKG}/mid/__init__.py": "",
            f"{self.PKG}/mid/use.py": "from ..leaf import core\n",
            f"{self.PKG}/top/__init__.py": "",
            f"{self.PKG}/top/app.py": "from . import helper\nfrom quenching.mid import use\n",
            f"{self.PKG}/top/helper.py": "",
            f"{TESTS}/test_base.py": "",
            f"{TESTS}/test_far.py": "import quenching.top.app\n",
            f"{TESTS}/test_other.py": "import quenching.top.helper\n",
        })
        got = self.select(root, f"{self.PKG}/leaf/core.py")
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_far.py", got.tests)
        self.assertNotIn(f"{TESTS}/test_other.py", got.tests)

    def test_a_deleted_module_still_selects_what_depended_on_it(self):
        root = self._tree({
            f"{self.PKG}/__init__.py": "",
            f"{self.PKG}/mid.py": "from . import gone\n",
            f"{TESTS}/test_base.py": "",
            f"{TESTS}/test_mid.py": "import quenching.mid\n",
        })
        got = self.select(root, f"{self.PKG}/gone.py")
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_mid.py", got.tests)

    def test_a_module_that_does_not_parse_fails_open(self):
        root = self._tree({
            f"{self.PKG}/__init__.py": "",
            f"{self.PKG}/leaf.py": "X = 1\n",
            f"{self.PKG}/broken.py": "def (:\n",
            f"{TESTS}/test_base.py": "",
        })
        got = self.select(root, f"{self.PKG}/leaf.py")
        self.assertTrue(got.complete)
        self.assertIn("does not parse", got.reasons[0])


class SourceCitations(unittest.TestCase):
    """A test that reads shipped source as text imports nothing, so only its literals reach it."""

    PKG = IndirectImports.PKG
    _tree = IndirectImports._tree
    select = IndirectImports.select

    def _with(self, tests: dict[str, str]) -> pathlib.Path:
        return self._tree({
            f"{self.PKG}/__init__.py": "",
            f"{self.PKG}/git/__init__.py": "",
            f"{self.PKG}/git/slots.py": "X = 1\n",
            f"{TESTS}/test_base.py": "",
            **{f"{TESTS}/{name}": body for name, body in tests.items()},
        })

    def test_the_real_tree_reaches_the_test_that_reads_the_git_package(self):
        got = affected.select(REPO_ROOT, files=[f"{self.PKG}/git/slots.py"])
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_deploy_opencode_config.py", got.tests)
        self.assertIn(f"{TESTS}/test_deploy_opencode_config.py cites a changed source file", got.reasons)

    def test_a_pathlib_chain_naming_the_directory_selects_the_test(self):
        root = self._with({"test_reads.py": 'ROOT / "assets" / "bin" / "quenching" / "git"\n'})
        self.assertIn(f"{TESTS}/test_reads.py", self.select(root, f"{self.PKG}/git/slots.py").tests)

    def test_a_string_naming_the_file_selects_the_test(self):
        root = self._with({"test_reads.py": 'PATH = "quenching/assets/bin/quenching/git/slots.py"\n'})
        self.assertIn(f"{TESTS}/test_reads.py", self.select(root, f"{self.PKG}/git/slots.py").tests)

    def test_the_package_root_or_another_package_selects_nothing(self):
        root = self._with({
            "test_root.py": 'ROOT / "assets" / "bin" / "quenching"\n',
            "test_other.py": 'ROOT / "assets/bin/quenching/specs"\n',
            "test_split.py": 'ROOT / "assets" / pkg / "bin" / "quenching" / "git"\n',
        })
        got = self.select(root, f"{self.PKG}/git/slots.py")
        self.assertFalse(got.complete)
        for name in ("test_root.py", "test_other.py", "test_split.py"):
            self.assertNotIn(f"{TESTS}/{name}", got.tests)

    def test_each_test_is_parsed_once_per_call(self):
        bodies = {
            "test_reads.py": 'ROOT / "assets" / "bin" / "quenching" / "git"\n',
            "test_imports.py": "import quenching.git.slots\n",
            "test_plain.py": "X = 'plain'\n",
        }
        root = self._with(bodies)
        affected._FACTS.clear()
        parse = affected.ast.parse
        seen: list[str] = []

        def counting(source, *args, **kwargs):
            seen.append(source)
            return parse(source, *args, **kwargs)

        with mock.patch.object(affected.ast, "parse", side_effect=counting):
            got = self.select(root, f"{self.PKG}/git/slots.py")
        self.assertIn(f"{TESTS}/test_reads.py", got.tests)
        self.assertIn(f"{TESTS}/test_imports.py", got.tests)
        for name, body in bodies.items():
            self.assertEqual(1, seen.count(body), name)

    def test_a_file_changed_between_two_calls_in_one_process_is_read_again(self):
        test = f"{TESTS}/test_reader.py"
        root = self._with({"test_reader.py": "import quenching.git.slots\n"})
        changed = f"{self.PKG}/git/slots.py"
        self.assertIn(test, self.select(root, changed).tests)
        (root / test).write_text("X = 1\n", encoding="utf-8")
        self.assertNotIn(test, self.select(root, changed).tests)
        (root / test).write_text("import quenching.git.audit\n", encoding="utf-8")
        self.assertNotIn(test, self.select(root, changed).tests)
        # A shipped module is re-read too: the new import is a new edge of the graph.
        (root / self.PKG / "git" / "audit.py").write_text("from quenching.git import slots\n",
                                                          encoding="utf-8")
        self.assertIn(test, self.select(root, changed).tests)

    def test_the_text_filter_never_drops_a_real_citation(self):
        for path in sorted((REPO_ROOT / TESTS).glob("test_*.py")):
            text = path.read_text(encoding="utf-8")
            if affected._source_citations(affected.ast.parse(text)):
                with self.subTest(test=path.name):
                    self.assertTrue(affected._may_cite_source(text))

    def test_a_test_that_does_not_parse_fails_open(self):
        root = self._with({"test_broken.py": "def (:\n"})
        got = self.select(root, f"{self.PKG}/git/slots.py")
        self.assertTrue(got.complete)
        self.assertIn("test_broken.py is unreadable", got.reasons[0])


class PathCitations(unittest.TestCase):
    """A doc, script or workflow a test reads as text is selected by citation."""

    def _root(self, files: dict[str, str]) -> pathlib.Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        files = {f"{TESTS}/test_base.py": "", **files}
        for name, body in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
        return root

    def test_the_real_tree_selects_the_test_that_reads_a_script_a_doc_or_a_workflow(self):
        for path, test in (("scripts/run_evals.py", "test_run_evals"),
                           ("docs/project/commands.md", "test_commands_catalog"),
                           ("scripts/hooks/pending.py", "test_pending_hook"),
                           ("scripts/hooks/guard-test-scope.py", "test_hook_guard_test_scope"),
                           ("docs/standards/workflows/task-execution.md", "test_specs_preexisting_errors"),
                           (".github/workflows/copilot-setup-steps.yml", "test_deploy_copilot_setup")):
            with self.subTest(path=path):
                got = affected.select(REPO_ROOT, files=[path])
                self.assertFalse(got.complete)
                self.assertIn(f"{TESTS}/{test}.py", got.tests)

    def test_a_chain_and_a_string_both_name_the_file(self):
        # Assembled so the citation check does not read the throwaway paths as claims about this checkout.
        docs = "do" + "cs"
        root = self._root({f"{docs}/x/a.md": "",
                           f"{TESTS}/test_surface_listings.py": "",
                           f"{TESTS}/test_chain.py": f'ROOT / "{docs}" / "x" / "a.md"\n',
                           f"{TESTS}/test_text.py": f'P = "{docs}/x/a.md"\n',
                           f"{TESTS}/test_other.py": f'P = "{docs}/y/a.md"\n'})
        got = affected.select(root, files=[f"{docs}/x/a.md"])
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_chain.py", got.tests)
        self.assertIn(f"{TESTS}/test_text.py", got.tests)
        self.assertNotIn(f"{TESTS}/test_other.py", got.tests)

    def test_integrations_and_fixtures_keep_the_full_suite_fallback(self):
        for path in ("integrations/opencode-guard/src/guard.ts",
                     f"{TESTS}/fixtures/hooks/cases.json",
                     f"{TESTS}/fixtures/golden/a.json"):
            with self.subTest(path=path):
                self.assertTrue(affected.select(REPO_ROOT, files=[path]).complete)

    SAMPLE = ("integrations/opencode-guard/src/guard.ts", "integrations/x/y.ts",
              f"{TESTS}/fixtures/hooks/cases.json", f"{TESTS}/fixtures/golden/a.json",
              "scripts/run_evals.py", "scripts/hooks/pending.py", "docs/project/commands.md",
              ".github/workflows/copilot-setup-steps.yml", "quenching/assets/bin/quenching/git/audit.py",
              "quenching/skills/quenching-git/SKILL.md", "pyproject.toml", "scripts/toolchain/affected.py",
              f"{TESTS}/test_git.py", ".quenching/x.html", "README.md")

    def test_the_selection_contains_the_one_without_the_citation_and_is_full_where_that_is(self):
        for path in self.SAMPLE:
            with self.subTest(path=path):
                new = affected.select(REPO_ROOT, files=[path])
                with mock.patch.object(affected, "_tests_citing_paths", return_value=set()):
                    old = affected.select(REPO_ROOT, files=[path])
                self.assertEqual(old.complete, new.complete)
                self.assertTrue(set(old.tests) <= set(new.tests))

    def test_a_test_that_does_not_parse_fails_open(self):
        root = self._root({"scripts/x.py": "", f"{TESTS}/test_broken.py": "def (:\n"})
        got = affected.select(root, files=["scripts/x.py"])
        self.assertTrue(got.complete)


class JoinedNames(unittest.TestCase):
    """A file named in two parts, a folder constant and a name, is still named."""

    _tree = IndirectImports._tree

    def test_a_folder_constant_and_a_name_reach_the_file_and_only_that_one(self):
        # Assembled so the citation check does not read the fixture paths as claims about this checkout.
        refs = "quenching/" + "skills/s/references"
        changed = f"{refs}/done/gate.md"
        root = self._tree({
            changed: "",
            f"{TESTS}/test_base.py": "",
            f"{TESTS}/test_joined.py": 'REFS = ROOT / "skills" / "s" / "references"\n'
                                       'DONE = REFS / "done"\nREAD = DONE / "gate.md"\n',
            f"{TESTS}/test_unknown.py": 'def read(folder):\n    return folder / "gate.md"\n',
            f"{TESTS}/test_listed.py": 'for name in ("gate.md",):\n    pass\n',
            f"{TESTS}/test_other.py": 'OTHER = ROOT / "open"\nREAD = OTHER / "gate.md"\n',
        })
        rules = (affected.Rule(("quenching/" + "skills/",), ("test_base",)),)
        with mock.patch.object(affected, "RULES", rules), mock.patch.object(affected, "SWEEPS", ()):
            got = affected.select(root, files=[changed])
        self.assertFalse(got.complete)
        names = ("test_base", "test_joined", "test_listed", "test_unknown")
        self.assertEqual(tuple(f"{TESTS}/{name}.py" for name in names), got.tests)

    def test_the_two_references_the_split_names_hid_reach_their_readers(self):
        refs = "quenching/" + "skills/quenching-specs/references"
        for path, test in ((f"{refs}/specs-conclude/step-7-gate.md", "test_git_prose"),
                           (f"{refs}/specs-execute/via-runner.md", "test_execute_via_runner")):
            with self.subTest(path=path):
                self.assertIn(f"{TESTS}/{test}.py", affected.select(REPO_ROOT, files=[path]).tests)


class ResolvedNames(unittest.TestCase):
    """Each name is resolved once per file, and a cycle answers as it did without that."""

    def names(self, *lines):
        return affected._file_names(ast.parse("\n".join(lines)))

    def test_a_long_chain_of_reassigned_names_is_resolved_once_per_name(self):
        lines = ["a0 = ROOT"]
        for i in range(1, 20):
            lines += [f'a{i} = a{i - 1} / "x"', f'a{i} = a{i - 1} / "y"']
        with mock.patch.object(affected, "_spellings", wraps=affected._spellings) as spelled:
            found = self.names(*lines, 'z = a19 / "f.py"')
        self.assertIn("x/" * 19 + "f.py", found)
        self.assertLess(spelled.call_count, 5_000)    # once per path would be over 500,000

    def test_a_name_first_met_inside_a_cycle_is_resolved_again_outside_it(self):
        lines = ['a = b / "in_a.py"', 'a = "top"', 'b = a / "in_b.py"']
        found = self.names(*lines, "x = a / 'one.py'", "y = b / 'two.py'")
        for name in ("top/one.py", "in_b.py/in_a.py/one.py", "top/in_b.py/two.py"):
            self.assertIn(name, found)


class MeasuredHoles(unittest.TestCase):
    """Each case is a red run the selector let through; the paths are the kind of change that broke it."""

    PKG = IndirectImports.PKG

    def assert_reaches(self, path: str, *names: str) -> None:
        got = affected.select(REPO_ROOT, files=[path])
        self.assertFalse(got.complete, got.reasons)
        for name in names:
            self.assertIn(f"{TESTS}/{name}.py", got.tests)

    def test_a_specs_or_config_change_reaches_the_golden_outputs(self):
        for path in (f"{self.PKG}/specs/iterations.py", f"{self.PKG}/config/effective.py"):
            with self.subTest(path=path):
                self.assert_reaches(path, "test_golden")

    def test_a_shipped_skill_change_reaches_the_deploy(self):
        # Assembled so the citation check does not read the fixture paths as claims about this checkout.
        skills = "quenching/" + "skills"
        for path in ("specs/references/execute.md", "git/SKILL.md", "knowledge/SKILL.md",
                     "components/SKILL.md", "align/SKILL.md"):
            with self.subTest(path=path):
                self.assert_reaches(f"{skills}/quenching-{path}", "test_deploy")

    def test_a_bin_change_reaches_the_tree_readers_and_the_real_graph_assertions(self):
        self.assert_reaches(f"{self.PKG}/mcp/cli.py", "test_config_file_named", "test_deploy_advice",
                            "test_toolchain_affected_tree")

    def test_a_python_change_in_the_package_reaches_the_import_budget(self):
        self.assert_reaches(f"{self.PKG}/git/audit.py", "test_cq_import_budget")
        shared = affected.select(REPO_ROOT, files=[f"{self.PKG}/common/output.py"])
        self.assertTrue(shared.complete, shared.reasons)    # the whole suite holds the budget
        budget = f"{TESTS}/test_cq_import_budget.py"
        for path in (f"{self.PKG}/session/pricing.json", "quenching/assets/hooks/test-required.py"):
            with self.subTest(path=path):
                got = affected.select(REPO_ROOT, files=[path])
                self.assertFalse(got.complete, got.reasons)
                self.assertNotIn(budget, got.tests)

    def test_the_repository_declaration_runs_the_whole_suite(self):
        got = affected.select(REPO_ROOT, files=[".agents/quenching.json"])
        self.assertTrue(got.complete)
        self.assertIn("is global", got.reasons[0])
        mirror = affected.select(REPO_ROOT, files=[".agents/" + "quenching/assets/bin/cq"])
        self.assertFalse(mirror.complete)
        self.assertEqual((), mirror.tests)


class GitSide(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        shutil.copytree(self._template(), self.root, dirs_exist_ok=True)

    _TEMPLATE: pathlib.Path | None = None

    @classmethod
    def _template(cls) -> pathlib.Path:
        """One initialised repository per process, copied per test instead of re-initialised."""
        if GitSide._TEMPLATE is None:
            tmp = tempfile.mkdtemp(prefix="cq-affected-template-")
            atexit.register(shutil.rmtree, tmp, ignore_errors=True)
            root = pathlib.Path(tmp)
            for argv in (("init", "-q", "-b", "main"), ("add", "kept.txt"),
                         ("commit", "-q", "-m", "base")):
                if argv[0] == "add":
                    (root / "kept.txt").write_text("one\n", encoding="utf-8")
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
                               cwd=root, check=True, capture_output=True, text=True)
            GitSide._TEMPLATE = root
        return GitSide._TEMPLATE

    def git(self, *argv: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
                              cwd=self.root, check=True, capture_output=True, text=True).stdout

    def test_the_working_tree_and_untracked_files_are_read(self):
        (self.root / "kept.txt").write_text("two\n", encoding="utf-8")
        (self.root / "new.txt").write_text("new\n", encoding="utf-8")
        self.assertEqual(("kept.txt", "new.txt"), affected.changed_paths(self.root))

    def test_the_merge_base_includes_committed_work(self):
        self.git("checkout", "-q", "-b", "work")
        (self.root / "committed.txt").write_text("x\n", encoding="utf-8")
        self.git("add", "committed.txt")
        self.git("commit", "-q", "-m", "task")
        self.assertEqual(("committed.txt",), affected.changed_paths(self.root, "main"))

    def test_a_non_ascii_name_is_read_as_is_and_still_runs_the_whole_suite(self):
        name = "/".join(("docs", "a\u00e7\u00e3o.md"))  # joined: not a citation
        (self.root / "docs").mkdir()
        (self.root / name).write_text("x\n", encoding="utf-8")
        self.assertEqual((name,), affected.changed_paths(self.root))
        self.assertTrue(affected.select(self.root).complete)

    def test_an_unresolvable_base_fails_open(self):
        got = affected.select(self.root, base="no-such-ref")
        self.assertTrue(got.complete)
        self.assertIn("cannot resolve the merge base", got.reasons[0])
        self.assertTrue(got.diff_unreadable)
        self.assertTrue(got.as_json()["diffUnreadable"])

    def test_a_readable_diff_is_never_marked_unreadable(self):
        self.assertFalse(affected.select(self.root, files=["README.md"]).diff_unreadable)
        self.assertFalse(affected.select(self.root, files=[]).as_json()["diffUnreadable"])


if __name__ == "__main__":
    unittest.main()
