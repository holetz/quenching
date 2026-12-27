"""The per-user bootstrap the deploy generates in `.quenching/bootstrap/`: written, never run, kept
out of the manifest's `files`, and not drift when a clone lacks it."""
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

from quenching.deploy import bootstrap  # noqa: E402
from quenching.deploy import tree as deploy_tree  # noqa: E402
from quenching.deploy.cli import main as deploy_main  # noqa: E402

DIR = ".quenching/bootstrap"


class Generated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)
        xdg = pathlib.Path(tempfile.mkdtemp(dir=tmp.name, prefix="xdg-"))
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg), "OPENCODE_CONFIG": ""})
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

    def manifest(self):
        return json.loads((self.target / ".agents/.quenching-deploy.json").read_text(encoding="utf-8"))

    def test_a_write_generates_the_three_files_and_runs_none_of_them(self):
        code, payload = self.deploy("--write", "--harness", "claude")
        self.assertEqual(0, code, payload)
        for rel in bootstrap.FILES:
            self.assertTrue((self.target / rel).is_file(), rel)
        self.assertEqual([], [p for p in (self.target / DIR).iterdir() if p.is_dir()])
        config = (self.target / bootstrap.SCRIPT).read_text(encoding="utf-8")
        self.assertIn('"harnesses": ["claude"]', config)
        self.assertNotIn(bootstrap.PLACEHOLDER, config)
        if os.name != "nt":
            self.assertTrue(os.access(self.target / bootstrap.SH, os.X_OK))
        self.assertIn(b"\r\n", (self.target / bootstrap.CMD).read_bytes())
        self.assertTrue(any("bootstrap.sh --check" in line for line in payload["suggestions"]))

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_link_at_a_bootstrap_file_is_a_conflict_and_nothing_is_written_through_it(self):
        outside = pathlib.Path(tempfile.mkdtemp(), "outside")
        self.addCleanup(outside.parent.rmdir)
        self.addCleanup(outside.unlink, missing_ok=True)
        outside.write_text("keep\n", encoding="utf-8")
        outside.chmod(0o600)
        (self.target / DIR).mkdir(parents=True)
        (self.target / bootstrap.SH).symlink_to(outside)
        code, payload = self.deploy("--write", "--harness", "claude")
        self.assertEqual((2, "ct-deploy-unowned"), (code, payload["code"]), payload)
        self.assertEqual([bootstrap.SH], [c["path"] for c in payload["conflicts"]])
        self.assertEqual("keep\n", outside.read_text(encoding="utf-8"))
        self.assertEqual(0o600, outside.stat().st_mode & 0o777)

    def test_the_manifest_lists_them_outside_files(self):
        self.deploy("--write", "--harness", "claude")
        manifest = self.manifest()
        self.assertEqual(sorted(bootstrap.FILES), manifest["bootstrap"])
        self.assertFalse([rel for rel in manifest["files"] if rel.startswith(".quenching/")])

    def test_a_clone_without_them_is_not_drift_and_a_stale_copy_only_warns(self):
        self.deploy("--write", "--harness", "claude")
        for rel in bootstrap.FILES:
            (self.target / rel).unlink()
        code, payload = self.deploy("--check")
        self.assertEqual(0, code, payload["changes"])
        absent = [line for line in payload["warnings"] if "absent here" in line]
        self.assertEqual(1, len(absent), payload["warnings"])
        for said in (*bootstrap.FILES, "`cq deploy --write` generates"):
            self.assertIn(said, absent[0])
        _code, payload = self.deploy("--write")
        self.assertFalse([line for line in payload["warnings"] if "absent here" in line])
        self.assertFalse([line for line in self.deploy("--check")[1]["warnings"]
                          if "absent here" in line])
        (self.target / bootstrap.SCRIPT).write_text("# stale\n", encoding="utf-8")
        code, payload = self.deploy("--check")
        self.assertEqual(0, code, payload["changes"])
        self.assertEqual([], payload["changes"])
        self.assertTrue(any(bootstrap.SCRIPT in line for line in payload["warnings"]), payload["warnings"])
        self.assertEqual(0, self.deploy("--write")[0])
        code, payload = self.deploy("--check")
        self.assertEqual(0, code)
        self.assertFalse(any(bootstrap.SCRIPT in line for line in payload["warnings"]))

    def test_a_deploy_from_the_targets_own_copy_leaves_the_versioned_files_alone(self):
        def git(*argv):
            return subprocess.run(["git", "-C", str(self.target), "-c", "user.name=t",
                                   "-c", "user.email=t@example.com", *argv], check=True,
                                  capture_output=True, text=True).stdout
        with mock.patch.object(deploy_tree, "source_commit", return_value="a" * 40):
            # Twice: a second deploy records the upgrade actions the first install is not asked about.
            for _ in range(2):
                self.assertEqual(0, self.deploy("--write", "--modules", "core")[0])
        (self.target / ".gitignore").write_text(".quenching/\nxdg-*/\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "deployed")
        for rel in bootstrap.FILES:
            (self.target / rel).unlink()
        done = subprocess.run([sys.executable, str(self.target / ".agents/quenching/assets/bin/cq"),
                               "deploy", "--target", str(self.target), "--write", "--json"],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertTrue((self.target / bootstrap.SCRIPT).is_file())
        self.assertEqual("a" * 40, self.manifest()["sourceCommit"])
        self.assertEqual("", git("status", "--porcelain"))

    def test_another_source_without_a_commit_records_none(self):
        with mock.patch.object(deploy_tree, "source_commit", return_value="a" * 40):
            self.deploy("--write", "--harness", "claude")
        with mock.patch.object(deploy_tree, "source_commit", return_value=None):
            self.deploy("--write", "--harness", "claude")
        self.assertNotIn("sourceCommit", self.manifest())

    def test_the_vscode_flag_follows_the_declared_projection(self):
        config = self.target / ".agents/quenching.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"shared": {"projections": ["github"]}}), encoding="utf-8")
        self.deploy("--write", "--harness", "claude")
        text = (self.target / bootstrap.SCRIPT).read_text(encoding="utf-8")
        self.assertIn('"vscode": true', text)

    def test_the_same_inputs_render_the_same_bytes(self):
        source = pathlib.Path(__file__).resolve().parent.parent
        first = bootstrap.files(source, "1.0.0", ["opencode", "claude"], False)
        second = bootstrap.files(source, "1.0.0", ["claude", "opencode"], False)
        self.assertEqual(first, second)

    def test_remove_deletes_them_and_keeps_the_backups(self):
        self.deploy("--write", "--harness", "claude")
        backups = self.target / DIR / "backups" / "20260101T000000"
        backups.mkdir(parents=True)
        (backups / "saved").write_text("mine", encoding="utf-8")
        code, payload = self.deploy("--remove", "--write")
        self.assertEqual(0, code, payload)
        for rel in bootstrap.FILES:
            self.assertFalse((self.target / rel).exists(), rel)
        self.assertTrue((backups / "saved").is_file())


if __name__ == "__main__":
    unittest.main()
