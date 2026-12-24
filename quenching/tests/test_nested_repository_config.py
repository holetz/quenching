"""The configuration search stops at the git repository the command runs in: a throwaway
repository inside a real one never reads its configuration nor writes to its store."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import config
from quenching.common.config import CONFIG_FILE, find_repo_root

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
       "-c", "protocol.file.allow=always", "-c", "init.defaultBranch=develop"]


def git(cwd, *argv: str) -> str:
    return subprocess.run([*GIT, *argv], cwd=cwd, check=True, capture_output=True, text=True).stdout


def declare(repo) -> None:
    path = pathlib.Path(repo) / CONFIG_FILE
    path.parent.mkdir(exist_ok=True)
    path.write_text('{"backend": "git"}\n', encoding="utf-8")


class NestedRepository(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        self.bare, self.real = base / "remote.git", base / "real"
        git(base, "init", "-q", "--bare", str(self.bare))
        git(base, "clone", "-q", str(self.bare), str(self.real))
        (self.real / "a.txt").write_text("a\n", encoding="utf-8")
        git(self.real, "add", "a.txt")
        git(self.real, "commit", "-qm", "start")
        git(self.real, "push", "-q", "origin", "HEAD:develop")
        # the configuration stays untracked, so no clone, slot or submodule carries its own copy
        declare(self.real)
        self.draft = self.real / ".quenching" / "specs" / "1" / "draft"

    def clone(self) -> pathlib.Path:
        git(self.real, "clone", "-q", str(self.bare), str(self.draft))
        return self.draft

    def governs(self, path, root) -> None:
        self.assertEqual(find_repo_root(str(path)), str(root))
        self.assertIsNone(config.enclosing_repository(str(path)))

    def new(self, cwd, *argv: str) -> tuple[int, dict]:
        env = {key: value for key, value in os.environ.items()
               if key not in ("QUENCHING_SPECS_READ_ONLY", "SPECS_ROOT")}
        env.update({f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER")
                    for key, value in (("NAME", "t"), ("EMAIL", "t@example.com"))})
        run = subprocess.run([sys.executable, str(CQ), "specs", *argv, "new", "draft", "--title", "T",
                              "--json"], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True)
        return run.returncode, json.loads(run.stdout)

    def write(self, cwd, *argv: str) -> None:
        code, said = self.new(cwd, *argv)
        self.assertEqual(code, 0, said)

    def pending(self, repo) -> str:
        return git(repo, "for-each-ref", "refs/quenching/pending")

    def test_a_clone_without_configuration_stops_at_its_own_top(self):
        (self.clone() / "sub").mkdir()
        self.assertEqual(find_repo_root(str(self.draft / "sub")), str(self.draft))
        self.assertEqual(config.enclosing_repository(str(self.draft)), (str(self.draft), str(self.real)))

    def test_a_worktree_of_the_clone_and_a_bare_repository_are_foreign_too(self):
        tree = self.draft.parent / "tree"
        git(self.clone(), "worktree", "add", "-q", str(tree), "-b", "tree")
        bare = self.draft.parent / "remote.git"
        git(self.real, "init", "-q", "--bare", str(bare))
        for path in (tree, bare):
            self.assertEqual(find_repo_root(str(path)), str(path))

    def test_a_configuration_above_every_repository_is_not_read(self):
        declare(self.real.parent)
        (self.real / CONFIG_FILE).unlink()
        self.governs(self.real, self.real)

    def test_a_write_in_the_clone_is_refused_naming_both(self):
        code, said = self.new(self.clone())
        self.assertEqual((code, said["code"]), (2, "sp-store-nested-repository"))
        self.assertEqual((said["repository"], said["enclosing"]),
                         (self.draft.as_posix(), self.real.as_posix()))
        for path in (self.draft, self.real):
            self.assertIn(path.as_posix(), said["message"])
            self.assertEqual(self.pending(path), "")

    def test_a_clone_with_its_configuration_writes_to_its_own_store(self):
        declare(self.clone())
        self.governs(self.draft, self.draft)
        self.write(self.draft)
        self.assertTrue(self.pending(self.draft))
        self.assertEqual(self.pending(self.real), "")

    def test_an_explicit_root_still_reaches_the_enclosing_store(self):
        self.write(self.clone(), "--root", str(self.real))
        self.assertTrue(self.pending(self.real))

    def test_a_slot_and_a_subfolder_keep_the_repository_configuration(self):
        slot = self.real / ".worktrees" / "real-slot-1"
        git(self.real, "worktree", "add", "-q", str(slot), "-b", "slot")
        (self.real / "packages" / "web").mkdir(parents=True)
        for path in (slot, self.real / "packages" / "web", self.real / ".git"):
            self.governs(path, self.real)
        self.write(slot)
        self.assertTrue(self.pending(self.real))

    def test_a_subfolder_configuration_wins_over_the_top(self):
        web = self.real / "packages" / "web"
        web.mkdir(parents=True)
        declare(web)
        self.governs(web, web)

    def test_a_submodule_keeps_the_superproject_configuration(self):
        git(self.real, "submodule", "--quiet", "add", str(self.bare), "module")
        tree = self.real / "module" / ".worktrees" / "one"
        git(self.real / "module", "worktree", "add", "-q", str(tree), "-b", "one")
        self.governs(self.real / "module", self.real)
        self.governs(tree, self.real)

    def test_a_submodule_with_its_own_git_directory_keeps_it_too(self):
        git(self.real, "clone", "-q", str(self.bare), "old")
        self.assertEqual(find_repo_root(str(self.real / "old")), str(self.real / "old"))
        git(self.real, "submodule", "--quiet", "add", str(self.bare), "old")
        self.assertTrue((self.real / "old" / ".git").is_dir())
        self.governs(self.real / "old", self.real)

    def test_a_repository_the_environment_selects_does_not_hide_the_submodule(self):
        git(self.real, "clone", "-q", str(self.bare), "old")
        git(self.real, "submodule", "--quiet", "add", str(self.bare), "old")
        other = self.real.parent / "other"
        git(self.real, "clone", "-q", str(self.bare), str(other))
        for selected in ({"GIT_DIR": str(self.real / ".git"), "GIT_WORK_TREE": str(self.real)},
                         {"GIT_WORK_TREE": str(other)}):
            with self.subTest(selected), mock.patch.dict(os.environ, selected):
                self.governs(self.real / "old", self.real)
                config._MEMBERS.clear()     # each case asks git again
                self.write(self.real / "old")
        self.assertIn("refs/quenching/pending", self.pending(self.real))


if __name__ == "__main__":
    unittest.main()
