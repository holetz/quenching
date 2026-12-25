"""A slot broken because the repository folder moved is named, with the repair command ready.

The move is real, on a throwaway repository: git keeps absolute paths on both sides of a
worktree, so `git status` in the slot dies and nothing else says why."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest

import _paths  # noqa: F401
from test_session_lock_e2e import CQ, Repo, _clean_env, _git


class Moved(Repo):
    def cq(self, root: str, *args: str) -> dict:
        done = subprocess.run([sys.executable, CQ, *args, "--json"], cwd=root,
                              capture_output=True, text=True, encoding="utf-8",
                              env=_clean_env())
        return json.loads(done.stdout)

    def acquire(self, root: str, branch: str) -> dict:
        return self.cq(root, "git", "worktree", "acquire", "--branch", branch, "--base", "main",
                       "--no-setup")

    def doctor(self, root: str) -> dict:
        return self.cq(root, "doctor", "--root", root)

    def inside(self) -> None:
        os.makedirs(os.path.join(self.main, ".agents"))
        with open(os.path.join(self.main, ".agents", "quenching.json"), "w") as fh:
            json.dump({"shared": {"worktreeSlots": {"location": "inside"}}}, fh)

    def move(self) -> str:
        moved = os.path.join(self.base, "elsewhere", "repo")
        os.makedirs(os.path.dirname(moved))
        os.rename(self.main, moved)
        return moved

    def broken(self, path: str) -> bool:
        return subprocess.run(["git", "-C", path, "status"], capture_output=True).returncode != 0

    def assert_repairs(self, root: str, slot: str, report: dict) -> None:
        self.assertEqual([slot], [s["path"] for s in report["slots"]])
        self.assertTrue(self.broken(slot))
        subprocess.run(shlex.split(report["repair"]), check=True, capture_output=True)
        self.assertFalse(self.broken(slot))
        self.assertNotIn("movedSlots", self.cq(root, "git", "worktree", "slots"))


class SlotsAcquireAndDoctor(Moved):
    def test_an_inside_slot_of_a_moved_repository_is_named_by_the_three(self):
        self.inside()
        slot = self.acquire(self.main, "plan/1-a")["path"]
        with open(os.path.join(slot, "wip.txt"), "w") as fh:
            fh.write("not committed")
        moved = self.move()
        slot = os.path.join(moved, os.path.relpath(slot, self.main))

        listed = self.cq(moved, "git", "worktree", "slots")["movedSlots"]
        self.assertEqual(listed, self.doctor(moved)["movedSlots"])
        self.assertEqual(listed, self.acquire(moved, "plan/2-b")["movedSlots"])
        # The branch the broken slot holds is refused: the refusal names the repair too.
        held = self.acquire(moved, "plan/1-a")
        self.assertEqual(listed, held["movedSlots"])
        self.assert_repairs(moved, slot, listed)
        self.assertTrue(os.path.isfile(os.path.join(slot, "wip.txt")))

    def test_a_sibling_slot_left_behind_is_named(self):
        slot = self.acquire(self.main, "plan/1-a")["path"]
        moved = self.move()
        self.assert_repairs(moved, slot, self.cq(moved, "git", "worktree", "slots")["movedSlots"])

    def test_the_text_output_carries_the_command(self):
        self.inside()
        self.acquire(self.main, "plan/1-a")
        moved = self.move()
        for args in (["git", "worktree", "slots"], ["doctor", "--root", moved]):
            out = subprocess.run([sys.executable, CQ, *args], cwd=moved, capture_output=True,
                                 text=True, encoding="utf-8", env=_clean_env()).stdout
            self.assertIn("worktree repair", out)

    def test_a_renamed_repository_is_told_the_slot_stays_out_of_the_pool(self):
        self.inside()
        self.acquire(self.main, "plan/1-a")
        renamed = os.path.join(self.base, "other-name")
        os.rename(self.main, renamed)
        report = self.cq(renamed, "git", "worktree", "slots")["movedSlots"]
        self.assertIn("legacy", report["message"])


class NothingToSay(Moved):
    def test_a_copy_beside_the_original_is_not_accused(self):
        self.inside()
        self.acquire(self.main, "plan/1-a")
        copy = os.path.join(self.base, "copy", "repo")
        shutil.copytree(self.main, copy, symlinks=True)
        self.assertNotIn("movedSlots", self.cq(copy, "git", "worktree", "slots"))
        self.assertNotIn("movedSlots", self.cq(self.main, "git", "worktree", "slots"))

    def test_an_unrelated_folder_in_the_equivalent_place_is_not_accused(self):
        self.inside()
        slot = self.acquire(self.main, "plan/1-a")["path"]
        relative = os.path.relpath(slot, self.main)
        moved = self.move()
        shutil.rmtree(os.path.join(moved, relative))
        os.makedirs(os.path.join(moved, relative))
        _git(os.path.join(moved, relative), "init", "-q")
        self.assertNotIn("movedSlots", self.cq(moved, "git", "worktree", "slots"))
        self.assertNotIn("movedSlots", self.doctor(moved))


if __name__ == "__main__":
    unittest.main()
