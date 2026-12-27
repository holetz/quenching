"""`_paths` isolates the client's session selectors and session stores, so a suite run directly
measures the tree and never the operator's own sessions."""
import _paths  # noqa: F401
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

TESTS = pathlib.Path(__file__).resolve().parent


class CopilotSelectorTests(unittest.TestCase):
    def test_importing_paths_drops_the_copilot_selectors(self):
        env = dict(os.environ, COPILOT_HOME="/operator/copilot", QUENCHING_COPILOT_HOME="/operator/other")
        code = ("import _paths, os; "
                "print(os.environ.get('COPILOT_HOME'), os.environ.get('QUENCHING_COPILOT_HOME'))")
        done = subprocess.run([sys.executable, "-c", code], cwd=TESTS, env=env,
                              capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "None None")


class SessionStoreTests(unittest.TestCase):
    def test_importing_paths_replaces_the_machine_session_stores(self):
        operator = ["/operator/opencode.db", "/operator/projects"]
        env = dict(os.environ, QUENCHING_OPENCODE_DB=operator[0], QUENCHING_TRANSCRIPTS_ROOT=operator[1])
        code = ("import _paths\n"
                "from quenching.session.commands.cache import opencode_db\n"
                "from quenching.session.transcript import projects_root\n"
                "print(opencode_db(None)); print(projects_root())")
        done = subprocess.run([sys.executable, "-c", code], cwd=TESTS, env=env,
                              capture_output=True, text=True, check=True)
        stores = [pathlib.Path(line) for line in done.stdout.splitlines()]
        self.assertEqual(len(stores), 2)
        for store, inherited in zip(stores, operator):
            self.assertNotEqual(store, pathlib.Path(inherited))
            self.assertFalse(store.exists(), store)

    def test_importing_paths_leaves_a_fake_home_enough_for_the_opencode_store(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, USERPROFILE=home, XDG_DATA_HOME="/operator/data")
            code = ("import _paths, os\n"
                    "from quenching.session.commands.cache import opencode_db\n"
                    "del os.environ['QUENCHING_OPENCODE_DB']\n"
                    "print(opencode_db(None))")
            done = subprocess.run([sys.executable, "-c", code], cwd=TESTS, env=env,
                                  capture_output=True, text=True, check=True)
            self.assertEqual(pathlib.Path(done.stdout.strip()),
                             pathlib.Path(home, ".local", "share", "opencode", "opencode.db"))


class CrashReportTests(unittest.TestCase):
    def test_importing_paths_points_apport_reports_at_the_null_device(self):
        env = dict(os.environ, APPORT_REPORT_DIR="/operator/crash")
        code = "import _paths, os; print(os.environ.get('APPORT_REPORT_DIR'))"
        done = subprocess.run([sys.executable, "-c", code], cwd=TESTS, env=env,
                              capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), os.devnull)


if __name__ == "__main__":
    unittest.main()
