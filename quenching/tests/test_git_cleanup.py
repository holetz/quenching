"""Manifest-backed `cq git stale` / `cq git prune`: assessed worktrees, dated entries with stable
ids, grouped candidates, and snapshot revalidation at delete time."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.git.prune import cmd_prune
from quenching.git.stale import entry_id, stale_report
from test_git import CLEANUP_COMMAND, CQ, RepoCase, _merged_branch, _run

NO_PRS = mock.patch("quenching.git.stale._open_pr_heads", return_value=set())


def _prune(repo, **kw):
    args = SimpleNamespace(branch=None, worktree=None, remote_branch=None, remote="origin",
                           expect_tip=None, id=None, confirm_inactive=False, json=True)
    vars(args).update(kw)
    os.chdir(repo)
    out = io.StringIO()
    with NO_PRS, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cmd_prune(args)
    return code, out.getvalue()


class RemoteDefaultIsProtected(RepoCase):
    """`releaseBranch` names another branch, and the remote's default is still never deleted."""

    def test_stale_prune_and_retire_leave_the_remotes_default_branch(self):
        origin = os.path.join(self.tmp, "origin.git")
        os.makedirs(origin)
        _run(origin, "init", "-q", "--bare")
        _run(self.repo, "remote", "add", "origin", origin)
        config = pathlib.Path(self.repo, ".claude", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"git": {
            "integrationBranch": "main", "releaseBranch": "rel"}}}), encoding="utf-8")
        _merged_branch(self.repo, "trunk")
        _run(self.repo, "push", "-q", "origin", "main", "trunk")
        _run(origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
        _run(self.repo, "remote", "set-head", "origin", "trunk")   # what a clone records

        os.chdir(self.repo)
        with NO_PRS:
            report = stale_report(self.repo)
        listed = [b["branch"] for key in ("staleBranches", "keptBranches", "remoteBranches")
                  for b in report[key]]
        self.assertNotIn("trunk", listed)

        def cq(*argv):
            done = subprocess.run([sys.executable, CQ, "git", *argv, "--json"], cwd=self.repo,
                                  capture_output=True, text=True, encoding="utf-8")
            return done.returncode, json.loads(done.stdout)

        code, pruned = cq("prune", "--branch", "trunk")
        self.assertEqual((code, pruned["code"]), (2, "git-prune-protected"))
        path = os.path.join(self.tmp, "wt")
        _run(self.repo, "worktree", "add", "-q", path, "trunk")
        code, retired = cq("worktree", "retire", "--path", path, "--branch", "trunk",
                           "--base", "main")
        self.assertEqual((code, retired.get("code")), (2, "git-worktree-retire-protected"))
        self.assertTrue(os.path.isdir(path))


class ProtectedAcrossRemotes(RepoCase):
    """Remote default `trunk`, `integrationBranch` `next`, `releaseBranch` `stable`, and a second
    remote `fork` whose default is `next`; all of them merged and all with work of their own."""

    def setUp(self):
        super().setUp()
        _run(self.repo, "checkout", "-q", "-b", "next")
        for branch in ("trunk", "feat", "other"):
            _run(self.repo, "checkout", "-q", "-b", branch, "main")
            pathlib.Path(self.repo, branch).write_text(branch, encoding="utf-8")
            _run(self.repo, "add", branch)
            _run(self.repo, "commit", "-qm", branch)
            _run(self.repo, "checkout", "-q", "next")
            _run(self.repo, "merge", "-q", "--no-ff", branch, "-m", f"merge {branch}")
        _run(self.repo, "branch", "-q", "stable", "trunk")
        config = pathlib.Path(self.repo, ".claude", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"git": {
            "integrationBranch": "next", "releaseBranch": "stable"}}}), encoding="utf-8")
        self.servers = {}
        for remote, head in (("origin", "trunk"), ("fork", "next")):
            server = self.servers[remote] = os.path.join(self.tmp, f"{remote}.git")
            os.makedirs(server)
            _run(server, "init", "-q", "--bare")
            _run(server, "config", "receive.denyDeleteCurrent", "ignore")
            _run(self.repo, "remote", "add", remote, server)
            _run(self.repo, "push", "-q", remote, "next", "trunk", "stable", "feat", "other")
            _run(server, "symbolic-ref", "HEAD", f"refs/heads/{head}")
            _run(self.repo, "remote", "set-head", remote, head)

    def _cq(self, *argv):
        done = subprocess.run([sys.executable, CQ, "git", *argv, "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        return json.loads(done.stdout)

    def _heads(self, path):
        done = subprocess.run(["git", "for-each-ref", "--format=%(refname:short)", "refs/heads"],
                              cwd=path, capture_output=True, text=True, encoding="utf-8",
                              check=True)
        return set(done.stdout.split())

    def test_another_remotes_default_is_neither_listed_nor_pruned(self):
        report = self._cq("stale", "--remote", "fork")
        self.assertEqual({b["branch"] for b in report["staleBranches"]},
                         {"feat", "other", "main"})
        self.assertEqual({b["branch"] for b in report["remoteBranches"]}, {"feat", "other"})
        for flag in ("--branch", "--remote-branch"):
            for branch in ("trunk", "stable"):
                got = self._cq("prune", "--remote", "fork", flag, branch)
                self.assertEqual(got["code"], "git-prune-protected", (flag, branch, got))
        self.assertLessEqual({"trunk", "stable"}, self._heads(self.repo))
        self.assertIn("trunk", self._heads(self.servers["fork"]))

    def test_retire_and_release_keep_another_remotes_default(self):
        path = os.path.join(self.tmp, "wt")
        _run(self.repo, "worktree", "add", "-q", path, "trunk")
        got = self._cq("worktree", "retire", "--path", path, "--branch", "trunk",
                       "--base", "next", "--remote", "fork")
        self.assertEqual(got["code"], "git-worktree-retire-protected", got)
        _run(self.repo, "worktree", "remove", path)
        slot = self._cq("worktree", "acquire", "--branch", "trunk", "--base", "next",
                        "--session", "s")
        got = self._cq("worktree", "release", "--path", slot["path"], "--branch", "trunk",
                       "--base", "next", "--remote", "fork", "--session", "s")
        self.assertEqual((got["released"], got["branchDeleted"]), (True, False), got)
        self.assertIn("trunk", self._heads(self.repo))

    def test_the_remote_is_asked_before_its_branch_is_deleted(self):
        _run(self.servers["origin"], "symbolic-ref", "HEAD", "refs/heads/feat")   # moved
        got = self._cq("prune", "--remote-branch", "feat")
        self.assertEqual(got["code"], "git-prune-protected", got)
        _run(self.repo, "remote", "set-head", "origin", "-d")   # never recorded
        self.assertIn("feat", [b["branch"] for b in self._cq("stale")["remoteBranches"]])
        got = self._cq("prune", "--remote-branch", "feat")
        self.assertEqual(got["code"], "git-prune-protected", got)
        self.assertIn("feat", self._heads(self.servers["origin"]))

    def test_a_remote_that_does_not_answer_keeps_its_branch(self):
        # `ls-remote` fails and a push would still go through.
        _run(self.repo, "config", "remote.origin.uploadpack", "false")
        got = self._cq("prune", "--remote-branch", "feat")
        self.assertEqual(got.get("code"), "git-prune-remote-silent", got)
        self.assertIn("feat", self._heads(self.servers["origin"]))

    def test_retire_refuses_the_release_branch(self):
        path = os.path.join(self.tmp, "wt")
        _run(self.repo, "worktree", "add", "-q", path, "stable")
        got = self._cq("worktree", "retire", "--path", path, "--branch", "stable",
                       "--base", "next")
        self.assertEqual(got["code"], "git-worktree-retire-protected", got)
        self.assertIn("release branch", got["message"])
        self.assertIn("stable", self._heads(self.repo))

    def test_a_merged_feature_branch_is_still_pruned_and_retired(self):
        self.assertTrue(self._cq("prune", "--remote-branch", "feat")["ok"])
        self.assertTrue(self._cq("prune", "--branch", "feat")["ok"])
        path = os.path.join(self.tmp, "wt")
        _run(self.repo, "worktree", "add", "-q", path, "other")
        got = self._cq("worktree", "retire", "--path", path, "--branch", "other",
                       "--base", "next")
        self.assertTrue(got["branchDeleted"], got)
        self.assertNotIn("feat", self._heads(self.servers["origin"]))
        self.assertFalse({"feat", "other"} & self._heads(self.repo))


class TheRemoteIsAskedOnlyWhereItMustBe(RepoCase):
    """A remote that does not answer costs one wait per question, so `stale` asks it nothing."""

    def _asked(self, *argv):
        """The network subcommands one `cq git` run starts, from git's own trace."""
        trace = os.path.join(self.tmp, "trace")
        with mock.patch.dict(os.environ, {"GIT_TRACE": trace}):
            done = subprocess.run([sys.executable, CQ, "git", *argv, "--json"], cwd=self.repo,
                                  capture_output=True, text=True, encoding="utf-8")
        text = pathlib.Path(trace).read_text(encoding="utf-8", errors="replace")
        os.remove(trace)
        asked = [verb for line in text.splitlines() for verb in ("ls-remote", "fetch")
                 if "built-in: git" in line and f" {verb} " in line]
        return json.loads(done.stdout), asked

    def test_stale_and_prune_ask_nothing_and_retire_waits_once(self):
        _run(self.repo, "remote", "add", "origin", os.path.join(self.tmp, "silent.git"))
        _merged_branch(self.repo, "done")
        self.assertEqual(self._asked("stale")[1], [])
        self.assertEqual(self._asked("prune", "--branch", "absent")[1], [])
        path = os.path.join(self.tmp, "wt")
        _run(self.repo, "worktree", "add", "-q", path, "done")
        retired, asked = self._asked("worktree", "retire", "--path", path, "--branch", "done",
                                     "--base", "main")
        self.assertEqual((retired["code"], asked), ("git-worktree-fetch-failed", ["fetch"]))


class Assessment(RepoCase):
    def _worktree(self, name="wt", branch="wt-branch"):
        path = os.path.join(self.tmp, name)
        _run(self.repo, "worktree", "add", "-q", "-b", branch, path)
        return os.path.realpath(path)

    def _exclude(self, *patterns):
        """Ignore patterns every worktree of this throwaway repo shares."""
        exclude = pathlib.Path(self.repo, ".git", "info", "exclude")
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("\n".join(patterns) + "\n", encoding="utf-8")

    def _declare(self, *paths):
        config = pathlib.Path(self.repo, ".claude", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"regenerablePaths": list(paths)}}) + "\n",
                          encoding="utf-8")

    def _report(self):
        with NO_PRS:
            return stale_report(self.repo)

    def _row(self, report, path):
        return next(w for w in report["worktrees"] if w["path"] == path)

    def test_a_clean_merged_linked_worktree_is_a_candidate_and_recommended(self):
        path = self._worktree()
        report = self._report()
        row = self._row(report, path)
        self.assertTrue(row["eligible"])
        self.assertEqual(row["ignored"], {"regenerable": [], "unrecognized": []})
        entry = next(e for e in report["manifest"] if e["kind"] == "worktree")
        self.assertEqual(entry["status"], "candidate")
        self.assertTrue(entry["recommended"])
        self.assertEqual(entry["action"]["argv"], ["git", "worktree", "remove", "--", path])
        self.assertIn("--confirm-inactive", entry["action"]["cq"])
        self.assertEqual(entry["id"], entry_id("worktree", path))

    def test_ignored_cache_only_worktree_is_candidate_and_recommended(self):
        self._exclude(".venv/")
        path = self._worktree()
        marker = pathlib.Path(path, ".venv", "lib", "marker")
        marker.parent.mkdir(parents=True)
        marker.write_text("x\n", encoding="utf-8")
        report = self._report()
        row = self._row(report, path)
        self.assertTrue(row["eligible"], row["blockers"])
        self.assertEqual(row["ignored"], {"regenerable": [".venv/"], "unrecognized": []})
        entry = next(e for e in report["manifest"] if e["kind"] == "worktree")
        self.assertTrue(entry["recommended"])
        self.assertEqual(entry["ignored"], row["ignored"])

    def test_a_declared_regenerable_path_is_silent(self):
        self._exclude("generated/")
        path = self._worktree()
        target = pathlib.Path(path, "generated", "report.json")
        target.parent.mkdir(parents=True)
        target.write_text("{}\n", encoding="utf-8")
        self._declare("generated")
        report = self._report()
        row = self._row(report, path)
        self.assertTrue(row["eligible"], row["blockers"])
        self.assertEqual(row["ignored"], {"regenerable": ["generated/"], "unrecognized": []})

    def test_undeclared_ignored_content_is_listed_and_preserved(self):
        self._exclude("*.tmp")
        path = self._worktree()
        pathlib.Path(path, "notes.tmp").write_text("x\n", encoding="utf-8")
        report = self._report()
        row = self._row(report, path)
        self.assertFalse(row["eligible"])
        self.assertIn("ignored-content-unrecognized", row["blockers"])
        self.assertEqual(row["ignored"], {"regenerable": [], "unrecognized": ["notes.tmp"]})
        entry = next(e for e in report["manifest"] if e["kind"] == "worktree")
        self.assertFalse(entry["recommended"])

    def test_a_cache_inside_an_undeclared_directory_is_reported_as_regenerable(self):
        self._exclude("output/")
        path = self._worktree()
        target = pathlib.Path(path, "output", ".coverage")
        target.parent.mkdir(parents=True)
        target.write_text("x\n", encoding="utf-8")
        report = self._report()
        row = self._row(report, path)
        self.assertTrue(row["eligible"], row["blockers"])
        self.assertEqual(row["ignored"], {
            "regenerable": [os.path.join("output", ".coverage")], "unrecognized": []})

    def test_full_emission_groups_the_regenerable_once_and_groups_unrecognized_too(self):
        from quenching.git.stale import cmd_stale
        self._exclude(".venv/", "*.tmp")
        path = self._worktree()
        for n in range(5):
            marker = pathlib.Path(path, ".venv", "lib", f"m{n}")
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("x\n", encoding="utf-8")
        pathlib.Path(path, "notes.tmp").write_text("x\n", encoding="utf-8")
        os.chdir(self.repo)
        out = io.StringIO()
        with NO_PRS, contextlib.redirect_stdout(out):
            cmd_stale(SimpleNamespace(json=True, remote=None, full=True))
        emitted = json.loads(out.getvalue())
        self.assertTrue(all("ignored" not in w for w in emitted["worktrees"]))
        entry = next(e for e in emitted["manifest"] if e["kind"] == "worktree")
        self.assertEqual(entry["ignored"]["regenerable"],
                         {"count": 1, "top": [{"path": ".venv/", "count": 1}]})
        self.assertEqual(entry["ignored"]["unrecognized"],
                         {"count": 1, "top": [{"path": "notes.tmp", "count": 1}]})
        self.assertIn("ignored-content-unrecognized",
                      next(w for w in emitted["worktrees"])["blockers"])

    @staticmethod
    def _synthetic_report(branches, worktrees, paths=50):
        from quenching.git.stale import DATE_SOURCE
        tip = "a" * 40
        rows = []
        for n in range(branches):
            rows.append({"id": f"remote-branch:{n:012d}", "kind": "remote-branch",
                         "scope": "remote", "ref": f"origin/plan/{n}-some-long-branch-name",
                         "tip": tip, "tipDate": "2026-12-01T10:00:00-03:00",
                         "dateSource": DATE_SOURCE, "status": "candidate", "reasons": ["merged"],
                         "action": {"argv": ["git", "push", "origin", "--delete", f"plan/{n}"],
                                    "cq": ["cq", "git", "prune", "--remote-branch", f"plan/{n}",
                                           "--remote", "origin", "--expect-tip", tip]},
                         "recommended": True})
        for n in range(worktrees):
            rows.append({"id": f"worktree:{n:012d}", "kind": "worktree", "scope": "local",
                         "ref": f"/work/slot-{n}", "tip": tip, "tipDate": None, "dateSource": None,
                         "status": "preserved", "reasons": ["ignored-content-unrecognized"],
                         "action": None, "recommended": False, "outsidePool": False,
                         "harness": None,
                         "ignored": {"regenerable": [f".venv/lib/m{i}" for i in range(paths)],
                                     "unrecognized": [f"notes-{n}-{i}.tmp" for i in range(paths)],
                                     "workarea": [f".quenching/specs/{n}/f{i}" for i in range(3)]}})
        return {"ok": True, "base": "develop", "staleBranches": [], "keptBranches": [],
                "remoteBranches": [], "orphanWorktrees": [], "unregisteredWorktrees": [],
                "worktrees": [{"path": "/w", "blockers": []}],
                "heldSlots": [{"slot": 1, "path": "/s", "blockers": []}],
                "groups": [{"kind": "x", "ids": ["a"]}], "manifest": rows}

    def test_rows_that_fit_the_mcp_budget_keep_every_field_and_the_workarea(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        report = self._synthetic_report(88, 12, paths=2)
        out = _compact(report)
        self.assertEqual(len(report["manifest"]), 100)
        self.assertLessEqual(len(dump(out)), COMPACT_BUDGET)
        self.assertFalse(out["overBudget"])
        self.assertTrue(out["manifestComplete"])
        self.assertEqual(out["omitted"], [])
        self.assertTrue(out["worktrees"] and out["heldSlots"] and out["groups"])
        worktrees = [e for e in out["manifest"] if e["kind"] == "worktree"]
        self.assertEqual(len(worktrees), 12)
        self.assertTrue(all(len(e["ignored"]["workarea"]) == 3 for e in worktrees))

    def test_over_the_budget_the_cut_is_declared_and_workarea_stays_whole(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        report = self._synthetic_report(400, 12, paths=2)
        out = _compact(report)
        self.assertLessEqual(len(dump(out)), COMPACT_BUDGET)
        self.assertFalse(out["overBudget"])
        self.assertFalse(out["manifestComplete"])
        self.assertGreater(out["manifestMissing"], 0)
        self.assertEqual(len(out["manifest"]) + out["manifestMissing"], 412)
        self.assertEqual(out["omitted"], ["action.argv", "heldSlots", "worktrees", "groups"])
        self.assertEqual(out["worktrees"], [])
        self.assertEqual(out["heldSlots"], [])
        self.assertEqual(out["groups"], [])
        worktrees = [e for e in out["manifest"] if e["kind"] == "worktree"]
        self.assertEqual(len(worktrees), 12)
        self.assertTrue(all(len(e["ignored"]["workarea"]) == 3 for e in worktrees))
        self.assertEqual(len(report["manifest"]), 412)
        source = {row["id"]: row for row in report["manifest"]}
        self.assertEqual(len({e["id"] for e in out["manifest"]}), len(out["manifest"]))
        for e in out["manifest"]:
            want = source[e["id"]]
            self.assertEqual(e["reasons"], want["reasons"])
            self.assertTrue(want["reasons"])
            if want["kind"] == "worktree":
                self.assertTrue(want["ignored"]["unrecognized"])
                self.assertEqual(e["ignored"]["unrecognized"]["count"],
                                 len(want["ignored"]["unrecognized"]))
                self.assertEqual(e["ignored"]["workarea"], want["ignored"]["workarea"])
                self.assertNotIn("action", e)
            else:
                self.assertTrue(want["action"]["cq"])
                self.assertEqual(e["action"], {"cq": want["action"]["cq"]})
                self.assertNotIn("ignored", e)

    @classmethod
    def _preserved_and_candidates(cls, kept, candidates, pad=0):
        """`kept` preserved local branches ahead of `candidates` removable remote ones."""
        from quenching.git.stale import DATE_SOURCE
        report = cls._synthetic_report(candidates, 0)
        tip = "b" * 40
        rows = [{"id": f"branch:{n:012d}", "kind": "branch", "scope": "local",
                 "ref": f"plan/{n}-a-kept-branch-with-a-long-name" + "x" * pad, "tip": tip,
                 "tipDate": "2026-12-01T10:00:00-03:00", "dateSource": DATE_SOURCE,
                 "status": "preserved", "reasons": ["open-pr" if n % 2 else "unmerged-commits"],
                 "action": None, "recommended": False} for n in range(kept)]
        report["manifest"] = rows + report["manifest"]
        return report

    def test_the_cut_drops_preserved_branches_first_and_counts_each_block_reason(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        report = self._preserved_and_candidates(400, 30)
        out = _compact(report)
        self.assertLessEqual(len(dump(out)), COMPACT_BUDGET)
        shown = [e for e in out["manifest"] if e["status"] == "candidate"]
        self.assertEqual(len(shown), 30)
        self.assertEqual(out["manifestMissing"], 430 - len(out["manifest"]))
        cut = out["preservedCut"]
        self.assertEqual(cut["count"], out["manifestMissing"])
        self.assertEqual(cut["kinds"], {"branch": cut["count"]})
        self.assertEqual(sum(cut["reasons"].values()), cut["count"])
        self.assertEqual(set(cut["reasons"]), {"open-pr", "unmerged-commits"})
        self.assertFalse(out["manifestComplete"])

    def test_two_cleanups_in_a_row_make_progress_when_many_branches_stay(self):
        from quenching.git.stale import _compact
        first = _compact(self._preserved_and_candidates(400, 30))
        pruned = {e["id"] for e in first["manifest"] if e["status"] == "candidate"}
        self.assertEqual(len(pruned), 30)
        again = self._preserved_and_candidates(400, 30)
        again["manifest"] = [e for e in again["manifest"] if e["id"] not in pruned]
        second = _compact(again)
        self.assertEqual([e for e in second["manifest"] if e["status"] == "candidate"], [])
        self.assertTrue(second["manifest"])

    def test_candidates_fall_only_after_every_preserved_branch_is_gone(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        out = _compact(self._preserved_and_candidates(20, 400))
        self.assertEqual(out["preservedCut"]["count"], 20)
        self.assertEqual([e for e in out["manifest"] if e["kind"] == "branch"], [])
        self.assertGreater(out["manifestMissing"], 20)
        self.assertEqual(out["candidatesCut"]["count"], out["manifestMissing"] - 20)
        self.assertEqual(out["candidatesCut"]["kinds"], {"remote-branch": out["candidatesCut"]["count"]})
        self.assertFalse(out["overBudget"])
        self.assertGreater(len(out["manifest"]), 0)
        self.assertEqual(COMPACT_BUDGET, 50_000)

    def test_the_cut_summary_counts_against_the_budget_at_every_edge(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        cut_seen = 0
        for pad in range(0, 120):
            out = _compact(self._preserved_and_candidates(300, 30, pad))
            size = len(dump(out))
            cut_seen += "preservedCut" in out
            self.assertLessEqual(size, COMPACT_BUDGET, pad)
            self.assertFalse(out["overBudget"], pad)
        self.assertGreater(cut_seen, 0)

    def test_candidates_alone_over_the_budget_are_pruned_run_after_run_with_exact_counts(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        rows = self._synthetic_report(700, 0)["manifest"]
        remaining = {e["id"] for e in rows}
        self.assertEqual(len(remaining), 700)
        runs = 0
        while remaining:
            report = self._synthetic_report(700, 0)
            report["manifest"] = [e for e in rows if e["id"] in remaining]
            out = _compact(report)
            runs += 1
            shown = {e["id"] for e in out["manifest"]}
            self.assertTrue(shown, runs)
            self.assertLessEqual(len(dump(out)), COMPACT_BUDGET, runs)
            self.assertFalse(out["overBudget"], runs)
            self.assertEqual(out["manifestMissing"], len(remaining) - len(shown))
            if out["manifestMissing"]:
                self.assertFalse(out["manifestComplete"])
                self.assertEqual(out["candidatesCut"]["count"], out["manifestMissing"])
                self.assertNotIn("preservedCut", out)
            else:
                self.assertTrue(out["manifestComplete"])
                self.assertNotIn("candidatesCut", out)
            self.assertTrue(shown <= remaining)
            remaining -= shown
            self.assertLess(runs, 20)
        self.assertGreater(runs, 1)

    @staticmethod
    def _repo_report(merged, kept):
        """What `stale_report` holds for `merged` branches with a remote copy and `kept` unmerged
        ones: each branch sits in its name list and in the manifest."""
        from quenching.git.stale import _groups, _manifest
        merged_rows = [{"branch": b, "reasons": ["merged"]} for b in merged]
        report = {"ok": True, "base": "develop", "remote": "origin", "prLookup": "ok",
                  "staleBranches": merged_rows,
                  "keptBranches": [{"branch": b, "reasons": ["unmerged-commits"]} for b in kept],
                  "remoteBranches": [{"remote": "origin", **b} for b in merged_rows],
                  "orphanWorktrees": [], "unregisteredWorktrees": []}
        with mock.patch("quenching.git.stale._git", return_value="a" * 40 + "\n"):
            manifest = _manifest("/repo", "origin", report, [], [])
        report.update(worktrees=[], heldSlots=[], manifest=manifest, groups=_groups(manifest))
        return report

    def _clean_until_empty(self, merged, kept):
        """Prune every candidate shown, rebuild the report, repeat; returns the rounds."""
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        local, remote, rounds = set(merged), set(merged), 0
        while local or remote:
            report = self._repo_report(sorted(local | remote), kept)
            report["staleBranches"] = [b for b in report["staleBranches"] if b["branch"] in local]
            report["remoteBranches"] = [b for b in report["remoteBranches"] if b["branch"] in remote]
            report["manifest"] = [
                e for e in report["manifest"] if e["status"] == "preserved"
                or (e["ref"] in local if e["kind"] == "branch"
                    else e["ref"].removeprefix("origin/") in remote)]
            before = json.dumps(report)
            out = _compact(report)
            rounds += 1
            self.assertEqual(json.dumps(report), before)
            self.assertLessEqual(len(dump(out)), COMPACT_BUDGET, rounds)
            self.assertFalse(out["overBudget"], rounds)
            for key in ("staleBranches", "keptBranches", "remoteBranches"):
                self.assertEqual(len(out[key]) + out.get("listsCut", {}).get(key, 0),
                                 len(report[key]), key)
            self.assertEqual(len(out["manifest"]) + out["manifestMissing"], len(report["manifest"]))
            shown = [e for e in out["manifest"] if e["status"] == "candidate"]
            self.assertEqual(len(shown) + out.get("candidatesCut", {}).get("count", 0),
                             len(local) + len(remote))
            self.assertTrue(shown, rounds)
            for e in shown:
                self.assertTrue(e["id"] and e["tip"] and e["reasons"] and e["action"]["cq"])
                (local if e["kind"] == "branch" else remote).discard(
                    e["ref"].removeprefix("origin/"))
            self.assertLess(rounds, 30)
        return rounds

    def test_350_merged_branches_with_remote_copies_are_cleaned_to_zero(self):
        merged = [f"plan/{n}-uma-branch-mergeada-com-nome-longo-de-spec" for n in range(350)]
        self.assertGreater(self._clean_until_empty(merged, []), 1)

    def test_600_kept_branches_never_hide_the_ten_merged_ones(self):
        merged = [f"plan/{n}-mergeada" for n in range(10)]
        kept = [f"plan/{n}-uma-branch-local-nao-mergeada-com-nome" for n in range(600)]
        self.assertEqual(self._clean_until_empty(merged, kept), 1)

    def test_the_lists_fall_after_the_preserved_rows_and_before_any_candidate(self):
        from quenching.git.stale import _compact
        merged = [f"plan/{n}-mergeada" for n in range(10)]
        kept = [f"plan/{n}-uma-branch-local-nao-mergeada-com-nome" for n in range(600)]
        out = _compact(self._repo_report(merged, kept))
        self.assertEqual(out["preservedCut"]["count"], 600)
        self.assertEqual((out["listsCut"]["staleBranches"], out["listsCut"]["remoteBranches"]),
                         (10, 10))
        self.assertTrue(0 < out["listsCut"]["keptBranches"] < 600)
        self.assertNotIn("candidatesCut", out)
        small = _compact(self._repo_report(merged, kept[:120]))
        self.assertIn("preservedCut", small)
        self.assertNotIn("listsCut", small)
        self.assertEqual(len(small["keptBranches"]), 120)

    def test_the_last_candidate_stays_at_every_edge_where_the_rest_fits(self):
        """The uncuttable part grows until one candidate row no longer fits beside it."""
        from quenching.git.stale import COMPACT_BUDGET, _compact, _size
        over = 0
        bare = _size(_compact(self._synthetic_report(0, 0)))
        for room in range(600, 150, -7):
            report = self._synthetic_report(3, 0)
            report["orphanWorktrees"] = ["x" * (COMPACT_BUDGET - bare - room)]
            report.update(worktrees=[], heldSlots=[], groups=[])
            out = _compact(report)
            self.assertTrue(out["manifest"], room)
            self.assertEqual(len(out["manifest"]) + out["manifestMissing"], 3)
            self.assertEqual(out["overBudget"], _size(out) > COMPACT_BUDGET)
            if out["overBudget"]:
                over += 1
                self.assertEqual(len(out["manifest"]), 1)
        self.assertGreater(over, 0)

    def test_the_printed_actions_clean_a_real_repository_to_zero_round_by_round(self):
        from quenching.git import stale
        origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
        _run(self.repo, "remote", "add", "origin", origin)
        for n in range(6):
            _merged_branch(self.repo, f"merged-{n}")
            _run(self.repo, "push", "-q", "origin", f"merged-{n}")
        base = stale.branch_flow(self.repo)["base"]
        for n in range(20):
            _run(self.repo, "checkout", "-q", "-b", f"kept-{n}", base)
            _run(self.repo, "commit", "-q", "--allow-empty", "-m", f"kept {n}")
        _run(self.repo, "checkout", "-q", base)
        _run(self.repo, "push", "-q", "origin", base)
        rounds = pruned = 0
        while True:
            os.chdir(self.repo)
            text = io.StringIO()
            with NO_PRS, mock.patch.object(stale, "COMPACT_BUDGET", 2_000), \
                    contextlib.redirect_stdout(text):
                stale.cmd_stale(SimpleNamespace(json=True, remote=None, full=True))
            out = json.loads(text.getvalue())
            shown = [e for e in out["manifest"] if e["status"] == "candidate"]
            if not shown:
                break
            rounds += 1
            self.assertLess(rounds, 13)
            for e in shown:
                flags = dict(zip(e["action"]["cq"][3::2], e["action"]["cq"][4::2]))
                code, said = _prune(self.repo, branch=flags.get("--branch"),
                                    remote_branch=flags.get("--remote-branch"),
                                    expect_tip=flags["--expect-tip"], id=e["id"])
                self.assertEqual(code, 0, said)
                pruned += 1
        self.assertEqual(pruned, 12)
        self.assertGreater(rounds, 1)
        self.assertNotIn("candidatesCut", out)
        self.assertEqual([b for b in stale._local_branches(self.repo) if b.startswith("merged-")], [])

    def test_informative_fields_stay_when_the_whole_fits(self):
        from quenching.git.stale import _compact
        out = _compact(self._synthetic_report(10, 1, paths=2))
        self.assertTrue(out["worktrees"] and out["heldSlots"] and out["groups"])
        self.assertTrue(out["manifestComplete"])

    def test_the_uncuttable_part_over_the_budget_is_emitted_whole_and_flagged(self):
        from quenching.git.stale import COMPACT_BUDGET, _compact
        from quenching.mcp.server import dump
        report = self._synthetic_report(5, 12, paths=400)
        out = _compact(report)
        self.assertGreater(len(dump(out)), COMPACT_BUDGET)
        self.assertTrue(out["overBudget"])
        worktrees = [e for e in out["manifest"] if e["kind"] == "worktree"]
        self.assertEqual(len(worktrees), 12)
        self.assertTrue(all(e["ignored"]["unrecognized"]["count"] == 400 for e in worktrees))
        self.assertTrue(all(len(e["ignored"]["workarea"]) == 3 for e in worktrees))
        self.assertEqual(out["manifestMissing"], 4)
        self.assertFalse(out["manifestComplete"])
        self.assertEqual(out["omitted"], ["action.argv", "heldSlots", "worktrees", "groups"])

    def test_the_shortest_candidate_survives_the_mcp_guard_when_the_rest_passes_the_budget(self):
        from quenching.git.stale import _compact
        from quenching.mcp.server import MAX_CHARS, dump, guard
        report = self._synthetic_report(5, 12, paths=400)
        report["manifest"] = report["manifest"][5:] + report["manifest"][:5]
        report["manifest"][-2]["ref"] = "origin/b"
        report["unregisteredWorktrees"] = [{"path": "/w" + "x" * 900, "branch": None, "size": 1}] * 80
        out = _compact(report)
        self.assertGreater(len(dump(out)), MAX_CHARS)
        self.assertTrue(out["overBudget"])
        shown = [e for e in out["manifest"] if e["status"] == "candidate"]
        self.assertEqual([e["ref"] for e in shown], ["origin/b"])
        self.assertEqual(out["candidatesCut"]["count"], 4)
        self.assertEqual(len(out["unregisteredWorktrees"]), 80)
        cut = guard(out, "")
        self.assertTrue(cut["truncated"])
        for part in (dump(shown[0]), '"overBudget":true', '"manifestMissing":4', '"candidatesCut":'):
            self.assertIn(part, cut["text"])

    def test_1500_undeclared_files_do_not_hide_the_candidate_from_the_mcp_tool(self):
        from quenching.mcp import catalog
        self._exclude("*.tmp")
        _merged_branch(self.repo, "merged-branch-with-a-longer-name")
        _merged_branch(self.repo, "m")
        path = self._worktree()
        for n in range(1500):
            pathlib.Path(path, f"um-arquivo-ignorado-sem-declaracao-{n:04d}.tmp").touch()
        with NO_PRS:
            answer, _error = catalog.call("git_stale", {"full": True}, self.repo)
        self.assertTrue(answer["truncated"])
        head = answer["text"]
        self.assertIn('"overBudget":true', head)
        row = json.JSONDecoder().raw_decode(head, head.index('"manifest":[') + len('"manifest":['))[0]
        self.assertEqual((row["ref"], row["status"]), ("m", "candidate"))
        code, said = _prune(self.repo, branch="m", expect_tip=row["tip"], id=row["id"])
        self.assertEqual(code, 0, said)

    def test_a_manifest_that_fits_is_declared_complete(self):
        from quenching.git.stale import _compact
        out = _compact({"ok": True, "worktrees": [], "heldSlots": [], "groups": [],
                        "manifest": []})
        self.assertTrue(out["manifestComplete"])
        self.assertEqual(out["manifestMissing"], 0)
        self.assertEqual(out["omitted"], [])

    def test_top_dirs_counts_paths_under_each_top_level_entry(self):
        from quenching.git.stale import _top_dirs
        got = _top_dirs(["a/b/c", "a/d", "a/", "x.pyc", ".venv/"])
        self.assertEqual(got["count"], 5)
        self.assertEqual(got["top"][0], {"path": "a/", "count": 3})

    def test_dirty_untracked_locked_and_unmerged_worktrees_are_preserved_with_reasons(self):
        dirty = self._worktree("dirty", "dirty-b")
        pathlib.Path(dirty, "x.txt").write_text("x\n", encoding="utf-8")
        locked = self._worktree("locked", "locked-b")
        _run(self.repo, "worktree", "lock", locked)
        ahead = self._worktree("ahead", "ahead-b")
        pathlib.Path(ahead, "y.txt").write_text("y\n", encoding="utf-8")
        _run(ahead, "add", "y.txt")
        _run(ahead, "commit", "-q", "-m", "ahead")
        report = self._report()
        self.assertIn("untracked-files", self._row(report, dirty)["blockers"])
        self.assertIn("locked", self._row(report, locked)["blockers"])
        self.assertIn("unmerged-head", self._row(report, ahead)["blockers"])
        self.assertFalse(any(w["eligible"] for w in report["worktrees"]))

    def test_a_worktree_outside_the_pool_is_marked_without_changing_its_eligibility(self):
        path = self._worktree()
        slot = os.path.realpath(os.path.join(self.tmp, "repo-slot-1"))
        _run(self.repo, "worktree", "add", "-q", "-b", "slot-b", slot)
        harness = os.path.realpath(os.path.join(self.repo + ".worktrees", "h"))
        _run(self.repo, "worktree", "add", "-q", "-b", "h-b", harness)
        report = self._report()
        self.assertTrue(self._row(report, path)["outsidePool"])
        self.assertTrue(self._row(report, path)["eligible"])
        self.assertFalse(self._row(report, slot)["outsidePool"])
        self.assertFalse(self._row(report, harness)["outsidePool"])
        entry = next(e for e in report["manifest"] if e["ref"] == path)
        self.assertTrue(entry["outsidePool"])
        self.assertEqual(["merged-clean"], entry["reasons"])

    def test_an_opencode_worktree_is_named_collected_when_clean_and_migrated_when_kept(self):
        from quenching.git.stale import cmd_stale
        clean = os.path.join(self.tmp, "opencode", "worktree", "h1", "brave-fox")
        dirty = os.path.join(self.tmp, "opencode", "worktree", "h1", "calm-owl")
        for path in (clean, dirty):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _run(self.repo, "worktree", "add", "-q", "--detach", path)
        clean, dirty = os.path.realpath(clean), os.path.realpath(dirty)
        pathlib.Path(dirty, "x.txt").write_text("x\n", encoding="utf-8")
        plain = self._worktree()
        report = self._report()
        row = self._row(report, clean)
        self.assertEqual(row["harness"], "opencode")
        self.assertTrue(row["outsidePool"] and row["eligible"], row["blockers"])
        entry = next(e for e in report["manifest"] if e["ref"] == clean)
        self.assertEqual((entry["harness"], entry["reasons"]), ("opencode", ["merged-clean"]))
        self.assertIsNone(self._row(report, plain)["harness"])
        os.chdir(self.repo)
        out = io.StringIO()
        with NO_PRS, contextlib.redirect_stdout(out):
            cmd_stale(SimpleNamespace(json=False, remote=None, full=False))
        text = out.getvalue()
        self.assertIn(f"{clean} (detached, candidate, outside-pool: opencode)", text)
        self.assertIn(f"migrate: commit the work on a branch there, `git -C {dirty} switch", text)
        self.assertNotIn(f"git -C {clean} switch", text)

    def test_a_tracked_change_blocks_with_its_own_reason(self):
        path = self._worktree()
        pathlib.Path(path, "a.txt").write_text("changed\n", encoding="utf-8")
        report = self._report()
        self.assertIn("tracked-changes", self._row(report, path)["blockers"])

    def test_unavailable_pr_lookup_blocks_worktrees_and_recommends_nothing(self):
        path = self._worktree()
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=None):
            report = stale_report(self.repo)
        self.assertIn("pr-lookup-unavailable", self._row(report, path)["blockers"])
        self.assertFalse(any(e["recommended"] for e in report["manifest"]))

    def test_open_pr_blocks_and_main_and_current_checkouts_are_not_assessed(self):
        path = self._worktree()
        with mock.patch("quenching.git.stale._open_pr_heads", return_value={"wt-branch"}):
            report = stale_report(self.repo)
        self.assertIn("open-pr", self._row(report, path)["blockers"])
        self.assertEqual([w["path"] for w in report["worktrees"]], [path])

    def test_the_primary_behind_the_integration_branch_is_never_offered(self):
        config = pathlib.Path(self.repo, ".agents", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"backend": "git", "shared": {"git": {
            "integrationBranch": "develop", "releaseBranch": "main"}}}) + "\n", encoding="utf-8")
        _run(self.repo, "checkout", "-q", "-b", "develop")
        _merged_branch(self.repo, "feature")          # merges into main …
        _run(self.repo, "checkout", "-q", "develop")
        _run(self.repo, "merge", "-q", "--no-ff", "-m", "back-merge", "main")
        _run(self.repo, "checkout", "-q", "-b", "elsewhere")
        report = self._report()
        refs = {e["ref"] for e in report["manifest"] if e["kind"] == "branch"}
        self.assertNotIn("main", refs)
        self.assertNotIn("develop", refs)
        self.assertIn("feature", refs)

    def test_manifest_dates_the_observed_tip_and_keeps_legacy_lists(self):
        _merged_branch(self.repo, "merged")
        report = self._report()
        entry = next(e for e in report["manifest"] if e["ref"] == "merged")
        sha = subprocess.run(["git", "rev-parse", "merged"], cwd=self.repo, capture_output=True,
                             text=True).stdout.strip()
        self.assertEqual(entry["tip"], sha)
        self.assertRegex(entry["tipDate"], r"^\d{4}-\d{2}-\d{2}T")
        self.assertIn("%cI", entry["dateSource"])
        self.assertTrue(entry["recommended"])
        self.assertEqual(report["staleBranches"], [{"branch": "merged", "reasons": ["merged"]}])
        group = next(g for g in report["groups"] if g["kind"] == "branch")
        self.assertEqual(group["ids"], [entry["id"]])


class Revalidation(RepoCase):
    def test_a_moved_tip_is_refused_and_the_branch_stands(self):
        _merged_branch(self.repo, "merged")
        old = subprocess.run(["git", "rev-parse", "merged"], cwd=self.repo, capture_output=True,
                             text=True).stdout.strip()
        code, _ = _prune(self.repo, branch="merged", expect_tip="0" * 40)
        self.assertEqual(code, 2)
        self.assertIn("merged", subprocess.run(["git", "branch"], cwd=self.repo,
                                               capture_output=True, text=True).stdout)
        code, _ = _prune(self.repo, branch="merged", expect_tip=old, id=entry_id("branch", "merged"))
        self.assertEqual(code, 0)

    def test_an_id_that_names_another_target_is_refused(self):
        _merged_branch(self.repo, "merged")
        code, out = _prune(self.repo, branch="merged", id=entry_id("branch", "other"))
        self.assertEqual(code, 2)
        self.assertIn("git-prune-id-mismatch", out)

    def test_a_live_worktree_needs_inactivity_confirmation_and_its_tip(self):
        path = os.path.realpath(os.path.join(self.tmp, "wt"))
        _run(self.repo, "worktree", "add", "-q", "-b", "wt-b", path)
        tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True,
                             text=True).stdout.strip()
        code, out = _prune(self.repo, worktree=path, expect_tip=tip)
        self.assertEqual((code, "git-prune-inactivity-unconfirmed" in out), (2, True))
        code, out = _prune(self.repo, worktree=path, confirm_inactive=True)
        self.assertEqual((code, "git-prune-tip-required" in out), (2, True))
        code, _ = _prune(self.repo, worktree=path, expect_tip="1" * 40, confirm_inactive=True)
        self.assertEqual(code, 2)
        self.assertTrue(os.path.isdir(path))
        code, _ = _prune(self.repo, worktree=path, expect_tip=tip, confirm_inactive=True,
                         id=entry_id("worktree", path))
        self.assertEqual(code, 0)
        self.assertFalse(os.path.isdir(path))

    def test_a_dirty_worktree_is_not_reported_so_it_is_refused(self):
        path = os.path.realpath(os.path.join(self.tmp, "wt"))
        _run(self.repo, "worktree", "add", "-q", "-b", "wt-b", path)
        pathlib.Path(path, "u.txt").write_text("u\n", encoding="utf-8")
        tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True,
                             text=True).stdout.strip()
        code, _ = _prune(self.repo, worktree=path, expect_tip=tip, confirm_inactive=True)
        self.assertEqual(code, 2)
        self.assertTrue(os.path.isdir(path))


class FreeSlots(RepoCase):
    def _free_slot(self, n):
        path = os.path.realpath(os.path.join(self.tmp, f"repo-slot-{n}"))
        _run(self.repo, "worktree", "add", "-q", "--detach", "--lock",
             "--reason", "quenching: available", path, "HEAD")
        return path

    def _five_free_slots(self):
        # The default floor preserves the four lowest-numbered free slots; the fifth is the
        # candidate a cleanup may remove.
        paths = [self._free_slot(n) for n in range(1, 6)]
        return paths, paths[-1]

    def test_the_pool_lock_does_not_block_eligibility(self):
        paths = [self._free_slot(n) for n in range(1, 6)]
        with NO_PRS:
            report = stale_report(self.repo)
        row = next(w for w in report["worktrees"] if w["path"] == paths[4])
        self.assertTrue(row["eligible"], row["blockers"])
        held = next(w for w in report["worktrees"] if w["path"] == paths[0])
        self.assertIn("slot-floor", held["blockers"])

    def test_prune_unlocks_a_free_slot_before_removing_it(self):
        _slots, candidate = self._five_free_slots()
        tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=candidate, capture_output=True,
                             text=True).stdout.strip()
        code, out = _prune(self.repo, worktree=candidate, expect_tip=tip, confirm_inactive=True,
                           id=entry_id("worktree", candidate))
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.isdir(candidate))

    def test_a_failed_removal_puts_the_pool_lock_back(self):
        _slots, candidate = self._five_free_slots()
        tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=candidate, capture_output=True,
                             text=True).stdout.strip()
        real = cmd_prune.__globals__["_git_run"]

        def fake(cwd, *argv, **kw):
            if "worktree" in argv and "remove" in argv:
                return 1, "", "boom"
            return real(cwd, *argv, **kw)

        with mock.patch("quenching.git.prune._git_run", side_effect=fake):
            code, _out = _prune(self.repo, worktree=candidate, expect_tip=tip,
                                confirm_inactive=True, id=entry_id("worktree", candidate))
        self.assertEqual(code, 1)
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.repo,
                                capture_output=True, text=True).stdout
        self.assertIn("quenching: available", listed)
        self.assertTrue(os.path.isdir(candidate))

    def _unlocked_candidate(self):
        _slots, candidate = self._five_free_slots()
        _run(self.repo, "worktree", "unlock", candidate)
        tip = subprocess.run(["git", "rev-parse", "HEAD"], cwd=candidate, capture_output=True,
                             text=True).stdout.strip()
        return candidate, tip

    def test_prune_removes_a_free_slot_that_carries_no_lock(self):
        candidate, tip = self._unlocked_candidate()
        code, out = _prune(self.repo, worktree=candidate, expect_tip=tip, confirm_inactive=True,
                           id=entry_id("worktree", candidate))
        self.assertEqual(code, 0, out)
        self.assertNotIn("git-prune-unlock-failed", out)
        self.assertFalse(os.path.isdir(candidate))

    def test_a_failed_removal_of_an_unlocked_slot_adds_no_lock(self):
        candidate, tip = self._unlocked_candidate()
        real = cmd_prune.__globals__["_git_run"]

        def fake(cwd, *argv, **kw):
            if "worktree" in argv and "remove" in argv:
                return 1, "", "boom"
            return real(cwd, *argv, **kw)

        with mock.patch("quenching.git.prune._git_run", side_effect=fake):
            code, _out = _prune(self.repo, worktree=candidate, expect_tip=tip,
                                confirm_inactive=True, id=entry_id("worktree", candidate))
        self.assertEqual(code, 1)
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.repo,
                                capture_output=True, text=True).stdout
        block = next(b for b in listed.split("\n\n") if candidate in b)
        self.assertNotIn("locked", block)
        self.assertTrue(os.path.isdir(candidate))


