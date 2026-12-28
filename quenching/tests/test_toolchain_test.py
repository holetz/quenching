"""The affected runner: the argv it builds, the fallback it states, and the layer it defers.

`build` and `plan` are pure enough to assert directly; the end-to-end case runs a real, tiny
selection so a broken launcher (a wrong `-p`, a filter that hides everything) fails here rather
than in a task lane.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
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
HAS_PYTEST = importlib.util.find_spec("pytest") is not None
HAS_XDIST = importlib.util.find_spec("xdist") is not None
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import test as runner  # noqa: E402


class Build(unittest.TestCase):
    def assert_no_marker_filter(self, argv: list[str]) -> None:
        filters = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "-m"]
        self.assertNotIn("not integration", filters, argv)

    def test_the_integration_layer_is_filtered_and_the_plugin_loaded(self):
        argv = runner.build(["quenching/tests"], False, ["-q"])
        self.assertIn("scripts.toolchain.layers", argv)
        self.assertIn("not integration", argv)
        self.assertEqual("-q", argv[-1])

    def test_with_integration_drops_the_filter(self):
        argv = runner.build(["quenching/tests"], True, [])
        self.assert_no_marker_filter(argv)

    @unittest.skipUnless(HAS_XDIST, "the runner adds -n only when pytest-xdist is installed")
    def test_the_workers_default_to_auto_and_do_not_duplicate_a_choice(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            argv = runner.build(["a"], True, [])
        self.assertEqual("auto", argv[argv.index("-n") + 1])
        explicit = runner.build(["a"], True, ["-n", "4"])
        self.assertEqual(1, explicit.count("-n"))
        self.assertNotIn("auto", explicit)

    @unittest.skipUnless(HAS_XDIST, "the runner adds -n only when pytest-xdist is installed")
    def test_the_worker_count_can_be_overridden_by_the_environment(self):
        with mock.patch.dict("os.environ", {runner.WORKERS_ENV: "3"}, clear=True):
            argv = runner.build(["a"], True, [])
        self.assertEqual("3", argv[argv.index("-n") + 1])
        with mock.patch.dict("os.environ", {runner.WORKERS_ENV: ""}, clear=True):
            self.assertNotIn("-n", runner.build(["a"], True, []))

    def test_the_targets_come_before_the_forwarded_arguments(self):
        argv = runner.build(["quenching/tests/test_git.py", "quenching/tests/test_deploy.py"], True, ["-k", "x"])
        self.assertEqual(["quenching/tests/test_git.py", "quenching/tests/test_deploy.py", "-k", "x"],
                         argv[-4:])


class Interpreter(unittest.TestCase):
    """Without xdist in the current python, the worktree's `.venv` runs pytest, or the run says it is serial."""

    def venv(self, root: pathlib.Path) -> pathlib.Path:
        python = root / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text("")
        return python

    def test_a_current_python_with_xdist_is_kept(self):
        with mock.patch.object(runner, "HAS_XDIST", True):
            self.assertEqual((sys.executable, True, None), runner.interpreter(REPO_ROOT))

    def test_the_venv_with_xdist_runs_the_suite(self):
        with tempfile.TemporaryDirectory() as tmp:
            python = self.venv(pathlib.Path(tmp))
            with mock.patch.object(runner, "HAS_XDIST", False), \
                    mock.patch.object(runner.subprocess, "run",
                                      return_value=subprocess.CompletedProcess([], 0)) as probe:
                chosen, xdist, note = runner.interpreter(pathlib.Path(tmp))
        self.assertEqual((str(python), True), (chosen, xdist))
        self.assertIn("import pytest, xdist", probe.call_args.args[0])
        self.assertIn("has no xdist", note)
        argv = runner.build(["a"], True, [], chosen, xdist)
        self.assertEqual(str(python), argv[0])
        self.assertIn("-n", argv)

    def test_without_a_usable_venv_the_run_says_it_is_serial(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.venv(pathlib.Path(tmp))
            with mock.patch.object(runner, "HAS_XDIST", False), \
                    mock.patch.object(runner.subprocess, "run",
                                      return_value=subprocess.CompletedProcess([], 1)):
                chosen, xdist, note = runner.interpreter(pathlib.Path(tmp))
            with mock.patch.object(runner, "HAS_XDIST", False):
                bare = runner.interpreter(pathlib.Path(tmp) / "none")
        self.assertEqual((sys.executable, False), (chosen, xdist))
        self.assertTrue(note.startswith("serial:"), note)
        self.assertEqual((sys.executable, False), bare[:2])
        self.assertNotIn("-n", runner.build(["a"], True, [], chosen, xdist))

    def checkouts(self, tmp: str, lock: str | None, primary_lock: str = "lock\n"):
        """A primary with a `.venv` and a linked worktree without one, in a real repository."""
        primary, tree = pathlib.Path(tmp) / "primary", pathlib.Path(tmp) / "tree"
        primary.mkdir()
        for argv in (["init", "-q"], ["config", "user.email", "test@example.com"],
                     ["config", "user.name", "Test"], ["commit", "-qm", "seed", "--allow-empty"],
                     ["worktree", "add", "-q", "--detach", str(tree)]):
            subprocess.run(["git", *argv], cwd=primary, check=True)
        (primary / "uv.lock").write_text(primary_lock)
        if lock is not None:
            (tree / "uv.lock").write_text(lock)
        return primary.resolve(), tree, self.venv(primary.resolve())

    def interpret(self, tree: pathlib.Path):
        real = subprocess.run

        def run(argv, *args, **kwargs):
            if argv[0] == "git":
                return real(argv, *args, **kwargs)
            return subprocess.CompletedProcess(argv, 0)

        with mock.patch.object(runner, "HAS_XDIST", False), \
                mock.patch.object(runner.subprocess, "run", side_effect=run):
            return runner.interpreter(tree)

    def test_the_primary_venv_runs_the_suite_under_the_same_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, tree, python = self.checkouts(tmp, "lock\n")
            chosen, xdist, note = self.interpret(tree)
        self.assertEqual((str(python), True), (chosen, xdist), note)
        self.assertIn("-n", runner.build(["a"], True, [], chosen, xdist))

    def test_another_or_a_missing_lock_is_serial_and_names_the_command(self):
        for lock in ("moved\n", None):
            with self.subTest(lock=lock), tempfile.TemporaryDirectory() as tmp:
                _, tree, _ = self.checkouts(tmp, lock)
                chosen, xdist, note = self.interpret(tree)
            self.assertEqual((sys.executable, False), (chosen, xdist))
            self.assertTrue(note.startswith("serial:"), note)
            self.assertIn("uv sync --frozen", note)

    def test_a_serial_run_says_it_again_after_pytest(self):
        with mock.patch.object(runner, "interpreter",
                               return_value=("/v/python", False, "serial: run `uv sync --frozen`")), \
                mock.patch.object(runner.subprocess, "call",
                                  side_effect=lambda *a, **k: print("pytest ran", file=sys.stderr) or 3), \
                mock.patch.object(runner, "take_gate_lock", return_value=None), \
                mock.patch.object(runner, "count_integration", return_value=0), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(3, runner.main([]))
        lines = err.getvalue().strip().splitlines()
        self.assertEqual("[test] serial: run `uv sync --frozen`", lines[-1])
        self.assertEqual(2, lines.count(lines[-1]))

    def test_main_prints_the_note_and_runs_the_chosen_python(self):
        with mock.patch.object(runner, "interpreter", return_value=("/v/python", True, "interpreter: /v/python")), \
                mock.patch.object(runner.subprocess, "call", return_value=0) as call, \
                mock.patch.object(runner, "take_gate_lock", return_value=None), \
                mock.patch.object(runner, "count_integration", return_value=0) as count, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            runner.main([])
        self.assertIn("[test] interpreter: /v/python", err.getvalue())
        self.assertEqual("/v/python", call.call_args.args[0][0])
        self.assertEqual("/v/python", count.call_args.args[2])


class Plan(unittest.TestCase):
    def test_without_affected_the_whole_suite_runs(self):
        targets, reason = runner.plan(REPO_ROOT, "origin/main", False)
        self.assertEqual(["quenching/tests"], targets)
        self.assertIsNone(reason)

    def test_a_global_change_states_why_the_whole_suite_runs(self):
        selection = runner.affected.Selection("main", ("pyproject.toml",), (),
                                              ("fail-open: pyproject.toml is global",), True)
        with mock.patch.object(runner.affected, "select", return_value=selection):
            targets, reason = runner.plan(REPO_ROOT, "main", True)
        self.assertEqual(["quenching/tests"], targets)
        self.assertIn("global", reason)

    def test_a_scoped_selection_returns_its_tests(self):
        selection = runner.affected.Selection("main", ("a.py",), ("quenching/tests/test_git.py",), (), False)
        with mock.patch.object(runner.affected, "select", return_value=selection):
            targets, reason = runner.plan(REPO_ROOT, "main", True)
        self.assertEqual(["quenching/tests/test_git.py"], targets)
        self.assertIsNone(reason)


    def test_explicit_paths_take_precedence_over_the_diff(self):
        targets, reason = runner.plan(REPO_ROOT, "main", False, ["quenching/tests/test_git.py"])
        self.assertEqual(["quenching/tests/test_git.py"], targets)
        self.assertIsNone(reason)


class ExplicitTargets(unittest.TestCase):
    """A named file or directory runs whole; only a run nobody aimed defers the heavy layer."""

    def pytest_argv(self, *argv: str) -> tuple[list[str], bool]:
        with mock.patch.object(runner.subprocess, "call", return_value=0) as call, \
                mock.patch.object(runner, "take_gate_lock", return_value=None), \
                mock.patch.object(runner, "check_citations", return_value=0), \
                mock.patch.object(runner, "count_integration", return_value=0) as count, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, runner.main(list(argv)))
        return call.call_args.args[0], count.called

    def test_a_named_file_or_directory_keeps_its_integration_layer(self):
        for target in ("quenching/tests/test_wheel_guard_plugin.py", "quenching/tests"):
            with self.subTest(target=target):
                argv, counted = self.pytest_argv(target)
                self.assertIn(target, argv)
                self.assertNotIn("not integration", argv)
                self.assertFalse(counted)

    def test_a_run_with_no_target_defers_the_layer(self):
        argv, counted = self.pytest_argv()
        self.assertIn("not integration", argv)
        self.assertTrue(counted)


