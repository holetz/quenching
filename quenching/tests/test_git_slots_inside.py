"""Slots inside the primary checkout (`shared.worktreeSlots.location: inside`), against real
repositories: both places are slots, the new one is ignored before it is cut, and a sibling leaves
the pool only when nothing of it can be lost."""
from __future__ import annotations

import json
import os
import pathlib
import shlex
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import access
from quenching.git import slots, stale
from quenching.session import worktrees as session_worktrees
from test_git_worktree_slots import CQ, SlotRepo, _git, _relock

LIMITS = {"min": 1, "max": 3, "waitMinutes": 1, "pollSeconds": 1}
# Without a readable /proc every slot is kept, so what expects a removal runs only with one.
needs_proc = unittest.skipUnless(os.path.isdir("/proc/self"), "no /proc: nothing is retired")


class InsideRepo(SlotRepo):
    def inside(self, **more):
        self.config({**LIMITS, **more, "location": "inside"})

    def sibling(self, **more):
        self.config({**LIMITS, **more})

    def take(self, branch):
        code, payload = self.run_verb("acquire", branch=branch)
        self.assertEqual(0, code, payload)
        return payload

    def nested(self, n):
        return os.path.join(self.main, ".worktrees", f"repo-slot-{n}")

    def beside(self, n):
        return os.path.join(self.base, f"repo-slot-{n}")

    def exclude(self):
        return pathlib.Path(self.main, ".git", "info", "exclude").read_text()


class Creation(InsideRepo):
    def test_the_slot_is_cut_inside_and_ignored_once(self):
        self.inside()
        self.assertEqual(self.nested(1), self.take("work/a")["path"])
        self.assertEqual(self.nested(2), self.take("work/b")["path"])
        self.assertEqual(1, self.exclude().splitlines().count("/.worktrees/"))
        self.assertNotIn(".worktrees", _git(self.main, "status", "--porcelain"))
        self.assertFalse(os.path.exists(os.path.join(self.main, ".worktrees", ".gitignore")))

    def test_nothing_is_cut_when_the_exclude_cannot_be_written(self):
        self.inside()
        info = os.path.join(self.main, ".git", "info", "exclude")
        if os.path.exists(info):
            os.remove(info)
        os.makedirs(info)
        code, payload = self.run_verb("acquire", branch="work/a")
        self.assertEqual(("git-worktree-exclude-failed", 2), (payload["code"], code))
        self.assertFalse(os.path.exists(os.path.join(self.main, ".worktrees")))

    def test_numbering_and_the_ceiling_count_both_places(self):
        self.sibling()
        self.take("work/a")
        self.inside(max=2)
        self.assertEqual(self.nested(2), self.take("work/b")["path"])
        code, payload = self.run_verb("acquire", branch="work/c")
        self.assertEqual("git-worktree-slots-full", payload["code"], code)
        self.assertEqual([1, 2], [s["n"] for s in slots.survey(self.main)["slots"]])
        # The other place still reads as a slot under the default.
        self.sibling()
        self.assertEqual([1, 2], [s["n"] for s in slots.survey(self.main)["slots"]])

    def test_a_free_sibling_is_the_last_resort_under_inside(self):
        self.sibling()
        self.take("work/a")
        self.run_verb("release", path=self.beside(1), branch="work/a")
        self.inside(max=2)
        self.assertEqual(self.nested(2), self.take("work/b")["path"])
        self.assertEqual(self.beside(1), self.take("work/c")["path"])


