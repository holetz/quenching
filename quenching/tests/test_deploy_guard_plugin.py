"""The deploy installs the `quenching-guard` plugin for the opencode harness (spec 2314)."""
from __future__ import annotations

import contextlib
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
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.opencode_guard import guard_report
from quenching.deploy import tree as deploy_tree
from quenching.deploy.cli import main as deploy_main

PLUGIN = ".opencode/plugins/quenching-guard"


class GuardPlugin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.target / "xdg"),
                                           "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.target), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def test_the_source_carries_the_package_without_modules_or_tests(self):
        files = deploy_tree.guard_plugin_files(deploy_tree.source_root())
        self.assertIn("package.json", files)
        self.assertIn("src/index.ts", files)
        self.assertFalse([rel for rel in files if "node_modules" in rel or rel.startswith("tests")])

    def test_opencode_gets_the_plugin_and_the_first_deploy_does_not_warn_about_it(self):
        code, payload = self.deploy("--harness", "opencode", "--modules", "core", "--write")
        self.assertEqual(0, code)
        self.assertTrue((self.target / PLUGIN / "package.json").is_file())
        self.assertTrue((self.target / PLUGIN / "src/index.ts").is_file())
        self.assertFalse([w for w in payload["warnings"] if "quenching-guard" in w])
        report = guard_report(str(self.target))
        self.assertTrue(report["installed"])
        manifest = json.loads((self.target / ".agents/.quenching-deploy.json").read_text())
        self.assertIn(f"{PLUGIN}/package.json", manifest["files"])

    def test_the_copy_is_checked_for_drift_and_refreshed(self):
        self.deploy("--harness", "opencode", "--modules", "core", "--write")
        index = self.target / PLUGIN / "src/index.ts"
        index.write_text("// stale\n", encoding="utf-8")
        code, payload = self.deploy("--harness", "opencode", "--modules", "core", "--check")
        self.assertEqual(1, code)
        self.assertIn(f"{PLUGIN}/src/index.ts", [c["path"] for c in payload["changes"]])
        index.unlink()
        code, payload = self.deploy("--harness", "opencode", "--modules", "core", "--check")
        self.assertEqual(1, code)
        self.assertEqual(0, self.deploy("--harness", "opencode", "--modules", "core", "--write")[0])
        self.assertNotIn("stale", index.read_text(encoding="utf-8"))

    def test_another_harness_installs_no_plugin(self):
        self.assertEqual(0, self.deploy("--harness", "claude", "--modules", "core", "--write")[0])
        self.assertFalse((self.target / PLUGIN).exists())

    def test_removing_the_harness_takes_the_plugin_out(self):
        self.deploy("--harness", "opencode", "--modules", "core", "--write")
        self.assertEqual(0, self.deploy("--harness", "opencode", "--remove", "--write")[0])
        self.assertFalse((self.target / PLUGIN / "package.json").exists())

    def snapshot(self):
        return {p.relative_to(self.target).as_posix(): p.read_bytes()
                for p in self.target.rglob("*") if p.is_file() and ".git" not in p.parts}

    def test_a_source_without_the_plugin_refuses_to_remove_it(self):
        self.deploy("--harness", "opencode", "--modules", "core", "--write")
        before = self.snapshot()
        with mock.patch.object(deploy_tree, "guard_plugin_files", return_value={}):
            for mode in ("--write", "--check"):
                code, payload = self.deploy("--modules", "core", mode)
                self.assertEqual(2, code)
                self.assertEqual("ct-deploy-guard-missing", payload["code"])
                self.assertIn("checkout", payload["remedy"])
        self.assertEqual(before, self.snapshot())

    def test_a_source_without_the_plugin_installs_and_warns_without_recommending_it(self):
        with mock.patch.object(deploy_tree, "guard_plugin_files", return_value={}):
            code, payload = self.deploy("--harness", "opencode", "--modules", "core", "--write")
        self.assertEqual(0, code)
        warning = next(w for w in payload["warnings"] if "quenching-guard" in w)
        self.assertIn("does not carry it", warning)
        self.assertNotIn("cq deploy --write", warning)

    def test_dropping_the_harness_still_removes_it_from_a_source_without_it(self):
        self.deploy("--harness", "opencode", "--modules", "core", "--write")
        with mock.patch.object(deploy_tree, "guard_plugin_files", return_value={}):
            self.assertEqual(0, self.deploy("--harness", "claude", "--modules", "core", "--write")[0])
        self.assertFalse((self.target / PLUGIN / "package.json").exists())


if __name__ == "__main__":
    unittest.main()