class Forwarding(unittest.TestCase):
    def test_everything_after_the_separator_goes_to_pytest(self):
        head, extra = runner.split_forwarded(["--affected", "--", "-q", "-k", "audit"])
        self.assertEqual(["--affected"], head)
        self.assertEqual(["-q", "-k", "audit"], extra)

    def test_an_option_the_runner_does_not_know_is_an_error_not_a_target(self):
        with self.assertRaises(SystemExit):
            runner.main(["--affected", "-n", "2"])

    def test_the_base_can_come_from_the_environment(self):
        selection = runner.affected.Selection("main", ("a.py",), ("quenching/tests/test_git.py",), (), False)
        with mock.patch.dict("os.environ", {runner.BASE_ENV: "HEAD"}), \
                mock.patch.object(runner.affected, "select", return_value=selection) as select, \
                mock.patch.object(runner.subprocess, "call", return_value=0), \
                mock.patch.object(runner, "count_integration", return_value=0), \
                mock.patch.object(runner, "check_citations", return_value=0):
            runner.main(["--affected"])
        self.assertEqual("HEAD", select.call_args.args[1])


class TheResolvedBase(unittest.TestCase):
    """Without `QUENCHING_TEST_BASE`, the diff's base is `origin/` plus `cq git base`'s answer."""

    def test_the_integration_base_is_used(self):
        with mock.patch("quenching.git.base.branch_flow",
                        return_value={"flow": "integration", "base": "develop",
                                      "releaseBranch": "main"}):
            self.assertEqual("origin/develop", runner.default_base(REPO_ROOT))

    def test_a_refusal_keeps_the_fallback(self):
        from quenching.common.config import GitFlowRefusal
        with mock.patch("quenching.git.base.branch_flow",
                        side_effect=GitFlowRefusal({"code": "x", "message": "m"})):
            self.assertEqual(runner.FALLBACK_BASE, runner.default_base(REPO_ROOT))

    def test_print_base_honours_the_override(self):
        with mock.patch.dict("os.environ", {runner.BASE_ENV: "origin/other"}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, runner.main(["--print-base"]))
        self.assertEqual("origin/other", out.getvalue().strip())

    def test_the_resolved_base_reaches_the_selector(self):
        selection = runner.affected.Selection("main", ("a.py",), ("quenching/tests/test_git.py",), (), False)
        with mock.patch.dict("os.environ", {runner.BASE_ENV: ""}), \
                mock.patch.object(runner, "default_base", return_value="origin/develop"), \
                mock.patch.object(runner.affected, "select", return_value=selection) as select, \
                mock.patch.object(runner.subprocess, "call", return_value=0), \
                mock.patch.object(runner, "count_integration", return_value=0), \
                mock.patch.object(runner, "check_citations", return_value=0):
            runner.main(["--affected"])
        self.assertEqual("origin/develop", select.call_args.args[1])


