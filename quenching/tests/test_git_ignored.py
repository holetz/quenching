"""The ignored-content rules and the one read of git's ignored entries, proved without running
git or writing fixtures to disk."""
from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.git import ignored


class RegenerableRulesTests(unittest.TestCase):
    def test_default_list(self):
        self.assertEqual(ignored.DEFAULT_REGENERABLE, (
            ".venv", "venv", "__pycache__", "*.py[cod]", ".pytest_cache", ".ruff_cache",
            ".mypy_cache", ".pyright", ".tox", ".nox", "htmlcov", ".coverage", ".coverage.*",
            "*.egg-info", ".eggs", "pip-wheel-metadata", ".cache", ".ipynb_checkpoints",
            ".hypothesis", "node_modules",
            ".quenching/git-base-cache.json", ".quenching/git-ci-cache.json",
            ".quenching/gate/",
            ".quenching/bootstrap/bootstrap.py", ".quenching/bootstrap/bootstrap.sh",
            ".quenching/bootstrap/bootstrap.cmd",
        ))
        rules = ignored.declared_regenerable({})
        for entry in ("build/", "dist/", "nested/build/manual.txt", "nested/dist/manual.txt"):
            with self.subTest(entry=entry):
                self.assertFalse(ignored.is_regenerable(entry, rules))

    def test_the_git_caches_are_regenerable_only_at_the_root(self):
        rules = ignored.declared_regenerable({})
        for entry in (".quenching/git-base-cache.json", ".quenching/git-ci-cache.json",
                      ".quenching/gate/record.json"):
            with self.subTest(entry=entry):
                self.assertTrue(ignored.is_regenerable(entry, rules))
                self.assertFalse(ignored.is_regenerable("pkg/" + entry, rules))
        for entry in (".quenching/bootstrap/", ".quenching/bootstrap/backups/20260101T000000/home_settings.json"):
            with self.subTest(entry=entry):
                self.assertFalse(ignored.is_regenerable(entry, rules))
        for entry in (".quenching/bootstrap/bootstrap.py",
                      ".quenching/bootstrap/bootstrap.sh", ".quenching/bootstrap/bootstrap.cmd"):
            with self.subTest(entry=entry):
                self.assertTrue(ignored.is_regenerable(entry, rules))
        self.assertFalse(ignored.is_regenerable("pkg/.quenching/bootstrap/bootstrap.py", rules))
        self.assertFalse(ignored.is_regenerable(".quenching/notes.json", rules))
        # The whole gate directory is the gate's output (spec 2348), only at the root.
        self.assertTrue(ignored.is_regenerable(".quenching/gate/notes.json", rules))
        self.assertFalse(ignored.is_regenerable("pkg/.quenching/gate/notes.json", rules))

    def test_a_hand_written_coverage_config_is_not_a_cache(self):
        rules = ignored.declared_regenerable({})
        for entry in (".coveragerc", "pkg/.coveragerc", "output/.coveragerc"):
            with self.subTest(entry=entry):
                self.assertFalse(ignored.is_regenerable(entry, rules))
        for entry in (".coverage", "pkg/.coverage", "pkg/.coverage.worker"):
            with self.subTest(entry=entry):
                self.assertTrue(ignored.is_regenerable(entry, rules))

    def test_defaults_match_at_any_depth(self):
        rules = ignored.declared_regenerable({})
        entries = (".venv/", "pkg/venv/lib/file", "pkg/__pycache__/x.pyc",
                   "pkg/x.pyc", "pkg/x.pyo", "pkg/x.pyd", "pkg/.pytest_cache/",
                   "pkg/.ruff_cache/", "pkg/.mypy_cache/", "pkg/.pyright/", "pkg/.tox/",
                   "pkg/.nox/", "pkg/htmlcov/", "pkg/.coverage", "pkg/.coverage.worker",
                   "pkg/demo.egg-info/PKG-INFO", "pkg/.eggs/", "pkg/pip-wheel-metadata/",
                   "pkg/.cache/", "pkg/.ipynb_checkpoints/", "pkg/.hypothesis/",
                   "pkg/node_modules/dependency/index.js")
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertTrue(ignored.is_regenerable(entry, rules))
        for entry in ("x.py", "x.pycc", "my.venv/", "node_modules_backup/file"):
            with self.subTest(entry=entry):
                self.assertFalse(ignored.is_regenerable(entry, rules))

    def test_config_adds_normalized_rules_after_defaults(self):
        config = {"namespaces": {"shared": {"regenerablePaths": [
            " build/ ", "./generated//reports/", "cache", "", "   ", None, 12,
            "/anchored/", "/", "//", "../outside", "cache/../outside", "/../outside",
        ]}}}
        rules = ignored.declared_regenerable(config)
        self.assertEqual(rules, list(ignored.DEFAULT_REGENERABLE) + [
            "build/", os.path.join("generated", "reports") + "/", "cache", "/anchored/",
        ])
        self.assertTrue(ignored.is_regenerable("build/manual.txt", rules))
        self.assertEqual(config["namespaces"]["shared"]["regenerablePaths"][0], " build/ ")

    def test_invalid_config_and_returned_lists_do_not_remove_defaults(self):
        for config in ({}, {"namespaces": {"shared": {}}},
                       {"namespaces": {"shared": {"regenerablePaths": []}}},
                       {"namespaces": {"shared": {"regenerablePaths": "build/"}}}):
            with self.subTest(config=config):
                rules = ignored.declared_regenerable(config)
                self.assertEqual(rules, list(ignored.DEFAULT_REGENERABLE))
                rules.clear()
                self.assertTrue(ignored.declared_regenerable(config))

    def test_component_rules_match_whole_components(self):
        for entry in ("cache", "cache/file", "nested/cache/file"):
            self.assertTrue(ignored.is_regenerable(entry, ["cache"]))
        self.assertFalse(ignored.is_regenerable("nested/cache-old/file", ["cache"]))

    def test_a_leading_or_inner_slash_anchors_literally_at_the_root(self):
        for rule in ("/data", "/data/", "output/data", "output/data/"):
            root = rule.strip("/")
            with self.subTest(rule=rule):
                self.assertTrue(ignored.is_regenerable(root + "/", [rule]))
                self.assertTrue(ignored.is_regenerable(root + "/file", [rule]))
                self.assertFalse(ignored.is_regenerable("nested/" + root + "/file", [rule]))
                self.assertFalse(ignored.is_regenerable(root + "-old/file", [rule]))
        self.assertFalse(ignored.is_regenerable("output/demo.egg-info/file", ["output/*.egg-info"]))
        self.assertTrue(ignored.is_regenerable("output/*.egg-info/file", ["output/*.egg-info"]))

    def test_a_trailing_slash_only_restricts_to_directories_at_any_depth(self):
        rules = ignored.declared_regenerable({
            "namespaces": {"shared": {"regenerablePaths": [".databricks/"]}},
        })
        for entry in (".databricks/", ".databricks/state.json", "databricks/.databricks/",
                      "databricks/.databricks/state.json"):
            with self.subTest(entry=entry):
                self.assertTrue(ignored.is_regenerable(entry, rules))
        for entry in (".databricks", "databricks/.databricks", "databricks/.databricks-old/x"):
            with self.subTest(entry=entry):
                self.assertFalse(ignored.is_regenerable(entry, rules))
        self.assertTrue(ignored.is_regenerable("pkg/demo.egg-info/file", ["*.egg-info/"]))
        self.assertFalse(ignored.is_regenerable("pkg/demo.egg-info", ["*.egg-info/"]))
        self.assertTrue(ignored.is_regenerable("output/data", ["/output/"]))
        self.assertFalse(ignored.is_regenerable("output", ["/output/"]))
        self.assertTrue(ignored.is_regenerable("output", ["/output"]))