class CommandBody(unittest.TestCase):
    def test_cleanup_shows_dates_groups_and_separate_worktree_confirmation(self):
        text = CLEANUP_COMMAND.read_text(encoding="utf-8")
        for needle in ("manifest", "expect_tip=", "confirm_inactive=true", "tipDate", "groups"):
            self.assertIn(needle, text)
        self.assertNotIn("git branch -D", text.replace("Never `git branch -D`", ""))

    def test_cleanup_stops_only_when_the_manifest_is_empty(self):
        text = " ".join(CLEANUP_COMMAND.read_text(encoding="utf-8").split())
        self.assertIn("`manifest` empty", text)
        self.assertNotIn("All four lists", text)

    def test_cleanup_gives_worktrees_their_own_decision_and_shows_both_ignored_classes(self):
        text = " ".join(CLEANUP_COMMAND.read_text(encoding="utf-8").split())
        for needle in ("D1", "D2", "D3", "ignored.regenerable", "ignored.unrecognized",
                       "ignored-content-unrecognized", "kept — not removable"):
            self.assertIn(needle, text)

    def test_cleanup_offers_archived_slots_as_their_own_decision(self):
        text = " ".join(CLEANUP_COMMAND.read_text(encoding="utf-8").split())
        for needle in ("D4 — archived slots", "kind: slot", "archived-holder",
                       "git_external(verb=\"prune\", slot=", ".quenching/handoff/", "process-in-slot"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
