"""`cq git conventions` shows `shared.git.testRequired` where the repository declares it."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
BLOCK = {"code": ["src/**"], "tests": ["tests/**"], "mode": "block"}


class ConventionsShowTestRequired(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def declare(self, git: dict):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as f:
            json.dump({"shared": {"git": git}}, f)

    def run_cq(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, CQ, "git", "conventions", *extra], cwd=self.root,
                              capture_output=True, text=True, encoding="utf-8")

    def test_absent_the_payload_and_text_say_nothing_of_it(self):
        done = self.run_cq("--json")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertNotIn("testRequired", json.loads(done.stdout))
        self.assertNotIn("testRequired", self.run_cq().stdout)

    def test_declared_the_payload_carries_it_and_the_text_names_the_mode(self):
        self.declare({"testRequired": BLOCK})
        self.assertEqual(BLOCK, json.loads(self.run_cq("--json").stdout)["testRequired"])
        self.assertIn("shared.git.testRequired (block)", self.run_cq().stdout)

    def test_the_mode_defaults_to_warn_in_the_text(self):
        self.declare({"testRequired": {"code": ["src/**"], "tests": ["tests/**"]}})
        self.assertIn("shared.git.testRequired (warn)", self.run_cq().stdout)


if __name__ == "__main__":
    unittest.main()
