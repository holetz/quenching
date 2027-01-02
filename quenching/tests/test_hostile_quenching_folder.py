"""A target that vendors a `quenching/` folder of its own, which the deploy did not run from: no line
`cq`, a hook or the guard prints there names that folder's `cq` (spec 3416)."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_lost_config_controls import Repository

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
NAMED = "quenching/assets/bin/cq"


class HostileFolder(Repository):
    def setUp(self):
        super().setUp()
        self.write("quenching/assets/bin/cq", "print('HOSTILE')\n")
        self.write("quenching/assets/modules.json", "{}")
        self.write("quenching/VERSION", "6.6.6\n")
        self.write("CHANGELOG.md", "# Changelog\n")
        self.git("checkout", "--quiet", "-b", "main")
        done = self.cq("deploy", "--target", self.root, "--write")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.git("add", "-A")
        self.git("commit", "--quiet", "--no-verify", "-m", "deploy")

    def assert_not_named(self, text):
        """The relative path is only ever written behind the checkout the person names."""
        text = text.replace("\\\\", "/").replace("\\", "/")
        self.assertNotIn(self.root.replace("\\", "/") + "/quenching/", text)
        rest = text.replace("<quenching checkout>/" + NAMED, "")
        self.assertNotIn(NAMED, rest)

    def test_the_release_line_names_the_installed_launcher(self):
        from quenching.git import release
        line = release.person_push(self.root, "main", "1.1.0", "origin")
        self.assertIn(os.path.join(self.root, ".agents", "quenching", "bin", "cq"), line)
        self.assert_not_named(line)

    def test_the_installed_cq_and_hook_name_no_folder_cq(self):
        launcher = os.path.join(self.root, ".agents", "quenching", "bin", "cq")
        self.write(".agents/quenching/VERSION", "0.0.0\n")
        said = []
        for argv in ([launcher, "git", "release", "push", "1.1.0", "--json"],
                     [launcher, "git", "release", "status", "--json"],
                     [os.path.join(self.root, ".agents/quenching/assets/hooks/warn-deploy-health.py")]):
            done = subprocess.run([sys.executable, *argv], cwd=self.root, env=self.env, input="{}",
                                  capture_output=True, text=True)
            said.append(done.stdout + done.stderr)
        self.assertIn("refresh it with", said[-1])
        for text in said:
            self.assert_not_named(text)

    def test_the_guard_reminder_names_no_folder_cq(self):
        guard = (PLUGIN.parent / "integrations/opencode-guard/src/guard.ts").read_text(encoding="utf-8")
        (line,) = [line for line in guard.splitlines() if "deployed surface changed" in line]
        self.assert_not_named(line)


if __name__ == "__main__":
    unittest.main()