class IgnoredEntriesTests(unittest.TestCase):
    @mock.patch.object(ignored, "_is_link", return_value=False)
    @mock.patch.object(ignored, "_git_run")
    def test_reads_only_ignored_lines_with_bounded_status(self, run, is_link):
        run.return_value = (0, " M tracked.txt\n?? untracked.txt\n!! .cache/\n!! notes.txt\n", "")
        self.assertEqual(ignored.ignored_entries("repo"), [".cache/", "notes.txt"])
        run.assert_called_once_with("repo", *ignored.SAFE, "status", "--porcelain",
                                    "--untracked-files=normal", "--ignored=matching")
        self.assertEqual(is_link.call_args_list, [
            mock.call(os.path.join("repo", ".cache")),
            mock.call(os.path.join("repo", "notes.txt")),
        ])

    @mock.patch.object(ignored, "_git_run")
    def test_failed_inspection_is_not_empty(self, run):
        run.return_value = (128, "!! .cache/\n", "failure")
        self.assertIsNone(ignored.ignored_entries("repo"))
        run.return_value = (0, "", "")
        self.assertEqual(ignored.ignored_entries("repo"), [])

    @mock.patch.object(ignored, "_is_link", side_effect=[True, True, False])
    @mock.patch.object(ignored, "_git_run", return_value=(
        0, "!! .venv/\n!! shared-file\n!! local.txt\n", ""))
    def test_excludes_shared_directory_and_file_links(self, run, is_link):
        self.assertEqual(ignored.ignored_entries("repo"), ["local.txt"])

    def test_link_detection(self):
        with mock.patch.object(ignored.os.path, "islink", return_value=True):
            self.assertTrue(ignored._is_link("shared"))
        with mock.patch.object(ignored.os.path, "islink", return_value=False):
            with mock.patch.object(ignored.os.path, "isjunction", create=True, return_value=True):
                self.assertTrue(ignored._is_link("shared"))
            with mock.patch.object(ignored.os.path, "isjunction", create=True, new=None):
                with mock.patch.object(ignored.os, "lstat", return_value=SimpleNamespace(
                        st_file_attributes=0x400)):
                    self.assertTrue(ignored._is_link("shared"))
                with mock.patch.object(ignored.os, "lstat", return_value=SimpleNamespace()):
                    self.assertFalse(ignored._is_link("local"))
                with mock.patch.object(ignored.os, "lstat", side_effect=OSError):
                    self.assertFalse(ignored._is_link("missing"))


