"""`cq deploy` never touches git's own folder through a link or a record, nor a skill's own source."""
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
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import links
from quenching.deploy import cli as deploy_cli
from quenching.deploy.cli import main as deploy_main

GIT, SAME = "ct-deploy-git-folder", "ct-deploy-same-file"
INSTALLS = ((), ("--check",), ("--write",), ("--write", "--force"))
BOTH = (("--check",), ("--write", "--force"))
REMOVES = (("--remove",), ("--remove", "--write"), ("--remove", "--write", "--force"))
SKILL = "---\nname: {0}\ndescription: Mine.\n---\n\n# {0}\n"


@unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
class GitFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(os.path.realpath(tmp.name))
        self.fired = self.base / "fired"
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(XDG_CONFIG_HOME=str(self.base / "xdg"), OPENCODE_CONFIG="",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for patch in (mock.patch.dict(os.environ, env, clear=True),
                      mock.patch("quenching.deploy.cli._precompile", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.repo = self.base / "main"
        self.repo.mkdir()
        self.git("init", "-q")

    def git(self, *argv, cwd=None):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *argv],
                       cwd=cwd or self.repo, check=True, capture_output=True)

    def deploy(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.repo), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def link(self, rel, to):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(to)
        return path

    def skill(self, name="mine"):
        folder = self.repo / ".agents/skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(SKILL.format(name), encoding="utf-8")
        hook = folder / "post-checkout"
        hook.write_text(f"#!/bin/sh\necho ran > '{self.fired}'\n", encoding="utf-8")
        hook.chmod(0o755)
        return folder

    def record(self, name="mine"):
        """The bridge's manifest, naming the copy of the skill `name`."""
        copies = self.repo / ".claude/skills"
        files = {f"{name}/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in (copies / name).iterdir()}
        (copies / ".generated-files.json").write_text(json.dumps({"files": files}), encoding="utf-8")

    def tree(self):
        """Everything on disk, git's folders included, but git's own index refresh."""
        return {str(p): (p.lstat().st_mode, os.readlink(p) if p.is_symlink()
                         else p.is_file() and p.read_bytes())
                for p in self.base.rglob("*") if p.name != "index"}

    def refused(self, code, named, runs=INSTALLS):
        before = self.tree()
        for argv in runs:
            with self.subTest(argv=argv, named=named):
                status, payload = self.deploy(*argv)
                self.assertEqual((2, code), (status, payload.get("code")), payload)
                self.assertIn(named, payload["message"])
                self.assertTrue(payload["remedy"])
                self.assertEqual(before, self.tree())

    def test_a_cloned_link_never_plants_a_hook_that_git_runs(self):
        self.skill("hooks")
        self.link(".claude/skills", "../.git")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "x")
        clone = self.base / "clone"
        self.git("clone", "-q", str(self.repo), str(clone))
        self.repo = clone
        self.refused(GIT, ".claude/skills")
        self.git("checkout", "-q", "-b", "z")
        self.assertFalse((clone / ".git/hooks/post-checkout").exists())
        self.assertFalse(self.fired.exists())

    def test_every_way_into_the_git_folder_is_named_and_refused(self):
        self.skill("hooks")
        (self.repo / "vendor/.git").mkdir(parents=True)
        (self.repo / ".GIT").mkdir(exist_ok=True)
        (self.repo / "hop").symlink_to(".git")
        for rel, to in ((".claude", ".git"), (".claude/skills", "../hop"),
                        (".claude/skills", "../.GIT"), (".claude/skills", "../vendor/.git"),
                        (".claude/skills", "../.git/absent"), (".claude/agents", "../.git/hooks"),
                        (".claude/skills/quenching-specs", "../../.git/hooks"),
                        (".claude/settings.json", "../.git/absent"), (".mcp.json", ".git/absent"),
                        ("opencode.json", ".git/absent"), (".codex/config.toml", "../.git/config"),
                        (".opencode", ".git"), (".quenching", ".git"), ("AGENTS.md", ".git/absent"),
                        (".agents/.quenching-deploy.json", "../.git/absent"),
                        (".agents/quenching", "../.git"),
                        (".agents/quenching/assets/x/__pycache__", "../../../../.git")):
            with self.subTest(rel=rel, to=to):
                path = self.link(rel, to)
                self.refused(GIT, rel, BOTH)
                path.unlink()
        for name in (".quenching/deploy-pending.json", ".quenching/deploy-written.json"):
            path = self.link(name, "../.git/absent")
            self.refused(GIT, name, (("--write",),))
            path.unlink()

    def test_only_the_harnesses_of_the_run_are_its_destinations(self):
        self.link(".codex/config.toml", "../.git/config")
        config = (self.repo / ".git/config").read_bytes()
        self.assertEqual(0, self.deploy("--harness", "claude", "--write")[0])
        self.assertEqual(config, (self.repo / ".git/config").read_bytes())
        self.refused(GIT, ".codex/config.toml", (("--harness", "codex", "--write"),))

    def test_a_linked_worktree_and_a_submodule(self):
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", "x")
        main = self.repo
        tree = self.base / "tree"
        self.git("worktree", "add", "-q", "--detach", str(tree))
        module = main / "module"
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(main), "module")
        for repo, way in ((tree, tree / ".git"), (tree, main / ".git"),
                          (tree, main / ".git/worktrees/tree"), (module, module / ".git"),
                          (module, main / ".git/modules/module"),
                          (main, main / ".git/modules/module")):
            with self.subTest(repo=repo, way=way):
                self.repo = repo
                for rel in (".claude/skills", ".claude/settings.json"):
                    path = self.link(rel, way)
                    self.refused(GIT, rel, BOTH[1:])
                    path.unlink()

    def test_a_separate_git_folder_with_and_without_git(self):
        self.git("init", "-q", "--separate-git-dir", str(self.repo / "store"))
        for rel in (".claude/skills", ".claude/skills/quenching-specs"):
            path = self.link(rel, self.repo / "store/hooks")
            self.refused(GIT, rel, BOTH)
            with mock.patch.dict(os.environ, {"PATH": str(self.base / "absent")}):
                self.refused(GIT, rel, BOTH)
            path.unlink()

    def test_the_checkouts_own_git_entry_counts_whatever_git_answers(self):
        """Git absent, answering for another repository, or not trusting the checkout."""
        other = self.base / "other"
        self.git("init", "-q", str(other))
        self.skill("hooks")
        entry, store = self.repo / ".git", self.repo / "store"
        entry.rename(store)
        environments = ({"PATH": str(self.base / "absent")}, {"GIT_DIR": str(other / ".git")},
                        {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}, {})
        for kind in ("link", "file"):
            if kind == "link":
                entry.symlink_to("store")
            else:
                entry.write_text("gitdir: store\n", encoding="utf-8")
            for to in ("../.git", "../store"):
                path = self.link(".claude/skills", to)
                for env in environments:
                    with self.subTest(kind=kind, to=to, env=env), mock.patch.dict(os.environ, env):
                        self.refused(GIT, ".claude/skills", BOTH[1:])
                path.unlink()
            entry.unlink()

    def test_a_checkout_that_is_its_own_git_folder(self):
        entry = self.repo / ".git"
        for path in list(entry.iterdir()):
            path.rename(self.repo / path.name)
        entry.rmdir()
        entry.write_text("gitdir: .\n", encoding="utf-8")
        self.skill("hooks")
        self.link(".claude/skills", "..")
        self.refused(GIT, "git's own folder")
        with mock.patch.dict(os.environ, {"PATH": str(self.base / "absent")}):
            self.refused(GIT, "git's own folder", BOTH[1:])

    def test_ordinary_checkouts_stay_ordinary(self):
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", "x")
        main = self.repo
        self.git("worktree", "add", "-q", "--detach", str(self.base / "tree"))
        self.git("worktree", "add", "-q", "--detach", str(main / ".git/inner/tree"))
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(main), "module")
        for repo in (self.base / "tree", main / ".git/inner/tree", main / "module"):
            for env in ({}, {"PATH": str(self.base / "absent")}):
                with self.subTest(repo=repo, env=env), mock.patch.dict(os.environ, env):
                    self.repo = repo
                    code, payload = self.deploy("--harness", "opencode", "--write")
                    self.assertEqual(0, code, payload)

    def test_without_git_the_name_still_refuses(self):
        self.link(".claude/skills", "../.git")
        with mock.patch.dict(os.environ, {"PATH": str(self.base / "absent")}):
            self.refused(GIT, ".claude/skills")

    def test_a_recorded_path_in_the_git_folder(self):
        self.assertEqual(0, self.deploy("--write")[0])
        hook = self.repo / ".git/hooks/mine"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"mine")
        path = self.repo / deploy_cli.MANIFEST
        text = path.read_text(encoding="utf-8")
        for key in ("files", "bootstrap"):
            manifest = json.loads(text)
            digest = hashlib.sha256(b"mine").hexdigest()
            if key == "files":
                manifest["files"][".git/hooks/mine"] = digest
            else:
                manifest["bootstrap"].append(".git/hooks/mine")
            path.write_text(json.dumps(manifest), encoding="utf-8")
            self.refused(GIT, ".git/hooks/mine", (BOTH if key == "files" else ()) + REMOVES[1:])

    def test_remove_through_a_link(self):
        self.assertEqual(0, self.deploy("--write")[0])
        for rel in (".claude/skills", ".claude/settings.json", ".mcp.json",
                    ".agents/quenching/assets/hooks"):
            with self.subTest(rel=rel):
                path, moved = self.repo / rel, self.repo / ".git/moved"
                path.rename(moved)
                path.symlink_to(moved)
                self.refused(GIT, rel, BOTH + REMOVES[:2])
                path.unlink()
                moved.rename(path)
        self.assertEqual(0, self.deploy("--remove", "--write")[0])

    def test_a_target_in_the_git_folder(self):
        self.repo = self.repo / ".git/hooks"
        self.repo.mkdir(exist_ok=True)
        self.refused(GIT, "the target itself")

    def test_a_worktree_inside_a_bare_repository_is_an_ordinary_target(self):
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", "x")
        bare = self.base / "bare.git"
        self.git("clone", "-q", "--bare", str(self.repo), str(bare))
        self.git("worktree", "add", "-q", "--detach", str(bare / "tree"), cwd=bare)
        self.repo = bare / "tree"
        path = self.link(".claude/settings.json", bare / "hooks/x")
        self.refused(GIT, ".claude/settings.json")
        path.unlink()
        self.assertEqual(0, self.deploy("--write")[0])
        self.assertEqual(0, self.deploy("--check")[0])

    def test_the_persons_skill_survives_when_its_copy_is_its_source(self):
        folder = self.skill()
        for rel, to in ((".claude/skills", "../.agents/skills"), (".claude", ".agents"),
                        (".claude/skills/mine", "../../.agents/skills/mine")):
            with self.subTest(rel=rel):
                path = self.link(rel, to)
                self.record()
                self.refused(SAME, rel, tuple(("--harness", "opencode", *run) for run in BOTH))
                (self.repo / ".claude/skills/.generated-files.json").unlink()
                path.unlink()
                shutil.rmtree(self.repo / ".claude", ignore_errors=True)
        self.assertTrue((folder / "SKILL.md").is_file())

    def test_a_copy_under_another_name_is_still_the_persons_source(self):
        folder = self.skill()
        path = self.link(".claude/skills/old", "../../.agents/skills/mine")
        self.record("old")
        runs = tuple(("--harness", "opencode", *run) for run in BOTH)
        self.refused(SAME, ".claude/skills/old", runs)
        # The other way round: the person's source is the link.
        path.unlink()
        folder.rename(path)
        self.link(".agents/skills/mine", "../../.claude/skills/old")
        self.refused(SAME, ".agents/skills/mine", runs)

    def test_the_two_copies_of_a_generated_skill_are_not_one_file(self):
        path = self.link(".claude/skills", "../.agents/skills")
        self.refused(SAME, ".claude/skills")
        # No copy to write or delete there: the link stays the person's, as before.
        self.assertEqual(0, self.deploy("--harness", "opencode", "--write")[0])
        path.unlink()
        (self.repo / ".agents/skills").rename(self.repo / ".claude/skills")
        self.link(".agents/skills", "../.claude/skills")
        self.refused(SAME, ".agents/skills", (("--harness", "claude", "--write"),))

    def test_git_is_asked_once(self):
        with mock.patch.object(links, "_git_run", wraps=links._git_run) as asked:
            self.assertEqual(0, self.deploy("--write")[0])
            self.assertEqual(1, asked.call_count)


if __name__ == "__main__":
    unittest.main()
