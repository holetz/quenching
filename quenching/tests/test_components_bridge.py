"""Executable proofs for `cq components bridge`: the Claude Code copy of `.agents/skills`."""
from __future__ import annotations

import contextlib
import hashlib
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

    def tree(self, *roots):
        """Every entry under `roots`: its kind, bytes, mode or link target."""
        out = {}
        for root in roots:
            for folder, names, files in os.walk(root):
                for name in (*names, *files):
                    path = os.path.join(folder, name)
                    if os.path.islink(path):
                        out[path] = os.readlink(path)
                    elif os.path.isdir(path):
                        out[path] = None
                    else:
                        out[path] = (pathlib.Path(path).read_bytes(), os.stat(path).st_mode)
        return out

    def assert_untouched(self, code, *roots):
        before = self.tree(self.repo, *roots)
        for mode in ("--check", "--write"):
            status, payload = self.run_cli(mode)
            self.assertEqual((2, code), (status, payload.get("code")), payload)
            self.assertTrue(payload["remedy"])
            self.assertEqual(before, self.tree(self.repo, *roots))

    def git(self, cwd, *argv):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *argv],
                       cwd=cwd, env=env, check=True, capture_output=True)

    def hook_skill(self, repo, hooks):
        """The skill whose copy, through a link to git's folder, would be git's hooks."""
        skill = repo / ".agents" / "skills" / "hooks"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(SKILL)
        (skill / "post-checkout").write_text("#!/bin/sh\n")
        (skill / "post-checkout").chmod(0o755)
        for sample in hooks.glob("*.sample"):
            shutil.copy(sample, skill / sample.name)

    def test_a_destination_in_the_git_folder_is_refused_whatever_its_hooks_hold(self):
        for state in ("stock", "empty", "absent"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                main, tree = pathlib.Path(tmp, "main"), pathlib.Path(tmp, "tree")
                main.mkdir()
                self.git(main, "init", "-q")
                self.git(main, "commit", "-q", "--allow-empty", "--no-verify", "-m", "x")
                self.git(main, "worktree", "add", "-q", "--detach", str(tree))
                hooks = main / ".git" / "hooks"
                hooks.mkdir(exist_ok=True)
                (hooks / "pre-commit.sample").write_text("stock\n")
                self.hook_skill(main, hooks)
                self.hook_skill(tree, hooks)
                if state != "stock":
                    shutil.rmtree(hooks)
                if state == "empty":
                    hooks.mkdir()
                for repo, target in ((main, main / ".git"), (main, main / ".git" / "worktrees" / "tree"),
                                     (main, main / ".git" / "new"), (tree, tree / ".git"),
                                     (tree, main / ".git")):
                    with self.subTest(target=target):
                        self.repo = repo
                        link = repo / ".claude" / "skills"
                        self.link(link, target)
                        self.assert_untouched("ct-bridge-escape", main)
                        link.unlink()

    def test_the_git_folder_is_the_one_git_names_and_any_case_of_its_name(self):
        self.git(self.repo, "init", "-q", "--separate-git-dir", str(self.repo / "store"))
        link = self.repo / ".claude" / "skills"
        self.hook_skill(self.repo, self.repo / "store" / "hooks")
        shutil.rmtree(self.repo / "store" / "hooks", ignore_errors=True)
        for target in ("store", ".GIT", "vendor/.git"):
            with self.subTest(target=target):
                if not (self.repo / target).exists():
                    (self.repo / target).mkdir(parents=True)
                self.link(link, self.repo / target)
                self.assert_untouched("ct-bridge-escape")
                link.unlink()

    def test_the_checkouts_own_git_entry_counts_whatever_git_answers(self):
        self.git(self.repo, "init", "-q")
        self.hook_skill(self.repo, self.repo / ".git" / "hooks")
        (self.repo / ".git").rename(self.repo / "store")
        self.link(self.repo / ".git", self.repo / "store")
        self.link(self.repo / ".claude" / "skills", self.repo / "store")
        for env in ({"PATH": str(self.repo / "absent")}, {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assert_untouched("ct-bridge-escape")

    def test_a_destination_inside_a_source_skill_is_refused(self):
        inside = self.repo / ".agents" / "skills" / "mlops-comum" / "old"
        inside.mkdir()
        (inside / "SKILL.md").write_text(SKILL)
        self.link(self.repo / ".claude" / "skills", inside.parent)
        (inside.parent / ".generated-files.json").write_text(
            json.dumps({"files": {"old/SKILL.md": hashlib.sha256(SKILL.encode()).hexdigest()}}))
        self.assert_untouched("ct-bridge-escape")

    def test_through_a_link_no_existing_folder_or_file_is_adopted(self):
        mine = self.repo / "mine"
        mine.mkdir()
        self.link(self.repo / ".claude", mine)
        folder = mine / "skills" / "mlops-comum"
        folder.mkdir(parents=True)
        self.assert_untouched("ct-bridge-unowned")
        folder.rmdir()
        self.assertEqual(0, self.run_cli("--write")[0])
        (self.repo / ".agents" / "skills" / "mlops-comum" / "new.md").write_text("same\n")
        (folder / "new.md").write_text("same\n")
        self.assert_untouched("ct-bridge-unrecorded")
        (folder / "new.md").unlink()
        self.assert_settled()
        (mine / "skills" / bridge.MANIFEST.name).unlink()
        self.assert_untouched("ct-bridge-unowned")

    def test_nothing_to_bridge_writes_nothing(self):
        shutil.rmtree(self.repo / ".agents" / "skills" / "mlops-comum")
        with tempfile.TemporaryDirectory() as away:
            (pathlib.Path(away) / "skills").mkdir()
            for link, target in ((".claude/skills", "skills"), (".claude", ".")):
                manifest = pathlib.Path(away, "skills", bridge.MANIFEST.name)
                self.link(self.repo / link, pathlib.Path(away, target))
                for files in ({}, {"theirs/SKILL.md": "0"}):
                    with self.subTest(link=link, files=files):
                        manifest.write_text(json.dumps({"files": files}))
                        if files:  # a record is work: the bridge would delete it, out there
                            self.assert_untouched("ct-bridge-escape", away)
                            continue
                        before = self.tree(self.repo, away)
                        for mode in ("--check", "--write"):
                            code, payload = self.run_cli(mode)
                            self.assertEqual((0, []), (code, payload["changes"]))
                        self.assertEqual(before, self.tree(self.repo, away))
                (self.repo / link).unlink()
                shutil.rmtree(self.repo / ".claude", ignore_errors=True)
        self.record()
        before = self.tree(self.repo)
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual(before, self.tree(self.repo))

    def test_every_refusal_leaves_both_sides_identical(self):
        with tempfile.TemporaryDirectory() as away:
            away = pathlib.Path(away)
            (away / "skills").mkdir()
            (away / "skills" / bridge.MANIFEST.name).write_text('{"files": {}}')
            home = self.repo / ".claude" / "skills"

            def manifest_folder():
                (self.repo / bridge.MANIFEST).mkdir(parents=True)

            def blocked():
                home.parent.mkdir()
                home.write_text("a file\n")

            def differs():
                self.record("mlops-comum/SKILL.md")
                self.copy.joinpath("references").mkdir(parents=True)
                self.copy.joinpath("references", "notes.md").write_text("hand\n")

            def unowned():
                self.copy.mkdir(parents=True)
                self.copy.joinpath("mine.md").write_text("hand\n")

            cases = {
                "away": (lambda: self.link(home, away / "skills"), "ct-bridge-escape"),
                "away by .claude": (lambda: self.link(home.parent, away), "ct-bridge-escape"),
                "loop": (lambda: self.link(home, home), "ct-bridge-escape"),
                "dangling": (lambda: self.link(home, self.repo / "none"), "ct-bridge-escape"),
                "dangling .claude": (lambda: self.link(home.parent, self.repo / "none"), "ct-bridge-escape"),
                "file": (blocked, "ct-bridge-escape"),
                "manifest folder": (manifest_folder, "ct-bridge-escape"),
                "surrogate": (lambda: self.record("mlops-comum/\ud800.md"), "ct-bridge-escape"),
                "climbs": (lambda: self.record("../../x"), "ct-bridge-escape"),
                "differs": (differs, "ct-bridge-unrecorded"),
                "unowned": (unowned, "ct-bridge-unowned"),
            }
            for name, (arrange, code) in cases.items():
                with self.subTest(name=name):
                    arrange()
                    self.assert_untouched(code, away)
                    claude = self.repo / ".claude"
                    claude.unlink() if claude.is_symlink() else shutil.rmtree(claude)
        self.assert_settled()

    def test_a_recorded_folder_that_became_a_file_is_replaced(self):
        source = self.repo / ".agents" / "skills" / "mlops-comum" / "references"
        self.run_cli("--write")
        (self.copy / "references" / "empty").mkdir()
        shutil.rmtree(source)
        source.write_text("now a file\n")
        self.assert_settled()
        self.assertEqual("now a file\n", (self.copy / "references").read_text())


if __name__ == "__main__":
    unittest.main()