class UndeclaredTests(unittest.TestCase):
    @mock.patch.object(ignored.os, "walk")
    def test_known_cache_does_not_expand(self, walk):
        self.assertEqual(ignored.undeclared("repo", ["pkg/.venv/"],
                                           ignored.declared_regenerable({})), [])
        walk.assert_not_called()

    @mock.patch.object(ignored.os, "walk")
    def test_wholly_ignored_directory_separates_declared_and_unknown_files(self, walk):
        walk.return_value = [
            (os.path.join("repo", "output"), ["cache"], ["notes.txt", ".coverage"]),
            (os.path.join("repo", "output", "cache"), [], ["result.txt"]),
        ]
        rules = ignored.declared_regenerable({
            "namespaces": {"shared": {"regenerablePaths": ["output/cache"]}},
        })
        self.assertEqual(ignored.undeclared("repo", ["output/", "private.txt"], rules),
                         [os.path.join("output", "notes.txt"), "private.txt"])
        walk.assert_called_once_with(os.path.join("repo", "output/"))

    @mock.patch.object(ignored.os, "walk", return_value=[])
    def test_unknown_empty_directory_is_preserved(self, walk):
        self.assertEqual(ignored.undeclared("repo", ["unknown/"], []), ["unknown/"])

    @mock.patch.object(ignored.os, "walk")
    def test_a_directory_holding_only_empty_regenerable_leaves_is_regenerable(self, walk):
        walk.return_value = [
            (os.path.join("repo", ".quenching"), ["coverage"], []),
            (os.path.join("repo", ".quenching", "coverage"), [], []),
        ]
        rules = ignored.declared_regenerable({
            "namespaces": {"shared": {"regenerablePaths": [".quenching/coverage"]}},
        })
        self.assertEqual(ignored.classify("repo", [".quenching/"], rules),
                         ([".quenching/"], []))

    @mock.patch.object(ignored.os, "walk")
    def test_an_empty_leaf_nobody_declared_still_refuses(self, walk):
        walk.return_value = [
            (os.path.join("repo", ".quenching"), ["coverage", "notes"], []),
            (os.path.join("repo", ".quenching", "coverage"), [], []),
            (os.path.join("repo", ".quenching", "notes"), [], []),
        ]
        rules = ignored.declared_regenerable({
            "namespaces": {"shared": {"regenerablePaths": [".quenching/coverage"]}},
        })
        self.assertEqual(ignored.undeclared("repo", [".quenching/"], rules), [".quenching/"])

    @mock.patch.object(ignored.os, "walk")
    def test_classify_names_a_cache_inside_an_undeclared_directory(self, walk):
        walk.return_value = [
            (os.path.join("repo", "output"), [], [".coverage", "notes.txt"]),
        ]
        rules = ignored.declared_regenerable({})
        self.assertEqual(ignored.classify("repo", ["output/"], rules),
                         ([os.path.join("output", ".coverage")],
                          [os.path.join("output", "notes.txt")]))