class Citations(unittest.TestCase):
    """The task lane refuses a made-up path in a file the gate reads and in a build's new file, and
    only warns on a draft of the primary checkout."""

    def run_affected(self, text: str, name: str = "fixture.py",
                     nested: str | None = None, staged: bool = False,
                     rewrite: str | None = None,
                     scope: str = "--affected", linked: bool = False,
                     ignored: bool = False) -> tuple[int, str, bool]:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp, "primary")
            for relative in (("assets", "checks", "citation-check.sh"), ("assets", "modules.json")):
                copy = root.joinpath("quenching", *relative)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO_ROOT.joinpath("quenching", *relative), copy)
            for argv in (["init", "-q"], ["config", "user.email", "test@example.com"],
                         ["config", "user.name", "Test"], ["add", "."], ["commit", "-qm", "fixture"]):
                subprocess.run(["git", *argv], cwd=root, check=True)
            if linked:
                tree = pathlib.Path(tmp, "linked")
                subprocess.run(["git", "worktree", "add", "-q", str(tree)], cwd=root, check=True)
                root = tree
            if ignored:
                exclude = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=root,
                                         check=True, capture_output=True, text=True).stdout.strip()
                (root / exclude).parent.mkdir(parents=True, exist_ok=True)
                (root / exclude).write_text(f"{name}\n", encoding="utf-8")
            # `staged` puts it where the gate reads; a task's new test is untracked when `verify:` runs.
            (root / name).write_text(text, encoding="utf-8")
            if staged:
                subprocess.run(["git", "add", "--", name], cwd=root, check=True)
            if rewrite:
                (root / name).write_text(rewrite, encoding="utf-8")
            if nested:
                subprocess.run(["git", "init", "-q", nested], cwd=root, check=True)
                (root / nested / "file.txt").write_text("x\n", encoding="utf-8")
            with mock.patch.object(runner.affected, "import_root", return_value=root), \
                    mock.patch.dict("os.environ", {"QUENCHING_TEST_SLOTS_HELD": "1"}), \
                    mock.patch.object(runner, "take_gate_lock", return_value=None), \
                    mock.patch.object(runner, "count_integration", return_value=0), \
                    mock.patch.object(runner.subprocess, "call", return_value=0) as call, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                code = runner.main([scope, "--base", "HEAD"])
        return code, err.getvalue(), call.called

    def test_a_made_up_path_stops_the_run_before_pytest(self):
        # Joined, so this file never cites the path itself.
        missing = "/".join(("docs", "a.md"))
        for scope in ("--affected", "quenching/tests/test_git.py"):
            with self.subTest(scope=scope):
                code, output, ran = self.run_affected(f'PATH = "{missing}"\n', staged=True, scope=scope)
                self.assertEqual(1, code, output)
                self.assertIn(missing, output)
                self.assertFalse(ran)

    def test_a_non_ascii_name_is_checked(self):
        missing = "/".join(("docs", "nope.md"))
        code, output, ran = self.run_affected(f'PATH = "{missing}"\n', name="a\u00e7\u00e3o.py",
                                               staged=True)
        self.assertEqual(1, code, output)
        self.assertIn(missing, output)
        self.assertFalse(ran)

    def test_a_file_changed_again_after_the_index_still_stops_the_run(self):
        missing = "/".join(("docs", "a.md"))
        code, output, ran = self.run_affected("VALUE = 1\n", staged=True,
                                              rewrite=f'PATH = "{missing}"\n')
        self.assertEqual(1, code, output)
        self.assertFalse(ran)

    def test_an_untracked_file_is_warned_about_and_the_tests_run(self):
        missing = ["/".join(("docs", f"nope-{n}.md")) for n in range(5)]
        for name, scope in (("draft.py", "--affected"), ("a\u00e7\u00e3o.py", "--affected"),
                            ("draft.py", "quenching/tests/test_git.py")):
            with self.subTest(name=name, scope=scope):
                code, output, ran = self.run_affected(f"PATHS = {missing}\n", name=name, scope=scope)
                self.assertEqual(0, code, output)
                self.assertTrue(ran)
                self.assertIn("5 finding(s) in untracked files", output)
                self.assertEqual(3, output.count(f"{name}: "), output)

    def assert_untracked_refusal(self, name: str, **kwargs) -> None:
        missing = "/".join(("docs", "a.md"))
        code, output, ran = self.run_affected(f'PATH = "{missing}"\n', name=name, **kwargs)
        self.assertEqual(1, code, output)
        self.assertFalse(ran)
        self.assertIn(missing, output)
        self.assertIn(f"untracked, judged: {name}", output)
        self.assertIn("info/exclude", output)

    def test_a_new_file_of_a_linked_worktree_stops_the_run(self):
        for scope in ("--affected", "quenching/tests/test_git.py"):
            with self.subTest(scope=scope):
                self.assert_untracked_refusal("fresh.py", linked=True, scope=scope)

    def test_an_unreadable_diff_still_judges_a_new_file_of_a_linked_worktree(self):
        check = runner.citation_check

        def tracked_tree_passes(root, argv, paths=None):
            # The fixture's minimal tree cannot be measured whole, which is not what is under test.
            if argv == ["--half", "2"]:
                return subprocess.CompletedProcess([], 0, b"", b"")
            return check(root, argv, paths)

        with mock.patch.object(runner.affected, "changed_paths", side_effect=ValueError("no base")), \
                mock.patch.object(runner, "citation_check", tracked_tree_passes):
            self.assert_untracked_refusal("fresh.py", linked=True)

    def test_an_untracked_file_named_as_the_target_stops_the_run(self):
        for scope in ("fixture.py", "./fixture.py::test_x"):
            with self.subTest(scope=scope):
                self.assert_untracked_refusal("fixture.py", scope=scope)

    def test_an_ignored_file_is_never_judged(self):
        missing = "/".join(("docs", "a.md"))
        for linked, scope in ((True, "--affected"), (False, "draft.py")):
            with self.subTest(linked=linked):
                code, output, ran = self.run_affected(f'PATH = "{missing}"\n', name="draft.py",
                                                      linked=linked, ignored=True, scope=scope)
                self.assertEqual(0, code, output)
                self.assertTrue(ran)

    def test_an_untracked_nested_repository_is_skipped(self):
        code, output, ran = self.run_affected("VALUE = 1\n", nested="sub")
        self.assertEqual(0, code, output)
        self.assertTrue(ran)

    def test_a_diff_that_cites_nothing_runs_the_tests(self):
        code, output, ran = self.run_affected("VALUE = 1\n")
        self.assertEqual(0, code, output)
        self.assertTrue(ran)


@unittest.skipUnless(HAS_PYTEST, "the end-to-end case runs pytest")
class EndToEnd(unittest.TestCase):
    def test_a_real_run_of_a_named_file_defers_nothing(self):
        proc = subprocess.run(
            [sys.executable, "-m", "scripts.toolchain.test",
             "--base", "HEAD", "quenching/tests/test_toolchain_layers.py", "--", "-q"],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={**os.environ, "QUENCHING_TEST_SLOTS_HELD": "1"})  # nested: takes no slot
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("target(s) given", proc.stderr)
        self.assertNotIn("integration:", proc.stderr)
        self.assertIn("passed", proc.stdout)


if __name__ == "__main__":
    unittest.main()
