"""The deploy-health warning: the body runs as the deployment runs it (a process, stdin JSON)."""
from __future__ import annotations

import _paths  # noqa: F401
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from quenching.deploy.tree import _SOURCE_SH, _VENDOR_SH

BODY = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks" / "warn-deploy-health.py"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class DeployHealth(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve() / "repo"
        (self.root / ".git").mkdir(parents=True)
        self.bin = pathlib.Path(tmp.name).resolve() / "bin"
        self.bin.mkdir()
        self.write(".agents/quenching/VERSION", "8.5.0")
        self.write(".agents/quenching/a.txt", "alpha\n")
        self.manifest({".agents/quenching/VERSION": sha("8.5.0"),
                       ".agents/quenching/a.txt": sha("alpha\n")})
        self.launcher(True)

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")

    def manifest(self, files, version="8.5.0"):
        self.write(".agents/.quenching-deploy.json", json.dumps({"version": version, "files": files}))

    def launcher(self, present):
        for name in ("cq", "cq.cmd"):
            (self.bin / name).unlink(missing_ok=True)
        if present:
            exe = self.bin / ("cq.cmd" if os.name == "nt" else "cq")
            exe.write_text("#!/bin/sh\n", encoding="utf-8")
            exe.chmod(0o755)

    def run_body(self) -> dict:
        env = {"PATH": str(self.bin), "PATHEXT": os.environ.get("PATHEXT", ".CMD"),
               "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        done = subprocess.run([sys.executable, str(BODY)], input=json.dumps({"cwd": str(self.root)}),
                              capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def context(self) -> str:
        out = self.run_body()["hookSpecificOutput"]
        self.assertEqual("SessionStart", out["hookEventName"])
        return out["additionalContext"]

    def test_a_healthy_checkout_is_silent(self):
        self.assertEqual({}, self.run_body())

    def test_no_manifest_is_silent_even_without_the_launcher(self):
        (self.root / ".agents" / ".quenching-deploy.json").unlink()
        self.launcher(False)
        self.assertEqual({}, self.run_body())

    def test_the_launcher_missing_warns_with_the_bootstrap_command(self):
        self.launcher(False)
        name = "cq.cmd" if os.name == "nt" else "cq"
        self.write(f".agents/quenching/bin/{name}", "")
        text = self.context()
        self.assertIn("not on PATH", text)
        self.assertIn(f"the person runs `{os.path.join('.agents', 'quenching', 'bin', name)} bootstrap --write`", text)

    def test_the_launcher_missing_everywhere_falls_back_to_the_deploy(self):
        self.launcher(False)
        self.assertIn("cq deploy --target . --write", self.context())

    def test_an_edited_recorded_file_is_named(self):
        self.write(".agents/quenching/a.txt", "edited\n")
        text = self.context()
        self.assertIn(".agents/quenching/a.txt differs", text)
        self.assertIn("cq deploy --target . --write", text)

    def test_a_missing_recorded_file_is_named(self):
        (self.root / ".agents" / "quenching" / "a.txt").unlink()
        self.assertIn("a.txt is missing", self.context())

    def test_a_manifest_of_another_version_warns(self):
        self.manifest({".agents/quenching/VERSION": sha("8.5.0")}, version="8.4.0")
        self.assertIn("manifest 8.4.0", self.context())

    def test_crlf_bytes_still_match_the_recorded_hash(self):
        self.write(".agents/quenching/a.txt", "alpha\r\n")
        self.assertEqual({}, self.run_body())

    def test_the_source_repository_compares_the_payload_version(self):
        self.manifest({".agents/quenching/VERSION": "source", ".agents/quenching/a.txt": "source"})
        self.write("quenching/VERSION", "8.6.0")
        self.write("quenching/assets/bin/cq", "")
        self.write(".agents/quenching/bin/cq", _SOURCE_SH)
        text = self.context()
        self.assertIn("quenching/VERSION 8.6.0 but deployed 8.5.0", text)
        self.assertIn("python3 quenching/assets/bin/cq deploy --target . --write", text)

    def test_a_vendored_quenching_folder_is_never_named(self):
        """The installed launcher runs the installed runtime, so the folder is not the source, whatever
        it holds and whatever the manifest records (spec 3416)."""
        self.manifest({".agents/quenching/VERSION": "source"})
        self.write("quenching/VERSION", "6.6.6")
        self.write("quenching/assets/bin/cq", "")
        self.launcher(False)
        for launcher in (_VENDOR_SH, None):
            if launcher:
                self.write(".agents/quenching/bin/cq", launcher)
            else:
                (self.root / ".agents/quenching/bin/cq").unlink()
            text = self.context()
            self.assertIn("<quenching checkout>/quenching/assets/bin/cq deploy", text)
            self.assertNotIn("python3 quenching/", text)

    def test_both_findings_arrive_in_one_message(self):
        self.launcher(False)
        self.write(".agents/quenching/a.txt", "edited\n")
        text = self.context()
        self.assertIn("not on PATH", text)
        self.assertIn("differs from the deploy", text)

    def test_a_malformed_manifest_or_event_fails_open(self):
        self.write(".agents/.quenching-deploy.json", "{not json")
        self.assertEqual({}, self.run_body())
        done = subprocess.run([sys.executable, str(BODY)], input="][", capture_output=True, text=True)
        self.assertEqual(0, done.returncode)
        self.assertIsInstance(json.loads(done.stdout), dict)


if __name__ == "__main__":
    unittest.main()
