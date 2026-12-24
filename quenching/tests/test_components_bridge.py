"""Executable proofs for `cq components bridge`: the Claude Code copy of `.agents/skills`."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.components.commands import bridge
from quenching.components.commands.cli import main as components_main

SKILL = "---\nname: mlops-comum\ndescription: Shared MLOps rules.\n---\n# Body\n"


class Bridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        skill = self.repo / ".agents" / "skills" / "mlops-comum"
        (skill / "references").mkdir(parents=True)
        (skill / "SKILL.md").write_text(SKILL)
        (skill / "references" / "notes.md").write_text("notes\n")
        self.copy = self.repo / ".claude" / "skills" / "mlops-comum"

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = components_main(["bridge", "--target", str(self.repo), "--json", *argv])
        return code, json.loads(out.getvalue() or "{}")

    def test_write_copies_the_folder_with_the_marker_and_the_manifest(self):
        code, payload = self.run_cli("--write")
        self.assertEqual((0, 1), (code, payload["skills"]))
        text = (self.copy / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---\nname: mlops-comum\n"))
        self.assertIn(bridge.marker("mlops-comum") + "\n# Body", text)
        self.assertEqual("notes\n", (self.copy / "references" / "notes.md").read_text())
        manifest = json.loads((self.repo / bridge.MANIFEST).read_text())
        self.assertEqual(bridge.VERIFIED_CLAUDE_CODE, manifest["verifiedClaudeCode"])
        self.assertEqual({"mlops-comum/SKILL.md", "mlops-comum/references/notes.md"},
                         set(manifest["files"]))

    def test_check_is_clean_after_write_and_fails_on_drift(self):
        self.run_cli("--write")
        self.assertEqual(0, self.run_cli("--check")[0])
        (self.copy / "SKILL.md").write_text("edited by hand\n")
        code, payload = self.run_cli("--check")
        self.assertEqual(1, code)
        self.assertEqual([{"path": "mlops-comum/SKILL.md", "change": "edited"}], payload["changes"])

    def test_check_fails_on_a_new_source_skill(self):
        self.run_cli("--write")
        other = self.repo / ".agents" / "skills" / "docs-comunicado"
        other.mkdir()
        (other / "SKILL.md").write_text(SKILL.replace("mlops-comum", "docs-comunicado"))
        self.assertEqual(1, self.run_cli("--check")[0])

    def test_orphan_copy_is_removed_on_write(self):
        self.run_cli("--write")
        for path in sorted((self.repo / ".agents" / "skills" / "mlops-comum").rglob("*"),
                           reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        (self.repo / ".agents" / "skills" / "mlops-comum").rmdir()
        code, payload = self.run_cli("--check")
        self.assertEqual(1, code)
        self.assertTrue(all(c["change"] == "orphan" for c in payload["changes"]))
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertFalse(self.copy.exists())

    def test_a_folder_the_bridge_did_not_generate_is_never_overwritten(self):
        self.copy.mkdir(parents=True)
        (self.copy / "SKILL.md").write_text("the human's own\n")
        code, _ = self.run_cli("--write")
        self.assertEqual(2, code)
        self.assertEqual("the human's own\n", (self.copy / "SKILL.md").read_text())

    def test_a_file_the_bridge_never_wrote_stays_and_is_named(self):
        self.run_cli("--write")
        (self.copy / "extra.md").write_text("hand\n")
        expected = (0, [{"path": "mlops-comum/extra.md", "change": "unrecorded"}])
        for argv in (("--check",), ("--write",), ("--write",), ("--check",)):
            code, payload = self.run_cli(*argv)
            self.assertEqual(expected, (code, payload["changes"]), argv)
        self.assertEqual("hand\n", (self.copy / "extra.md").read_text())

    def test_a_removed_skill_loses_its_recorded_files_and_keeps_the_person_s(self):
        self.run_cli("--write")
        (self.copy / "references" / "mine.md").write_text("hand\n")
        shutil.rmtree(self.repo / ".agents" / "skills" / "mlops-comum")
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual([self.copy / "references" / "mine.md"],
                         [p for p in self.copy.rglob("*") if p.is_file()])
        code, payload = self.run_cli("--write")
        self.assertEqual((0, []), (code, payload["changes"]))
        self.assertEqual("hand\n", (self.copy / "references" / "mine.md").read_text())

    def test_an_executable_script_stays_executable_in_the_copy(self):
        script = self.repo / ".agents" / "skills" / "mlops-comum" / "run.sh"
        script.write_text("#!/bin/sh\n")
        script.chmod(0o755)
        self.run_cli("--write")
        # Windows keeps no execute bit (`chmod` only toggles read-only): what is left to prove
        # there is that a read-only source still leaves a writable copy.
        posix = os.name != "nt"
        if posix:
            self.assertTrue(os.access(self.copy / "run.sh", os.X_OK))
        script.chmod(0o555)
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertTrue(os.access(self.copy / "run.sh", os.W_OK))
        if posix:
            (self.copy / "run.sh").chmod(0o644)
            code, payload = self.run_cli("--check")
            self.assertEqual((1, [{"path": "mlops-comum/run.sh", "change": "update"}]),
                             (code, payload["changes"]))

    def test_a_deploy_generated_skill_is_not_the_bridge_s_to_create_or_orphan(self):
        # `.agents/.quenching-deploy.json` names the skills the deploy generates; it writes their
        # `.claude` copy and hashes both in its own manifest. The bridge must not expect the copy
        # (it may be absent) nor report a stale entry as an orphan.
        (self.repo / ".agents" / ".quenching-deploy.json").write_text(
            json.dumps({"skills": ["mlops-comum"]}), encoding="utf-8")
        (self.repo / bridge.MANIFEST).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / bridge.MANIFEST).write_text(
            json.dumps({"generator": "stale", "files": {"mlops-comum/SKILL.md": "stale"}}),
            encoding="utf-8")
        self.assertEqual(set(), set(bridge.expected_tree(self.repo)))
        code, payload = self.run_cli("--check")
        self.assertEqual((0, []), (code, payload["changes"]))
        self.assertEqual(0, payload["skills"])
        self.copy.mkdir(parents=True)
        (self.copy / "SKILL.md").write_text("the deploy's own copy\n", encoding="utf-8")
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual("the deploy's own copy\n", (self.copy / "SKILL.md").read_text())

    def test_the_marker_follows_a_crlf_frontmatter(self):
        text = bridge.with_marker("---\r\nname: x\r\n---\r\nBody\r\n", "x")
        self.assertEqual("---\r\nname: x\r\n---\r\n" + bridge.marker("x") + "\r\nBody\r\n", text)

    def _crlf(self, path):
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    def test_a_crlf_copy_of_a_clean_file_is_neither_edited_nor_rewritten(self):
        for path in (self.repo / ".agents" / "skills" / "mlops-comum").rglob("*"):
            if path.is_file():  # `write_text` in setUp gives CRLF on Windows: pin the source to LF
                path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
        self.run_cli("--write")
        for path in (p for p in self.copy.rglob("*") if p.is_file()):
            self._crlf(path)
        before = {p: p.read_bytes() for p in self.copy.rglob("*") if p.is_file()}
        code, payload = self.run_cli("--check")
        self.assertEqual((0, []), (code, payload["changes"]))
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual(before, {p: p.read_bytes() for p in self.copy.rglob("*") if p.is_file()})

    def test_a_crlf_source_is_generated_and_hashed_as_lf(self):
        for path in (self.repo / ".agents" / "skills" / "mlops-comum").rglob("*"):
            if path.is_file():
                self._crlf(path)
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual(b"notes\n", (self.copy / "references" / "notes.md").read_bytes())
        manifest = json.loads((self.repo / bridge.MANIFEST).read_text())
        self.assertEqual(bridge.sha256(b"notes\n"), manifest["files"]["mlops-comum/references/notes.md"])

    def test_a_real_edit_under_crlf_is_still_edited(self):
        self.run_cli("--write")
        (self.copy / "references" / "notes.md").write_bytes(b"changed\r\n")
        code, payload = self.run_cli("--check")
        self.assertEqual((1, [{"path": "mlops-comum/references/notes.md", "change": "edited"}]),
                         (code, payload["changes"]))

    def declare(self, harnesses):
        manifest = self.repo / bridge.DEPLOY_MANIFEST
        manifest.write_text(json.dumps({"skills": [], "harnesses": harnesses}))

    def test_no_copy_when_the_declared_harnesses_omit_claude(self):
        self.declare(["opencode"])
        code, payload = self.run_cli("--write")
        self.assertEqual((0, 0, []), (code, payload["skills"], payload["changes"]))
        self.assertFalse(self.copy.exists())

    def test_the_copy_stays_when_claude_is_declared_or_nothing_is(self):
        self.declare(["claude", "opencode"])
        self.assertEqual(1, self.run_cli("--write")[1]["skills"])
        self.assertTrue(self.copy.is_dir())
        self.declare([])
        self.assertEqual(0, self.run_cli("--check")[0])

    def test_an_existing_copy_leaves_when_claude_is_no_longer_declared(self):
        self.run_cli("--write")
        self.declare(["opencode"])
        code, payload = self.run_cli("--check")
        self.assertEqual(1, code)
        self.assertTrue(all(c["change"] == "orphan" for c in payload["changes"]))
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertFalse(self.copy.exists())


if __name__ == "__main__":
    unittest.main()