class Retirement(InsideRepo):
    @needs_proc
    def test_releasing_a_held_sibling_removes_it(self):
        self.sibling()
        self.take("work/a")
        os.makedirs(os.path.join(self.beside(1), ".venv"))
        self.inside()
        code, payload = self.run_verb("release", path=self.beside(1), branch="work/a")
        self.assertEqual((0, True), (code, payload["retired"]), payload)
        self.assertFalse(os.path.exists(self.beside(1)))
        self.assertEqual([], slots.survey(self.main)["slots"])

    def test_releasing_an_inside_slot_pools_it(self):
        self.inside()
        self.take("work/a")
        _code, payload = self.run_verb("release", path=self.nested(1), branch="work/a")
        self.assertNotIn("retired", payload)
        self.assertEqual("free", slots.survey(self.main)["slots"][0]["state"])

    def pool(self, count):
        self.sibling(min=count, max=count + 1)
        for n in range(1, count + 1):
            self.take(f"work/{n}")
        for n in range(1, count + 1):
            self.run_verb("release", path=self.beside(n), branch=f"work/{n}")

    @needs_proc
    def test_migrate_is_a_dry_run_then_ignores_the_floor(self):
        self.pool(3)
        self.inside(min=3, max=4)
        # empty ignored directories are nothing to keep, inside the work area or out of it
        os.makedirs(os.path.join(self.beside(1), ".quenching", "specs", "7"))
        os.makedirs(os.path.join(self.beside(2), ".tmp", "deep", "deeper"))
        code, payload = self.run_verb("migrate", write=False)
        self.assertEqual(0, code)
        self.assertEqual([1, 2, 3], [r["slot"] for r in payload["retired"]], payload)
        self.assertTrue(all(os.path.isdir(self.beside(n)) for n in (1, 2, 3)))
        _code, payload = self.run_verb("migrate", write=True)
        self.assertEqual([1, 2, 3], [r["slot"] for r in payload["retired"]], payload)
        self.assertEqual([], slots.survey(self.main)["slots"])
        self.assertEqual(self.nested(1), self.take("work/next")["path"])

    def test_migrate_keeps_what_it_could_lose_and_names_it(self):
        self.pool(3)
        self.sibling(min=1, max=4)
        with open(os.path.join(self.main, ".git", "info", "exclude"), "a") as fh:
            fh.write("secret.txt\n")
        pathlib.Path(self.beside(2), "secret.txt").write_text("x")
        pathlib.Path(self.beside(3), "new.txt").write_text("x")
        self.assertEqual(self.beside(1), self.take("work/held")["path"])
        self.inside(max=4)
        _code, payload = self.run_verb("migrate", write=True)
        reasons = {k["slot"]: k["reason"] for k in payload["kept"]}
        self.assertEqual([], payload["retired"], payload)
        self.assertIn("held", reasons[1])
        self.assertIn("secret.txt", reasons[2])
        self.assertIn("uncommitted", reasons[3])
        self.assertTrue(all(os.path.isdir(self.beside(n)) for n in (1, 2, 3)))

    @needs_proc
    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a folder this user cannot write")
    def test_migrate_keeps_a_slot_whose_files_cannot_be_moved_and_names_the_folder(self):
        self.pool(1)
        self.inside()
        with open(os.path.join(self.main, ".git", "info", "exclude"), "a") as fh:
            fh.write(".quenching/\n")
        note = pathlib.Path(self.beside(1), ".quenching", "handoff", "next.md")
        note.parent.mkdir(parents=True)
        note.write_text("mine\n")
        area = pathlib.Path(self.main, ".quenching")
        area.mkdir(exist_ok=True)
        area.chmod(0o500)
        self.addCleanup(area.chmod, 0o700)
        code, payload = self.run_verb("migrate", write=True)
        self.assertEqual((1, []), (code, payload["retired"]), payload)
        self.assertIn(str(area), payload["kept"][0]["reason"])
        self.assertEqual("mine\n", note.read_text())
        self.assertEqual("free", slots.survey(self.main)["slots"][0]["state"])

    def test_migrate_does_nothing_under_sibling(self):
        self.pool(1)
        _code, payload = self.run_verb("migrate", write=True)
        self.assertEqual(([], "sibling"), (payload["retired"], payload["location"]))
        self.assertTrue(os.path.isdir(self.beside(1)))


