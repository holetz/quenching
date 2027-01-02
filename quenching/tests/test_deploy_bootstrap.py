"""`cq bootstrap` from a deployed repository, and the forwarders the deploy leaves at its old path in
`.quenching/bootstrap/`: written, never run, kept out of the manifest's `files`, and not drift when a
clone lacks them."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import re
import shutil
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

from quenching.deploy import bootstrap, forwarder  # noqa: E402
from quenching.deploy import tree as deploy_tree  # noqa: E402
from quenching.deploy.cli import main as deploy_main  # noqa: E402

DIR = ".quenching/bootstrap"


class Deployed(unittest.TestCase):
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


class Generated(Deployed):
    def test_a_write_generates_the_three_files_and_runs_none_of_them(self):
        code, payload = self.deploy("--write", "--harness", "claude")
        self.assertEqual(0, code, payload)
        for rel in forwarder.FILES:
            self.assertTrue((self.target / rel).is_file(), rel)
        self.assertEqual([], [p for p in (self.target / DIR).iterdir() if p.is_dir()])
        if os.name != "nt":
            self.assertTrue(os.access(self.target / forwarder.SH, os.X_OK))
        self.assertIn(b"\r\n", (self.target / forwarder.CMD).read_bytes())
        self.assertTrue(any("bin/cq bootstrap --check" in line for line in payload["suggestions"]))

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_link_at_a_bootstrap_file_is_a_conflict_and_nothing_is_written_through_it(self):
        outside = pathlib.Path(tempfile.mkdtemp(), "outside")
        self.addCleanup(outside.parent.rmdir)
        self.addCleanup(outside.unlink, missing_ok=True)
        outside.write_text("keep\n", encoding="utf-8")
        outside.chmod(0o600)
        (self.target / DIR).mkdir(parents=True)
        (self.target / forwarder.SH).symlink_to(outside)
        code, payload = self.deploy("--write", "--harness", "claude")
        self.assertEqual((2, "ct-deploy-unowned"), (code, payload["code"]), payload)
        self.assertEqual([forwarder.SH], [c["path"] for c in payload["conflicts"]])
        self.assertEqual("keep\n", outside.read_text(encoding="utf-8"))
        self.assertEqual(0o600, outside.stat().st_mode & 0o777)

    def test_the_manifest_lists_them_outside_files(self):
        self.deploy("--write", "--harness", "claude")
        manifest = self.manifest()
        self.assertEqual(sorted(forwarder.FILES), manifest["bootstrap"])
        self.assertFalse([rel for rel in manifest["files"] if rel.startswith(".quenching/")])

    def test_a_clone_without_them_is_not_drift_and_a_stale_copy_only_warns(self):
        self.deploy("--write", "--harness", "claude")
        for rel in forwarder.FILES:
            (self.target / rel).unlink()
        code, payload = self.deploy("--check")
        self.assertEqual(0, code, payload["changes"])
        self.assertFalse([line for line in payload["warnings"] if DIR in line])
        self.deploy("--write")
        (self.target / forwarder.SCRIPT).write_text("# stale\n", encoding="utf-8")
        code, payload = self.deploy("--check")
        self.assertEqual(0, code, payload["changes"])
        self.assertEqual([], payload["changes"])
        self.assertTrue(any(forwarder.SCRIPT in line for line in payload["warnings"]), payload["warnings"])
        self.assertEqual(0, self.deploy("--write")[0])
        code, payload = self.deploy("--check")
        self.assertEqual(0, code)
        self.assertFalse(any(forwarder.SCRIPT in line for line in payload["warnings"]))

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
        for rel in forwarder.FILES:
            (self.target / rel).unlink()
        done = subprocess.run([sys.executable, str(self.target / ".agents/quenching/assets/bin/cq"),
                               "deploy", "--target", str(self.target), "--write", "--json"],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertTrue((self.target / forwarder.SCRIPT).is_file())
        self.assertEqual("a" * 40, self.manifest()["sourceCommit"])
        self.assertEqual("", git("status", "--porcelain"))

    def test_another_source_without_a_commit_records_none(self):
        with mock.patch.object(deploy_tree, "source_commit", return_value="a" * 40):
            self.deploy("--write", "--harness", "claude")
        with mock.patch.object(deploy_tree, "source_commit", return_value=None):
            self.deploy("--write", "--harness", "claude")
        self.assertNotIn("sourceCommit", self.manifest())

    def test_a_write_keeps_the_backups_of_an_earlier_version(self):
        self.deploy("--write", "--harness", "claude")
        saved = self.target / DIR / "backups" / "20260101T000000" / "settings.json"
        saved.parent.mkdir(parents=True)
        saved.write_text("mine", encoding="utf-8")
        (self.target / forwarder.SCRIPT).write_text("# an older version\n", encoding="utf-8")
        for _ in range(2):
            code, payload = self.deploy("--write")
            self.assertEqual(0, code, payload)
            self.assertEqual("mine", saved.read_text(encoding="utf-8"))
            self.assertEqual([saved], [p for p in (self.target / DIR / "backups").rglob("*") if p.is_file()])
        self.assertEqual(forwarder.files()[forwarder.SCRIPT][0], (self.target / forwarder.SCRIPT).read_bytes())

    def test_remove_deletes_them_and_keeps_the_backups(self):
        self.deploy("--write", "--harness", "claude")
        backups = self.target / DIR / "backups" / "20260101T000000"
        backups.mkdir(parents=True)
        (backups / "saved").write_text("mine", encoding="utf-8")
        code, payload = self.deploy("--remove", "--write")
        self.assertEqual(0, code, payload)
        for rel in forwarder.FILES:
            self.assertFalse((self.target / rel).exists(), rel)
        self.assertTrue((backups / "saved").is_file())


@unittest.skipIf(os.name == "nt", "the POSIX launcher and an empty PATH")
class TheVerb(Deployed):
    """The person's first run: a deployed repository, no `cq` on the `PATH`, no terminal."""

    def setUp(self):
        super().setUp()
        self.deploy("--write", "--harness", "claude")
        shutil.rmtree(self.target / ".quenching")  # a fresh clone never has it
        machine = tempfile.TemporaryDirectory()  # outside the clone: its own programs are not started
        self.addCleanup(machine.cleanup)
        self.home, self.bin = self.target / "home", pathlib.Path(machine.name)
        self.home.mkdir()
        for name, real in (("python3", sys.executable), ("git", shutil.which("git")),
                           ("dirname", shutil.which("dirname"))):
            (self.bin / name).symlink_to(real)
        self.launcher = self.target / ".agents/quenching/bin/cq"

    def run_it(self, *argv, cwd=None, **env):
        return subprocess.run([str(word) for word in argv], cwd=cwd or self.home, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8",
                              env={"HOME": str(self.home), "PATH": str(self.bin), **env})

    def test_a_fresh_clone_answers_by_the_path_of_the_launcher_from_any_folder(self):
        before = sorted(self.home.rglob("*"))
        done = self.run_it(self.launcher, "bootstrap", "--check")
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn(f"— {self.target.resolve()}\n", done.stdout)
        self.assertIn("todo   launcher", done.stdout)
        self.assertEqual(before, sorted(self.home.rglob("*")))
        self.assertFalse((self.target / ".quenching").exists())

    def test_the_write_installs_the_launcher_and_the_second_writes_nothing(self):
        done = self.run_it(self.launcher, "bootstrap", "--write")
        self.assertIn("done   launcher", done.stdout, done.stderr)
        installed = self.home / ".local/bin/cq"
        env = {"PATH": f"{installed.parent}{os.pathsep}{self.bin}"}
        done = self.run_it(installed, "bootstrap", "--write", **env)
        self.assertEqual((0, True), (done.returncode, "nothing to write" in done.stdout), done.stdout)
        self.assertFalse((self.target / ".quenching").exists())

    def test_a_backup_goes_to_the_data_folder_of_the_person_alone(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text("{}", encoding="utf-8")
        self.run_it(self.launcher, "bootstrap", "--write", XDG_DATA_HOME=str(self.home / "data"))
        saved, = (self.home / "data/quenching/backups").glob("*/*settings.json")
        self.assertEqual("{}", saved.read_text(encoding="utf-8"))
        self.assertEqual(0o700, saved.parent.stat().st_mode & 0o777)

    def test_the_version_and_the_declarations_are_read_live(self):
        version = self.target / ".agents/quenching/assets/bin/quenching/common/version.py"
        text = version.read_text(encoding="utf-8")
        version.write_text(re.sub(r'VERSION = "[^"]+"', 'VERSION = "98.7.6"', text), encoding="utf-8")
        said = self.run_it(self.launcher, "bootstrap").stdout
        self.assertIn("quenching bootstrap 98.7.6 — ", said)
        self.assertNotIn("vscode-settings", said)
        self.assertNotIn("opencode-", said)
        config = self.target / ".agents/quenching.json"
        config.write_text(json.dumps({"shared": {"projections": ["github"]}}), encoding="utf-8")
        manifest = self.target / ".agents/.quenching-deploy.json"
        manifest.write_text(json.dumps({**self.manifest(), "harnesses": ["opencode"]}), encoding="utf-8")
        said = self.run_it(self.launcher, "bootstrap").stdout
        self.assertIn("vscode-settings", said)
        self.assertIn("opencode-depth", said)
        self.assertNotIn("claude-access", said)

    def test_a_folder_with_no_deployed_cq_is_refused(self):
        for argv in (("bootstrap", "--root", self.home), ("--root", self.home, "bootstrap", "--write")):
            done = self.run_it(self.launcher, *argv)
            self.assertEqual((2, ""), (done.returncode, done.stdout))
            self.assertIn("carries no deployed cq", done.stderr)
        self.assertEqual([], list(self.home.iterdir()))

    def test_the_old_files_run_the_verb_and_name_it(self):
        self.deploy("--write")
        verb = self.run_it(self.launcher, "bootstrap", "--check")
        for argv in ((self.bin / "python3", self.target / forwarder.SCRIPT), ("/bin/sh", self.target / forwarder.SH)):
            done = self.run_it(*argv, "--check")
            self.assertEqual((verb.returncode, verb.stdout), (done.returncode, done.stdout))
            self.assertIn("call `.agents/quenching/bin/cq bootstrap`", done.stderr)
        done = self.run_it("/bin/sh", self.target / forwarder.SH, "--write")
        self.assertTrue((self.home / ".local/bin/cq").is_file(), done.stderr)
        shutil.rmtree(self.target / ".agents/quenching")
        done = self.run_it("/bin/sh", self.target / forwarder.SH)
        self.assertEqual(2, done.returncode)
        self.assertIn("run `cq deploy --write`", done.stderr)


class TheWindowsLauncher(unittest.TestCase):
    """The branch a Windows machine takes, forced here; `test_windows_bootstrap.py` runs the check on one."""

    def test_the_repository_is_found_by_its_cq_cmd(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(bootstrap, "WINDOWS", True), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            launcher = pathlib.Path(tmp, ".agents/quenching/bin/cq")
            launcher.parent.mkdir(parents=True)
            launcher.touch()
            self.assertEqual(2, bootstrap.main(["--root", tmp]))
            self.assertIn("carries no deployed cq", err.getvalue())
            launcher.with_name("cq.cmd").touch()
            with mock.patch.object(bootstrap, "run", return_value=0) as run:
                self.assertEqual(0, bootstrap.main(["--root", tmp]))
            run.assert_called_once()

    def test_the_old_cmd_file_hands_its_arguments_to_the_forwarder(self):
        text = forwarder.files()[forwarder.CMD][0].decode("utf-8")
        self.assertEqual(2, text.count('"%~dp0bootstrap.py" %*\r\n'))
        self.assertTrue(text.endswith("exit /b %ERRORLEVEL%\r\n"))


if __name__ == "__main__":
    unittest.main()
