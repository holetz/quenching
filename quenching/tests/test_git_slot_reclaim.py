"""Reclaiming a slot whose spec is archived: `release` carries `.quenching/handoff/` to the
primary checkout, `cq git stale` reports the held slot as `kind: slot` only with every piece of
evidence in favour, and `cq git prune --slot` releases it against the approved tip and id."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import pathlib
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import slots
from quenching.git.ignored import declared_regenerable
from quenching.git.prune import cmd_prune
from quenching.git.stale import entry_id, stale_report
from test_git_worktree_slots import SlotRepo, _git


class ReclaimRepo(SlotRepo):
    def setUp(self):
        super().setUp()
        exclude = pathlib.Path(self.main, ".git", "info", "exclude")
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(".quenching/\n.agents/\n", encoding="utf-8")

    def handoff(self, root, name, text):
        path = pathlib.Path(root, ".quenching", "handoff", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def held(self, spec="7", merged=True, own=True, recent=False):
        """A slot held under a quenching lock naming `spec`, with one commit merged (pushed to
        origin/main) or not; `own=False` leaves the slot on the base tip with no commit. The lock
        is two hours old unless `recent`."""
        got = self.run_verb("acquire", branch=f"plan/{spec}-x")[1]
        path = got["path"]
        if own:
            pathlib.Path(path, f"f-{spec}.txt").write_text("f\n", encoding="utf-8")
            _git(path, "add", f"f-{spec}.txt")
            _git(path, "commit", "-q", "-m", f"plan/{spec}-x: 1.1 work")
        if merged and own:
            _git(path, "push", "-q", "origin", "HEAD:main")
            _git(self.main, "fetch", "-q", "origin")
        _git(self.main, "worktree", "unlock", path)
        reason = slots.lock_reason(spec, "s1")
        if not recent:
            old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=2)
            reason = reason.rsplit(slots.SEP, 1)[0] + slots.SEP + old.strftime("%Y-%m-%dT%H:%M:%SZ")
        _git(self.main, "worktree", "lock", "--reason", reason, path)
        return path


class ReleaseCarriesTheHandoff(ReclaimRepo):
    def test_a_handoff_is_moved_to_the_primary_checkout_and_the_slot_is_released(self):
        got = self.run_verb("acquire", branch="plan/1-a")[1]
        self.handoff(got["path"], "next.md", "slot\n")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["released"])
        moved = pathlib.Path(self.main, ".quenching", "handoff", "next.md")
        self.assertEqual(moved.read_text(encoding="utf-8"), "slot\n")
        self.assertEqual([h["to"] for h in out["handoff"]], [str(moved)])
        self.assertFalse(pathlib.Path(got["path"], ".quenching", "handoff").exists())

    def test_a_name_taken_in_the_primary_is_never_overwritten(self):
        got = self.run_verb("acquire", branch="plan/1-a")[1]
        kept = self.handoff(self.main, "next.md", "primary\n")
        self.handoff(got["path"], "next.md", "slot\n")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        self.assertEqual(kept.read_text(encoding="utf-8"), "primary\n")
        target = pathlib.Path(out["handoff"][0]["to"])
        self.assertEqual(target.name, f"next-{os.path.basename(got['path'])}-1.md")
        self.assertEqual(target.read_text(encoding="utf-8"), "slot\n")

    def test_other_ignored_content_still_keeps_the_slot_held(self):
        got = self.run_verb("acquire", branch="plan/1-a")[1]
        self.handoff(got["path"], "next.md", "slot\n")
        pathlib.Path(got["path"], ".tmp").mkdir()
        pathlib.Path(got["path"], ".tmp", "work.txt").write_text("w\n", encoding="utf-8")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 1, out)
        self.assertFalse(out["released"])
        self.assertTrue(pathlib.Path(got["path"], ".quenching", "handoff", "next.md").exists())


class ReleaseMovesTheWorkArea(ReclaimRepo):
    def notes(self, root, name="notas.md"):
        path = pathlib.Path(root, ".quenching", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("n\n", encoding="utf-8")
        return path

    def test_the_work_area_is_moved_to_the_primary_and_the_slot_is_released(self):
        got = self.run_verb("acquire", branch="plan/5-a")[1]
        self.notes(got["path"])
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["released"])
        self.assertEqual(len(out["workarea"]), 1)
        target = pathlib.Path(out["workarea"][0]["to"])
        self.assertEqual(target.read_text(encoding="utf-8"), "n\n")
        self.assertEqual(target.name, "notas.md")
        self.assertIn(f"slots{os.sep}{os.path.basename(got['path'])}-", str(target))
        self.assertTrue(str(target).startswith(os.path.join(self.main, ".quenching")))
        self.assertFalse(pathlib.Path(got["path"], ".quenching", "notas.md").exists())

    def test_other_ignored_content_still_keeps_the_slot_and_moves_nothing(self):
        got = self.run_verb("acquire", branch="plan/5-a")[1]
        kept = self.notes(got["path"])
        pathlib.Path(got["path"], ".tmp").mkdir()
        pathlib.Path(got["path"], ".tmp", "w.txt").write_text("w\n", encoding="utf-8")
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual(code, 1, out)
        self.assertFalse(out["released"])
        self.assertTrue(kept.exists())
        self.assertEqual(out["ignored"], [os.path.join(".tmp", "w.txt")])

    def test_a_free_slot_keeps_a_file_the_new_branch_tracks_under_the_work_area(self):
        _git(self.main, "checkout", "-q", "-b", "plan/6-b")
        self.notes(self.main).write_text("tracked\n", encoding="utf-8")
        _git(self.main, "add", "-f", ".quenching/notas.md")
        _git(self.main, "commit", "-q", "-m", "tracks it")
        _git(self.main, "checkout", "-q", "main")
        got = self.run_verb("acquire", branch="plan/5-a")[1]
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        note = self.notes(got["path"])
        code, out = self.run_verb("acquire", branch="plan/6-b")
        self.assertEqual((code, out["path"]), (0, got["path"]), out)
        self.assertEqual(note.read_text(encoding="utf-8"), "tracked\n")
        kept = list(pathlib.Path(self.main, ".quenching", "slots").rglob("notas.md"))
        self.assertEqual([p.read_text(encoding="utf-8") for p in kept], ["n\n"])

    def test_a_free_slot_keeps_a_bootstrap_file_the_new_branch_tracks(self):
        _git(self.main, "checkout", "-q", "-b", "plan/6-b")
        self.notes(self.main, "bootstrap/mine.txt").write_text("tracked\n", encoding="utf-8")
        _git(self.main, "add", "-f", ".quenching/bootstrap/mine.txt")
        _git(self.main, "commit", "-q", "-m", "tracks it")
        _git(self.main, "checkout", "-q", "main")
        got = self.run_verb("acquire", branch="plan/5-a")[1]
        self.assertEqual(self.run_verb("release", path=got["path"])[0], 0)
        mine = self.notes(got["path"], "bootstrap/mine.txt")
        other = self.notes(got["path"], "bootstrap/other.txt")
        code, out = self.run_verb("acquire", branch="plan/6-b")
        self.assertEqual((code, out["path"]), (0, got["path"]), out)
        self.assertEqual(mine.read_text(encoding="utf-8"), "tracked\n")
        self.assertEqual(other.read_text(encoding="utf-8"), "n\n")
        kept = list(pathlib.Path(self.main, ".quenching", "slots").rglob("*.txt"))
        self.assertEqual([(p.name, p.read_text(encoding="utf-8")) for p in kept],
                         [("mine.txt", "n\n")])

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "chmod does not stop a write there")
    def test_a_primary_that_cannot_be_written_refuses_and_keeps_the_slot(self):
        got = self.run_verb("acquire", branch="plan/5-a")[1]
        note = self.notes(got["path"])
        area = pathlib.Path(self.main, ".quenching")
        area.mkdir(exist_ok=True)
        area.chmod(0o500)
        self.addCleanup(area.chmod, 0o700)
        code, out = self.run_verb("release", path=got["path"])
        self.assertEqual((code, out["code"]), (2, "git-worktree-release-move-failed"), out)
        self.assertIn(str(area), out["message"])
        self.assertTrue(note.exists())


class Evidence(ReclaimRepo):
    def evidence(self, path, phase="archive", processes=(), claimed=frozenset(),
                 readable=True):
        slot = next(s for s in slots.survey(self.main)["slots"] if s["path"] == path)
        with mock.patch.object(slots, "processes_in", return_value=processes):
            return slots.reclaim_evidence(self.main, slot, "origin", "main",
                                          declared_regenerable({}), phase, claimed, readable)

    def test_every_fact_in_favour_makes_the_slot_eligible(self):
        path = self.held()
        self.handoff(path, "next.md", "h\n")
        got = self.evidence(path, processes=[])
        self.assertTrue(got["eligible"], got)
        self.assertEqual(got["blockers"], [])
        self.assertEqual(got["spec"], "7")

    def test_each_contrary_fact_is_a_named_blocker(self):
        path = self.held()
        self.assertEqual(self.evidence(path, phase="plans")["blockers"], ["holder-not-archived"])
        self.assertEqual(self.evidence(path, phase=None)["blockers"], ["holder-unknown"])
        self.assertEqual(self.evidence(path, processes=[4242])["blockers"], ["process-in-slot"])
        self.assertEqual(self.evidence(path, processes=None)["blockers"],
                         ["process-lookup-unavailable"])
        pathlib.Path(path, ".tmp").mkdir()
        pathlib.Path(path, ".tmp", "w.txt").write_text("w\n", encoding="utf-8")
        got = self.evidence(path, processes=[])
        self.assertEqual(got["blockers"], ["ignored-content-unrecognized"])
        self.assertEqual(got["ignored"]["unrecognized"], [os.path.join(".tmp", "w.txt")])
        pathlib.Path(path, "f-7.txt").write_text("changed\n", encoding="utf-8")
        self.assertIn("dirty", self.evidence(path, processes=[])["blockers"])

    def test_the_work_area_alone_does_not_block_and_is_named(self):
        path = self.held()
        notes = pathlib.Path(path, ".quenching", "notas.md")
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("n\n", encoding="utf-8")
        got = self.evidence(path, processes=[])
        self.assertTrue(got["eligible"], got)
        self.assertEqual(got["ignored"]["unrecognized"], [])
        self.assertEqual(got["ignored"]["workarea"], [os.path.join(".quenching", "notas.md")])

    def test_a_parked_holder_with_no_commit_of_its_own_gives_the_slot_back(self):
        path = self.held(own=False)
        got = self.evidence(path, phase="plans", processes=[])
        self.assertTrue(got["eligible"], got)
        self.assertEqual(got["blockers"], [])

    def test_a_freshly_acquired_slot_is_not_a_parked_one(self):
        path = self.held("9999", own=False, recent=True)
        got = self.evidence(path, phase="approved", processes=[])
        self.assertFalse(got["eligible"], got)
        self.assertEqual(got["blockers"], ["holder-recent"])

    def test_a_live_claim_keeps_the_slot_and_an_archived_holder_ignores_both(self):
        path = self.held("8", own=False)
        got = self.evidence(path, phase="approved", processes=[], claimed=frozenset({"8"}))
        self.assertEqual(got["blockers"], ["holder-claimed"])
        fresh = self.held("6", recent=True)
        done = self.evidence(fresh, phase="archive", processes=[], claimed=frozenset({"6"}))
        self.assertTrue(done["eligible"], done)

    def test_unreadable_claims_keep_a_parked_slot_but_not_an_archived_one(self):
        path = self.held("8", own=False)
        got = self.evidence(path, phase="approved", processes=[], readable=False)
        self.assertEqual(got["blockers"], ["claims-unreadable"])
        done = self.evidence(self.held("6"), phase="archive", processes=[], readable=False)
        self.assertTrue(done["eligible"], done)

    def test_a_repository_without_remote_reads_its_claims(self):
        from quenching.specs import claims
        self.assertTrue(claims.snapshot(self.main, "no-such-remote")["available"])

    def test_a_parked_holder_keeps_a_slot_that_is_dirty_unmerged_or_unknown(self):
        path = self.held("8", own=False)
        pathlib.Path(path, "scratch.txt").write_text("w\n", encoding="utf-8")
        self.assertIn("dirty", self.evidence(path, phase="plans", processes=[])["blockers"])
        self.assertIn("holder-unknown", self.evidence(path, phase=None, processes=[])["blockers"])
        unmerged = self.held("9", merged=False)
        self.assertEqual(self.evidence(unmerged, phase="plans", processes=[])["blockers"],
                         ["holder-not-archived", "unmerged-head"])

    def test_a_head_outside_the_remote_base_is_unmerged(self):
        path = self.held(merged=False)
        self.assertEqual(self.evidence(path, processes=[])["blockers"], ["unmerged-head"])

    def test_a_lock_naming_a_branch_is_not_a_spec(self):
        got = self.run_verb("acquire", branch="plan/1-a")[1]
        self.assertIn("holder-not-a-spec", self.evidence(got["path"], processes=[])["blockers"])

    @unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc")
    def test_this_process_is_seen_when_its_cwd_is_in_the_slot(self):
        path = self.held()
        os.chdir(path)
        self.assertIn(os.getpid(), slots.processes_in(path))
        os.chdir(self.main)
        self.assertNotIn(os.getpid(), slots.processes_in(path))


class StaleReportsHeldSlots(ReclaimRepo):
    def report(self, phases):
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()), \
                mock.patch.object(slots, "spec_phases", return_value=phases), \
                mock.patch.object(slots, "processes_in", return_value=[]):
            return stale_report(self.main)

    def test_a_parked_holder_without_own_commit_is_labelled_parked_not_archived(self):
        parked = os.path.realpath(self.held("5", own=False))
        done = os.path.realpath(self.held("6"))
        report = self.report({"5": "plans", "6": "archive"})
        rows = {e["ref"]: e for e in report["manifest"] if e["kind"] == "slot"}
        self.assertEqual(rows[parked]["status"], "candidate")
        self.assertEqual(rows[parked]["reasons"], ["parked-holder"])
        self.assertEqual(rows[done]["reasons"], ["archived-holder"])

    def test_a_parked_holder_with_a_live_claim_is_preserved(self):
        parked = os.path.realpath(self.held("5", own=False))
        from quenching.specs import claims
        snap = {"available": True, "scope": "remote", "me": "m", "at": claims.now(),
                "leases": {"5": {"holder": "m:s", "expires": "2999-01-01T00:00:00Z"}}}
        with mock.patch.object(claims, "snapshot", return_value=snap):
            report = self.report({"5": "approved"})
        row = next(e for e in report["manifest"] if e["ref"] == parked)
        self.assertEqual(row["status"], "preserved")
        self.assertEqual(row["reasons"], ["holder-claimed"])

    def test_a_parked_holder_with_unreadable_claims_is_preserved_and_readable_ones_free_it(self):
        parked = os.path.realpath(self.held("5", own=False))
        from quenching.specs import claims
        snap = {"available": False, "scope": None, "me": "", "at": claims.now(), "leases": {}}
        with mock.patch.object(claims, "snapshot", return_value=snap):
            report = self.report({"5": "approved"})
        row = next(e for e in report["manifest"] if e["ref"] == parked)
        self.assertEqual(row["status"], "preserved")
        self.assertEqual(row["reasons"], ["claims-unreadable"])
        again = next(e for e in self.report({"5": "approved"})["manifest"] if e["ref"] == parked)
        self.assertEqual(again["status"], "candidate")

    def push_lease(self, spec, files):
        """A claim ref on `origin` whose tree holds `files` (`{name: text}`), as a writer would push."""
        from quenching.specs import claims
        def plumb(*argv, text=None, env=None):
            return subprocess.run(["git", *argv], cwd=self.main, input=text, env=env,
                                  capture_output=True, text=True, check=True).stdout.strip()

        entries = "".join(f"100644 blob {plumb('hash-object', '-w', '--stdin', text=text)}\t{name}\n"
                          for name, text in files.items())
        tree = plumb("mktree", text=entries)
        sha = plumb("commit-tree", tree, "-m", "claim", env={**os.environ, **claims.IDENTITY})
        _git(self.main, "push", "-q", "origin", f"+{sha}:{claims.CLAIMS}{spec}")
        claims.invalidate()

    def parked_row(self, parked, remote="origin"):
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()), \
                mock.patch.object(slots, "spec_phases", return_value={"5": "approved"}), \
                mock.patch.object(slots, "processes_in", return_value=[]):
            report = stale_report(self.main, remote)
        return next(e for e in report["manifest"] if e["ref"] == parked)

    def test_the_reservation_is_read_from_origin_whatever_remote_the_cleanup_names(self):
        parked = os.path.realpath(self.held("5", own=False))
        other = pathlib.Path(self.main).parent / "upstream.git"
        _git(self.main, "init", "-q", "--bare", str(other))
        _git(self.main, "remote", "add", "upstream", str(other))
        _git(self.main, "fetch", "-q", "upstream")
        expires = "2999-01-01T00:00:00Z"
        self.push_lease("5", {"lease.json": json.dumps({"spec": "5", "holder": "m:s",
                                                          "expires": expires})})
        for remote in ("origin", "upstream"):
            row = self.parked_row(parked, remote)
            self.assertEqual(row["status"], "preserved", remote)
            self.assertIn("holder-claimed", row["reasons"], remote)

    def test_a_corrupt_or_absent_lease_is_unreadable_not_expired(self):
        parked = os.path.realpath(self.held("5", own=False))
        self.assertEqual(self.parked_row(parked)["status"], "candidate")
        for files in ({"lease.json": "{not json"}, {"other.txt": "x\n"}, {"lease.json": "{}"}):
            self.push_lease("5", files)
            row = self.parked_row(parked)
            self.assertEqual(row["status"], "preserved", files)
            self.assertEqual(row["reasons"], ["claims-unreadable"], files)

    def test_reclaim_evidence_has_no_optimistic_default_for_the_claims(self):
        import inspect
        for name in ("claimed", "claims_readable"):
            self.assertIs(inspect.signature(slots.reclaim_evidence).parameters[name].default,
                          inspect.Parameter.empty)

    def test_an_archived_holder_is_a_slot_candidate_and_a_live_one_is_preserved(self):
        done = os.path.realpath(self.held("7"))
        live = os.path.realpath(self.held("8"))
        report = self.report({"7": "archive", "8": "plans"})
        rows = {e["ref"]: e for e in report["manifest"] if e["kind"] == "slot"}
        self.assertEqual(rows[done]["status"], "candidate")
        self.assertEqual(rows[done]["reasons"], ["archived-holder"])
        self.assertTrue(rows[done]["recommended"])
        self.assertEqual(rows[done]["spec"], "7")
        self.assertEqual(rows[done]["action"]["cq"][:4], ["cq", "git", "prune", "--slot"])
        self.assertEqual(rows[live]["status"], "preserved")
        self.assertEqual(rows[live]["reasons"], ["holder-not-archived"])
        self.assertIsNone(rows[live]["action"])
        worktree_refs = {e["ref"] for e in report["manifest"] if e["kind"] == "worktree"}
        self.assertFalse({done, live} & worktree_refs)
        group = next(g for g in report["groups"] if g["kind"] == "slot")
        self.assertEqual(group["ids"], [rows[done]["id"]])


class PruneReleasesTheSlot(ReclaimRepo):
    def prune(self, phases, **kw):
        args = SimpleNamespace(branch=None, worktree=None, remote_branch=None, slot=None,
                               remote="origin", expect_tip=None, id=None,
                               confirm_inactive=False, json=True)
        vars(args).update(kw)
        buf = io.StringIO()
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()), \
                mock.patch.object(slots, "spec_phases", return_value=phases), \
                mock.patch.object(slots, "processes_in", return_value=[]), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = cmd_prune(args)
        return code, json.loads(buf.getvalue())

    def approved(self, path):
        real = os.path.realpath(path)
        return {"slot": path, "expect_tip": _git(path, "rev-parse", "HEAD").strip(),
                "id": entry_id("slot", real), "confirm_inactive": True}

    def state(self, path):
        return next(s["state"] for s in slots.survey(self.main)["slots"] if s["path"] == path)

    def test_an_approved_candidate_is_released_and_its_handoff_carried(self):
        path = self.held("7")
        self.handoff(path, "next.md", "h\n")
        code, out = self.prune({"7": "archive"}, **self.approved(path))
        self.assertEqual(code, 0, out)
        self.assertTrue(out["released"])
        self.assertEqual(self.state(path), "free")
        self.assertTrue(pathlib.Path(self.main, ".quenching", "handoff", "next.md").exists())

    def test_a_live_holder_is_preserved_with_no_command_and_prune_refuses_it(self):
        path = self.held("7", recent=True)
        real = os.path.realpath(path)
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()), \
                mock.patch.object(slots, "spec_phases", return_value={"7": "archive"}), \
                mock.patch.object(slots, "processes_in", return_value=[]):
            report = stale_report(self.main, "origin")
        row = next(e for e in report["manifest"] if e["ref"] == real)
        self.assertEqual(("preserved", ["holder-live"], None, "7", "s1"),
                         (row["status"], row["reasons"], row["action"], row["spec"],
                          row["session"]), row)
        code, out = self.prune({"7": "archive"}, **self.approved(path))
        self.assertEqual((2, "git-prune-not-reported"), (code, out["code"]), out)
        self.assertEqual(self.state(path), "held")

    def test_prune_says_which_branch_and_spec_it_releases(self):
        path = self.held("7")
        with mock.patch.object(slots, "release", return_value=0) as release:
            buf = io.StringIO()
            args = SimpleNamespace(branch=None, worktree=None, remote_branch=None,
                                   remote="origin", json=True, **self.approved(path))
            with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()), \
                    mock.patch.object(slots, "spec_phases", return_value={"7": "archive"}), \
                    mock.patch.object(slots, "processes_in", return_value=[]), \
                    contextlib.redirect_stdout(buf):
                cmd_prune(args)
        given = release.call_args.args[0]
        self.assertEqual(("plan/7-x", "7"), (given.branch, given.spec))

    def test_every_missing_approval_is_a_refusal_and_the_slot_stays_held(self):
        path = self.held("7")
        good = self.approved(path)
        for change, code in (({"confirm_inactive": False}, "git-prune-inactivity-unconfirmed"),
                             ({"expect_tip": None}, "git-prune-tip-required"),
                             ({"expect_tip": "0" * 40}, "git-prune-tip-changed"),
                             ({"id": "slot:000000000000"}, "git-prune-id-mismatch")):
            got, out = self.prune({"7": "archive"}, **{**good, **change})
            self.assertEqual((got, out["code"]), (2, code))
        got, out = self.prune({"7": "plans"}, **good)
        self.assertEqual((got, out["code"]), (2, "git-prune-not-reported"))
        self.assertEqual(self.state(path), "held")


if __name__ == "__main__":
    unittest.main()
