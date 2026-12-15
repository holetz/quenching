"""The affected-test selector: what a diff reaches, and every road back to the whole suite.

The rules are exercised against the real tree (a rule that names a test which stopped existing is
the failure mode worth catching), the git side against a throwaway repository, and the fail-open
answers one by one. Each case asserts `complete`, because "ran the whole suite" and "ran nothing"
must never be confused for each other.
"""

from __future__ import annotations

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

    def test_a_mapped_source_selects_its_tests_alone(self):
        got = self.selected("quenching/assets/bin/quenching/git/audit.py")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_git.py", got.tests)
        self.assertNotIn("quenching/tests/test_deploy.py", got.tests)

    def test_a_direct_import_adds_a_test_the_rule_does_not_name(self):
        got = self.selected("quenching/assets/bin/quenching/config/autonomy.py")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_autonomy_config.py", got.tests)

    def test_each_global_file_runs_the_whole_suite(self):
        for path in ("pyproject.toml", "uv.lock", "scripts/toolchain/tmproot.py",
                     "quenching/tests/_paths.py", "quenching/assets/bin/quenching/common/io.py"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertTrue(got.complete)
                self.assertIn("fail-open", got.reasons[0])

    def test_a_changed_test_selects_itself(self):
        got = self.selected("quenching/tests/test_deploy.py")
        self.assertEqual(("quenching/tests/test_deploy.py",), got.tests)
        self.assertFalse(got.complete)

    def test_a_path_no_rule_covers_fails_open(self):
        got = self.selected("mystery/thing.txt")
        self.assertTrue(got.complete)
        self.assertIn("no rule covers", got.reasons[0])

    def test_the_harness_config_files_the_deploy_writes_select_the_deploy_tests(self):
        for path in ("opencode.json", ".mcp.json", ".claude/settings.json"):
            with self.subTest(path=path):
                got = self.selected(path)
                self.assertFalse(got.complete)
                self.assertIn("quenching/tests/test_deploy.py", got.tests)

    def test_a_generated_tree_alone_selects_nothing_and_is_not_a_failure(self):
        got = self.selected("site/index.html")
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

    def test_an_agent_body_selects_the_tests_that_cite_it(self):
        got = self.selected("quenching/agents/spec-runner.md")
        self.assertFalse(got.complete)
        # Read by name, not by import: only the citation scan reaches it.
        self.assertIn("quenching/tests/test_specs_run_record.py", got.tests)
        self.assertIn("quenching/tests/test_git.py", self.selected("quenching/agents/spec-verifier.md").tests)

    def test_a_skill_reference_selects_the_tests_that_cite_it(self):
        got = self.selected("quenching/skills/quenching-specs/references/conclude.md")
        self.assertIn("quenching/tests/test_specs_conclude_autonomous.py", got.tests)

    def test_an_unreadable_test_makes_the_citation_scan_fail_open(self):
        with mock.patch.object(affected, "_tests_citing", side_effect=affected._TestUnreadable("t.py")):
            got = self.selected("quenching/agents/spec-runner.md")
        self.assertTrue(got.complete)

    def test_a_changed_test_selects_the_tests_that_import_it(self):
        got = self.selected("quenching/tests/test_specs_git_backend.py")
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_leak_store_guard.py", got.tests)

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

    def test_a_module_imported_by_another_package_selects_the_tests_of_that_package(self):
        got = affected.select(REPO_ROOT, files=[f"{self.PKG}/session/worktrees.py"])
        self.assertFalse(got.complete)
        self.assertIn("quenching/tests/test_git.py", got.tests)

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
    """A doc, script, workflow, integration or fixture a test reads as text is selected by citation."""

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
                           (".github/workflows/desktop-release.yml", "test_desktop_release")):
            with self.subTest(path=path):
                got = affected.select(REPO_ROOT, files=[path])
                self.assertFalse(got.complete)
                self.assertIn(f"{TESTS}/{test}.py", got.tests)

    def test_the_corpus_selects_the_tests_that_read_it_and_not_the_whole_suite(self):
        got = affected.select(REPO_ROOT, files=[f"{TESTS}/fixtures/hooks/cases.json"])
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_hook_conformance.py", got.tests)

    def test_an_integration_file_selects_the_python_tests_that_name_it(self):
        got = affected.select(REPO_ROOT, files=["integrations/opencode-vitrine/src/warnings.ts"])
        self.assertFalse(got.complete)
        self.assertIn(f"{TESTS}/test_deploy_opencode_config.py", got.tests)

    def test_a_chain_and_a_string_both_name_the_file(self):
        root = self._root({"integrations/x/src/a.ts": "",
                           f"{TESTS}/test_chain.py": 'ROOT / "integrations" / "x" / "src" / "a.ts"\n',
                           f"{TESTS}/test_text.py": 'P = "integrations/x/src/a.ts"\n',
                           f"{TESTS}/test_other.py": 'P = "integrations/y/src/a.ts"\n'})
        got = affected.select(root, files=["integrations/x/src/a.ts"])
        self.assertFalse(got.complete)
        self.assertEqual((f"{TESTS}/test_chain.py", f"{TESTS}/test_text.py"), got.tests)

    def test_an_integration_file_no_test_names_fails_open(self):
        root = self._root({f"{TESTS}/test_other.py": 'P = "integrations/y/src/a.ts"\n'})
        got = affected.select(root, files=["integrations/x/src/a.ts"])
        self.assertTrue(got.complete)
        self.assertIn("no test cites integrations/x/src/a.ts", got.reasons[0])

    def test_a_fixture_no_test_names_fails_open(self):
        root = self._root({f"{TESTS}/fixtures/hooks/cases.json": "[]"})
        got = affected.select(root, files=[f"{TESTS}/fixtures/hooks/cases.json"])
        self.assertTrue(got.complete)
        self.assertIn("no test cites", got.reasons[0])

    def test_a_fixture_cited_relative_to_the_tests_directory_selects_the_test(self):
        root = self._root({f"{TESTS}/fixtures/hooks/cases.json": "[]",
                           f"{TESTS}/test_reads.py": 'C = HERE / "fixtures" / "hooks" / "cases.json"\n'})
        got = affected.select(root, files=[f"{TESTS}/fixtures/hooks/cases.json"])
        self.assertEqual((f"{TESTS}/test_reads.py",), got.tests)

    def test_a_fixture_read_through_a_helper_module_selects_the_test_that_imports_it(self):
        root = self._root({f"{TESTS}/fixtures/golden/a.json": "{}",
                           f"{TESTS}/capture_golden.py": 'DIR = HERE / "fixtures" / "golden"\n',
                           f"{TESTS}/test_golden.py": "import capture_golden as cg\n",
                           f"{TESTS}/test_other.py": "import json\n"})
        got = affected.select(root, files=[f"{TESTS}/fixtures/golden/a.json"])
        self.assertFalse(got.complete)
        self.assertEqual((f"{TESTS}/test_golden.py",), got.tests)

    def test_every_real_golden_fixture_selects_test_golden(self):
        for path in sorted((REPO_ROOT / TESTS / "fixtures" / "golden").glob("*.json")):
            with self.subTest(path=path.name):
                got = affected.select(REPO_ROOT, files=[str(path.relative_to(REPO_ROOT))])
                self.assertFalse(got.complete)
                self.assertIn(f"{TESTS}/test_golden.py", got.tests)

    def test_a_support_file_that_is_not_a_fixture_still_fails_open(self):
        got = affected.select(REPO_ROOT, files=[f"{TESTS}/_paths.py"])
        self.assertTrue(got.complete)

    def test_a_test_that_does_not_parse_fails_open(self):
        root = self._root({"scripts/x.py": "", f"{TESTS}/test_broken.py": "def (:\n"})
        got = affected.select(root, files=["scripts/x.py"])
        self.assertTrue(got.complete)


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