class WorkspaceSeedTests(unittest.TestCase):
    """The `.vscode/settings.json` and `.vscode/tasks.json` the deploy seeds are regenerable only
    while byte-identical to the seed (spec 2347); an edited copy is the human's and stays."""

    def classify(self, contents: dict[str, bytes | None]):
        def read(path):
            return contents.get(path.replace("\\", "/").split("/repo/", 1)[-1])
        with mock.patch.object(ignored, "_read_bytes", side_effect=read):
            return ignored.classify("/repo", list(contents), ignored.declared_regenerable({}))

    def test_an_intact_seed_is_regenerable(self):
        from quenching.common import workspace
        regenerable, unrecognized = self.classify({
            ".vscode/settings.json": workspace.snippet().encode("utf-8"),
            ".vscode/tasks.json": workspace.tasks_snippet().replace("\n", "\r\n").encode("utf-8"),
        })
        self.assertEqual([".vscode/settings.json", ".vscode/tasks.json"], regenerable)
        self.assertEqual([], unrecognized)

    def test_an_edited_seed_or_another_name_stays_unrecognized(self):
        from quenching.common import workspace
        regenerable, unrecognized = self.classify({
            ".vscode/settings.json": workspace.snippet().encode("utf-8") + b"// mine\n",
            ".vscode/launch.json": workspace.snippet().encode("utf-8"),
            "pkg/.vscode/tasks.json": workspace.tasks_snippet().encode("utf-8"),
            ".vscode/tasks.json": None,
        })
        self.assertEqual([], regenerable)
        self.assertEqual(4, len(unrecognized))


class GateLogTests(unittest.TestCase):
    """The gate's own output under the root `.quenching/` — its logs and `.quenching/gate/` — is
    regenerable; the same names elsewhere stay unrecognized (spec 2348)."""

    @mock.patch.object(ignored.os, "walk")
    def test_gate_logs_and_the_gate_directory_are_regenerable(self, walk):
        walk.return_value = [
            (os.path.join("repo", ".quenching"), ["gate"], ["gate.log", "gate-504.log", "notes.md"]),
            (os.path.join("repo", ".quenching", "gate"), [], ["repro.sh", "full-2301.log"]),
        ]
        regenerable, unrecognized = ignored.classify("repo", [".quenching/"],
                                                     ignored.declared_regenerable({}))
        self.assertEqual(sorted(regenerable), sorted([
            os.path.join(".quenching", "gate.log"), os.path.join(".quenching", "gate-504.log"),
            os.path.join(".quenching", "gate", "repro.sh"),
            os.path.join(".quenching", "gate", "full-2301.log")]))
        self.assertEqual(unrecognized, [os.path.join(".quenching", "notes.md")])

    def test_gate_logs_only_at_the_root(self):
        rules = ignored.declared_regenerable({})
        for entry in ("pkg/.quenching/gate.log", "gate.log", ".quenching/gate-1.txt",
                      ".quenching/logs/gate-1.log", ".quenching/gatekeeper.md"):
            with self.subTest(entry=entry):
                self.assertEqual(ignored.classify("repo", [entry], rules), ([], [entry]))
        self.assertEqual(ignored.classify("repo", [".quenching/gate.log"], rules),
                         ([".quenching/gate.log"], []))

    def test_the_detached_gate_exit_file_is_regenerable_only_at_the_root(self):
        """The exit a detached gate writes beside its log no longer holds the slot (spec 2412)."""
        rules = ignored.declared_regenerable({})
        for entry in (".quenching/gate-2407.exit", ".quenching/gate.exit"):
            with self.subTest(entry=entry):
                self.assertEqual(ignored.classify("repo", [entry], rules), ([entry], []))
        for entry in ("pkg/.quenching/gate.exit", ".quenching/logs/gate-1.exit",
                      ".quenching/gatekeeper.exit.md", "gate-1.exit"):
            with self.subTest(entry=entry):
                self.assertEqual(ignored.classify("repo", [entry], rules), ([], [entry]))

    @mock.patch.object(ignored.os, "walk", return_value=[])
    def test_an_empty_directory_does_not_break_the_next_entry(self, walk):
        self.assertEqual(ignored.classify("repo", ["empty/", "private.txt"], []),
                         ([], ["empty/", "private.txt"]))


if __name__ == "__main__":
    unittest.main()
