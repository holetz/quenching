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

    def record(self, *rels):
        manifest = self.repo / bridge.MANIFEST
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"files": {rel: "0" * 64 for rel in rels}}))

    def link(self, path, target):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(target, path, target_is_directory=target.is_dir())
        except OSError as error:
            self.skipTest(f"no symlink here: {error}")

    def snapshot(self):
        return {p.relative_to(self.repo).as_posix(): p.read_bytes()
                for folder in (".agents", ".claude", "outside", "mine")
                for p in (self.repo / folder).rglob("*") if p.is_file()}

    def assert_refused(self, code, *paths):
        """Both modes refuse with `code`, name `paths` and touch nothing."""
        before = self.snapshot()
        for mode in ("--check", "--write"):
            status, payload = self.run_cli(mode)
            self.assertEqual((2, code), (status, payload.get("code")), payload)
            named = [c["path"] if isinstance(c, dict) else c for c in payload["conflicts"]]
            self.assertEqual(sorted(paths), sorted(named))
            for path in paths:
                self.assertIn(path.replace("\\", "\\\\"), payload["message"])
            self.assertEqual(before, self.snapshot())

    def assert_settled(self):
        """The rerun writes, and the one after it changes nothing."""
        self.assertEqual(0, self.run_cli("--write")[0])
        before = self.snapshot()
        code, payload = self.run_cli("--write")
        self.assertEqual((0, []), (code, payload["changes"]))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(0, self.run_cli("--check")[0])

    def test_a_manifest_key_that_leaves_the_folder_is_refused_and_nothing_is_touched(self):
        outside = self.repo / "outside" / "x.txt"
        outside.parent.mkdir()
        outside.write_text("the person's\n")
        for key in ("../../outside/x.txt", str(outside), "mlops-comum/../../../outside/x.txt",
                    "..\\..\\outside\\x.txt", "C:/outside/x.txt", "C:x.txt",
                    "./mlops-comum/SKILL.md", "mlops-comum//SKILL.md", "", ".", "a\0b"):
            with self.subTest(key=key):
                self.record(key, "mlops-comum/gone.md")
                if "\0" in key:
                    self.assertEqual(2, self.run_cli("--write")[0])
                else:
                    self.assert_refused("ct-bridge-escape", key)
        self.record("mlops-comum/gone.md")
        self.assert_settled()
        self.assertEqual("the person's\n", outside.read_text())

    def test_a_destination_linked_out_of_the_repository_is_refused(self):
        with tempfile.TemporaryDirectory() as away:
            away = pathlib.Path(away)
            (away / "mlops-comum").mkdir()
            (away / "mlops-comum" / "gone.md").write_text("the person's\n")
            self.link(self.repo / ".claude" / "skills", away)
            self.record("mlops-comum/gone.md")
            self.assert_refused("ct-bridge-escape", ".claude/skills")
            self.assertEqual("the person's\n", (away / "mlops-comum" / "gone.md").read_text())
            self.assertFalse((away / "mlops-comum" / "SKILL.md").exists())
        (self.repo / ".claude" / "skills").unlink()
        self.assert_settled()

    def test_a_link_below_the_destination_is_refused_and_its_target_stays(self):
        mine = self.repo / "mine"
        mine.mkdir()
        (mine / "SKILL.md").write_text("the person's\n")
        self.record("mlops-comum/SKILL.md")
        for link, target in ((self.copy, mine), (self.copy / "SKILL.md", mine / "SKILL.md"),
                             (self.repo / bridge.MANIFEST, mine / "manifest.json")):
            with self.subTest(link=link):
                if link.name == bridge.MANIFEST.name:
                    os.replace(link, target)
                self.link(link, target)
                self.assert_refused("ct-bridge-escape",
                                    link.relative_to(self.repo / bridge.DESTINATION).as_posix())
                link.unlink()
        self.record("mlops-comum/SKILL.md")
        self.assert_settled()
        self.assertEqual("the person's\n", (mine / "SKILL.md").read_text())

    def test_a_copy_that_is_the_source_through_a_link_is_refused(self):
        source = self.repo / ".agents" / "skills"
        for link, target in ((self.repo / ".claude" / "skills", source),
                             (self.repo / ".claude", self.repo / ".agents"),
                             (self.copy, source / "mlops-comum")):
            for harnesses in ([], ["opencode"]):  # without `claude` every record is an orphan
                with self.subTest(link=link, harnesses=harnesses):
                    self.link(link, target)
                    self.record("mlops-comum/SKILL.md", "mlops-comum/references/notes.md")
                    self.declare(harnesses)
                    self.assert_refused("ct-bridge-escape", "mlops-comum")
                    link.unlink()
                    shutil.rmtree(self.repo / ".claude", ignore_errors=True)
        (self.repo / bridge.DEPLOY_MANIFEST).unlink()
        self.assert_settled()

    def test_a_source_that_is_a_link_to_the_copy_is_not_deleted(self):
        source = self.repo / ".agents" / "skills"
        self.copy.parent.parent.mkdir()
        os.replace(source, self.copy.parent)
        self.link(source, self.copy.parent)
        self.record("mlops-comum/SKILL.md", "mlops-comum/references/notes.md")
        self.declare(["opencode"])
        self.assert_refused("ct-bridge-escape", "mlops-comum")

    def test_a_destination_linked_elsewhere_inside_the_repository_still_works(self):
        mine = self.repo / "mine"
        mine.mkdir()
        self.link(self.repo / ".claude", mine)
        self.assert_settled()
        self.assertTrue((mine / "skills" / "mlops-comum" / "SKILL.md").is_file())

    def test_an_unrecorded_file_at_a_new_source_path_is_refused_when_it_differs(self):
        self.run_cli("--write")
        new = self.repo / ".agents" / "skills" / "mlops-comum" / "new.md"
        new.write_text("source\n")
        (self.repo / ".agents" / "skills" / "mlops-comum" / "references" / "notes.md").write_text("v2\n")
        (self.copy / "new.md").write_text("hand\n")
        self.assert_refused("ct-bridge-unrecorded", "mlops-comum/new.md")
        os.replace(self.copy / "new.md", self.copy / "kept.md")
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual(("source\n", "hand\n"),
                         tuple((self.copy / name).read_text() for name in ("new.md", "kept.md")))

    def test_an_unrecorded_file_with_the_generated_content_is_adopted(self):
        self.run_cli("--write")
        (self.repo / ".agents" / "skills" / "mlops-comum" / "new.md").write_text("same\n")
        (self.copy / "new.md").write_text("same\n")
        code, payload = self.run_cli("--check")
        self.assertEqual((1, [{"path": "mlops-comum/new.md", "change": "adopt"}]),
                         (code, payload["changes"]))
        self.assert_settled()
        self.assertIn("mlops-comum/new.md", bridge.read_manifest(self.repo))

    def test_a_copy_whose_manifest_was_lost_is_adopted(self):
        self.run_cli("--write")
        (self.repo / bridge.MANIFEST).unlink()
        self.assert_settled()

    def test_a_folder_or_a_file_in_the_way_of_the_tree_is_refused_before_any_write(self):
        self.run_cli("--write")
        source = self.repo / ".agents" / "skills" / "mlops-comum"
        (source / "a.md").write_text("a\n")
        (source / "data").mkdir()
        (source / "data" / "b.md").write_text("b\n")
        (self.copy / "a.md").mkdir()
        (self.copy / "data").write_text("hand\n")
        self.assert_refused("ct-bridge-unrecorded", "mlops-comum/a.md", "mlops-comum/data")
        (self.copy / "a.md").rmdir()
        (self.copy / "data").unlink()
        self.assert_settled()

    def test_a_source_file_that_became_a_folder_replaces_its_copy(self):
        notes = self.repo / ".agents" / "skills" / "mlops-comum" / "references" / "notes.md"
        self.run_cli("--write")
        notes.unlink()
        notes.mkdir()
        (notes / "one.md").write_text("one\n")
        self.assert_settled()
        self.assertTrue((self.copy / "references" / "notes.md" / "one.md").is_file())

    def test_the_way_out_of_an_unowned_folder_works(self):
        for leave in ("files moved", "folder renamed"):
            with self.subTest(leave=leave):
                shutil.rmtree(self.repo / ".claude", ignore_errors=True)
                (self.copy / "references").mkdir(parents=True)
                (self.copy / "references" / "mine.md").write_text("hand\n")
                self.assert_refused("ct-bridge-unowned", "mlops-comum")
                if leave == "files moved":  # the empty folders that stay are no one's
                    os.replace(self.copy / "references" / "mine.md", self.repo / "mine.md")
                else:
                    os.replace(self.copy, self.copy.with_name("mlops-mine"))
                self.assert_settled()


if __name__ == "__main__":
    unittest.main()