class NothingThatCanBeLost(InsideRepo):
    def free_sibling(self):
        self.sibling()
        self.take("work/a")
        self.run_verb("release", path=self.beside(1), branch="work/a")

    def held_sibling(self):
        self.sibling()
        self.take("work/a")

    def orphan_commit(self):
        _git(self.beside(1), "switch", "-q", "--detach")
        _git(self.beside(1), "commit", "-q", "--allow-empty", "-m", "only here")
        return _git(self.beside(1), "rev-parse", "HEAD").strip()

    def live_process(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                                 cwd=self.beside(1))
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)

    def migrated(self):
        code, payload = self.run_verb("migrate", write=True)
        self.assertEqual((0, []), (code, payload["retired"]), payload)
        self.assertTrue(os.path.isdir(self.beside(1)))
        return payload["kept"][0]["reason"]

    def released(self):
        code, payload = self.run_verb("release", path=self.beside(1))
        self.assertEqual((0, True, False), (code, payload["released"], payload["retired"]), payload)
        self.assertTrue(os.path.isdir(self.beside(1)))
        self.assertEqual("free", slots.survey(self.main)["slots"][0]["state"])
        return payload["retireKept"]

    def test_migrate_keeps_a_slot_when_processes_cannot_be_checked(self):
        self.free_sibling()
        self.inside()
        with mock.patch.object(slots, "processes_in", return_value=None):
            self.assertIn("could not be checked", self.migrated())

    def test_release_pools_a_slot_when_processes_cannot_be_checked(self):
        self.held_sibling()
        self.inside()
        with mock.patch.object(slots, "processes_in", return_value=None):
            self.assertIn("could not be checked", self.released())

    def test_an_unlistable_proc_is_not_an_empty_one(self):
        with mock.patch.object(slots.os.path, "isdir", return_value=True), \
                mock.patch.object(slots.os, "listdir", side_effect=PermissionError):
            self.assertIsNone(slots.processes_in(self.main))

    @needs_proc
    def test_migrate_keeps_a_slot_with_a_live_process(self):
        self.free_sibling()
        self.live_process()
        self.inside()
        self.assertIn("process is running", self.migrated())

    @needs_proc
    def test_release_pools_a_slot_with_a_live_process(self):
        self.held_sibling()
        self.live_process()
        self.inside()
        self.assertIn("process is running", self.released())

    def test_migrate_keeps_a_commit_no_ref_reaches(self):
        self.free_sibling()
        head = self.orphan_commit()
        self.inside()
        self.assertIn(head[:12], self.migrated())
        self.assertEqual(head, _git(self.beside(1), "rev-parse", "HEAD").strip())

    def test_release_keeps_a_commit_no_ref_reaches(self):
        self.held_sibling()
        head = self.orphan_commit()
        self.inside()
        self.assertIn(head[:12], self.released())
        self.assertEqual(head, _git(self.beside(1), "rev-parse", "HEAD").strip())
        self.assertIn(head[:12], self.migrated())

    @needs_proc
    def test_a_commit_a_tag_reaches_lets_the_slot_go(self):
        self.free_sibling()
        head = self.orphan_commit()
        _git(self.main, "tag", "kept", head)
        self.inside()
        _code, payload = self.run_verb("migrate", write=True)
        self.assertEqual([1], [r["slot"] for r in payload["retired"]], payload)


