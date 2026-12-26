"""`cq git stale` reads each fact once, and `cq git prune` reads only its own target's: the git
process count does not grow with the branches, and both judge alike."""
from __future__ import annotations

import contextlib
import io
import os
import pathlib
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.git import stale
from quenching.git.audit import _reflog
from quenching.git.prune import cmd_prune
from test_git import RepoCase, _merged_branch, _run

NO_PRS = mock.patch("quenching.git.stale._open_pr_heads", return_value=set())


@contextlib.contextmanager
def _git_processes():
    """Every git process started inside, as its argv."""
    seen: list[list[str]] = []
    real = subprocess.Popen.__init__

    def init(self, args, *rest, **kw):
        if not isinstance(args, str) and os.path.basename(str(args[0])) in ("git", "git.exe"):
            seen.append(list(args[1:]))
        real(self, args, *rest, **kw)

    with mock.patch.object(subprocess.Popen, "__init__", init):
        yield seen


def _prune(repo, **kw):
    args = SimpleNamespace(branch=None, worktree=None, remote_branch=None, remote="origin",
                           expect_tip=None, id=None, confirm_inactive=False, json=True)
    vars(args).update(kw)
    os.chdir(repo)
    out = io.StringIO()
    with NO_PRS, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cmd_prune(args)
    return code, out.getvalue()


class Processes(RepoCase):
    def setUp(self):
        super().setUp()
        origin = os.path.join(self.tmp, "origin.git")
        os.makedirs(origin)
        _run(origin, "init", "-q", "--bare")
        _run(self.repo, "remote", "add", "origin", origin)

    def _branches(self, first: int, last: int):
        for n in range(first, last):
            _merged_branch(self.repo, f"done/{n}")
            _run(self.repo, "branch", "-q", f"cut/{n}", "main")
        _run(self.repo, "push", "-q", "origin", "--all")

    def _count(self) -> int:
        os.chdir(self.repo)
        with NO_PRS, _git_processes() as seen:
            stale.stale_report(self.repo)
        return len(seen)

    def test_stale_starts_as_many_processes_for_many_branches_as_for_few(self):
        self._branches(0, 2)
        few = self._count()
        self._branches(2, 12)
        self.assertEqual(self._count(), few)

    def test_prune_of_one_branch_starts_a_fixed_small_number(self):
        counts = []
        for first, last in ((0, 2), (2, 12)):
            self._branches(first, last)
            with _git_processes() as seen:
                code, out = _prune(self.repo, branch=f"done/{first}")
            self.assertEqual(code, 0, out)
            self.assertFalse([a for a in seen if "status" in a or "show" in a], seen)
            counts.append(len(seen))
        self.assertEqual(counts[0], counts[1])
        self.assertLessEqual(counts[0], 30)

    def test_prune_of_one_remote_branch_does_not_grow_with_the_branches(self):
        counts = []
        for first, last in ((0, 2), (2, 12)):
            self._branches(first, last)
            with _git_processes() as seen:
                code, out = _prune(self.repo, remote_branch=f"done/{first}")
            self.assertEqual(code, 0, out)
            counts.append(len(seen))
        self.assertEqual(counts[0], counts[1])


