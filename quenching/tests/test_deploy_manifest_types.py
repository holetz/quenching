"""A deploy manifest with `files` or `mcp.command` of a wrong type is refused, not a traceback."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401

CQ = Path(__file__).resolve().parents[1] / "assets/bin/cq"
MANIFEST = ".agents/.quenching-deploy.json"


class WrongTypes(unittest.TestCase):
    def test_each_wrong_type_is_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder, "target")
            target.mkdir()
            subprocess.run(["git", "init", "-q", str(target)], check=True)
            env = {**os.environ, "HOME": folder}

            def deploy(*argv):
                return subprocess.run([sys.executable, str(CQ), "deploy", "--target", str(target), "--json",
                                       *argv], capture_output=True, text=True, env=env)

            self.assertEqual(0, deploy("--write").returncode)
            manifest = target / MANIFEST
            whole = manifest.read_text(encoding="utf-8")
            for key, value in (("mcp.command", [3]), ("mcp.command", 3), ("files", 3)):
                document = json.loads(whole)
                if key == "files":
                    document["files"] = value
                else:
                    document["mcp"]["command"] = value
                broken = json.dumps(document)
                manifest.write_text(broken, encoding="utf-8")
                for argv in ((), ("--check",), ("--write",)):
                    with self.subTest(key=key, value=value, argv=argv):
                        done = deploy(*argv)
                        self.assertNotIn("Traceback", done.stderr)
                        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
                        said = json.loads(done.stdout)
                        self.assertEqual(("ct-deploy-manifest", key), (said["code"], said["key"]))
                        self.assertEqual(broken, manifest.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
