"""`cq doctor` and `cq deploy` say whether the OpenCode `quenching-guard` plugin is configured and
which guards an OpenCode session lacks without it; nothing is installed (spec 2309)."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import opencode_guard


class _Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name, "repo")
        self.config = pathlib.Path(tmp.name, "xdg")
        self.root.mkdir()
        self.env = {"XDG_CONFIG_HOME": str(self.config)}
        empty = pathlib.Path(tmp.name, "gitconfig")
        empty.write_text("", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(empty),
                                             "GIT_CONFIG_NOSYSTEM": "1"})
        patch.start()
        self.addCleanup(patch.stop)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def manifest(self, harnesses):
        path = self.root / ".agents" / ".quenching-deploy.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"harnesses": harnesses}), encoding="utf-8")

    def report(self, **kwargs):
        return opencode_guard.guard_report(str(self.root), self.env, **kwargs)

    def hooks(self, directory, *, executable=True, names=("pre-commit",)):
        """`directory` (under the repo root unless absolute) holding `names` as hook files."""
        path = self.root / directory
        path.mkdir(parents=True, exist_ok=True)
        for name in names:
            hook = path / name
            hook.write_text("#!/bin/sh\n", encoding="utf-8")
            hook.chmod(0o755 if executable else 0o644)
        return path

    def hooks_path(self, value):
        subprocess.run(["git", "-C", str(self.root), "config", "core.hooksPath", value],
                       check=True)

    @staticmethod
    def package(path, name="quenching-guard"):
        (path / "src").mkdir(parents=True)
        (path / "package.json").write_text(
            json.dumps({"name": name, "exports": {".": "./src/index.ts"}}), encoding="utf-8")
        (path / "src" / "index.ts").write_text("", encoding="utf-8")
        return path


class GuardReport(_Repo):

    def test_without_the_opencode_harness_nothing_is_reported(self):
        self.manifest(["claude"])
        self.assertIsNone(self.report())
        self.assertIsNone(opencode_guard.guard_line(None))
        self.assertEqual([], opencode_guard.deploy_warning(None))

    def test_an_undeployed_root_reports_nothing(self):
        self.assertIsNone(self.report())

    def test_the_project_plugins_key_counts_as_installed(self):
        self.manifest(["claude", "opencode"])
        package = self.package(self.root.parent / "integrations" / "opencode-guard")
        (self.root / "opencode.jsonc").write_text(
            '{\n  // the guard\n  "plugins": [' + json.dumps(str(package)) + ',],\n}\n',
            encoding="utf-8")
        report = self.report()
        self.assertTrue(report["installed"])
        self.assertEqual(str(self.root / "opencode.jsonc"), report["source"])
        self.assertEqual([], report["missing"])
        self.assertIn("configured", opencode_guard.guard_line(report))
        self.assertEqual([], opencode_guard.deploy_warning(report))

    def test_a_guard_loaded_from_two_sources_is_reported_as_a_duplicate(self):
        self.manifest(["opencode"])
        local = self.package(self.root / ".opencode" / "plugins" / "quenching-guard")
        package = self.package(self.root.parent / "integrations" / "opencode-guard")
        (self.config / "opencode").mkdir(parents=True)
        glob = self.config / "opencode" / "opencode.jsonc"
        glob.write_text(json.dumps({"plugins": [str(package)]}), encoding="utf-8")
        report = self.report()
        self.assertTrue(report["installed"])
        self.assertEqual(2, len(report["sources"]))
        self.assertEqual(1, len(report["duplicates"]))
        self.assertEqual(str(glob), report["source"])
        for text in (opencode_guard.guard_line(report), opencode_guard.deploy_warning(report)[0]):
            self.assertIn("opencode-guard-duplicate", text)
            self.assertIn(str(local), text)
            self.assertIn("quenching-guard", text)

    def test_the_config_env_naming_the_default_global_file_is_no_duplicate(self):
        self.manifest(["opencode"])
        package = self.package(self.root.parent / "integrations" / "opencode-guard")
        (self.config / "opencode").mkdir(parents=True)
        glob = self.config / "opencode" / "opencode.json"
        glob.write_text(json.dumps({"plugins": [str(package)]}), encoding="utf-8")
        self.env["OPENCODE_CONFIG"] = str(glob)
        report = self.report()
        self.assertEqual(1, len(report["sources"]))
        self.assertEqual([], report["duplicates"])
        self.assertEqual([], opencode_guard.deploy_warning(report))

    def test_the_config_dir_env_naming_the_default_dir_is_no_duplicate(self):
        self.manifest(["opencode"])
        plugins = self.config / "opencode" / "plugins"
        self.package(plugins / "quenching-guard")
        self.env["OPENCODE_CONFIG_DIR"] = str(self.config / "opencode")
        report = self.report()
        self.assertEqual(1, len(report["sources"]))
        self.assertEqual([], report["duplicates"])
        self.assertNotIn("duplicate", opencode_guard.guard_line(report))

    def test_a_single_source_is_no_duplicate(self):
        self.manifest(["opencode"])
        self.package(self.root / ".opencode" / "plugins" / "quenching-guard")
        report = self.report()
        self.assertEqual([], report["duplicates"])
        self.assertEqual([], opencode_guard.deploy_warning(report))
        self.assertNotIn("duplicate", opencode_guard.guard_line(report))

    def test_the_global_config_and_the_v1_key_count(self):
        (self.config / "opencode").mkdir(parents=True)
        (self.config / "opencode" / "opencode.json").write_text(
            json.dumps({"plugin": [["quenching-guard", {"maxTimeoutMs": 1}]]}), encoding="utf-8")
        report = self.report(harnesses=["opencode"])
        self.assertTrue(report["installed"])
        self.assertTrue(report["source"].startswith(str(self.config)))

    def test_a_plugin_file_in_the_project_plugin_dir_counts(self):
        plugins = self.root / ".opencode" / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "quenching-guard.ts").write_text("", encoding="utf-8")
        self.assertTrue(self.report(harnesses=["opencode"])["installed"])

    def test_a_plugin_in_the_global_plugin_dir_counts(self):
        plugins = self.config / "opencode" / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "quenching-guard.ts").write_text("", encoding="utf-8")
        report = self.report(harnesses=["opencode"])
        self.assertTrue(report["installed"])
        self.assertEqual(str(plugins / "quenching-guard.ts"), report["source"])
        self.assertIn(str(plugins), report["checked"])

    def test_an_empty_package_dir_in_the_opencode_config_dir_does_not_count(self):
        custom = self.root.parent / "custom-config"
        (custom / "plugins" / "opencode-guard").mkdir(parents=True)
        self.env["OPENCODE_CONFIG_DIR"] = str(custom)
        report = self.report(harnesses=["opencode"])
        self.assertFalse(report["installed"])
        self.assertIn(str(custom / "plugins"), report["checked"])

    def test_a_disabled_plugin_file_does_not_count(self):
        custom = self.root.parent / "custom-config"
        (custom / "plugins").mkdir(parents=True)
        (custom / "plugins" / "quenching-guard.ts.disabled").write_text("", encoding="utf-8")
        self.env["OPENCODE_CONFIG_DIR"] = str(custom)
        self.assertFalse(self.report(harnesses=["opencode"])["installed"])

    def test_a_package_dir_with_only_a_tui_part_does_not_count(self):
        plugins = self.root / ".opencode" / "plugins" / "quenching-guard"
        plugins.mkdir(parents=True)
        (plugins / "tui.tsx").write_text("", encoding="utf-8")
        (plugins / "package.json").write_text("{not json", encoding="utf-8")
        self.assertFalse(self.report(harnesses=["opencode"])["installed"])

    def test_a_plugin_package_with_name_and_exports_counts(self):
        custom = self.root.parent / "custom-config"
        package = custom / "plugins" / "opencode-guard"
        package.mkdir(parents=True)
        (package / "package.json").write_text(
            json.dumps({"name": "quenching-guard", "exports": {".": "./src/index.ts"}}),
            encoding="utf-8")
        self.env["OPENCODE_CONFIG_DIR"] = str(custom)
        report = self.report(harnesses=["opencode"])
        self.assertTrue(report["installed"])
        self.assertEqual(str(package), report["source"])

    def test_a_plugin_package_with_a_root_index_counts(self):
        package = self.config / "opencode" / "plugins" / "quenching-guard"
        package.mkdir(parents=True)
        (package / "index.ts").write_text("", encoding="utf-8")
        self.assertTrue(self.report(harnesses=["opencode"])["installed"])

    def test_a_direct_js_plugin_file_counts(self):
        plugins = self.root / ".opencode" / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "quenching-guard.js").write_text("", encoding="utf-8")
        self.assertTrue(self.report(harnesses=["opencode"])["installed"])

    def test_a_global_plugin_dir_without_the_guard_is_named_where_it_looked(self):
        plugins = self.config / "opencode" / "plugins"
        plugins.mkdir(parents=True)
        (plugins / "other.ts").write_text("", encoding="utf-8")
        report = self.report(harnesses=["opencode"])
        self.assertFalse(report["installed"])
        self.assertIn(str(plugins), opencode_guard.guard_line(report))

    def test_absent_names_the_missing_guards_and_the_githooks(self):
        self.manifest(["opencode"])
        (self.root / "opencode.json").write_text(json.dumps({"plugins": ["other"]}),
                                                 encoding="utf-8")
        report = self.report()
        self.assertFalse(report["installed"])
        self.assertIs(False, report["githooks"])
        line = opencode_guard.guard_line(report)
        for guard in ("guard-shell", "guard-edits", "deny-claude-coauthor", "worktree_create"):
            self.assertIn(guard, line)
        self.assertIn("core.hooksPath", line)
        self.assertIn("nothing installed", line)
        self.assertEqual(1, len(opencode_guard.deploy_warning(report)))

    def test_active_githooks_are_named_as_what_still_judges(self):
        self.hooks(opencode_guard.GITHOOKS, names=opencode_guard.HOOKS)
        self.hooks_path(opencode_guard.GITHOOKS)
        report = self.report(harnesses=["opencode"])
        self.assertIs(True, report["githooks"])
        line = opencode_guard.guard_line(report)
        self.assertIn("only the githooks", line)
        self.assertNotIn("through core.hooksPath", line)

    def test_an_absolute_path_to_the_shipped_githooks_is_active(self):
        shipped = self.hooks(opencode_guard.GITHOOKS)
        self.hooks_path(str(shipped) + "/")
        report = self.report(harnesses=["opencode"])
        self.assertIs(True, report["githooks"])
        self.assertIs(True, report["shipped"])
        self.assertNotIn("through core.hooksPath", opencode_guard.guard_line(report))

    def test_a_wrapper_hooks_path_is_active_and_never_overwritten(self):
        self.hooks("scripts/githooks", names=opencode_guard.HOOKS)
        self.hooks_path("scripts/githooks")
        report = self.report(harnesses=["opencode"])
        self.assertIs(True, report["githooks"])
        self.assertEqual("scripts/githooks", report["hooksPath"])
        line = opencode_guard.guard_line(report)
        self.assertIn("only the githooks", line)
        self.assertIn("through core.hooksPath scripts/githooks", line)
        self.assertIn(opencode_guard.GITHOOKS, line)
        self.assertNotIn("git config core.hooksPath", line)
        self.assertNotIn("inactive", line)

    def assert_inactive_and_kept(self, value):
        report = self.report(harnesses=["opencode"])
        self.assertIs(False, report["githooks"])
        self.assertEqual(value, report["hooksPath"])
        line = opencode_guard.guard_line(report)
        self.assertNotIn("only the githooks", line)
        self.assertIn(f"core.hooksPath {value} holds no executable shipped hook", line)
        self.assertIn(opencode_guard.GITHOOKS, line)
        self.assertNotIn("git config core.hooksPath", line)

    def test_a_missing_hooks_path_is_inactive_and_never_overwritten(self):
        self.hooks_path("/nonexistent")
        self.assert_inactive_and_kept("/nonexistent")

    def test_an_empty_hooks_path_is_inactive(self):
        (self.root / "hooks").mkdir()
        self.hooks_path("hooks")
        self.assert_inactive_and_kept("hooks")

    def test_a_hooks_path_with_only_unshipped_hooks_is_inactive(self):
        self.hooks("hooks", names=("post-checkout",))
        self.hooks_path("hooks")
        self.assert_inactive_and_kept("hooks")

    @unittest.skipIf(os.name == "nt", "the executable bit is POSIX")
    def test_a_non_executable_shipped_hook_is_inactive(self):
        self.hooks("hooks", executable=False, names=opencode_guard.HOOKS)
        self.hooks_path("hooks")
        self.assert_inactive_and_kept("hooks")

    def test_the_hook_names_are_the_shipped_githooks(self):
        shipped = pathlib.Path(opencode_guard.__file__).resolve().parents[3] / "githooks"
        self.assertEqual(sorted(opencode_guard.HOOKS), sorted(os.listdir(shipped)))

    def test_an_absent_hooks_path_suggests_the_activation(self):
        report = self.report(harnesses=["opencode"])
        self.assertIs(False, report["githooks"])
        self.assertIsNone(report["hooksPath"])
        self.assertIn(f"git config core.hooksPath {opencode_guard.GITHOOKS}",
                      opencode_guard.guard_line(report))
        self.assertIn("cq git hooks --write", opencode_guard.guard_line(report))

    def test_an_unreadable_config_is_reported_not_raised(self):
        (self.root / "opencode.json").write_text("{not json", encoding="utf-8")
        report = self.report(harnesses=["opencode"])
        self.assertFalse(report["installed"])
        self.assertEqual([str(self.root / "opencode.json")], report["unreadable"])
        self.assertIn("1 unreadable", opencode_guard.guard_line(report))

    def test_nothing_is_written(self):
        self.manifest(["opencode"])
        before = sorted(p.relative_to(self.root) for p in self.root.rglob("*")
                        if ".git" not in p.parts)
        self.report()
        after = sorted(p.relative_to(self.root) for p in self.root.rglob("*")
                       if ".git" not in p.parts)
        self.assertEqual(before, after)
        self.assertFalse(self.config.exists())


class ConfigEntry(_Repo):
    """A `plugins` entry counts by the package it names, never by containing the name (2334)."""

    def installed(self, *entries, where="opencode.json"):
        path = self.root / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"plugins": list(entries)}), encoding="utf-8")
        return self.report(harnesses=["opencode"])["installed"]

    def test_a_missing_path_does_not_count(self):
        self.assertFalse(self.installed("/nonexistent/quenching-guard"))

    def test_a_lookalike_package_name_does_not_count(self):
        self.assertFalse(self.installed("opencode-guardrails"))
        self.assertFalse(self.installed("quenching-guard-extra"))
        self.assertFalse(self.installed("opencode-guard"))

    def test_the_exact_package_name_counts_with_or_without_a_version(self):
        self.assertTrue(self.installed("quenching-guard"))
        self.assertTrue(self.installed("quenching-guard@0.1.0"))

    def test_an_existing_dir_of_another_package_does_not_count(self):
        other = self.package(self.root.parent / "quenching-guard", name="something-else")
        self.assertFalse(self.installed(str(other)))

    def test_an_existing_dir_without_a_package_does_not_count(self):
        bare = self.root.parent / "quenching-guard"
        bare.mkdir()
        self.assertFalse(self.installed(str(bare)))

    def test_the_package_dir_counts_whatever_its_dir_name(self):
        package = self.package(self.root.parent / "anywhere")
        self.assertTrue(self.installed(str(package)))
        self.assertTrue(self.installed("file://" + str(package)))

    def test_a_ts_file_of_the_package_counts(self):
        package = self.package(self.root.parent / "opencode-guard")
        self.assertTrue(self.installed(str(package / "src" / "index.ts")))

    def test_a_file_outside_the_package_or_of_another_suffix_does_not_count(self):
        loose = self.root.parent / "quenching-guard.ts"
        loose.write_text("", encoding="utf-8")
        self.assertFalse(self.installed(str(loose)))
        package = self.package(self.root.parent / "opencode-guard")
        self.assertFalse(self.installed(str(package / "package.json")))

    def test_a_relative_path_resolves_from_the_declaring_file(self):
        self.package(self.root / "vendor" / "guard")
        self.assertTrue(self.installed("../vendor/guard", where=".opencode/opencode.json"))
        self.assertFalse(self.installed("./vendor/guard", where=".opencode/opencode.json"))


class Wiring(_Repo):
    """The doctor's payload and the deploy's warnings carry the report."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def doctor(self) -> dict:
        import contextlib
        import io

        from quenching.common import doctor
        out = io.StringIO()
        with mock.patch.object(doctor, "inspect_environment", return_value={
                "root": str(self.root), "python": {"available": True, "version": "3",
                                                   "required": "3"},
                "missing": [], "requirements": [], "profile": {"effective": []},
                "backend": None}), contextlib.redirect_stdout(out):
            doctor.run(True, str(self.root))
        return json.loads(out.getvalue())

    def test_the_doctor_payload_carries_the_report_only_with_the_harness(self):
        self.manifest(["claude"])
        self.assertNotIn("opencodeGuard", self.doctor())
        self.manifest(["claude", "opencode"])
        payload = self.doctor()
        self.assertFalse(payload["opencodeGuard"]["installed"])

    def deploy_warnings(self) -> list[str]:
        from quenching.deploy import cli as deploy_cli
        refusal, payload = deploy_cli.deploy_plan(self.root)
        self.assertIsNone(refusal)
        return [w for w in payload["warnings"] if "quenching-guard" in w]

    def test_the_deploy_warns_only_without_the_plugin(self):
        # The deploy installs the plugin itself; it warns only where its source carries none.
        self.assertEqual([], self.deploy_warnings())
        with mock.patch("quenching.deploy.tree.guard_plugin_files", return_value={}):
            self.assertEqual(1, len(self.deploy_warnings()))
        (self.root / "opencode.json").write_text(json.dumps({"plugins": ["quenching-guard"]}),
                                                 encoding="utf-8")
        self.assertEqual([], self.deploy_warnings())

if __name__ == "__main__":
    unittest.main()