class BatchedReads(RepoCase):
    """The one read of all tips and reflogs answers as the per-ref commands do."""

    def setUp(self):
        super().setUp()
        _merged_branch(self.repo, "fix/nested/done")
        _run(self.repo, "branch", "-q", "cut", "main")
        _run(self.repo, "branch", "-q", "twin", "fix/nested/done")
        _run(self.repo, "tag", "cut", "fix/nested/done")   # shadows the short name
        _run(self.repo, "branch", "-q", "no-reflog", "main")
        os.remove(os.path.join(self.repo, ".git", "logs", "refs", "heads", "no-reflog"))
        self.refs = [f"refs/heads/{b}" for b in
                     ("main", "cut", "twin", "no-reflog", "fix/nested/done", "absent")]

    def test_tips_dates_and_reflogs_match_the_per_ref_reads(self):
        facts = stale._Facts(self.repo)
        for ref in self.refs:
            tip = stale._git(self.repo, "rev-parse", "--verify", "--quiet", ref).strip() or None
            self.assertEqual(facts.tip(ref), tip, ref)
            self.assertEqual(facts.reflog(ref), _reflog(self.repo, ref), ref)
            if tip:
                self.assertEqual(facts.dates()[tip],
                                 stale._git(self.repo, "show", "-s", "--format=%cI", tip).strip())

    def test_an_unanswered_batch_falls_back_to_the_per_ref_read(self):
        real = stale._git_run

        def fail(cwd, *argv, **kw):
            if "for-each-ref" in argv or "-g" in argv:
                return 128, "", "boom"
            return real(cwd, *argv, **kw)

        with mock.patch("quenching.git.stale._git_run", side_effect=fail):
            facts = stale._Facts(self.repo)
            for ref in self.refs:
                self.assertEqual(facts.reflog(ref), _reflog(self.repo, ref), ref)
                self.assertEqual(
                    facts.tip(ref),
                    stale._git(self.repo, "rev-parse", "--verify", "--quiet", ref).strip() or None)


class SameVerdict(RepoCase):
    """What prune judges for one target is what the report says about it."""

    def test_each_branch_is_listed_alone_as_in_the_report(self):
        origin = os.path.join(self.tmp, "origin.git")
        os.makedirs(origin)
        _run(origin, "init", "-q", "--bare")
        _run(self.repo, "remote", "add", "origin", origin)
        for name in ("merged", "gone", "held"):
            _merged_branch(self.repo, name)
        _run(self.repo, "branch", "-q", "cut", "main")
        _run(self.repo, "checkout", "-q", "-b", "unmerged")
        _run(self.repo, "commit", "-qm", "u", "--allow-empty")
        _run(self.repo, "checkout", "-q", "main")
        _run(self.repo, "push", "-q", "-u", "origin", "main", "merged", "gone")
        _run(self.repo, "push", "-q", "origin", "--delete", "gone")
        path = os.path.join(self.tmp, "wt")
        _run(self.repo, "worktree", "add", "-q", path, "held")
        os.chdir(self.repo)
        with NO_PRS:
            report = stale.stale_report(self.repo)
            for branch in ("merged", "gone", "held", "cut", "unmerged", "main", "absent"):
                alone = stale.target_report(self.repo, "origin", branch=branch)
                for key in ("staleBranches", "keptBranches"):
                    self.assertEqual(alone[key], [b for b in report[key] if b["branch"] == branch])
                alone = stale.target_report(self.repo, "origin", remote_branch=branch)
                self.assertEqual(alone["remoteBranches"],
                                 [b for b in report["remoteBranches"] if b["branch"] == branch])

    def test_each_slot_worktree_is_judged_alone_as_in_the_report(self):
        config = pathlib.Path(self.repo, ".claude", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{"shared": {"worktreeSlots": {"min": 2}}}', encoding="utf-8")
        _run(self.repo, "add", ".claude")
        _run(self.repo, "commit", "-qm", "config")
        paths = []
        for n in range(1, 6):
            path = os.path.join(os.path.dirname(self.repo),
                                f"{os.path.basename(self.repo)}-slot-{n}")
            _run(self.repo, "worktree", "add", "-q", "--detach", path, "main")
            self.addCleanup(_run, self.repo, "worktree", "remove", "--force", "--force", path)
            paths.append(path)
        pathlib.Path(paths[1], "dirty").write_text("x", encoding="utf-8")
        _run(self.repo, "worktree", "lock", "--reason", "mine", paths[3])
        os.chdir(self.repo)
        with NO_PRS:
            rows = stale.stale_report(self.repo)["worktrees"]
        self.assertEqual([w["eligible"] for w in rows], [False, False, False, False, True])
        for row in rows:
            alone = stale._assess_worktrees(self.repo, "main", set(), only=row["path"])
            self.assertEqual(alone, [row])


if __name__ == "__main__":
    unittest.main()