class OrphanHeadIsNeverSwitched(InsideRepo):
    def orphan(self, path):
        _git(path, "switch", "-q", "--detach")
        _git(path, "commit", "-q", "--allow-empty", "-m", "only here")
        return _git(path, "rev-parse", "HEAD").strip()

    def lost_sequence(self, place):
        """acquire, commit detached, release, acquire: the commit stays where it is."""
        self.sibling(max=1)
        path = self.take("work/a")["path"]
        sha = self.orphan(path)
        if place == "inside":
            self.inside(max=1)
        code, out = self.run_verb("release", path=path, force=True)
        self.assertEqual((0, True), (code, out["released"]), out)
        self.assertIn(sha[:12], out.get("retireKept" if place == "inside" else "headKept", ""))
        self.assertEqual(sha, _git(path, "rev-parse", "HEAD").strip())
        code, out = self.run_verb("acquire", branch="work/b")
        self.assertEqual((2, "git-worktree-slots-full"), (code, out.get("code")), out)
        self.assertEqual([1], [o["slot"] for o in out["orphans"]])
        keep = f"git -C {path} branch kept/{sha[:12]} {sha}"
        self.assertIn(keep, out["message"])
        _git(self.main, "gc", "-q", "--prune=now")
        self.assertEqual(sha, _git(path, "rev-parse", "HEAD").strip())
        _git(self.main, *shlex.split(keep)[1:])
        self.take("work/b")
        self.assertEqual(sha, _git(self.main, "rev-parse", f"kept/{sha[:12]}").strip())

    def test_the_commit_survives_under_sibling(self):
        self.lost_sequence("sibling")

    def test_the_commit_survives_under_inside(self):
        self.lost_sequence("inside")

    def test_a_pool_of_only_orphan_slots_names_each_one(self):
        self.sibling(max=2)
        paths = [self.take(f"work/{n}")["path"] for n in (1, 2)]
        shas = [self.orphan(path) for path in paths]
        for path in paths:
            self.run_verb("release", path=path, force=True)
        code, out = self.run_verb("acquire", branch="work/c")
        self.assertEqual((2, []), (code, out["holders"]), out)
        for sha in shas:
            self.assertIn(sha[:12], out["message"])
        self.assertEqual(shas, [_git(p, "rev-parse", "HEAD").strip() for p in paths])

    def test_an_orphan_slot_is_passed_over_for_the_next_free_one(self):
        self.sibling(max=2)
        first, second = (self.take(f"work/{n}")["path"] for n in (1, 2))
        sha = self.orphan(first)
        for path in (first, second):
            self.run_verb("release", path=path, force=True)
        self.assertEqual(second, self.take("work/c")["path"])
        self.assertEqual(sha, _git(first, "rev-parse", "HEAD").strip())

    def test_a_merged_holder_seen_before_its_head_left_the_branch_is_not_taken(self):
        self.sibling(max=1)
        path = self.take("work/a")["path"]
        _git(path, "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "push", "-q", "origin", "work/a:main")
        _relock(self.main, path, "s1")
        stale = slots.survey(self.main)
        base_sha = _git(path, "rev-parse", "HEAD").strip()
        sha = self.orphan(path)
        freed: list = []
        slot, _created, _failure = slots._take(
            self.main, stale, 1, slots.lock_reason("work/b", "s2"), base_sha, freed)
        self.assertEqual((None, []), (slot, freed))
        self.assertEqual(sha, _git(path, "rev-parse", "HEAD").strip())


class AcquireRacingMigrate(InsideRepo):
    @needs_proc
    def test_a_slot_retired_between_the_count_and_the_claim_is_counted_again(self):
        self.sibling(max=1)
        self.take("work/a")
        self.run_verb("release", path=self.beside(1), branch="work/a")
        self.inside(max=1)
        claim, migrated = slots._claim, []

        def migrate_first(*args, **kwargs):
            if not migrated:
                done = subprocess.run([sys.executable, CQ, "git", "worktree", "migrate",
                                       "--write", "--json"], cwd=self.main, capture_output=True,
                                      text=True, check=True)
                migrated.extend(json.loads(done.stdout)["retired"])
            return claim(*args, **kwargs)

        with mock.patch.object(slots, "_claim", migrate_first):
            path = self.take("work/b")["path"]
        self.assertEqual([1], [r["slot"] for r in migrated])
        self.assertEqual(self.nested(1), path)


class Command(InsideRepo):
    @needs_proc
    def test_migrate_runs_from_the_command_line_as_a_dry_run_by_default(self):
        self.sibling()
        self.take("work/a")
        self.run_verb("release", path=self.beside(1), branch="work/a")
        self.inside()
        for extra, there in (((), True), (("--write",), False)):
            done = subprocess.run([sys.executable, CQ, "git", "worktree", "migrate", *extra, "--json"],
                                  cwd=self.main, capture_output=True, text=True, check=True)
            self.assertEqual([1], [r["slot"] for r in json.loads(done.stdout)["retired"]])
            self.assertEqual(there, os.path.isdir(self.beside(1)))


class BothPlaces(InsideRepo):
    def test_the_shared_rule_reads_both_places_and_nothing_else(self):
        for good in (self.beside(3), self.nested(3)):
            self.assertTrue(slots.is_slot_path(self.main, good), good)
        for bad in (os.path.join(self.main, "repo-slot-3"), os.path.join(self.nested(3), "x"),
                    os.path.join(self.base, "other", "repo-slot-3")):
            self.assertFalse(slots.is_slot_path(self.main, bad), bad)

    def test_access_names_both_families(self):
        found = access.patterns(self.main)
        self.assertIn(f"{self.base}/repo-slot-*", found)
        self.assertIn(f"{self.main}/.worktrees/repo-slot-*", found)

    def test_an_unregistered_slot_folder_is_reported_in_both_places(self):
        self.inside()
        self.take("work/a")
        admin = os.path.join(self.main, ".git", "worktrees", "repo-slot-1")
        left = self.nested(9)
        os.makedirs(left)
        pathlib.Path(left, ".git").write_text(f"gitdir: {admin}-gone\n")
        self.assertIn(left, [w["path"] for w in stale._unregistered_worktrees(self.main)])

    def test_a_removed_inside_slot_is_still_the_repositorys(self):
        self.assertTrue(session_worktrees.removed_slot(self.nested(4), self.main))
        self.assertTrue(session_worktrees.removed_slot(self.beside(4), self.main))


if __name__ == "__main__":
    unittest.main()
