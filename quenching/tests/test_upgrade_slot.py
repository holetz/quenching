"""An upgrade deployed in a slot: its pending actions reach the primary checkout with the merge, and
the slot goes back to the pool. The target ignores dotfiles, as the one this was seen in does."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import upgrade
from quenching.common.deploy import MANIFEST
from quenching.git import slots

import test_deploy_upgrade as base
import test_git_worktree_slots as slot_base


class DeployInASlot(base.Base):
    def setUp(self):
        super().setUp()
        self.primary = self.target
        origin = self.primary.parent / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True,
                       capture_output=True)
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.ship("1-a", base.action())
        self.installed()
        (self.primary / ".gitignore").write_text(".*\n")
        self.git("add", "-A")
        self.git("add", "-f", ".gitignore", ".agents", ".claude", ".mcp.json")
        self.git("commit", "-q", "-m", "deployed at 1.0.0")
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        cwd = os.getcwd()
        os.chdir(self.primary)
        self.addCleanup(os.chdir, cwd)
        self.slot = pathlib.Path(self.slots("acquire", branch="plan/7-upgrade")[1]["path"])

    def git(self, *argv, at=None) -> str:
        return slot_base._git(str(at or self.primary), *argv)

    def slots(self, verb: str, **kw) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = getattr(slots, verb)(slot_base._args(**kw))
        return code, json.loads(out.getvalue())

    def at(self, root: pathlib.Path, *argv) -> tuple[int, dict]:
        self.target = root
        return self.deploy(*argv)

    def commit_and_merge(self) -> None:
        self.git("add", "-u", at=self.slot)
        self.git("commit", "-q", "-m", "upgrade", at=self.slot)
        self.git("merge", "-q", "--ff-only", "plan/7-upgrade")
        self.git("push", "-q", "origin", "main")

    def test_the_list_arrives_with_the_merge_and_the_slot_is_released(self):
        self.assertEqual(self.at(self.slot, "--write")[0], 0)
        self.assertEqual(self.at(self.primary, "--actions")[0], 0, "nothing merged yet")
        self.commit_and_merge()

        code, payload = self.slots("release", path=str(self.slot), branch="plan/7-upgrade")
        self.assertEqual((code, payload["released"]), (0, True), payload)
        code, payload = self.at(self.primary, "--actions")
        self.assertEqual((code, [i["id"] for i in payload["upgrade"]["actions"]]), (1, ["1-a"]))

        # Settled here, it stays settled: the tree is clean and the next slot does not ask it.
        self.ship("1-a", base.action(**base.ALREADY_DONE))
        self.assertEqual(self.at(self.primary, "--settle-actions")[1]["settled"], ["1-a"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.ship("1-a", base.action())
        again = pathlib.Path(self.slots("acquire", branch="plan/8-next")[1]["path"])
        self.assertIn("1-a", (again / MANIFEST).read_text())
        for root in (self.primary, again):
            self.assertEqual(self.at(root, "--actions")[0], 0)

    def test_a_settlement_in_the_slot_travels_with_its_branch(self):
        self.assertEqual(self.at(self.slot, "--write")[0], 0)
        self.ship("1-a", base.action(**base.ALREADY_DONE))
        self.assertEqual(self.at(self.slot, "--settle-actions")[1]["settled"], ["1-a"])
        self.assertNotIn(upgrade.MANIFEST_KEY, json.loads((self.slot / MANIFEST).read_text()))
        self.assertEqual(upgrade.settled(self.primary), set(), "the branch may never be merged")
        self.commit_and_merge()
        self.assertEqual(self.at(self.primary, "--actions")[0], 0)

    def test_a_list_of_an_earlier_version_still_holds_the_slot_until_it_is_moved(self):
        self.target = self.slot
        self.old_list("1-a")
        code, payload = self.slots("release", path=str(self.slot), branch="plan/7-upgrade")
        self.assertEqual((code, payload["ignored"]), (1, [upgrade.PENDING_LIST]))
        self.assertEqual(self.at(self.slot, "--write")[0], 0)
        self.commit_and_merge()
        self.assertEqual(self.slots("release", path=str(self.slot),
                                    branch="plan/7-upgrade")[0], 0)
        self.assertEqual(self.at(self.primary, "--actions")[0], 1)


if __name__ == "__main__":
    unittest.main()
