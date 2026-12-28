"""`scripts/toolchain/npm_stale.py`: an install older than its lockfile is told apart from a fresh one."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent

LOCKED = {
    "": {"name": "pkg", "version": "0.1.0"},
    "node_modules/@scope/plugin": {"version": "2.6.7"},
    "node_modules/@scope/plugin/node_modules/nested": {"version": "1.0.0"},
}
INSTALLED = {path: entry for path, entry in LOCKED.items() if path}


class AStaleInstall(unittest.TestCase):
    def _run(self, locked=LOCKED, installed=INSTALLED, hidden=None, modules=True):
        with tempfile.TemporaryDirectory() as tmp:
            package = pathlib.Path(tmp)
            (package / "package-lock.json").write_text(json.dumps({"packages": locked}), encoding="utf-8")
            if modules:
                (package / "node_modules").mkdir()
                if hidden is None and installed is not None:
                    hidden = json.dumps({"packages": installed})
                if hidden is not None:
                    (package / "node_modules" / ".package-lock.json").write_text(hidden, encoding="utf-8")
            return subprocess.run([sys.executable, "-m", "scripts.toolchain.npm_stale", str(package)],
                                  cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8")

    def _stale(self, **kwargs):
        done = self._run(**kwargs)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("node_modules is stale: ", done.stdout)
        self.assertIn("`npm ci --prefix ", done.stdout)
        return done.stdout

    def _fresh(self, **kwargs):
        done = self._run(**kwargs)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_a_differing_version_names_the_dependency_and_both_versions(self):
        out = self._stale(installed={**INSTALLED, "node_modules/@scope/plugin": {"version": "2.3.0"}})
        self.assertIn("@scope/plugin is locked at 2.6.7 and installed at 2.3.0", out)

    def test_a_missing_package_that_is_not_optional_is_stale(self):
        out = self._stale(installed={"node_modules/@scope/plugin": {"version": "2.6.7"}})
        self.assertIn("nested is locked at 1.0.0 and not installed", out)

    def test_a_package_the_lockfile_lacks_is_stale(self):
        out = self._stale(installed={**INSTALLED, "node_modules/extra": {"version": "3.0.0"}})
        self.assertIn("extra is installed at 3.0.0 and not locked", out)

    def test_a_matching_install_is_fresh_and_the_root_entry_is_not_compared(self):
        self._fresh()

    def test_what_npm_skips_for_this_platform_is_not_stale(self):
        for mark in ("optional", "devOptional"):
            self._fresh(locked={**LOCKED, "node_modules/@scope/other-os": {"version": "1.0.0", mark: True}})

    def test_an_absent_or_unreadable_record_of_the_install_is_not_stale(self):
        self._fresh(modules=False)
        self._fresh(installed=None)
        self._fresh(hidden="{")

    def test_an_unreadable_lockfile_does_not_pass_in_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            modules = pathlib.Path(tmp, "node_modules")
            modules.mkdir()
            (modules / ".package-lock.json").write_text('{"packages": {}}', encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "scripts.toolchain.npm_stale", tmp],
                                  cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertNotEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
