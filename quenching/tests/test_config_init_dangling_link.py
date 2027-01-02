"""`config init` where `.agents` links to a missing folder is refused, not a traceback."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401

CQ = Path(__file__).resolve().parents[1] / "assets/bin/cq"


class InitOverADanglingLink(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "links")
    def test_it_is_refused_with_a_code_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            os.symlink("missing", os.path.join(root, ".agents"))
            for extra in ([], ["--write"]):
                with self.subTest(extra):
                    done = subprocess.run([sys.executable, str(CQ), "config", "init", *extra, "--json"],
                                          cwd=root, capture_output=True, text=True)
                    self.assertNotIn("Traceback", done.stderr)
                    self.assertEqual(2, done.returncode, done.stdout + done.stderr)
                    said = json.loads(done.stdout)
                    self.assertEqual("cq-config-unparseable", said["code"])
                    self.assertIn("fix or remove what is there", said["remedy"])
            self.assertFalse(os.path.exists(os.path.join(root, "missing")))
            # the way out works as named
            os.remove(os.path.join(root, ".agents"))
            done = subprocess.run([sys.executable, str(CQ), "config", "init", "--write"], cwd=root,
                                  capture_output=True, text=True)
            self.assertEqual(0, done.returncode, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
