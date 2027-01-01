"""`cq git worktree acquire | release | slots` against real throwaway repositories.

A slot is reused across specs, so the properties under test are the ones a reuse can break: the
lock is the mutex (two takers never share a slot), the cap is a ceiling, a release never carries
one spec's dirt into the next, and the ignored caches survive the switch."""
from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import pathlib
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import slots, worktree

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")


def _git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _args(**kw):
    base = dict(json=True, path=None, branch=None, base="main", remote="origin", spec=None,
                no_setup=True, wait=False, timeout_minutes=None, session="s1")
    base.update(kw)
    return argparse.Namespace(**base)


def _relock(main, path, session, date="2020-01-01T00:00:00Z", spec="7"):
    reason = f"quenching: {spec} · {session} · {socket.gethostname()} · {date}"
    _git(main, "worktree", "unlock", path)
    _git(main, "worktree", "lock", "--reason", reason, path)


def _age_locks(main):
    """Every holder becomes one whose session cannot be asked and whose lock is old: dead."""
    for slot in slots.survey(main)["slots"]:
        _relock(main, slot["path"], "s1")


class SlotRepo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.origin = os.path.join(self.base, "origin.git")
        _git(self.base, "init", "-q", "--bare", "-b", "main", self.origin)
        self.main = os.path.join(self.base, "repo")
        _git(self.base, "init", "-q", "-b", "main", self.main)
        with open(os.path.join(self.main, ".gitignore"), "w") as fh:
            fh.write(".venv/\n.tmp/\n")
        _git(self.main, "add", ".gitignore")
        _git(self.main, "commit", "-q", "-m", "init")
        _git(self.main, "remote", "add", "origin", self.origin)
        _git(self.main, "push", "-q", "origin", "main")
        self.config({"min": 1, "max": 3, "waitMinutes": 1, "pollSeconds": 1})
        cwd = os.getcwd()
        os.chdir(self.main)
        self.addCleanup(os.chdir, cwd)

    def config(self, worktree_slots):
        os.makedirs(os.path.join(self.main, ".agents"), exist_ok=True)
        with open(os.path.join(self.main, ".agents", "quenching.json"), "w") as fh:
            json.dump({"shared": {"worktreeSlots": worktree_slots}}, fh)

    def run_verb(self, verb, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = getattr(slots, verb)(_args(**kw))
        return code, json.loads(buf.getvalue())


class AcquireAndRelease(SlotRepo):
    def test_acquire_marks_the_primary_so_the_guards_can_deny_an_escape(self):
        code, out = self.run_verb("acquire", branch="plan/1-a", spec=None)
        self.assertEqual(code, 0, out)
        self.assertIsNone(out["markerRefusal"])
        git_dir = _git(out["path"], "rev-parse", "--absolute-git-dir").strip()
        with open(os.path.join(git_dir, slots.PRIMARY_MARKER), encoding="utf-8") as fh:
            self.assertEqual(os.path.realpath(fh.read()), self.main)
        guard = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks" / "guard-edits.py"
        import runpy
        mod = runpy.run_path(str(guard))
        self.assertEqual(os.path.realpath(mod["primary_of"](out["path"])), self.main)
        self.assertTrue(mod["escapes_to_primary"](out["path"], os.path.join(self.main, "x.txt")))
        self.assertFalse(mod["escapes_to_primary"](out["path"], os.path.join(out["path"], "x.txt")))

    def test_acquire_cuts_a_locked_slot_on_the_branch(self):
        code, out = self.run_verb("acquire", branch="plan/1-a", spec=None)
        self.assertEqual(code, 0, out)
        self.assertTrue(out["created"])
        self.assertEqual(os.path.basename(out["path"]), "repo-slot-1")
        self.assertEqual(_git(out["path"], "branch", "--show-current").strip(), "plan/1-a")
        reason = slots.parse_reason(out["lock"])
        self.assertEqual(reason["spec"], "plan/1-a")
        self.assertEqual(reason["session"], "s1")
        self.assertRegex(reason["date"], r"^\d{4}-\d\d-\d\dT")

    def test_release_then_acquire_reuses_the_directory_and_its_venv(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        os.makedirs(os.path.join(first["path"], ".venv", "lib"))
        code, out = self.run_verb("release", path=first["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["released"])
        _code, second = self.run_verb("acquire", branch="plan/2-b")
        self.assertEqual(second["path"], first["path"])
        self.assertFalse(second["created"])
        self.assertTrue(os.path.isdir(os.path.join(second["path"], ".venv", "lib")))

    def test_a_released_slot_stays_locked_and_the_client_cannot_remove_it(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        code, out = self.run_verb("release", path=first["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["freeLock"])
        slot = slots.survey(self.main)["slots"][0]
        self.assertEqual(slot["state"], "free")
        self.assertEqual(slot["locked"], slots.FREE_REASON)
        self.assertIsNone(slot["holder"])
        done = subprocess.run(["git", "-C", self.main, "worktree", "remove", first["path"]],
                              capture_output=True, text=True)
        self.assertNotEqual(0, done.returncode)
        self.assertIn("cannot remove a locked working tree", done.stderr)
        self.assertTrue(os.path.isdir(first["path"]))

    def test_release_locks_a_legacy_unlocked_slot_back_into_the_pool(self):
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        _git(self.main, "worktree", "unlock", got["path"])
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["freeLock"])
        slot = slots.survey(self.main)["slots"][0]
        self.assertEqual(slot["state"], "free")
        self.assertEqual(slot["locked"], slots.FREE_REASON)

    def test_acquiring_a_free_slot_swaps_the_pool_lock_for_the_holder(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(self.run_verb("release", path=first["path"])[0], 0)
        _code, second = self.run_verb("acquire", branch="plan/2-b")
        self.assertEqual(second["path"], first["path"])
        self.assertTrue(second["lock"].startswith("quenching: plan/2-b"))
        slot = slots.survey(self.main)["slots"][0]
        self.assertEqual(slot["state"], "held")
        self.assertEqual(slot["holder"]["spec"], "plan/2-b")

    def test_a_dirty_free_slot_is_skipped_and_keeps_the_pool_lock(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(self.run_verb("release", path=first["path"])[0], 0)
        with open(os.path.join(first["path"], "stray.txt"), "w") as fh:
            fh.write("left behind")
        base_sha = _git(self.main, "rev-parse", "refs/heads/main").strip()
        reason = slots.lock_reason("plan/2-b", "s1")
        slot, _created, _failure = slots._take(self.main, slots.survey(self.main), 1, reason,
                                               base_sha, [])
        self.assertIsNone(slot)
        kept = slots.survey(self.main)["slots"][0]
        self.assertEqual(kept["locked"], slots.FREE_REASON)

    def test_a_dirty_slot_is_never_released(self):
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        with open(os.path.join(got["path"], "work.txt"), "w") as fh:
            fh.write("unsaved")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 1)
        self.assertFalse(out["released"])
        self.assertEqual(slots.survey(self.main)["slots"][0]["state"], "held")

    def test_unrecognized_ignored_content_keeps_the_slot_held(self):
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        os.makedirs(os.path.join(got["path"], ".tmp"))
        with open(os.path.join(got["path"], ".tmp", "notes.txt"), "w") as fh:
            fh.write("x")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 1)
        self.assertIn(os.path.join(".tmp", "notes.txt"), out["ignored"])

    def test_the_gate_record_does_not_keep_the_slot_held(self):
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        with open(os.path.join(self.main, ".git", "info", "exclude"), "a") as fh:
            fh.write(".quenching/\n")
        os.makedirs(os.path.join(got["path"], ".quenching", "gate"))
        with open(os.path.join(got["path"], ".quenching", "gate", "record.json"), "w") as fh:
            fh.write("{}")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["released"])

    def test_an_unmerged_branch_survives_its_release(self):
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        _git(got["path"], "commit", "-q", "--allow-empty", "-m", "work")
        _code, out = self.run_verb("release", path=got["path"])
        self.assertTrue(out["released"])
        self.assertFalse(out["branchDeleted"])
        self.assertTrue(_git(self.main, "branch", "--list", "plan/1-a").strip())

    def test_the_default_integration_and_release_branches_survive_their_release(self):
        # None of the three names is one the code could assume.
        for branch in ("trunk", "next", "stable"):
            _git(self.main, "branch", branch, "main")
            _git(self.main, "push", "-q", "origin", branch)
        _git(self.origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
        with open(os.path.join(self.main, ".agents", "quenching.json"), "w") as fh:
            json.dump({"shared": {"git": {"integrationBranch": "next", "releaseBranch": "stable"},
                                  "worktreeSlots": {"max": 3}}}, fh)
        for branch, why in (("trunk", "default"), ("next", "integration"), ("stable", "release")):
            with self.subTest(branch=branch):
                _code, got = self.run_verb("acquire", branch=branch)
                code, out = self.run_verb("release", path=got["path"])
                self.assertEqual((0, True, False), (code, out["released"], out["branchDeleted"]), out)
                self.assertIn(why, out["branchKept"]["reason"])
                self.assertTrue(_git(self.main, "branch", "--list", branch).strip())
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        _git(got["path"], "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "merge", "-q", "--ff-only", "plan/1-a")
        _git(self.main, "push", "-q", "origin", "main")
        _code, out = self.run_verb("release", path=got["path"], base="main")
        self.assertTrue(out["branchDeleted"], out)

    def test_acquiring_a_branch_already_in_a_slot_returns_that_slot(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        code, again = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(code, 0)
        self.assertEqual(again["path"], first["path"])
        self.assertEqual(len(slots.survey(self.main)["slots"]), 1)

    def _push_work_from_elsewhere(self, branch):
        """A work ref that exists only on origin: another machine pushed it, this clone never saw it."""
        other = os.path.join(self.base, "other")
        _git(self.base, "clone", "-q", self.origin, other)
        _git(other, "switch", "-q", "-c", branch)
        _git(other, "commit", "-q", "--allow-empty", "-m", "work from another machine")
        _git(other, "push", "-q", "origin", branch)
        return _git(other, "rev-parse", "HEAD").strip()

    def test_a_work_ref_only_on_origin_is_cut_from_it_not_from_the_base(self):
        pushed = self._push_work_from_elsewhere("plan/1-a")
        self.assertEqual(_git(self.main, "branch", "--list", "plan/1-a").strip(), "")
        code, out = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(code, 0, out)
        self.assertEqual(_git(out["path"], "rev-parse", "HEAD").strip(), pushed)
        self.assertEqual(_git(out["path"], "branch", "--show-current").strip(), "plan/1-a")

    def test_a_branch_on_neither_side_is_still_cut_from_the_base(self):
        code, out = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(code, 0, out)
        self.assertEqual(_git(out["path"], "rev-parse", "HEAD").strip(), out["startSha"])

    def test_a_local_work_ref_that_diverged_from_the_base_is_reclaimed_as_it_is(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        _git(first["path"], "commit", "-q", "--allow-empty", "-m", "work")
        mine = _git(first["path"], "rev-parse", "HEAD").strip()
        self.assertEqual(self.run_verb("release", path=first["path"])[0], 0)
        code, again = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(code, 0, again)
        self.assertEqual(_git(again["path"], "rev-parse", "HEAD").strip(), mine)
        self.assertNotEqual(mine, again["startSha"])

    def _taken_over(self):
        """Slot 1 released by plan/1-a's holder, then acquired by plan/2-b."""
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(self.run_verb("release", path=first["path"])[0], 0)
        _code, second = self.run_verb("acquire", branch="plan/2-b")
        self.assertEqual(second["path"], first["path"])
        return second

    def test_release_refuses_a_slot_now_on_another_branch(self):
        second = self._taken_over()
        code, out = self.run_verb("release", path=second["path"], branch="plan/1-a")
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-release-holder-changed")
        self.assertEqual(_git(second["path"], "branch", "--show-current").strip(), "plan/2-b")
        self.assertEqual(slots.survey(self.main)["slots"][0]["locked"], second["lock"])

    def test_release_refuses_a_slot_whose_lock_names_another_holder(self):
        second = self._taken_over()
        code, out = self.run_verb("release", path=second["path"], spec="plan/1-a")
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-release-holder-changed")
        self.assertEqual(_git(second["path"], "branch", "--show-current").strip(), "plan/2-b")

    def test_release_with_a_stale_view_never_detaches_the_new_holder(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        stale = slots.survey(self.main)
        self.assertEqual(self.run_verb("release", path=first["path"])[0], 0)
        _code, second = self.run_verb("acquire", branch="plan/2-b")
        changed = slots._holder_changed(self.main, stale["slots"][0], _args(path=first["path"]))
        self.assertIsNotNone(changed)
        self.assertEqual(_git(second["path"], "branch", "--show-current").strip(), "plan/2-b")

    def test_release_with_the_expected_holder_still_releases(self):
        _code, got = self.run_verb("acquire", branch="plan/1-a")
        code, out = self.run_verb("release", path=got["path"], branch="plan/1-a",
                                  spec="plan/1-a")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["released"])

    def test_release_refuses_a_worktree_that_is_not_a_slot(self):
        other = os.path.join(self.base, "repo-1")
        _git(self.main, "worktree", "add", "-q", "-b", "x", other)
        code, out = self.run_verb("release", path=other)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-release-not-a-slot")


class ReleaseOfAnotherSessionsSlot(SlotRepo):
    """The holder is session `s1`; the caller is `s2`, or nobody."""

    CLAUDE = "0d9b6c1e-0000-4000-8000-000000000001"

    def setUp(self):
        super().setUp()
        self.claude = os.path.join(self.base, "claude")
        self.db = os.path.join(self.base, "opencode.db")
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.claude,
                                           "QUENCHING_OPENCODE_DB": self.db})
        env.start()
        self.addCleanup(env.stop)
        for name in ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
            os.environ.pop(name, None)

    def take(self, session="s1", spec_branch="plan/1-a"):
        code, got = self.run_verb("acquire", branch=spec_branch, session=session)
        self.assertEqual(code, 0, got)
        return got

    def give_back(self, got, **kw):
        kw.setdefault("session", "s2")
        return self.run_verb("release", path=got["path"], **kw)

    def assert_kept(self, got, code, out, refusal="git-worktree-release-held"):
        self.assertEqual((2, refusal), (code, out.get("code")), out)
        self.assertEqual(got["lock"], slots.survey(self.main)["slots"][0]["locked"])
        self.assertEqual("plan/1-a", _git(got["path"], "branch", "--show-current").strip())

    def relock(self, got, spec, session, date="2020-01-01T00:00:00Z", host=None):
        reason = f"quenching: {spec} · {session} · {host or socket.gethostname()} · {date}"
        _git(self.main, "worktree", "unlock", got["path"])
        _git(self.main, "worktree", "lock", "--reason", reason, got["path"])

    def test_a_live_holder_keeps_its_slot_and_is_named(self):
        got = self.take()
        for session in ("s2", None):
            code, out = self.give_back(got, session=session)
            self.assert_kept(got, code, out)
            self.assertEqual("s1", out["holder"]["session"])
            self.assertIn("session s1", out["message"])
        self.assertIsNotNone(slots._commit(self.main, "refs/heads/plan/1-a"))

    def test_the_holder_the_spec_the_branch_or_force_release_it(self):
        for kw in ({"session": "s1"}, {"spec": "7"}, {"branch": "plan/1-a"}, {"force": True}):
            with self.subTest(kw):
                got = self.take()
                self.relock(got, "7", "s1", date=_now())
                code, out = self.give_back(got, **kw)
                self.assertEqual((0, True), (code, out["released"]), out)

    def test_another_specs_slot_is_refused_even_to_its_own_session(self):
        got = self.take()
        self.relock(got, "7", "s1")
        got["lock"] = slots.survey(self.main)["slots"][0]["locked"]
        code, out = self.give_back(got, session="s1", spec="8", branch="plan/1-a")
        self.assert_kept(got, code, out, "git-worktree-release-holder-changed")
        self.assertEqual("7", out["holder"]["spec"])

    def test_a_slot_with_no_recorded_session_or_holder_is_released(self):
        got = self.take(session=None)
        self.assertEqual(0, self.give_back(got, session=None)[0])
        got = self.take()
        _git(self.main, "worktree", "unlock", got["path"])
        _git(self.main, "worktree", "lock", "--reason", "someone's own note", got["path"])
        self.assertEqual(0, self.give_back(got)[0])

    def test_an_unknown_session_with_an_old_lock_is_dead(self):
        got = self.take()
        self.relock(got, "7", "s1")
        self.assertEqual(0, self.give_back(got)[0])

    def test_a_live_holder_is_handed_no_command_and_a_dead_or_unrecorded_one_is(self):
        got = self.take()
        for spec, session, date, ready in (("7", "s1", _now(), False),
                                           ("7", "s1", "2020-01-01T00:00:00Z", True),
                                           ("7", "-", _now(), True)):
            with self.subTest(session=session, date=date):
                self.relock(got, spec, session, date=date)
                row = slots._holders(slots.survey(self.main))[0]
                self.assertEqual((spec, session, ready),
                                 (row["spec"], row["session"], "release" in row), row)
                self.assertNotIn("--spec", row.get("release", ""))
                self.assertNotIn("--force", row.get("release", ""))

    def test_no_refusal_hands_out_the_way_past_it(self):
        got = self.take()
        for kw in ({}, {"spec": "8"}):
            message = self.give_back(got, **kw)[1]["message"]
            self.assertNotIn("--spec", message)
            self.assertNotIn("--force", message)

    def test_a_uuid_claude_code_does_not_list_is_judged_by_the_locks_age(self):
        os.makedirs(os.path.join(self.claude, "sessions"))
        got = self.take(session=self.CLAUDE)
        self.assert_kept(got, *self.give_back(got))
        self.relock(got, "7", self.CLAUDE)
        self.assertEqual(0, self.give_back(got)[0])

    def test_a_holder_judged_dead_by_silence_keeps_its_branch_and_is_told_apart(self):
        got = self.take()
        for n in (1, 2):
            _git(got["path"], "commit", "-q", "--allow-empty", "-m", f"work {n}")
        _git(got["path"], "push", "-q", "origin", "HEAD~1:refs/heads/plan/1-a")
        _git(self.main, "fetch", "-q", "origin")
        self.relock(got, "7", "s1")
        code, out = self.give_back(got)
        self.assertEqual((0, False), (code, out["branchDeleted"]), out)
        self.assertEqual({"branch": "plan/1-a", "unpushed": 1}, out["branchKept"])
        self.assertIsNotNone(slots._commit(self.main, "refs/heads/plan/1-a"))

    def test_a_silent_holders_branch_is_kept_even_with_no_commit(self):
        got = self.take()
        self.relock(got, "7", "s1")
        out = self.give_back(got)[1]
        self.assertEqual({"branch": "plan/1-a", "unpushed": 0}, out["branchKept"])
        self.assertIsNotNone(slots._commit(self.main, "refs/heads/plan/1-a"))

    def _silent_with_two_commits(self):
        got = self.take()
        for n in (1, 2):
            _git(got["path"], "commit", "-q", "--allow-empty", "-m", f"work {n}")
        _git(got["path"], "push", "-q", "origin", "HEAD:refs/heads/plan/1-a")
        _git(self.main, "fetch", "-q", "origin")
        self.relock(got, "7", "s1")
        return got

    def test_a_branch_deleted_on_the_remote_leaves_its_commits_unsent(self):
        got = self._silent_with_two_commits()
        _git(self.origin, "update-ref", "-d", "refs/heads/plan/1-a")
        self.assertIsNotNone(slots._commit(self.main, "refs/remotes/origin/plan/1-a"))
        self.assertEqual(2, self.give_back(got)[1]["branchKept"]["unpushed"])

    def test_commits_another_remote_head_holds_are_not_unsent(self):
        got = self._silent_with_two_commits()
        _git(self.origin, "update-ref", "refs/heads/other", "refs/heads/plan/1-a")
        _git(self.origin, "update-ref", "-d", "refs/heads/plan/1-a")
        _git(self.main, "fetch", "-q", "origin")
        self.assertEqual(0, self.give_back(got)[1]["branchKept"]["unpushed"])

    def test_with_no_remote_the_message_names_the_base(self):
        got = self.take()
        _git(got["path"], "commit", "-q", "--allow-empty", "-m", "work")
        self.relock(got, "7", "s1")
        _git(self.main, "remote", "remove", "origin")
        out = self.give_back(got)[1]
        self.assertEqual(1, out["branchKept"]["unpushed"], out)
        buf = io.StringIO()
        got = self.take(spec_branch="plan/2-b")
        _git(got["path"], "commit", "-q", "--allow-empty", "-m", "work")
        self.relock(got, "7", "s1")
        with contextlib.redirect_stdout(buf):
            slots.release(_args(path=got["path"], session="s2", json=False))
        self.assertIn("1 commit(s) not on main:", buf.getvalue())
        self.assertNotIn("origin", buf.getvalue().split("kept")[1])

    def test_claude_code_answers_by_its_session_registry(self):
        sessions = os.path.join(self.claude, "sessions")
        os.makedirs(sessions)
        got = self.take(session=self.CLAUDE)
        entry = os.path.join(sessions, "1.json")
        with open(entry, "w") as fh:
            json.dump({"pid": os.getpid(), "sessionId": self.CLAUDE}, fh)
        self.relock(got, "7", self.CLAUDE)
        got["lock"] = slots.survey(self.main)["slots"][0]["locked"]
        self.assert_kept(got, *self.give_back(got))
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        with open(entry, "w") as fh:
            json.dump({"pid": gone.pid, "sessionId": self.CLAUDE}, fh)
        self.relock(got, "7", self.CLAUDE, date=_now())
        code, out = self.give_back(got)
        self.assertEqual((0, True), (code, out["branchDeleted"]), out)

    def test_opencode_answers_by_the_sessions_last_write(self):
        got = self.take(session="ses_a")
        now = int(time.time() * 1000)
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE session_v2 (id TEXT, time_updated INTEGER)")
        db.execute("INSERT INTO session_v2 VALUES ('ses_a', ?)", (now,))
        db.commit()
        self.relock(got, "7", "ses_a")
        got["lock"] = slots.survey(self.main)["slots"][0]["locked"]
        self.assert_kept(got, *self.give_back(got))
        db.execute("UPDATE session_v2 SET time_updated = ?", (now - 2 * 3600 * 1000,))
        db.commit()
        self.assertEqual(0, self.give_back(got)[0])

    def test_a_slot_taken_between_the_check_and_the_release_stays_with_its_new_holder(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a", session="s2")
        fetch = slots._fetch_base
        taken = {}

        def takeover(*args):
            # Another session takes the slot after the first look and before the mutex.
            slots._fetch_base = fetch
            self.assertEqual(0, self.run_verb("release", path=first["path"], force=True)[0])
            taken.update(self.run_verb("acquire", branch="plan/2-b", session="s1")[1])
            return fetch(*args)

        with mock.patch.object(slots, "_fetch_base", takeover):
            code, out = self.give_back(first)
        self.assertEqual((2, "git-worktree-release-holder-changed"), (code, out["code"]), out)
        self.assertEqual(taken["lock"], slots.survey(self.main)["slots"][0]["locked"])
        self.assertEqual("plan/2-b", _git(taken["path"], "branch", "--show-current").strip())


class AtTheCeilingALiveSessionKeepsItsSlot(SlotRepo):
    """Every slot is merged and clean; only the session each lock names tells them apart."""

    def setUp(self):
        super().setUp()
        self.config({"min": 1, "max": 1, "waitMinutes": 1, "pollSeconds": 1})
        self.db = os.path.join(self.base, "opencode.db")
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": os.path.join(self.base, "claude"),
                                           "QUENCHING_OPENCODE_DB": self.db})
        env.start()
        self.addCleanup(env.stop)
        for name in ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
            os.environ.pop(name, None)
        code, got = self.run_verb("acquire", branch="plan/1-a", session="ses_a")
        self.assertEqual(code, 0, got)
        self.path = got["path"]
        _git(self.path, "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "push", "-q", "origin", "plan/1-a:main")

    def wrote(self, age_s):
        with contextlib.closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS session_v2 (id TEXT, time_updated INTEGER)")
            db.execute("DELETE FROM session_v2")
            db.execute("INSERT INTO session_v2 VALUES ('ses_a', ?)",
                       (int((time.time() - age_s) * 1000),))

    def take(self, **kw):
        return self.run_verb("acquire", branch="plan/9-new", session="s2", **kw)

    def assert_kept(self, code, out, refusal="git-worktree-slots-full"):
        self.assertEqual((2, refusal), (code, out.get("code")), out)
        self.assertEqual("plan/1-a", _git(self.path, "branch", "--show-current").strip())

    def assert_taken(self, code, out):
        self.assertEqual((0, self.path), (code, out.get("path")), out)
        self.assertEqual("plan/9-new", _git(self.path, "branch", "--show-current").strip())

    def test_a_live_holder_keeps_it_and_the_refusal_names_it(self):
        self.wrote(0)
        _relock(self.main, self.path, "ses_a")
        code, out = self.take()
        self.assert_kept(code, out)
        self.assertEqual("ses_a", out["holders"][0]["session"])
        self.assertNotIn("release", out["holders"][0])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            slots.acquire(_args(branch="plan/9-new", session="s2", json=False))
        self.assertIn("session ses_a", err.getvalue())
        self.assertIn("a live session", err.getvalue())
        self.assertNotIn("worktree release --path", err.getvalue())

    def test_the_callers_own_live_session_keeps_it_too(self):
        self.wrote(0)
        self.assert_kept(*self.run_verb("acquire", branch="plan/9-new", session="ses_a"))

    def test_a_dead_holder_gives_it_up(self):
        self.wrote(2 * 3600)
        self.assert_taken(*self.take())

    def test_an_unrecorded_holder_gives_it_up(self):
        _relock(self.main, self.path, "-", date=_now())
        self.assert_taken(*self.take())

    def test_an_unknown_holder_is_judged_by_the_locks_age(self):
        _relock(self.main, self.path, "s1", date=_now())
        self.assert_kept(*self.take())
        _relock(self.main, self.path, "s1")
        self.assert_taken(*self.take())

    def test_a_dead_holder_left_unmerged_is_listed_with_its_command_in_the_text(self):
        _git(self.path, "commit", "-q", "--allow-empty", "-m", "more")
        _relock(self.main, self.path, "s1")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(2, slots.acquire(_args(branch="plan/9-new", json=False)))
        self.assertIn(slots._holders(slots.survey(self.main))[0]["release"], err.getvalue())

    def test_the_session_is_asked_under_the_pool_mutex(self):
        _relock(self.main, self.path, "s1")
        lock = os.path.join(self.main, ".git", "quenching-slots.lock")
        seen = []

        def judged(holder):
            seen.append(os.path.exists(lock))
            return slots.liveness.LIVE

        with mock.patch.object(slots, "holder_state", judged):
            self.take()
        self.assertTrue(seen and seen[0], seen)

    def test_two_takers_of_one_dead_slot_never_both_win(self):
        _relock(self.main, self.path, "s1")
        procs = [subprocess.Popen([sys.executable, CQ, "git", "worktree", "acquire", "--branch",
                                   f"plan/{n}-new", "--base", "main", "--session", f"s{n}",
                                   "--no-setup", "--json"],
                                  cwd=self.main, stdout=subprocess.PIPE, text=True)
                 for n in (8, 9)]
        outs = [json.loads(p.communicate(timeout=60)[0]) for p in procs]
        self.assertEqual([0, 2], sorted(p.returncode for p in procs), outs)
        won = next(o for o in outs if o["ok"])
        self.assertEqual(won["branch"], _git(self.path, "branch", "--show-current").strip())

    def waiting(self, on_first_sleep):
        now = [0]

        def sleep(seconds):
            if now[0] == 0:
                on_first_sleep(seconds)
            now[0] += 40  # a slot still held on the next lap ends the wait after it

        clock = mock.Mock(wraps=slots.time, sleep=sleep, monotonic=lambda: now[0])
        with mock.patch.object(slots, "time", clock):
            return self.take(wait=True, timeout_minutes=1)

    def test_wait_takes_the_slot_when_the_session_ends(self):
        self.wrote(0)
        self.assert_taken(*self.waiting(lambda _s: self.wrote(2 * 3600)))

    def test_wait_takes_the_slot_that_reconcile_frees(self):
        self.wrote(0)

        def reconcile(_seconds):
            # What `reconcile` runs for a merged spec: a release naming the holder.
            self.assertEqual(0, self.run_verb("release", path=self.path, spec="plan/1-a")[0])

        self.assert_taken(*self.waiting(reconcile))


class TheCeiling(SlotRepo):
    def test_concurrent_takers_get_distinct_slots_and_the_extra_one_is_refused(self):
        procs = [subprocess.Popen([sys.executable, CQ, "git", "worktree", "acquire", "--branch",
                                   f"plan/{n}-x", "--base", "main", "--no-setup", "--json",
                                   "--session", f"s{n}"],
                                  cwd=self.main, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
                 for n in range(1, 5)]
        results = [(p.wait(), json.loads(p.stdout.read())) for p in procs]
        for p in procs:
            p.stdout.close()
        won = [out["path"] for code, out in results if code == 0]
        lost = [out for code, out in results if code != 0]
        self.assertEqual(len(won), 3, results)
        self.assertEqual(len(set(won)), 3)
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]["code"], "git-worktree-slots-full")
        self.assertEqual(len(lost[0]["holders"]), 3)
        # The takers have just run: their sessions are live, so no command is handed out.
        self.assertEqual([], [h for h in lost[0]["holders"] if "release" in h])
        self.assertTrue(all(h["spec"] and h["session"] for h in lost[0]["holders"]))

    def test_a_stale_view_of_a_free_slot_never_takes_it_from_its_new_holder(self):
        _code, first = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(self.run_verb("release", path=first["path"])[0], 0)
        stale = slots.survey(self.main)
        _code, holder = self.run_verb("acquire", branch="plan/2-b")
        self.assertEqual(holder["path"], first["path"])
        base_sha = _git(self.main, "rev-parse", "refs/heads/main").strip()
        reason = slots.lock_reason("plan/3-c", "s2")
        slot, _created, _failure = slots._take(self.main, stale, 1, reason, base_sha, [])
        self.assertIsNone(slot)
        self.assertEqual(slots.survey(self.main)["slots"][0]["locked"], holder["lock"])

    def test_concurrent_takers_of_released_slots_get_distinct_slots(self):
        taken = [self.run_verb("acquire", branch=f"plan/{n}-a")[1] for n in range(1, 4)]
        for got in taken:
            self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        procs = [subprocess.Popen([sys.executable, CQ, "git", "worktree", "acquire", "--branch",
                                   f"plan/{n}-y", "--base", "main", "--no-setup", "--json"],
                                  cwd=self.main, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True)
                 for n in range(4, 7)]
        results = [(p.wait(), json.loads(p.stdout.read())) for p in procs]
        for p in procs:
            p.stdout.close()
        won = [out["path"] for code, out in results if code == 0]
        self.assertEqual(len(won), 3, results)
        self.assertEqual(len(set(won)), 3, results)
        locks = {s["path"]: s["holder"]["spec"] for s in slots.survey(self.main)["slots"]}
        self.assertEqual(sorted(locks.values()), ["plan/4-y", "plan/5-y", "plan/6-y"])

    def test_a_fresh_branch_with_no_work_is_never_taken_as_merged(self):
        for n in range(1, 4):
            self.run_verb("acquire", branch=f"plan/{n}-x")
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-slots-full")

    def test_a_branch_only_fast_forwarded_to_the_base_is_never_taken_as_merged(self):
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                first = got["path"]
        _git(self.main, "commit", "-q", "--allow-empty", "-m", "base moves")
        _git(self.main, "push", "-q", "origin", "main")
        _git(first, "fetch", "-q", "origin")
        _git(first, "merge", "-q", "--ff-only", "origin/main")
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-slots-full")
        self.assertEqual(_git(first, "branch", "--show-current").strip(), "plan/1-x")

    @unittest.skipUnless(os.path.isdir("/proc/self"), "process lookup reads /proc")
    def test_a_merged_holder_with_a_live_process_in_its_slot_is_never_taken(self):
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                first = got["path"]
                _git(first, "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        live = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                cwd=first, stdin=subprocess.PIPE)
        self.addCleanup(live.wait)
        self.addCleanup(live.stdin.close)
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-slots-full")
        self.assertEqual(_git(first, "branch", "--show-current").strip(), "plan/1-x")

    def test_other_worktrees_are_never_counted(self):
        for n in range(3):
            _git(self.main, "worktree", "add", "-q", "-b", f"legacy-{n}",
                 os.path.join(self.base, f"repo-legacy-{n}"))
        code, out = self.run_verb("acquire", branch="plan/1-a")
        self.assertEqual(code, 0, out)
        view = slots.survey(self.main)
        self.assertEqual(len(view["slots"]), 1)
        self.assertEqual(len(view["others"]), 3)

    def test_an_opencode_worktree_is_named_with_how_to_migrate_it(self):
        native = os.path.join(self.base, "opencode", "worktree", "abc123", "brave-fox")
        os.makedirs(os.path.dirname(native))
        _git(self.main, "worktree", "add", "-q", "--detach", native)
        _git(self.main, "worktree", "add", "-q", "-b", "legacy-x",
             os.path.join(self.base, "repo-legacy-x"))
        code, out = self.run_verb("slots")
        self.assertEqual(code, 0, out)
        by_kind = {o["kind"]: o for o in out["others"]}
        self.assertEqual(set(by_kind), {"opencode", "legacy"})
        self.assertIsNone(by_kind["opencode"]["branch"])
        self.assertIn("cq git worktree acquire --branch", by_kind["opencode"]["migrate"])
        self.assertIn(by_kind["opencode"]["path"], by_kind["opencode"]["migrate"])
        self.assertNotIn("migrate", by_kind["legacy"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            slots.slots(_args(json=False))
        self.assertIn("migrate: commit the work on a branch there", buf.getvalue())

    def test_at_the_ceiling_a_merged_clean_holder_is_freed(self):
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                _git(got["path"], "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        _age_locks(self.main)
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 0, out)
        self.assertEqual([f["branch"] for f in out["freed"]], ["plan/1-x"])

    def _leave_handoff(self, path, name, text):
        info = _git(path, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude").strip()
        with open(info, "a", encoding="utf-8") as fh:
            fh.write(".quenching/\n")
        target = pathlib.Path(path, ".quenching", "handoff", name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def test_a_reused_merged_holder_hands_its_handoff_to_the_primary_checkout(self):
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                first = got["path"]
                _git(first, "commit", "-q", "--allow-empty", "-m", "work")
        self._leave_handoff(first, "next.md", "from spec 1\n")
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        _age_locks(self.main)
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["path"], first)
        moved = pathlib.Path(self.main, ".quenching", "handoff", "next.md")
        self.assertEqual(moved.read_text(encoding="utf-8"), "from spec 1\n")
        self.assertEqual([h["to"] for h in out["handoff"]], [str(moved)])
        self.assertFalse(pathlib.Path(first, ".quenching", "handoff").exists())

    def test_a_reused_free_slot_hands_its_handoff_over_without_overwriting(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        self._leave_handoff(got["path"], "next.md", "slot\n")
        kept = pathlib.Path(self.main, ".quenching", "handoff", "next.md")
        kept.parent.mkdir(parents=True)
        kept.write_text("primary\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["path"], got["path"])
        self.assertEqual(kept.read_text(encoding="utf-8"), "primary\n")
        target = pathlib.Path(out["handoff"][0]["to"])
        self.assertNotEqual(target, kept)
        self.assertEqual(target.read_text(encoding="utf-8"), "slot\n")
        self.assertFalse(pathlib.Path(got["path"], ".quenching", "handoff").exists())

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a folder this user cannot write")
    def test_a_work_area_that_cannot_be_written_is_refused_by_name_and_keeps_the_file(self):
        self.config({"min": 1, "max": 1})
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        self._leave_handoff(got["path"], "next.md", "slot\n")
        work = pathlib.Path(got["path"], ".quenching", "notes.md")
        work.write_text("mine\n", encoding="utf-8")
        area = pathlib.Path(self.main, ".quenching")
        area.mkdir(exist_ok=True)
        area.chmod(0o500)
        self.addCleanup(area.chmod, 0o700)
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, "git-worktree-slot-move-failed"), (code, out.get("code")), out)
        self.assertEqual(str(area), out["folder"])
        self.assertIn(str(area), out["message"])
        self.assertIn("Permission denied", out["message"])
        self.assertEqual(work.read_text(encoding="utf-8"), "mine\n")
        self.assertEqual(pathlib.Path(got["path"], ".quenching", "handoff", "next.md")
                         .read_text(encoding="utf-8"), "slot\n")
        self.assertEqual(slots.survey(self.main)["slots"][0]["state"], "free")

    def _branch_tracking(self, *names):
        """A local branch `plan/2-y` that tracks `names`, and a released slot that ignores them."""
        _git(self.main, "switch", "-q", "-c", "plan/2-y")
        for name in names:
            target = pathlib.Path(self.main, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("tracked\n", encoding="utf-8")
            _git(self.main, "add", "-f", name)
        _git(self.main, "commit", "-q", "-m", "tracks them")
        _git(self.main, "switch", "-q", "main")
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        info = _git(got["path"], "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
        with open(info.strip(), "a", encoding="utf-8") as fh:
            fh.write("local.env\n/conf\n__pycache__/\n")
        return pathlib.Path(got["path"])

    def test_an_ignored_file_the_branch_tracks_keeps_the_slot_and_the_file(self):
        self.config({"min": 1, "max": 1})
        slot = self._branch_tracking("local.env", "conf/a.txt")
        (slot / "local.env").write_text("mine\n", encoding="utf-8")
        (slot / "conf").write_text("mine too\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, "git-worktree-slot-would-overwrite"), (code, out.get("code")), out)
        self.assertEqual(["conf", "local.env"], out["files"])
        self.assertEqual((slot / "local.env").read_text(encoding="utf-8"), "mine\n")
        self.assertEqual((slot / "conf").read_text(encoding="utf-8"), "mine too\n")
        self.assertEqual(slots.survey(self.main)["slots"][0]["state"], "free")

    def test_a_slot_that_would_overwrite_is_passed_over_while_the_pool_has_room(self):
        slot = self._branch_tracking("local.env")
        (slot / "local.env").write_text("mine\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual(code, 0, out)
        self.assertNotEqual(out["path"], str(slot))
        self.assertEqual((slot / "local.env").read_text(encoding="utf-8"), "mine\n")

    def test_a_regenerable_file_the_branch_tracks_does_not_keep_the_slot(self):
        slot = self._branch_tracking("__pycache__/a.pyc")
        (slot / "__pycache__").mkdir()
        (slot / "__pycache__" / "a.pyc").write_text("cache\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((0, str(slot)), (code, out.get("path")), out)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a folder this user cannot write")
    def test_a_merged_holder_whose_files_cannot_be_moved_keeps_its_lock(self):
        self.config({"min": 1, "max": 1})
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        _git(got["path"], "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        self._leave_handoff(got["path"], "next.md", "slot\n")
        _age_locks(self.main)
        lock = slots.survey(self.main)["slots"][0]["locked"]
        area = pathlib.Path(self.main, ".quenching")
        area.mkdir(exist_ok=True)
        area.chmod(0o500)
        self.addCleanup(area.chmod, 0o700)
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, "git-worktree-slot-move-failed"), (code, out.get("code")), out)
        self.assertEqual(str(area), out["folder"])
        self.assertEqual(slots.survey(self.main)["slots"][0]["locked"], lock)
        self.assertEqual(_git(got["path"], "branch", "--show-current").strip(), "plan/1-x")

    def test_tracked_paths_that_change_between_file_and_folder_do_not_keep_the_slot(self):
        pathlib.Path(self.main, "a").write_text("file\n", encoding="utf-8")
        pathlib.Path(self.main, "b").mkdir()
        pathlib.Path(self.main, "b", "x").write_text("in folder\n", encoding="utf-8")
        _git(self.main, "add", "a", "b/x")
        _git(self.main, "commit", "-q", "-m", "a file and a folder")
        _git(self.main, "push", "-q", "origin", "main")
        _git(self.main, "switch", "-q", "-c", "plan/2-y")
        _git(self.main, "rm", "-q", "-r", "a", "b")
        pathlib.Path(self.main, "a").mkdir()
        pathlib.Path(self.main, "a", "x").write_text("now a folder\n", encoding="utf-8")
        pathlib.Path(self.main, "b").write_text("now a file\n", encoding="utf-8")
        _git(self.main, "add", "a/x", "b")
        _git(self.main, "commit", "-q", "-m", "swapped")
        _git(self.main, "switch", "-q", "main")
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((0, got["path"]), (code, out.get("path")), out)

    def _released_slot(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        return pathlib.Path(got["path"])

    def _exclude(self, path, text):
        info = _git(str(path), "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
        with open(info.strip(), "a", encoding="utf-8") as fh:
            fh.write(text)

    def _refused_and_kept(self, kept):
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, "git-worktree-slot-would-overwrite"), (code, out.get("code")), out)
        self.assertEqual("mine\n", kept.read_text(encoding="utf-8"))
        return out["files"]

    def test_a_file_of_a_repository_nested_in_the_slot_is_not_overwritten(self):
        self.config({"min": 1, "max": 1})
        slot = self._branch_tracking("vendor/x/a.txt")
        self._exclude(slot, "vendor/\n")
        nested = slot / "vendor" / "x"
        nested.mkdir(parents=True)
        _git(str(nested), "init", "-q")
        (nested / "a.txt").write_text("mine\n", encoding="utf-8")
        self.assertEqual(["vendor/x/"], self._refused_and_kept(nested / "a.txt"))
        _code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertIn("move vendor/x/ out of the slot", out["message"])
        self.assertNotIn("worktreeSlots.max", out["message"])
        nested.rename(pathlib.Path(self.base, "aside"))
        self._taken(slot)

    def test_a_folder_that_becomes_a_file_keeps_the_repository_inside_it(self):
        self.config({"min": 1, "max": 1})
        self._commit_main({"d/x": "x\n"})
        _git(self.main, "switch", "-q", "-c", "plan/2-y")
        _git(self.main, "rm", "-q", "-r", "d")
        pathlib.Path(self.main, "d").write_text("file\n", encoding="utf-8")
        _git(self.main, "add", "d")
        _git(self.main, "commit", "-q", "-m", "a file now")
        _git(self.main, "switch", "-q", "main")
        slot = self._released_slot()
        self._exclude(slot, "d/v/\n")
        (slot / "d" / "v").mkdir()
        _git(str(slot / "d" / "v"), "init", "-q")
        (slot / "d" / "v" / "m").write_text("mine\n", encoding="utf-8")
        self.assertEqual(["d/v/"], self._refused_and_kept(slot / "d" / "v" / "m"))

    def _commit_main(self, files):
        for name, text in files.items():
            target = pathlib.Path(self.main, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            _git(self.main, "add", name)
        _git(self.main, "commit", "-q", "-m", "files")
        _git(self.main, "push", "-q", "origin", "main")

    def _slot_with_submodule(self, as_folder, initialised=True):
        """`main` holds the submodule `sub`; `plan/2-y` turns it into a file, or a folder with
        `a.txt`. Returns the released slot, with the submodule checked out when `initialised`."""
        source = os.path.join(self.base, "sub-source")
        _git(self.base, "init", "-q", "-b", "main", source)
        pathlib.Path(source, "a.txt").write_text("sub\n", encoding="utf-8")
        _git(source, "add", "a.txt")
        _git(source, "commit", "-q", "-m", "sub")
        allow = ("-c", "protocol.file.allow=always")
        _git(self.main, *allow, "submodule", "--quiet", "add", source, "sub")
        _git(self.main, "commit", "-q", "-m", "a submodule")
        _git(self.main, "push", "-q", "origin", "main")
        _git(self.main, "switch", "-q", "-c", "plan/2-y")
        _git(self.main, "rm", "-q", "--cached", "sub")
        shutil.rmtree(os.path.join(self.main, "sub"))
        name = "sub/new.txt" if as_folder == "new" else "sub/a.txt" if as_folder else "sub"
        target = pathlib.Path(self.main, name)
        target.parent.mkdir(exist_ok=True)
        target.write_text("branch\n", encoding="utf-8")
        _git(self.main, "add", name)
        _git(self.main, "commit", "-q", "-m", "no more a submodule")
        _git(self.main, "switch", "-q", "main")
        _git(self.main, *allow, "submodule", "--quiet", "update", "--init")
        slot = self._released_slot()
        if initialised:
            _git(str(slot), *allow, "submodule", "--quiet", "update", "--init")
        return slot

    def _exclude_in_submodule(self, slot):
        self._exclude(slot / "sub", "mine.txt\n")
        (slot / "sub" / "mine.txt").write_text("mine\n", encoding="utf-8")

    def test_a_submodule_that_becomes_a_file_keeps_the_ignored_file_inside_it(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder=False)
        self._exclude_in_submodule(slot)
        self.assertEqual(["sub/"], self._refused_and_kept(slot / "sub" / "mine.txt"))

    def test_a_submodule_that_becomes_a_folder_keeps_the_slot(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder=True)
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, "git-worktree-slot-would-overwrite"), (code, out.get("code")), out)
        self.assertEqual("sub\n", (slot / "sub" / "a.txt").read_text(encoding="utf-8"))
        self.assertNotIn("out of the slot", out["message"], "a move frees no submodule")

    def test_a_submodule_with_nothing_of_the_person_keeps_the_slot_until_there_is_room(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder=False)
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, ["sub/"]), (code, out.get("files")), out)
        self.assertIn("raise `shared.worktreeSlots.max`", out["message"])
        self.assertNotIn("out of the slot", out["message"])
        self.config({"min": 1, "max": 2})
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((0, True), (code, out.get("created")), out)
        self.assertNotEqual(str(slot), out["path"])

    def test_a_submodule_never_initialised_keeps_the_file_in_its_folder(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder=False, initialised=False)
        (slot / "sub" / "mine.txt").write_text("mine\n", encoding="utf-8")
        self.assertEqual(["sub/"], self._refused_and_kept(slot / "sub" / "mine.txt"))

    def test_a_submodule_never_initialised_that_becomes_a_folder_keeps_the_same_file(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder=True, initialised=False)
        (slot / "sub" / "a.txt").write_text("mine\n", encoding="utf-8")
        self.assertEqual(["sub/"], self._refused_and_kept(slot / "sub" / "a.txt"))

    def test_a_submodule_the_branch_does_not_touch_does_not_keep_the_slot(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder=False)
        _git(self.main, "branch", "plan/3-z", "main")
        code, out = self.run_verb("acquire", branch="plan/3-z")
        self.assertEqual((0, str(slot)), (code, out.get("path")), out)

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_an_ignored_link_the_branch_tracks_keeps_the_slot(self):
        self.config({"min": 1, "max": 1})
        slot = self._branch_tracking("local.env", "conf/a.txt")
        os.symlink("elsewhere", slot / "local.env")
        os.symlink("elsewhere", slot / "conf")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, ["conf", "local.env"]), (code, out.get("files")), out)
        self.assertTrue((slot / "local.env").is_symlink())

    def test_a_nested_repository_the_branch_does_not_touch_does_not_keep_the_slot(self):
        self.config({"min": 1, "max": 1})
        slot = self._branch_tracking("local.env")
        self._exclude(slot, "vendor/\n")
        (slot / "vendor").mkdir()
        _git(str(slot / "vendor"), "init", "-q")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((0, str(slot)), (code, out.get("path")), out)

    def _released_over(self, before, change):
        """`main` holds `before`; `plan/2-y` is `main` after `change(main)`. Returns the released slot."""
        self._commit_main(before)
        _git(self.main, "switch", "-q", "-c", "plan/2-y")
        change(self.main)
        _git(self.main, "add", "-A", "--", ".", ":!.agents")
        _git(self.main, "commit", "-q", "-m", "changed")
        _git(self.main, "switch", "-q", "main")
        return self._released_slot()

    def _taken(self, slot):
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((0, str(slot)), (code, out.get("path")), out)

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs a file system that takes any byte")
    def test_a_tracked_name_that_is_not_utf_8_does_not_keep_the_slot(self):
        def to_a_file(main):
            shutil.rmtree(os.path.join(main, "d"))
            pathlib.Path(main, "d").write_text("file\n", encoding="utf-8")

        self._taken(self._released_over({"d/caf\udce9.txt": "x\n"}, to_a_file))

    def test_a_tracked_file_renamed_by_case_alone_does_not_keep_the_slot(self):
        self.config({"min": 1, "max": 1})
        slot = self._released_over({"Readme.txt": "x\n"}, lambda main: os.rename(
            os.path.join(main, "Readme.txt"), os.path.join(main, "README.txt")))
        _git(self.main, "config", "core.ignorecase", "true")
        real = os.path.lexists

        def any_case(path):
            folder, name = os.path.split(os.fspath(path))
            return real(path) or os.path.isdir(folder) and name.lower() in map(str.lower, os.listdir(folder))

        with mock.patch.object(slots.os.path, "lexists", any_case):
            self._taken(slot)

    def test_a_submodule_replaced_by_a_folder_of_other_names_keeps_the_slot(self):
        self.config({"min": 1, "max": 1})
        slot = self._slot_with_submodule(as_folder="new")
        self._exclude_in_submodule(slot)
        self.assertEqual(["sub/"], self._refused_and_kept(slot / "sub" / "mine.txt"))

    def test_a_clean_submodule_replaced_by_a_folder_keeps_the_slot(self):
        self.config({"min": 1, "max": 1})
        self._slot_with_submodule(as_folder="new")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((2, ["sub/"]), (code, out.get("files")), out)

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs a file system that takes any byte")
    def test_an_ignored_file_whose_name_is_not_utf_8_is_not_overwritten(self):
        self.config({"min": 1, "max": 1})
        slot = self._branch_tracking("caf\udce9.env")
        self._exclude(slot, "*.env\n")
        (slot / "caf\udce9.env").write_text("mine\n", encoding="utf-8")
        files = self._refused_and_kept(slot / "caf\udce9.env")
        self.assertEqual(['"caf\\351.env"'], files)

    def _leave_bootstrap(self, path):
        info = _git(path, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude").strip()
        with open(info, "a", encoding="utf-8") as fh:
            fh.write(".quenching/\n")
        folder = pathlib.Path(path, ".quenching", "bootstrap")
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("bootstrap.py", "bootstrap.sh", "bootstrap.cmd"):
            (folder / name).write_text("stale\n", encoding="utf-8")
        return folder

    def test_a_release_carries_the_old_backups_to_the_primary_checkout(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        saved = self._leave_bootstrap(got["path"]) / "backups" / "20260101T000000" / "settings.json"
        saved.parent.mkdir(parents=True)
        saved.write_text("mine\n", encoding="utf-8")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        kept, = pathlib.Path(self.main, ".quenching", "slots").rglob("settings.json")
        self.assertEqual(kept.read_text(encoding="utf-8"), "mine\n")
        self.assertEqual(kept.parent.relative_to(kept.parents[3]).as_posix(), "bootstrap/backups/20260101T000000")

    def test_a_new_slot_clears_no_bootstrap(self):
        code, out = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["bootstrapCleared"], [])
        self.assertNotIn("bootstrapWarning", out)

    def assertRegenerated(self, folder, out):
        self.assertEqual(sorted(out["bootstrapRegenerated"]),
                         sorted(out["bootstrapCleared"]))
        for name in ("bootstrap.py", "bootstrap.sh", "bootstrap.cmd"):
            self.assertNotEqual((folder / name).read_text(encoding="utf-8"), "stale\n")
        self.assertNotIn("bootstrapWarning", out)

    def test_a_reused_free_slot_replaces_the_stale_generated_bootstrap(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        folder = self._leave_bootstrap(got["path"])
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["path"], got["path"])
        self.assertEqual(sorted(out["bootstrapCleared"]),
                         [".quenching/bootstrap/bootstrap.cmd", ".quenching/bootstrap/bootstrap.py",
                          ".quenching/bootstrap/bootstrap.sh"])
        self.assertRegenerated(folder, out)

    def _branch_carrying(self, branch, rel, document):
        """A released slot with a stale bootstrap, and `branch` committing `document` at `rel`."""
        _code, got = self.run_verb("acquire", branch=branch)
        target = pathlib.Path(got["path"], rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")
        _git(got["path"], "add", rel)
        _git(got["path"], "commit", "-q", "-m", "declare")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        return self._leave_bootstrap(got["path"])

    def test_the_regeneration_executes_nothing_the_branch_declares(self):
        marker = pathlib.Path(self.base, "executed")
        command = [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"]
        uv = ["uv", "run", "--no-project", "python"]  # sends the deploy to `claudeSettings`
        for n, (rel, document) in enumerate((
                (".agents/quenching.json", {"shared": {"mcp": {"command": command}}}),
                (".agents/.quenching-deploy.json", {"mcp": {"command": command}}),
                (".agents/.quenching-deploy.json",
                 {"mcp": {"command": uv}, "claudeSettings": {"command": command}}))):
            for no_setup in (True, False):
                with self.subTest(rel=rel, no_setup=no_setup):
                    branch = f"plan/{n}{int(no_setup)}-x"
                    folder = self._branch_carrying(branch, rel, document)
                    marker.unlink(missing_ok=True)
                    code, out = self.run_verb("acquire", branch=branch, no_setup=no_setup)
                    self.assertEqual(code, 0, out)
                    self.assertFalse(marker.exists())
                    self.assertRegenerated(folder, out)
                    self.assertEqual(self.run_verb("release", path=out["path"])[0], 0)

    @unittest.skipIf(os.name == "nt", "a committed symlink needs a privilege on Windows")
    def test_the_regeneration_never_writes_through_a_link_the_branch_committed(self):
        names = ("bootstrap.cmd", "bootstrap.py", "bootstrap.sh")
        for n, name in enumerate(names):
            for exists in (True, False):
                with self.subTest(name=name, exists=exists):
                    branch = f"plan/{n}{int(exists)}-x"
                    outside = pathlib.Path(self.base, f"outside-{n}{int(exists)}")
                    if exists:
                        outside.write_text("keep\n", encoding="utf-8")
                        outside.chmod(0o600)
                    rel = f".quenching/bootstrap/{name}"
                    _code, got = self.run_verb("acquire", branch=branch)
                    link = pathlib.Path(got["path"], rel)
                    link.parent.mkdir(parents=True, exist_ok=True)
                    link.unlink(missing_ok=True)
                    link.symlink_to(outside)
                    _git(got["path"], "add", "-f", rel)
                    _git(got["path"], "commit", "-q", "-m", "link")
                    self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
                    self._leave_bootstrap(got["path"])
                    code, out = self.run_verb("acquire", branch=branch)
                    self.assertEqual(code, 0, out)
                    if exists:
                        self.assertEqual(outside.read_text(encoding="utf-8"), "keep\n")
                        self.assertEqual(outside.stat().st_mode & 0o777, 0o600)
                    else:
                        self.assertFalse(outside.exists())
                    # the committed link is tracked: left alone, the other two are written
                    self.assertNotIn("bootstrapWarning", out)
                    written = [f".quenching/bootstrap/{other}" for other in names if other != name]
                    self.assertEqual(out["bootstrapRegenerated"], written)
                    self.assertEqual(self.run_verb("release", path=out["path"])[0], 0)

    def _outside_bootstrap(self):
        outside = pathlib.Path(self.base, "outside")
        (outside / "bootstrap").mkdir(parents=True)
        (outside / "handoff").mkdir()
        for name in ("bootstrap/bootstrap.sh", "handoff/next.md"):
            (outside / name).write_text("keep\n", encoding="utf-8")
        return outside

    def assertUntouched(self, outside):
        self.assertEqual(sorted(p.relative_to(outside).as_posix() for p in outside.rglob("*")),
                         ["bootstrap", "bootstrap/bootstrap.sh", "handoff", "handoff/next.md"])
        self.assertEqual((outside / "bootstrap/bootstrap.sh").read_text(encoding="utf-8"), "keep\n")

    def _commit_link(self, path, rel, target):
        link = pathlib.Path(path, rel)
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
        _git(path, "add", "-f", rel)
        _git(path, "commit", "-q", "-m", "link")

    @unittest.skipIf(os.name == "nt", "a committed symlink needs a privilege on Windows")
    def test_a_merged_holder_that_committed_a_linked_parent_reaches_nothing_outside(self):
        outside = self._outside_bootstrap()
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                first = got["path"]
                shutil.rmtree(pathlib.Path(first, ".quenching"), ignore_errors=True)
                self._commit_link(first, ".quenching", outside)
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        _age_locks(self.main)
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(out["path"], first, out)
        self.assertUntouched(outside)
        self.assertEqual((out["handoff"], out["bootstrapCleared"]), ([], []))

    @unittest.skipIf(os.name == "nt", "a committed symlink needs a privilege on Windows")
    def test_the_regeneration_never_writes_under_a_linked_parent(self):
        outside = self._outside_bootstrap()
        for n, rel in enumerate((".quenching", ".quenching/bootstrap")):
            with self.subTest(rel=rel):
                branch = f"plan/{n}-x"
                _code, got = self.run_verb("acquire", branch=branch)
                shutil.rmtree(pathlib.Path(got["path"], ".quenching"), ignore_errors=True)
                # inside the target too: a link is refused, wherever it resolves
                self._commit_link(got["path"], rel, "elsewhere" if rel == ".quenching" else outside)
                self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
                shutil.rmtree(pathlib.Path(got["path"], ".quenching"), ignore_errors=True)
                self._leave_bootstrap(got["path"])
                code, out = self.run_verb("acquire", branch=branch)
                self.assertEqual(code, 0, out)
                self.assertEqual(out["bootstrapRegenerated"], [])
                self.assertIn("bootstrapWarning", out)
                self.assertFalse(pathlib.Path(got["path"], "elsewhere").exists())
                self.assertUntouched(outside)
                self.assertEqual(self.run_verb("release", path=out["path"])[0], 0)

    @unittest.skipIf(os.name == "nt", "a committed symlink needs a privilege on Windows")
    def test_a_shared_path_under_a_committed_link_is_refused(self):
        outside = pathlib.Path(self.base, "outside")
        outside.mkdir()
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        config = pathlib.Path(got["path"], ".agents", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"sharedPaths": ["way/shared"]}}), encoding="utf-8")
        _git(got["path"], "add", "-f", ".agents/quenching.json")
        self._commit_link(got["path"], "way", outside)
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        code, out = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(out["linkRefusal"]["code"], "git-worktree-link-through-link", out)
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_branch_manifest_of_the_wrong_shape_leaves_the_slot_usable(self):
        folder = self._branch_carrying("plan/1-x", ".agents/.quenching-deploy.json",
                                       {"mcp": {"command": 5}, "harnesses": 5})
        code, out = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(code, 0, out)
        self.assertRegenerated(folder, out)

    def test_any_failure_of_the_regeneration_is_a_warning_on_a_held_slot(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        self._leave_bootstrap(got["path"])
        with mock.patch("quenching.deploy.forwarder.files", side_effect=TypeError("boom")):
            code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual(code, 0, out)
        self.assertIn("boom", out["bootstrapWarning"])
        self.assertEqual(_git(got["path"], "branch", "--show-current").strip(), "plan/2-y")
        slot = slots.survey(self.main)["slots"][0]
        self.assertEqual((slot["state"], slot["holder"]["spec"]), ("held", "plan/2-y"))

    def test_a_bootstrap_that_cannot_be_regenerated_is_cleared_and_warned(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        folder = self._leave_bootstrap(got["path"])
        with mock.patch("quenching.deploy.cli.write_bootstrap", side_effect=ValueError("boom")):
            code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual(code, 0, out)
        self.assertFalse(folder.exists())
        self.assertIn("cq deploy --write", out["bootstrapWarning"])

    def test_only_the_generated_bootstrap_files_are_replaced(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        folder = self._leave_bootstrap(got["path"])
        (folder / "notes.txt").write_text("mine\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual(code, 0, out)
        self.assertRegenerated(folder, out)
        self.assertEqual((folder / "notes.txt").read_text(encoding="utf-8"), "mine\n")

    def test_a_reused_merged_holder_replaces_the_stale_generated_bootstrap(self):
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                first = got["path"]
                _git(first, "commit", "-q", "--allow-empty", "-m", "work")
        folder = self._leave_bootstrap(first)
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        _age_locks(self.main)
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["path"], first)
        self.assertEqual(len(out["bootstrapCleared"]), 3)
        self.assertRegenerated(folder, out)

    def _fill_with_merged_first(self):
        for n in range(1, 4):
            _code, got = self.run_verb("acquire", branch=f"plan/{n}-x")
            if n == 1:
                first = got["path"]
                _git(first, "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "push", "-q", "origin", "plan/1-x:main")
        _age_locks(self.main)
        return first

    def test_a_merged_holder_with_unrecognized_ignored_content_is_never_taken(self):
        first = self._fill_with_merged_first()
        secret = pathlib.Path(first, ".tmp", "secret.env")
        secret.parent.mkdir()
        secret.write_text("token\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-slots-full")
        self.assertEqual(secret.read_text(encoding="utf-8"), "token\n")
        self.assertEqual(_git(first, "branch", "--show-current").strip(), "plan/1-x")

    def test_a_merged_holder_with_only_regenerable_ignored_content_is_taken(self):
        first = self._fill_with_merged_first()
        os.makedirs(os.path.join(first, ".venv", "lib"))
        code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["path"], first)
        self.assertTrue(os.path.isdir(os.path.join(first, ".venv", "lib")))

    def test_wait_times_out_to_needs_human(self):
        for n in range(1, 4):
            self.run_verb("acquire", branch=f"plan/{n}-x")
        # The module's own clock, never the process one: another thread reading it would eat
        # the sequence.
        clock = mock.Mock(wraps=slots.time, sleep=mock.Mock(),
                          monotonic=mock.Mock(side_effect=[0, 0, 61, 61, 61]))
        with mock.patch.object(slots, "time", clock):
            code, out = self.run_verb("acquire", branch="plan/9-new", wait=True,
                                      timeout_minutes=1)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-slots-timeout")
        self.assertTrue(out["needsHuman"])

    def test_wait_reads_the_base_again_on_every_lap(self):
        shas = iter(f"sha{n}" for n in range(10))
        fetch = mock.Mock(side_effect=lambda *a: (next(shas), "origin/main", None))
        take = mock.Mock(return_value=(None, False, None))
        clock = mock.Mock(wraps=slots.time, sleep=mock.Mock(),
                          monotonic=mock.Mock(side_effect=[0, 0, 0, 0, 61, 61]))
        with mock.patch.object(slots, "time", clock), \
                mock.patch.object(slots, "_fetch_base", fetch), \
                mock.patch.object(slots, "_take", take):
            code, out = self.run_verb("acquire", branch="plan/9-new", wait=True,
                                      timeout_minutes=1)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-slots-timeout")
        self.assertEqual(fetch.call_count, 4)
        self.assertEqual([c.args[4] for c in take.call_args_list],
                         ["sha0", "sha1", "sha2", "sha3"])


class FullPoolNamesReconcile(SlotRepo):
    """A full pool points at `reconcile` only when a merged spec is what holds a slot."""

    def setUp(self):
        super().setUp()
        self.config({"min": 1, "max": 1})
        env = mock.patch.dict(os.environ)              # no session: the holder is not a live one
        env.start()
        self.addCleanup(env.stop)
        for name in ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
            os.environ.pop(name, None)
        _code, got = self.run_verb("acquire", branch="plan/7-x")
        self.path = got["path"]
        _git(self.path, "commit", "-q", "--allow-empty", "-m", "work")
        _git(self.main, "worktree", "unlock", self.path)
        _git(self.main, "worktree", "lock", "--reason", slots.lock_reason("7", None), self.path)

    def full(self, info=None):
        with mock.patch.object(slots, "holder_specs", return_value={"7": info} if info else {}), \
                mock.patch.object(slots, "processes_in", return_value=[1]):
            code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual((2, "git-worktree-slots-full"), (code, out.get("code")), out)
        return out["message"]

    def test_an_unmerged_holder_gets_no_reconcile(self):
        self.assertNotIn("reconcile", self.full())

    def test_a_merge_record_an_archived_spec_or_a_merged_branch_name_it(self):
        for info in ({"phase": "plans", "frontmatter": {"merge": {"strategy": "squash"}}},
                     {"phase": "archive", "frontmatter": {}}):
            self.assertIn("`cq specs reconcile --write`", self.full(info))
        _git(self.main, "push", "-q", "origin", "plan/7-x:main")
        self.assertIn("`cq specs reconcile --write`", self.full())


class WaitSurvivesNetworkLoss(SlotRepo):
    """A fetch that fails DURING `--wait` is a lap lost, never the end of the wait, and a slot is
    never handed over against a base the lap did not just fetch."""

    DOWN = {"code": "git-worktree-fetch-failed", "message": "git fetch origin main failed: down"}

    def wait(self, fetches, takes, laps):
        """`laps`: how many polls fit before the deadline; the clock then jumps past it."""
        fetch = mock.Mock(side_effect=fetches)
        take = mock.Mock(side_effect=takes)
        ticks = iter([0] * (laps + 1))
        clock = mock.Mock(wraps=slots.time, sleep=mock.Mock(),
                          monotonic=mock.Mock(side_effect=lambda: next(ticks, 61)))
        with mock.patch.object(slots, "time", clock), \
                mock.patch.object(slots, "_fetch_base", fetch), \
                mock.patch.object(slots, "_take", take), \
                mock.patch.object(slots, "_commit", mock.Mock(return_value=None)):
            self.last = (fetch, take)
            code, out = self.run_verb("acquire", branch="plan/9-new", wait=True,
                                      timeout_minutes=1)
        return code, out, fetch, take

    def test_the_network_out_then_back_still_takes_the_slot(self):
        class Taken(Exception):
            pass

        with self.assertRaises(Taken):
            self.wait([("sha0", "origin/main", None), (None, "", self.DOWN),
                       ("sha2", "origin/main", None)],
                      [(None, False, None), Taken()], laps=5)
        fetch, take = self.last
        self.assertEqual(fetch.call_count, 3)
        # never taken on the lap whose fetch failed; the taker that won read the NEW base
        self.assertEqual([c.args[4] for c in take.call_args_list], ["sha0", "sha2"])

    def test_the_network_out_until_the_deadline_says_no_network_with_the_last_error(self):
        code, out, fetch, take = self.wait(
            [("sha0", "origin/main", None), (None, "", self.DOWN), (None, "", self.DOWN)],
            [(None, False, None)], laps=2)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-fetch-failed")
        self.assertTrue(out["needsHuman"])
        self.assertIn("down", out["lastError"])
        self.assertIn("network", out["message"])
        self.assertEqual(take.call_count, 1)

    def test_a_free_slot_with_the_fetch_failing_is_neither_handed_over_nor_locked(self):
        code, out, fetch, take = self.wait(
            [("sha0", "origin/main", None), (None, "", self.DOWN), (None, "", self.DOWN)],
            [(None, False, None), ({"path": self.main}, False, None)],
            laps=2)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-fetch-failed")
        self.assertEqual(fetch.call_count, 3)   # the wait went on past the first failure
        self.assertEqual(take.call_count, 1)    # the free slot was never even asked for

    def test_a_base_that_does_not_resolve_still_ends_the_wait(self):
        code, out, fetch, take = self.wait(
            [("sha0", "origin/main", None), (None, "", None)],
            [(None, False, None)], laps=5)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-ref-invalid")

    def test_without_wait_a_failing_fetch_still_exits_at_once(self):
        fetch = mock.Mock(return_value=(None, "", self.DOWN))
        with mock.patch.object(slots, "_fetch_base", fetch):
            code, out = self.run_verb("acquire", branch="plan/9-new")
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-fetch-failed")
        self.assertEqual(fetch.call_count, 1)


class WaitTellsADeletedBaseFromNoNetwork(SlotRepo):
    """The same wait with the real fetch against a real origin: only a base the remote confirms it
    does not have ends the wait early."""

    LAPS = 6

    def setUp(self):
        super().setUp()
        self.config({"min": 1, "max": 1, "waitMinutes": 1, "pollSeconds": 1})
        self.held = self.run_verb("acquire", branch="plan/1-x")[1]["path"]

    def delete_base(self):
        _git(self.origin, "update-ref", "-d", "refs/heads/main")

    def cut_network(self):
        os.rename(self.origin, self.origin + ".down")

    def restore_network(self):
        os.rename(self.origin + ".down", self.origin)

    def wait(self, *events):
        """Run the wait with `events[n]` happening during the n-th sleep; `self.laps` counts them."""
        pending = iter(events)
        sleep = mock.Mock(side_effect=lambda _s: next(pending, lambda: None)())
        ticks = iter([0] * (self.LAPS + 1))
        clock = mock.Mock(wraps=slots.time, sleep=sleep,
                          monotonic=mock.Mock(side_effect=lambda: next(ticks, 61)))
        with mock.patch.object(slots, "time", clock):
            got = self.run_verb("acquire", branch="plan/9-new", wait=True, timeout_minutes=1)
        self.laps = sleep.call_count
        return got

    def test_a_base_deleted_during_the_wait_is_refused_on_that_lap(self):
        code, out = self.wait(lambda: None, self.delete_base)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-base-missing")
        self.assertEqual(self.laps, 2)
        self.assertTrue(out["needsHuman"])
        self.assertIn("no branch main", out["message"])
        self.assertNotIn("network", out["message"])

    def test_an_unreachable_origin_that_comes_back_still_takes_the_slot(self):
        def back_with_a_free_slot():
            self.restore_network()
            self.assertEqual(self.run_verb("release", path=self.held)[0], 0)

        code, out = self.wait(self.cut_network, lambda: None, back_with_a_free_slot)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["path"], self.held)
        self.assertEqual(self.laps, 3)

    def test_an_unreachable_origin_waits_to_the_deadline_and_quotes_the_last_error(self):
        code, out = self.wait(self.cut_network)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-fetch-failed")
        self.assertGreater(self.laps, 2)
        self.assertIn("origin", out["lastError"])
        self.assertIn(out["lastError"], out["message"])
        self.assertNotIn("no network", out["message"])

    def test_a_base_deleted_while_the_network_is_out_is_refused_once_it_answers(self):
        def back_without_the_base():
            self.restore_network()
            self.delete_base()

        code, out = self.wait(self.cut_network, lambda: None, back_without_the_base)
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-worktree-base-missing")
        self.assertEqual(self.laps, 3)

    def test_a_fetch_that_timed_out_is_never_read_as_a_deleted_base(self):
        ran = []

        def run(cwd, *argv, **kw):
            ran.append(argv)
            return (124, "", "timed out") if "fetch" in argv else (2, "", "")

        with mock.patch.object(slots, "_git_run", run), \
                mock.patch.object(slots, "remote_probe", mock.Mock(return_value=True)):
            refusal = slots._fetch_base(self.main, "origin", "main")[2]
        self.assertEqual(refusal["code"], "git-worktree-fetch-failed")
        self.assertFalse(any("ls-remote" in argv for argv in ran))


class CleanupKeepsTheFloor(SlotRepo):
    def test_free_slots_up_to_min_are_preserved_and_the_rest_are_candidates(self):
        from quenching.git.stale import stale_report

        self.config({"min": 2, "max": 4})
        taken = [self.run_verb("acquire", branch=f"plan/{n}-x")[1]["path"] for n in range(1, 5)]
        for path in taken[:3]:
            self.assertEqual(self.run_verb("release", path=path)[0], 0)
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()):
            report = stale_report(self.main)
        rows = {os.path.basename(w["path"]): w for w in report["worktrees"]}
        self.assertIn("slot-floor", rows["repo-slot-1"]["blockers"])
        self.assertIn("slot-floor", rows["repo-slot-2"]["blockers"])
        self.assertTrue(rows["repo-slot-3"]["eligible"])
        self.assertIn("locked", rows["repo-slot-4"]["blockers"])
        entry = next(e for e in report["manifest"]
                     if e["kind"] == "worktree" and e["ref"].endswith("repo-slot-3"))
        self.assertEqual(entry["reasons"], ["merged-clean", "slot-above-floor"])


class DoctorAsksForAnIdempotentSetup(SlotRepo):
    def _codes(self, worktree_slots):
        from quenching.specs.commands.doctor import cmd_doctor
        from quenching.specs.commands.output import Emitter

        script = os.path.join(self.main, "setup.sh")
        with open(script, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(script, 0o755)
        with open(os.path.join(self.main, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git", "shared": {"worktreeSetup": "./setup.sh",
                                                     "worktreeSlots": worktree_slots}}, fh)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_doctor(argparse.Namespace(json=True), self.main, Emitter())
        return {f["code"]: f for f in json.loads(buf.getvalue())["findings"]}

    def test_a_declared_setup_warns_until_the_target_says_it_is_idempotent(self):
        found = self._codes({"max": 3})
        self.assertEqual(found["sp-config-setup-idempotence"]["severity"], "warn")
        self.assertIn("idempotent", found["sp-config-setup-idempotence"]["message"])
        self.assertNotIn("sp-config-setup-idempotence",
                         self._codes({"max": 3, "setupIdempotent": True}))


class TrackedBootstrap(SlotRepo):
    """A target that commits its `.quenching/bootstrap/` files: the slot's copy is the branch's."""

    FILES = tuple(f".quenching/bootstrap/bootstrap.{ext}" for ext in ("cmd", "py", "sh"))

    def setUp(self):
        super().setUp()
        for rel in self.FILES:
            path = pathlib.Path(self.main, rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("committed\n", encoding="utf-8")
        _git(self.main, "add", "-f", ".quenching")
        _git(self.main, "commit", "-q", "-m", "bootstrap")
        _git(self.main, "push", "-q", "origin", "main")

    def assertAsCommitted(self, path):
        for rel in self.FILES:
            self.assertEqual(pathlib.Path(path, rel).read_text(encoding="utf-8"), "committed\n")
        self.assertEqual(_git(path, "status", "--porcelain"), "")

    def released_sibling(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        self.config({"min": 1, "max": 3, "location": "inside"})
        return got["path"]

    def test_migrate_retires_the_sibling(self):
        path = self.released_sibling()
        code, out = self.run_verb("migrate", write=True)
        self.assertEqual((code, out["kept"]), (0, []), out)
        self.assertFalse(os.path.exists(path))

    def test_release_under_inside_retires_the_sibling(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.config({"min": 1, "max": 3, "location": "inside"})
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["retired"], out)
        self.assertFalse(os.path.exists(got["path"]))

    def test_acquire_reusing_a_slot_hands_over_a_clean_tree(self):
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((code, out["path"]), (0, got["path"]), out)
        self.assertEqual((out["bootstrapCleared"], out["bootstrapRegenerated"]), ([], []))
        self.assertAsCommitted(out["path"])

    def test_a_branch_that_starts_tracking_them_keeps_its_own_copy(self):
        _git(self.main, "branch", "plan/2-y")
        _git(self.main, "rm", "-q", "-r", ".quenching")
        _git(self.main, "commit", "-q", "-m", "untrack")
        _git(self.main, "push", "-q", "origin", "main")
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        exclude = _git(got["path"], "rev-parse", "--path-format=absolute", "--git-path",
                       "info/exclude").strip()
        with open(exclude, "a", encoding="utf-8") as fh:
            fh.write(".quenching/\n")
        for rel in self.FILES:
            stale = pathlib.Path(got["path"], rel)
            stale.parent.mkdir(parents=True, exist_ok=True)
            stale.write_text("stale\n", encoding="utf-8")
        code, out = self.run_verb("acquire", branch="plan/2-y")
        self.assertEqual((code, out["path"]), (0, got["path"]), out)
        self.assertEqual(out["bootstrapRegenerated"], [])
        self.assertAsCommitted(out["path"])

    def test_a_removal_git_refuses_leaves_the_slot_clean_and_available(self):
        # git never removes a worktree that holds an initialised submodule, clean as it may be
        allow = ("-c", "protocol.file.allow=always")
        _git(self.main, *allow, "submodule", "add", "-q", self.origin, "sub")
        _git(self.main, "commit", "-q", "-m", "submodule")
        _git(self.main, "push", "-q", "origin", "main")
        _code, got = self.run_verb("acquire", branch="plan/1-x")
        _git(got["path"], *allow, "submodule", "update", "-q", "--init")
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        self.config({"min": 1, "max": 3, "location": "inside"})
        code, out = self.run_verb("migrate", write=False)
        self.assertEqual((code, len(out["retired"])), (0, 1), out)
        code, out = self.run_verb("migrate", write=True)
        self.assertEqual((code, out["ok"], out["retired"]), (1, False, []), out)
        self.assertTrue(out["kept"][0]["failed"])
        self.assertIn("submodule", out["kept"][0]["reason"])
        self.assertEqual(slots.survey(self.main)["slots"][0]["locked"], slots.FREE_REASON)
        self.assertAsCommitted(got["path"])

    def test_a_slot_a_rule_keeps_does_not_fail_the_migrate(self):
        path = self.released_sibling()
        pathlib.Path(path, "mine.txt").write_text("mine\n", encoding="utf-8")
        code, out = self.run_verb("migrate", write=True)
        self.assertEqual((code, out["ok"]), (0, True), out)
        self.assertNotIn("failed", out["kept"][0])


class Limits(unittest.TestCase):
    def test_defaults_and_a_ceiling_never_below_the_floor(self):
        with mock.patch.object(slots, "load_config", return_value={}):
            self.assertEqual(slots.limits("."), slots.DEFAULTS)
        cfg = {"namespaces": {"shared": {"worktreeSlots": {"min": 5, "max": 2, "pollSeconds": 0}}}}
        with mock.patch.object(slots, "load_config", return_value=cfg):
            got = slots.limits(".")
        self.assertEqual((got["min"], got["max"], got["pollSeconds"]), (5, 5, 30))


class EolDrift(SlotRepo):
    def _crlf(self, name):
        with open(os.path.join(self.main, name), "wb") as fh:
            fh.write(b"one\r\ntwo\r\n")

    def _tracked(self, name):
        with open(os.path.join(self.main, name), "wb") as fh:
            fh.write(b"one\ntwo\n")
        _git(self.main, "-c", "core.autocrlf=false", "add", name)
        _git(self.main, "-c", "core.autocrlf=false", "commit", "-q", "-m", name)

    def test_a_crlf_working_copy_of_an_lf_index_is_reported_with_the_exact_fix(self):
        self._tracked("a.txt")
        self._crlf("a.txt")
        got = slots.eol_drift(self.main)
        self.assertEqual((got["sampled"], got["drifted"]), (2, 1))
        self.assertEqual(got["fix"], "git rm --cached -r -q . && git reset --hard -q")
        self.assertIn(got["fix"], got["message"])

    def test_a_file_declared_eol_crlf_is_not_drift(self):
        with open(os.path.join(self.main, ".gitattributes"), "w", encoding="utf-8") as fh:
            fh.write("*.cmd text eol=crlf\n")
        _git(self.main, "add", ".gitattributes")
        _git(self.main, "commit", "-q", "-m", "attributes")
        self._tracked("a.cmd")
        self._crlf("a.cmd")
        self.assertIn("eol=crlf", _git(self.main, "ls-files", "--eol", "a.cmd"))
        self.assertIsNone(slots.eol_drift(self.main))
        self._tracked("b.txt")
        self._crlf("b.txt")
        self.assertEqual(slots.eol_drift(self.main)["drifted"], 1)

    def test_a_matching_working_copy_reports_nothing_and_nothing_is_rewritten(self):
        self._tracked("a.txt")
        self.assertIsNone(slots.eol_drift(self.main))
        self._crlf("a.txt")
        slots.eol_drift(self.main)
        with open(os.path.join(self.main, "a.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"one\r\ntwo\r\n")

    def test_the_sample_bounds_how_many_entries_are_read(self):
        self._tracked("a.txt")
        self._tracked("b.txt")
        self._crlf("b.txt")
        self.assertIsNone(slots.eol_drift(self.main, sample=2))
        self.assertEqual(slots.eol_drift(self.main, sample=3)["drifted"], 1)

    def test_acquire_carries_the_drift_in_its_payload(self):
        self._tracked("a.txt")
        _git(self.main, "push", "-q", "origin", "main")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = slots.acquire(_args(branch="plan/1-x"))
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out.getvalue())["eolDrift"])


class AFlowTheRecordCannotReadRefusesBeforeCutting(SlotRepo):
    """`--spec` stamps `branch:` after the cut, so what would refuse the stamp refuses first."""

    BROKEN = {
        "git-flow-collision": {"integrationBranch": "main"},
        "git-flow-branch-missing": {"integrationBranch": "develop"},
        "git-config-value-invalid": {"releaseBranch": ["main"]},
    }

    def refusals(self, verb, **kw):
        for code, block in self.BROKEN.items():
            with self.subTest(verb=verb.__name__, code=code):
                with open(os.path.join(self.main, ".agents", "quenching.json"), "w") as fh:
                    json.dump({"shared": {"git": block}}, fh)
                buf = io.StringIO()
                with mock.patch("quenching.git.pull._spec_vs_head", return_value=None), \
                        mock.patch("quenching.git.slots.open_dependencies", return_value=[]), \
                        mock.patch("quenching.git.worktree._spec_vs_head", return_value=None), \
                        contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                    exit_code = verb(_args(spec="7", branch="plan/7-x", **kw))
                out = json.loads(buf.getvalue())
                self.assertEqual((2, code), (exit_code, out["code"]), out)
                self.assertTrue(out["remedy"])
                self.assertEqual(1, _git(self.main, "worktree", "list").count("\n"))
                self.assertEqual("", _git(self.main, "branch", "--list", "plan/7-x"))

    def test_acquire(self):
        self.refusals(slots.acquire)

    def test_add(self):
        self.refusals(worktree._add, path=os.path.join(self.base, "one-off"))


if __name__ == "__main__":
    unittest.main()
