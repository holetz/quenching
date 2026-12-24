"""`cq deploy` never writes, deletes or changes the mode of a file outside the target through a link."""
from __future__ import annotations

import contextlib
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
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import cli as deploy_cli
from quenching.deploy.cli import main as deploy_main

MANIFEST = deploy_cli.MANIFEST
WRITES = (("--write",), ("--write", "--force"))
REMOVES = (("--remove", "--write"), ("--remove", "--write", "--force"))


@unittest.skipIf(os.name == "nt", "a file symlink needs a privilege on Windows")
class OutsideLinks(unittest.TestCase):
    def setUp(self):
        for name in ("target", "outside", "xdg"):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            setattr(self, name, pathlib.Path(os.path.realpath(tmp.name)))
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True, capture_output=True)
        for patch in (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.xdg),
                                                   "OPENCODE_CONFIG": ""}),
                      mock.patch("quenching.deploy.cli._precompile", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def deploy(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.target), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def install(self):
        """Every client's copies: `.agents/`, `.claude/`, `.opencode/` and `.github/` (`.codex/`
        holds only the person's config)."""
        config = self.target / ".agents/quenching.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"projections": ["github"]}}), encoding="utf-8")
        code, payload = self.deploy("--modules", "core", "--write")
        self.assertEqual(0, code, payload)

    def owned(self):
        return json.loads((self.target / MANIFEST).read_text(encoding="utf-8"))["files"]

    def link_out(self, rel, data=None):
        """Replace `rel` by a link to a file outside holding `data`, or the bytes `rel` had."""
        path = self.target / rel
        outside = self.outside / rel.replace("/", "-")
        outside.write_bytes(path.read_bytes() if data is None else data)
        outside.chmod(0o600)
        if path.is_symlink() or path.exists():
            path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(outside)
        return outside

    def snapshot(self):
        return {str(p.relative_to(self.outside)): (p.lstat().st_mode, p.is_file() and p.read_bytes())
                for p in self.outside.rglob("*")}

    def assert_refused(self, rels, *runs):
        """Each run exits 2 naming the `rels`, and neither the outside folder nor the target moves."""
        rels = [rels] if isinstance(rels, str) else rels
        before = self.snapshot()
        others = {p: p.read_bytes() for p in self.target.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(self.target).parts[:1]}
        for argv in runs:
            with self.subTest(rels=rels, argv=argv):
                code, payload = self.deploy(*argv)
                self.assertEqual(2, code, payload)
                found = {c["path"]: c["why"] for c in payload["conflicts"]}
                self.assertEqual(sorted(rels), sorted(found))
                for why in found.values():
                    self.assertIn(str(self.outside), why)
                    self.assertIn("is a symlink", why)
                if "--check" not in argv:
                    self.assertEqual("ct-deploy-unowned", payload["code"])
                self.assertEqual(before, self.snapshot())
                self.assertEqual(others, {p: p.read_bytes() for p in others if p.is_file()})

    def test_every_client_copy_linked_outside_is_refused_with_and_without_force(self):
        self.install()
        owned = sorted(self.owned())
        rels = [next(name for name in owned if name.startswith(home)) for home in
                (".agents/skills/", ".agents/quenching/", ".claude/skills/", ".claude/agents/",
                 ".opencode/agents/", ".opencode/plugins/", ".github/agents/")]
        for data in (None, b"mine\n"):
            for rel in rels:
                self.link_out(rel, data)
            self.assert_refused(rels, ("--check",), *WRITES, *REMOVES)

    def test_a_dangling_link_a_chain_and_the_manifest_are_refused(self):
        self.install()
        rel = ".claude/skills/quenching-specs/SKILL.md"
        path = self.target / rel
        original = path.read_bytes()
        path.unlink()
        path.symlink_to(self.outside / "absent")
        self.assert_refused(rel, ("--check",), *WRITES, *REMOVES)
        self.assertFalse((self.outside / "absent").exists())
        outside = self.link_out(rel, b"mine\n")
        path.unlink()
        (self.target / "hop").symlink_to(outside)
        path.symlink_to(self.target / "hop")
        # A folder link that stays inside is not the one to name.
        path.parent.rename(self.target / "moved")
        path.parent.symlink_to(self.target / "moved")
        self.assertIn(f"{rel} is a symlink", self.deploy("--check")[1]["conflicts"][0]["why"])
        self.assert_refused(rel, ("--check",), *WRITES, *REMOVES)
        path.unlink()
        path.write_bytes(original)
        self.link_out(MANIFEST)
        self.assert_refused(MANIFEST, ("--check",), *WRITES, *REMOVES)

    def test_a_linked_file_leaving_the_tree_and_a_linked_bytecode_folder_are_refused(self):
        self.install()
        orphan = ".agents/skills/quenching-specs/references/gone.md"
        manifest = json.loads((self.target / MANIFEST).read_text(encoding="utf-8"))
        (self.target / orphan).parent.mkdir(parents=True, exist_ok=True)
        self.link_out(orphan, b"mine\n")
        # No manifest lists it yet: a stray of a folder the deploy writes whole.
        self.assert_refused(orphan, ("--check",), *WRITES)
        manifest["files"][orphan] = "0" * 64
        (self.target / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_refused(orphan, ("--check",), *WRITES, *REMOVES)
        (self.target / orphan).unlink()
        folder = ".agents/quenching/assets/bin/quenching/deploy"
        (self.outside / "cli.cpython-311.pyc").write_bytes(b"mine")
        (self.target / folder / "__pycache__").symlink_to(self.outside)
        self.assert_refused(f"{folder}/__pycache__", ("--check",), *WRITES, *REMOVES)

    def test_following_the_remove_remedy_on_a_linked_tree_removes_everything(self):
        self.install()
        link, moved = self.target / ".agents", self.outside / "agents"
        link.rename(moved)
        link.symlink_to(moved, target_is_directory=True)
        code, payload = self.deploy("--remove", "--write")
        self.assertEqual(2, code, payload)
        self.assertIn("replace each symlink", payload["remedy"])
        self.assertIn("same content", payload["remedy"])
        link.unlink()
        shutil.copytree(moved, link)
        code, payload = self.deploy("--remove", "--write")
        self.assertEqual(0, code, payload)
        self.assertEqual([], payload["kept"])
        self.assertFalse((self.target / MANIFEST).exists())
        self.assertEqual([], [p for p in (link / "quenching").rglob("*") if p.is_file()])
        for config in (".claude/settings.json", ".mcp.json"):
            path = self.target / config
            self.assertNotIn("quenching", path.read_text(encoding="utf-8")
                             if path.is_file() else "", config)

    def test_a_seed_is_not_created_through_a_link(self):
        (self.target / "AGENTS.md").symlink_to(self.outside / "absent.md")
        self.assert_refused("AGENTS.md", ("--check",), *WRITES)
        self.assertEqual([], os.listdir(self.outside))

    def test_an_existing_seed_linked_outside_is_the_persons_and_stays(self):
        outside = self.outside / "agents.md"
        outside.write_text("# Mine\n", encoding="utf-8")
        (self.target / "AGENTS.md").symlink_to(outside)
        before = self.snapshot()
        self.assertEqual(0, self.deploy("--modules", "core", "--write")[0])
        self.assertEqual(before, self.snapshot())

    def test_a_link_that_resolves_inside_the_target_is_still_followed(self):
        self.install()
        rel = ".claude/skills/quenching-specs/SKILL.md"
        path = self.target / rel
        wanted = path.read_bytes()
        kept = self.target / "kept.md"
        path.rename(kept)
        path.symlink_to(kept)
        self.assertEqual(0, self.deploy("--check")[0])
        kept.write_bytes(b"older\n")
        self.assertEqual(0, self.deploy("--write", "--force")[0])
        self.assertTrue(path.is_symlink())
        self.assertEqual(wanted, kept.read_bytes())

    def test_settings_and_mcp_configs_linked_to_dotfiles_are_still_merged(self):
        linked = (".claude/settings.json", ".mcp.json", "opencode.json", ".codex/config.toml")
        for rel in linked:
            dotfile = self.outside / rel.replace("/", "-")
            dotfile.write_text("" if rel.endswith(".toml") else "{}\n", encoding="utf-8")
            (self.target / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.target / rel).symlink_to(dotfile)
        code, payload = self.deploy("--modules", "core", "--write")
        self.assertEqual(0, code, payload)
        for rel in linked:
            self.assertTrue((self.target / rel).is_symlink(), rel)
            self.assertIn("quenching", (self.outside / rel.replace("/", "-")).read_text(encoding="utf-8"))
        self.assertEqual(0, self.deploy("--check")[0])


@unittest.skipIf(os.name == "nt", "a folder symlink needs a privilege on Windows")
class InsideLinkedFolders(unittest.TestCase):
    """The person links a client folder to another one inside the target: emptying it keeps both."""

    LINKED = (".claude/skills", ".claude")
    setUp = OutsideLinks.setUp
    deploy = OutsideLinks.deploy

    def install_linked(self, rel):
        code, payload = self.deploy("--modules", "core", "--write")
        self.assertEqual(0, code, payload)
        kept = self.target / "kept"
        (self.target / rel).rename(kept)
        (self.target / rel).symlink_to(kept, target_is_directory=True)
        return self.target / rel

    def snapshot(self):
        return {str(p.relative_to(self.target)): (p.is_symlink(), p.is_file() and p.read_bytes())
                for p in self.target.rglob("*")
                if p.relative_to(self.target).parts[0] != ".git"}

    def assert_link_kept_and_emptied(self, link):
        self.assertTrue(link.is_symlink())
        self.assertEqual([], [p for p in (link / "quenching-specs").rglob("*")])
        self.assertEqual([], [p for p in (self.target / "kept").rglob("SKILL.md")])

    def test_remove_stops_at_the_persons_link(self):
        for rel in self.LINKED:
            with self.subTest(rel=rel):
                self.setUp()
                link = self.install_linked(rel)
                code, payload = self.deploy("--remove", "--write")
                self.assertEqual(0, code, payload)
                self.assert_link_kept_and_emptied(link)
                self.assertFalse((self.target / MANIFEST).exists())
                for config in (".claude/settings.json", ".mcp.json"):
                    path = self.target / config
                    self.assertNotIn("quenching", path.read_text(encoding="utf-8")
                                     if path.is_file() else "", config)
                before = self.snapshot()
                self.assertEqual("ct-deploy-remove", self.deploy("--remove", "--write")[1]["code"])
                self.assertEqual(before, self.snapshot())

    def test_remove_keeps_a_linked_bytecode_folder_and_finishes(self):
        code, payload = self.deploy("--modules", "core", "--write")
        self.assertEqual(0, code, payload)
        folder = self.target / ".agents/quenching/assets/bin/quenching/deploy"
        kept = self.target / "kept"
        kept.mkdir()
        (kept / "cli.cpython-311.pyc").write_bytes(b"stale")
        if (folder / "__pycache__").exists():
            shutil.rmtree(folder / "__pycache__")
        (folder / "__pycache__").symlink_to(kept, target_is_directory=True)
        code, payload = self.deploy("--remove", "--write")
        self.assertEqual(0, code, payload)
        self.assertTrue((folder / "__pycache__").is_symlink())
        self.assertTrue(kept.is_dir())
        self.assertEqual([], os.listdir(kept))
        self.assertFalse((folder / "cli.py").exists())
        self.assertFalse((self.target / MANIFEST).exists())

    def test_an_upgrade_that_deletes_the_last_file_stops_at_the_persons_link(self):
        upgrade = ("--harness", "opencode", "--write")
        for rel in self.LINKED:
            with self.subTest(rel=rel):
                self.setUp()
                link = self.install_linked(rel)
                code, payload = self.deploy(*upgrade)
                self.assertEqual(0, code, payload)
                self.assert_link_kept_and_emptied(link)
                before = self.snapshot()
                code, payload = self.deploy(*upgrade)
                self.assertEqual(0, code, payload)
                self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()
