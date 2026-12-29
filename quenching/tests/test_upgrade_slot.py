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
import tarfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import upgrade
from quenching.common.deploy import MANIFEST
from quenching.config.seed import seed_document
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

        # Settled here, the tree stays clean, and the next slot asks what its own checks say.
        self.ship("1-a", base.action(**base.ALREADY_DONE))
        self.assertEqual(self.at(self.primary, "--settle-actions")[1]["settled"], ["1-a"])
        self.assertEqual(self.git("status", "--porcelain"), "")
        again = pathlib.Path(self.slots("acquire", branch="plan/8-next")[1]["path"])
        self.assertIn("1-a", (again / MANIFEST).read_text())
        for root in (self.primary, again):
            self.assertEqual(self.pending(root), [])
        self.ship("1-a", base.action())
        for root in (self.primary, again):
            self.assertEqual(self.pending(root), ["1-a"])

    def test_a_settlement_in_the_slot_travels_with_its_branch(self):
        self.assertEqual(self.at(self.slot, "--write")[0], 0)
        self.ship("1-a", base.action(**base.ALREADY_DONE))
        self.assertEqual(self.at(self.slot, "--settle-actions")[1]["settled"], ["1-a"])
        self.assertEqual(self.recorded(self.slot), [])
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

    def upgraded(self, version="next") -> None:
        """`1-a` pending on main: deployed in the slot, merged and pushed."""
        self.ship("1-a", base.action(version=version))
        self.assertEqual(self.at(self.slot, "--write")[0], 0)
        self.commit_and_merge()
        self.assertEqual(self.pending(self.primary), ["1-a"])

    def pending(self, root: pathlib.Path) -> list[str]:
        """What `--actions` asks at `root`, its exit code agreeing with the list."""
        code, payload = self.at(root, "--actions")
        found = [item["id"] for item in payload["upgrade"]["actions"]]
        self.assertEqual(code, int(bool(found)), payload)
        return found

    def recorded(self, root: pathlib.Path):
        return json.loads((root / MANIFEST).read_text()).get(upgrade.MANIFEST_KEY)

    def do_the_work(self, root: pathlib.Path) -> None:
        """What `1-a` asks for: its own checks answer done on this tree afterwards."""
        (root / ".agents/quenching.json").write_text(json.dumps(seed_document(str(root))))

    def test_a_branch_that_never_merges_hides_the_action_nowhere(self):
        self.upgraded()
        self.git("switch", "-q", "-c", "try")
        self.do_the_work(self.primary)
        self.git("commit", "-q", "-a", "-m", "the work, on a branch")
        self.assertEqual(self.pending(self.primary), [])
        self.assertEqual(self.at(self.primary, "--settle-actions")[0], 0)
        self.assertEqual(self.git("status", "--porcelain"), "")

        self.git("switch", "-q", "main")
        self.assertEqual(self.pending(self.primary), ["1-a"])
        self.assertEqual(self.at(self.primary, "--write")[0], 0)
        self.assertEqual(self.recorded(self.primary), ["1-a"])

    def test_a_second_clone_asks_until_its_own_tree_is_done(self):
        self.upgraded()
        clone = self.primary.parent / "clone"
        self.git("clone", "-q", str(self.primary.parent / "origin.git"), str(clone))
        self.do_the_work(self.primary)
        self.assertEqual(self.at(self.primary, "--settle-actions")[0], 0)
        self.assertEqual(self.pending(clone), ["1-a"])
        self.git("commit", "-q", "-a", "-m", "the work")
        self.git("push", "-q", "origin", "main")
        self.git("pull", "-q", "--ff-only", at=clone)
        self.assertEqual(self.pending(clone), [])
        self.assertEqual(self.at(clone, "--write")[0], 0)
        self.assertEqual(self.recorded(clone), [], "the redeploy drops what its checks say is done")

    def test_a_deploy_by_14_1_0_loses_no_action(self):
        self.upgraded(version="2.0.0")
        old = self.primary.parent / "old"
        old.mkdir()
        repository = pathlib.Path(__file__).resolve().parents[2]
        packed = subprocess.run(["git", "-C", str(repository), "archive", "14.1.0", "quenching"],
                                capture_output=True)
        if packed.returncode:
            self.skipTest("this checkout does not hold the tag 14.1.0")
        with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as tree:
            tree.extractall(old, filter="data")
        done = subprocess.run(
            [sys.executable, str(old / "quenching/assets/bin/cq"), "deploy", "--target",
             str(self.primary), "--harness", "claude", "--write", "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads((self.primary / MANIFEST).read_text())["version"], "14.1.0")
        self.assertIsNone(self.recorded(self.primary), "14.1.0 knows no such key")

        self.assertEqual(self.pending(self.primary), ["1-a"])
        self.assertEqual(self.at(self.primary, "--write")[0], 0)
        self.assertEqual(self.recorded(self.primary), ["1-a"])


if __name__ == "__main__":
    unittest.main()
