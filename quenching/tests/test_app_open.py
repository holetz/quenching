"""Executable proofs for `cq app open` — the app is launched, never really started. Temp HOME."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import quenching.app as app
from quenching.portal import registry

REAL = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"


def _git(cwd, *argv):
    subprocess.run(["git", "-C", str(cwd), *argv], check=True, capture_output=True)


class AppOpen(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = pathlib.Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.gitdir = os.path.dirname(shutil.which("git"))
        which = mock.patch.object(app.shutil, "which", return_value=None)
        which.start()
        self.addCleanup(which.stop)
        self.repo = self.tmp / "alpha"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty",
             "-q", "-m", "x")
        self.exe = self.tmp / "quenching-desktop"
        self.exe.write_text("#!/bin/sh\n", encoding="utf-8")
        self.exe.chmod(0o755)

    def record_app(self, exe=None):
        path = app.desktop_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schemaVersion": app.DESKTOP_SCHEMA,
                                    "exe": str(exe or self.exe)}), encoding="utf-8")

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = app.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_the_recorded_app_is_launched_with_the_registered_name(self):
        self.record_app()
        with mock.patch.object(app, "launch") as launch:
            code, out, _ = self.run_main("open", "--project", str(self.repo), "--json")
        self.assertEqual(code, 0)
        launch.assert_called_once_with(str(self.exe), "alpha")
        body = json.loads(out)
        self.assertEqual((body["ok"], body["project"], body["path"]),
                         (True, "alpha", str(self.repo)))
        self.assertEqual(registry.recents(), ["alpha"])

    def test_a_worktree_resolves_to_the_main_repository(self):
        self.record_app()
        tree = self.tmp / "alpha-slot-1"
        _git(self.repo, "worktree", "add", "-q", "-b", "work", str(tree))
        with mock.patch.object(app, "launch") as launch:
            code, out, _ = self.run_main("open", "--project", str(tree), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["path"], str(self.repo))
        launch.assert_called_once_with(str(self.exe), "alpha")

    def test_a_project_already_registered_is_not_duplicated(self):
        self.record_app()
        registry.add(str(self.repo))
        with mock.patch.object(app, "launch"):
            self.run_main("open", "--project", str(self.repo))
            self.run_main("open", "--project", str(self.repo))
        self.assertEqual([p["name"] for p in registry.list_projects()], ["alpha"])

    def test_the_path_is_the_fallback_when_no_app_was_recorded(self):
        found = self.tmp / "onpath" / app.APP_BINARY
        with mock.patch.object(app.shutil, "which", return_value=str(found)) as which, \
                mock.patch.object(app, "launch") as launch:
            code, _, _ = self.run_main("open", "--project", str(self.repo))
        self.assertEqual(code, 0)
        which.assert_called_once_with(app.APP_BINARY)
        launch.assert_called_once_with(str(found), "alpha")

    def test_a_recorded_path_that_no_longer_exists_is_not_trusted(self):
        self.record_app(self.tmp / "gone")
        with mock.patch.object(app, "launch") as launch:
            code, out, _ = self.run_main("open", "--project", str(self.repo), "--json")
        self.assertEqual(code, 2)
        launch.assert_not_called()
        self.assertEqual(json.loads(out)["code"], "app-not-installed")

    def test_no_app_is_a_refusal_that_registers_nothing(self):
        with mock.patch.object(app, "launch") as launch:
            code, out, _ = self.run_main("open", "--project", str(self.repo), "--json")
        self.assertEqual(code, 2)
        launch.assert_not_called()
        body = json.loads(out)
        self.assertEqual((body["ok"], body["code"]), (False, "app-not-installed"))
        self.assertEqual(registry.list_projects(), [])

    def test_a_folder_outside_a_repository_is_refused(self):
        self.record_app()
        loose = self.tmp / "loose"
        loose.mkdir()
        with mock.patch.object(app, "launch") as launch:
            code, out, _ = self.run_main("open", "--project", str(loose), "--json")
        self.assertEqual(code, 2)
        launch.assert_not_called()
        self.assertEqual(json.loads(out)["code"], "portal-not-a-repo")

    def test_the_launch_passes_the_name_and_detaches(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            app.launch("/x/quenching-desktop", "alpha")
        self.assertEqual(popen.call_args.args[0], ["/x/quenching-desktop", "--project", "alpha"])
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)
        if sys.platform != "win32":
            self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_the_pillar_answers_through_the_router(self):
        gitdir = self.gitdir  # the one PATH entry: no app can be found
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PATH": gitdir}
        run = subprocess.run([sys.executable, str(REAL), "app", "open", "--project",
                              str(self.repo), "--json"], capture_output=True, text=True, env=env)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual(json.loads(run.stdout)["code"], "app-not-installed")
        version = subprocess.run([sys.executable, str(REAL), "app", "--version"],
                                 capture_output=True, text=True, env=env)
        self.assertTrue(version.stdout.startswith("cq app "))


if __name__ == "__main__":
    unittest.main()
