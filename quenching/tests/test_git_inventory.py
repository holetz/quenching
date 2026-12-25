"""`cq git inventory` (spec 2696): what the integration branch carries and the primary does not yet,
read from git alone, over real throwaway repositories with a bare `origin`.

`Flow` builds the history the promotion verbs read; `test_git_promotion_branch.py` reuses it."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import git as common_git
from quenching.git.inventory import InventoryRefusal, _human, build_inventory, identify

CQ = str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq")
FLOW = {"flow": "integration", "base": "develop", "releaseBranch": "main"}
SELECTIVE = {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main",
                                "promotion": "selective"}}}


def git(cwd: str, *argv: str, check: bool = True, env: dict | None = None) -> str:
    proc = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", env=env)
    if check and proc.returncode != 0:
        raise AssertionError(f"git {' '.join(argv)}: {proc.stderr}")
    return proc.stdout


@contextlib.contextmanager
def failing_git(*needles: str):
    """Every `git` call whose arguments hold all of `needles` exits 128, whichever helper runs it."""
    def failing(real):
        def run(argv, *args, **kwargs):
            if argv[0] == "git" and all(any(n in word for word in argv[1:]) for n in needles):
                text = kwargs.get("text")
                return subprocess.CompletedProcess(argv, 128, "" if text else b"",
                                                   "fatal: boom" if text else b"fatal: boom")
            return real(argv, *args, **kwargs)
        return run

    with mock.patch("subprocess.run", failing(subprocess.run)), \
            mock.patch.object(common_git, "run_network", failing(common_git.run_network)):
        yield


class Flow:
    """A clone of a bare `origin` holding `main` and `develop`, with helpers to merge a spec
    branch into `develop` and to copy commits onto `main`."""

    def __init__(self, case: unittest.TestCase) -> None:
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.bare = os.path.join(tmp.name, "origin.git")
        self.repo = os.path.join(tmp.name, "repo")
        git(tmp.name, "init", "-q", "--bare", "-b", "main", self.bare)
        git(tmp.name, "init", "-q", "-b", "main", self.repo)
        for key, value in (("user.email", "t@example.com"), ("user.name", "T"),
                           ("commit.gpgsign", "false"),
                           ("core.hooksPath", os.path.join(self.repo, ".git", "hooks"))):
            git(self.repo, "config", key, value)
        git(self.repo, "remote", "add", "origin", self.bare)
        self.write("README.md", "seed\n")
        self.commit("init")
        git(self.repo, "branch", "develop")
        self.push()

    def write(self, path: str, text: str) -> None:
        full = pathlib.Path(self.repo, path)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text, encoding="utf-8")
        git(self.repo, "add", path)

    def commit(self, subject: str, *, date: str | None = None) -> str:
        env = None
        if date:
            env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        git(self.repo, "commit", "-q", "--no-verify", "-m", subject, env=env)
        return self.head()

    def head(self, ref: str = "HEAD") -> str:
        return git(self.repo, "rev-parse", ref).strip()

    def push(self) -> None:
        git(self.repo, "push", "-q", "-f", "origin", "main", "develop")
        git(self.repo, "fetch", "-q", "origin")

    def spec(self, branch: str, files: dict[str, str], *, subject: str | None = None,
             body: str = "", task: str = "1.1 work", date: str | None = None) -> dict:
        """Cut `branch` from develop, commit `files` under a task subject, merge it with a merge
        commit; returns `{commit, merge}`."""
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", branch)
        for path, text in files.items():
            self.write(path, text)
        commit = self.commit(f"{branch}: {task}", date=date)
        git(self.repo, "checkout", "-q", "develop")
        message = subject or f"Merge pull request #1 from owner/{branch}"
        env = None
        if date:
            env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        args = ["merge", "-q", "--no-ff", "--no-verify", "-m", message]
        if body:
            args += ["-m", body]
        git(self.repo, *args, branch, env=env)
        merge = self.head()
        self.push()
        return {"commit": commit, "merge": merge}

    def direct(self, files: dict[str, str], subject: str) -> str:
        git(self.repo, "checkout", "-q", "develop")
        for path, text in files.items():
            self.write(path, text)
        sha = self.commit(subject)
        self.push()
        return sha

    def copy(self, sha: str, *, trailer: bool = True) -> str:
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "cherry-pick", *(["-x"] if trailer else []), sha)
        new = self.head()
        self.push()
        return new

    def hotfix(self, files: dict[str, str], subject: str = "fix: hotfix on main") -> str:
        git(self.repo, "checkout", "-q", "main")
        for path, text in files.items():
            self.write(path, text)
        sha = self.commit(subject)
        self.push()
        return sha

    def back_merge(self) -> None:
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge branch 'main' into develop", "main")
        self.push()

    def declare(self, cfg: dict) -> None:
        path = pathlib.Path(self.repo, ".agents", "quenching.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"backend": "git", **cfg}), encoding="utf-8")

    def inventory(self, cfg: dict | None = None, now: datetime | None = None) -> dict:
        return build_inventory(self.repo, cfg or SELECTIVE, FLOW, now=now)


def doubtful(payload: dict) -> list[str]:
    return [row["spec"] for row in payload["doubtful"]]


def ids(payload: dict) -> list[str]:
    return [row["spec"] for row in payload["specs"]]


class Identification(unittest.TestCase):
    """The chain: the merged branch, then `Related work items`, then the commits' subject anchor."""

    def test_the_branch_in_the_subject(self):
        for subject in ("Merge pull request #12 from owner/plan/101-a",
                        "Merge pull request 12 from plan/101-a into develop",
                        "Merge branch 'plan/101-a' into develop",
                        "Merge pull request #3 from org/feat/101-thing",
                        "plan/101-a: merge (merge)", "fix/101-thing: merge (merge)"):
            with self.subTest(subject=subject):
                self.assertEqual(identify(subject, "", []), ("101", "branch"))

    def test_the_azure_work_item_then_the_subject_anchor(self):
        self.assertEqual(identify("Merged PR 7: title", "x\n\nRelated work items: #104", []),
                         ("104", "workItem"))
        commits = [{"subject": "plan/105-x: 1.1 work"}]
        self.assertEqual(identify("Merged PR 8: title", "", commits), ("105", "subject"))
        self.assertEqual(identify("Merge pull request #9 from owner/topic", "", []), (None, None))


class Inventory(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)

    def test_three_specs_in_entry_order_with_date_age_commits_and_paths(self):
        old = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"}, date=old)
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.spec("plan/103-c", {"c.txt": "c\n"})
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["101", "102", "103"])
        first = out["specs"][0]
        self.assertEqual(first["merge"], a["merge"])
        self.assertEqual([c["sha"] for c in first["commits"]], [a["commit"]])
        self.assertEqual(first["paths"], ["a.txt"])
        self.assertEqual(first["identifiedBy"], "branch")
        self.assertEqual(first["merges"][0]["pr"], 1)
        self.assertGreaterEqual(first["ageDays"], 9)
        self.assertEqual(out["promotion"], "selective")
        self.assertEqual(out["range"], "origin/main..origin/develop")

    def test_promoted_by_trailer_or_by_patch_leaves_the_list(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        b = self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.spec("plan/103-c", {"c.txt": "c\n"})
        self.flow.copy(a["commit"], trailer=True)
        self.flow.copy(b["commit"], trailer=False)
        self.assertEqual(ids(self.flow.inventory()), ["103"])

    def test_the_trailer_wins_when_the_patch_changed(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.copy(a["commit"], trailer=True)
        git(self.flow.repo, "checkout", "-q", "main")
        self.flow.write("a.txt", "a regenerated\n")
        git(self.flow.repo, "commit", "-q", "--amend", "--no-edit", "--no-verify")
        self.flow.push()
        self.assertEqual(ids(self.flow.inventory()), [])

    def test_a_back_merge_brings_the_copies_and_the_spec_stays_promoted(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.copy(a["commit"])
        self.flow.back_merge()
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["102"])
        self.assertEqual(out["unowned"], [])

    def hotfix_copy(self, *, undone: bool) -> dict:
        """101 reaches `main` without the trailer (and `main` then deletes its file), before the
        back-merge."""
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.hotfix({"m.txt": "m\n"})          # or the copy is the very same commit
        self.flow.copy(a["commit"], trailer=False)
        if undone:
            git(self.flow.repo, "rm", "-q", "a.txt")
            self.flow.commit("fix: remove a")
            self.flow.push()
        return a

    def test_a_copy_without_the_trailer_stays_promoted_after_the_back_merge(self):
        for undone in (False, True):
            with self.subTest(undone=undone):
                self.flow = Flow(self)
                self.hotfix_copy(undone=undone)
                for merged in (False, True):
                    if merged:
                        self.flow.back_merge()
                    out = self.flow.inventory()
                    self.assertEqual((ids(out), doubtful(out)), (["102"], ["101"]))

    def test_a_patch_the_primary_had_before_the_commit_promotes_nothing(self):
        self.flow.hotfix({"a.txt": "a\n"})
        git(self.flow.repo, "rm", "-q", "a.txt")
        self.flow.commit("fix: remove a")
        self.flow.push()
        self.flow.back_merge()
        self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.assertEqual(ids(self.flow.inventory()), ["101"])

    def test_a_trailer_that_names_another_commit_promotes_no_equal_patch(self):
        first = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        repo = self.flow.repo
        git(repo, "checkout", "-q", "-b", "plan/102-b", "develop")
        git(repo, "rm", "-q", "a.txt")
        self.flow.commit("plan/102-b: 1.1 drop")
        git(repo, "checkout", "-q", "develop")
        git(repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #2 from owner/plan/102-b", "plan/102-b")
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.spec("plan/103-c", {"a.txt": "a\n"})
        self.flow.hotfix({"n.txt": "n\n"})
        self.flow.copy(first["commit"])
        self.flow.back_merge()
        self.assertIn("103", ids(self.flow.inventory()))

    def assertDoubt(self, spec: list[str], copies: int = 1) -> None:
        out = self.flow.inventory()
        self.assertEqual((ids(out), doubtful(out)), ([], spec))
        for row in out["doubtful"]:
            self.assertEqual(len(row["doubts"][0]["primary"]), copies)
        text = _human(out)
        self.assertNotIn("nothing on the integration branch", text)
        self.assertIn(out["doubtful"][0]["doubts"][0]["primary"][0][:9], text)

    def test_two_specs_with_the_same_patch_and_one_copy_are_both_in_doubt(self):
        self.flow.hotfix({"v.txt": "1\n"})
        self.flow.back_merge()
        a = self.flow.spec("plan/101-a", {"v.txt": "2\n"})
        repo = self.flow.repo
        git(repo, "checkout", "-q", "-b", "plan/102-b", a["commit"] + "~1")
        self.flow.write("v.txt", "2\n")
        self.flow.commit("plan/102-b: 1.1 work")
        git(repo, "checkout", "-q", "develop")
        git(repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #2 from o/plan/102-b", "plan/102-b")
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(a["commit"], trailer=False)
        self.flow.back_merge()
        self.assertDoubt(["101", "102"])

    def test_an_old_primary_patch_is_a_doubt_on_a_branch_cut_before_the_back_merge(self):
        for merged_before in (False, True):
            with self.subTest(merged_before=merged_before):
                self.flow = Flow(self)
                repo = self.flow.repo
                git(repo, "checkout", "-q", "-b", "plan/103-c", "develop")
                self.flow.write("a.txt", "a\n")
                self.flow.commit("plan/103-c: 1.1 work")
                self.flow.hotfix({"a.txt": "a\n"}, "fix: add")
                git(repo, "rm", "-q", "a.txt")
                self.flow.commit("fix: remove a")
                self.flow.push()
                if merged_before:
                    self.flow.back_merge()
                git(repo, "checkout", "-q", "develop")
                git(repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
                    "Merge pull request #3 from o/plan/103-c", "plan/103-c")
                self.flow.push()
                self.assertDoubt(["103"])

    def test_code_that_differs_only_in_indentation_is_not_the_same_patch(self):
        base = "def f(x):\n    if x:\n        a()\n"
        self.flow.hotfix({"p.py": base})
        self.flow.back_merge()
        self.flow.spec("plan/104-d", {"p.py": base + "        b()\n"})
        self.flow.hotfix({"p.py": base + "    b()\n"})
        repo = self.flow.repo
        git(repo, "checkout", "-q", "develop")
        git(repo, "merge", "-q", "--no-ff", "--no-verify", "-s", "ours", "-m",
            "Merge branch 'main' into develop", "main")
        self.flow.push()
        out = self.flow.inventory()
        self.assertEqual((ids(out), doubtful(out)), (["104"], []))

    def test_a_spec_with_only_some_commits_on_the_primary_says_so_in_text(self):
        repo = self.flow.repo
        git(repo, "checkout", "-q", "-b", "plan/101-a", "develop")
        self.flow.write("a.txt", "a\n")
        first = self.flow.commit("plan/101-a: 1.1 work")
        self.flow.write("b.txt", "b\n")
        self.flow.commit("plan/101-a: 1.2 work")
        git(repo, "checkout", "-q", "develop")
        git(repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #1 from o/plan/101-a", "plan/101-a")
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(first, trailer=False)
        self.assertIn("in doubt, 1 of 2 pending commits", _human(self.flow.inventory()))
        git(repo, "commit", "-q", "--amend", "--no-verify", "-m",
            f"copy\n\n(cherry picked from commit {first})")
        self.flow.push()
        self.assertIn("partial: 1 already on the primary", _human(self.flow.inventory()))

    def test_an_unowned_commit_matched_by_patch_stays_and_says_so(self):
        sha = self.flow.direct({"x.txt": "x\n"}, "squashed work (#5)")
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(sha, trailer=False)
        out = self.flow.inventory()
        self.assertEqual((out["unowned"], [u["sha"] for u in out["unownedDoubtful"]]), ([], [sha]))
        self.assertIn(f"doubtful unowned: {sha[:9]}", _human(out))

    def test_line_endings_and_bytes_that_are_not_utf8_count(self):
        for spec, ours, theirs in (("101", b"x\r\n", b"x\n"), ("102", b"caf\xe9\n", b"caf\xe8\n")):
            with self.subTest(spec=spec):
                flow = self.flow = Flow(self)
                git(flow.repo, "config", "core.autocrlf", "false")
                for branch, data in ((f"plan/{spec}-a", ours), ("main", theirs)):
                    git(flow.repo, "checkout", "-q", *(["-b", branch, "develop"] if branch != "main" else [branch]))
                    pathlib.Path(flow.repo, "t.txt").write_bytes(data)
                    git(flow.repo, "add", "t.txt")
                    flow.commit(f"{branch}: 1.1 work")
                git(flow.repo, "checkout", "-q", "develop")
                git(flow.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
                    f"Merge pull request #1 from o/plan/{spec}-a", f"plan/{spec}-a")
                flow.push()
                out = flow.inventory()
                self.assertEqual((ids(out), doubtful(out)), ([spec], []))

    def test_doubts_lists_one_trailer_line_per_commit_in_doubt(self):
        a = self.hotfix_copy(undone=False)
        self.flow.declare(SELECTIVE)
        proc = subprocess.run([sys.executable, CQ, "git", "inventory", "--doubts"], cwd=self.flow.repo,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.stdout.strip(),
                         f"(cherry picked from commit {a['commit']})  spec 101: plan/101-a: 1.1 work")

    def test_merge_mode_does_not_read_the_back_merged_copy(self):
        self.hotfix_copy(undone=True)
        self.flow.back_merge()
        merge = {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}}
        self.assertEqual(ids(self.flow.inventory(merge)), ["101", "102"])

    def test_a_single_parent_commit_is_unowned_with_the_remedy(self):
        self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        sha = self.flow.direct({"x.txt": "x\n"}, "squashed work (#5)")
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["101"])
        self.assertEqual([(u["sha"], u["reason"]) for u in out["unowned"]], [(sha, "single-parent")])
        self.assertIn("merge commit", out["unowned"][0]["remedy"])

    def test_an_unidentified_merge_is_unowned(self):
        self.flow.spec("topic", {"t.txt": "t\n"}, task="tweak")
        out = self.flow.inventory()
        self.assertEqual(ids(out), [])
        self.assertEqual([u["reason"] for u in out["unowned"]], ["unidentified"])

    def test_a_semantic_local_merge_is_the_specs(self):
        git(self.flow.repo, "checkout", "-q", "-b", "feat/107-x", "develop")
        self.flow.write("src/107.txt", "1\n")
        self.flow.commit("feat(git): 1.1 work")
        git(self.flow.repo, "checkout", "-q", "develop")
        git(self.flow.repo, "merge", "-q", "--no-ff", "-m", "feat/107-x: merge (merge)", "feat/107-x")
        self.flow.push()
        payload = self.flow.inventory()
        self.assertEqual((["107"], []), (ids(payload), payload["unowned"]))

    def test_an_azure_merge_names_its_work_item(self):
        self.flow.spec("users/someone/work", {"w.txt": "w\n"}, subject="Merged PR 7: Some title",
                       body="Related work items: #104", task="tweak")
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["104"])
        self.assertEqual((out["specs"][0]["identifiedBy"], out["specs"][0]["merges"][0]["pr"]),
                         ("workItem", 7))

    def test_overlapping_paths_are_probable_dependencies_never_included(self):
        self.flow.spec("plan/101-a", {"shared.txt": "1\n", "a.txt": "a\n"})
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.spec("plan/103-c", {"shared.txt": "2\n"})
        out = self.flow.inventory()
        deps = {row["spec"]: row["probableDependencies"] for row in out["specs"]}
        self.assertEqual(deps["103"], [{"spec": "101", "paths": ["shared.txt"]}])
        self.assertEqual(deps["101"], [])
        self.assertEqual(deps["102"], [])

    def test_a_reverted_merge_leaves_the_list(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        git(self.flow.repo, "checkout", "-q", "develop")
        git(self.flow.repo, "revert", "--no-edit", "-m", "1", a["merge"])
        self.flow.push()
        out = self.flow.inventory()
        self.assertEqual(ids(out), ["102"])
        self.assertEqual([(r["spec"], r["merge"]) for r in out["reverted"]], [("101", a["merge"])])
        self.assertEqual(out["unowned"], [])

    def test_a_missing_remote_ref_refuses(self):
        git(self.flow.repo, "update-ref", "-d", "refs/remotes/origin/develop")
        with self.assertRaises(InventoryRefusal) as ctx:
            self.flow.inventory()
        self.assertEqual(ctx.exception.err["code"], "git-inventory-ref-missing")


class PatchCases(unittest.TestCase):
    """The histories the verification of spec 2764 built, each with the group its specs land in."""

    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo

    def groups(self) -> tuple[list[str], list[str], list[str]]:
        """`(listed, doubtful, reverted)`."""
        out = self.flow.inventory()
        return ids(out), doubtful(out), [r["spec"] for r in out["reverted"]]

    def branch_off(self, name: str, path: str, data: bytes, start: str = "develop") -> None:
        git(self.repo, "checkout", "-q", "-b", name, start)
        self.put(path, data, f"{name}: 1.1 work")

    def put(self, path: str, data: bytes, subject: str) -> None:
        pathlib.Path(self.repo, path).write_bytes(data)
        git(self.repo, "add", path)
        self.flow.commit(subject)

    def merge(self, name: str) -> None:
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            f"Merge pull request #5 from o/{name}", name)
        self.flow.push()

    def on_main(self, path: str, data: bytes) -> None:
        git(self.repo, "checkout", "-q", "main")
        self.put(path, data, "fix: on main")
        self.flow.push()

    def drop_on_main(self, path: str) -> None:
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "rm", "-q", path)
        self.flow.commit("fix: remove")
        self.flow.push()

    def promoted_by_hand(self) -> dict:
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(a["commit"], trailer=False)
        return a

    def again(self) -> None:
        """Spec 103 adds back a file develop still had after the back-merge."""
        git(self.repo, "checkout", "-q", "develop")
        if pathlib.Path(self.repo, "a.txt").exists():
            git(self.repo, "rm", "-q", "a.txt")
            self.flow.commit("plan/200-y: 1.1 rm")
        self.flow.spec("plan/103-c", {"a.txt": "a\n"})

    def test_a_trailer_on_one_of_two_equal_patches_leaves_the_other_plainly_missing(self):
        self.flow.hotfix({"c.txt": "x=0\n"})
        self.flow.back_merge()
        a = self.flow.spec("plan/101-a", {"c.txt": "x=1\n"})
        self.flow.direct({"c.txt": "x=0\n"}, "plan/300-z: 1.1 reset")
        self.flow.spec("plan/102-b", {"c.txt": "x=1\n"})
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(a["commit"])
        self.flow.back_merge()
        self.assertEqual(self.groups(), (["102"], [], []))

    def test_an_empty_commit_has_no_patch_to_doubt(self):
        git(self.repo, "checkout", "-q", "-b", "plan/101-a", "develop")
        git(self.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "plan/101-a: 1.1 empty")
        self.merge("plan/101-a")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "empty on main")
        self.flow.push()
        self.assertEqual(self.groups(), (["101"], [], []))

    def test_a_stale_branch_merged_after_the_back_merge_is_a_doubt(self):
        git(self.repo, "branch", "stale", "develop")
        self.on_main("a.txt", b"a\n")
        self.drop_on_main("a.txt")
        self.flow.back_merge()
        self.branch_off("plan/101-a", "a.txt", b"a\n", "stale")
        self.merge("plan/101-a")
        self.assertEqual(self.groups(), ([], ["101"], []))

    def test_a_copy_reverted_on_the_primary_and_applied_again_is_reverted(self):
        self.promoted_by_hand()
        git(self.repo, "revert", "--no-edit", "HEAD")
        self.flow.push()
        self.flow.back_merge()
        self.assertEqual(self.groups(), ([], [], ["101"]))
        self.again()
        self.assertEqual(self.groups(), ([], [], ["101", "103"]))

    def test_a_patch_applied_again_after_a_plain_removal_is_plainly_missing(self):
        self.promoted_by_hand()
        self.drop_on_main("a.txt")
        self.flow.back_merge()
        self.assertEqual(self.groups(), ([], ["101"], []))
        self.again()
        self.assertEqual(self.groups(), (["103"], ["101"], []))

    def test_a_patch_the_primary_wrote_apart_and_removed_is_a_doubt(self):
        self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.on_main("a.txt", b"a\n")
        self.drop_on_main("a.txt")
        self.assertEqual(self.groups(), ([], ["101"], []))
        self.flow.back_merge()
        self.assertEqual(self.groups(), ([], ["101"], []))

    def test_binary_files_that_differ_are_not_the_same_patch(self):
        self.on_main("logo.png", b"\0v0")
        self.flow.back_merge()
        for spec, before in (("101", False), ("102", True)):
            with self.subTest(cut_before_the_hotfix=before):
                name = f"plan/{spec}-a"
                if before:
                    git(self.repo, "branch", name, "develop")
                self.on_main("logo.png", f"\0hotfix {spec}".encode())
                if not before:
                    self.flow.back_merge()
                    git(self.repo, "branch", name, "develop")
                git(self.repo, "checkout", "-q", name)
                self.put("logo.png", f"\0design {spec}".encode(), f"{name}: 1.1 work")
                git(self.repo, "checkout", "-q", "develop")
                git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-X", "theirs", "-m",
                    f"Merge pull request #5 from o/{name}", name)
                self.flow.push()
                self.assertEqual(doubtful(self.flow.inventory()), [])
                self.assertIn(spec, ids(self.flow.inventory()))

    def test_the_same_empty_file_on_both_sides_is_a_doubt(self):
        self.branch_off("plan/101-a", "empty", b"")
        self.merge("plan/101-a")
        self.on_main("empty", b"")
        self.assertEqual(self.groups(), ([], ["101"], []))


class Command(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)

    def run_cq(self) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, CQ, "git", "inventory", "--json"],
                              cwd=self.flow.repo, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, json.loads(proc.stdout)

    def test_the_merge_flow_answers_merge(self):
        self.flow.declare({"shared": {"git": {"integrationBranch": "develop",
                                              "releaseBranch": "main"}}})
        self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        code, out = self.run_cq()
        self.assertEqual((code, out["promotion"], ids(out)), (0, "merge", ["101"]))

    def test_selective_under_trunk_is_exit_2(self):
        self.flow.declare({"shared": {"git": {"promotion": "selective"}}})
        code, out = self.run_cq()
        self.assertEqual((code, out["code"]), (2, "git-promotion-needs-integration"))

    def test_the_trunk_has_nothing_to_list(self):
        code, out = self.run_cq()
        self.assertEqual((code, out["flow"], out["specs"], out["range"]), (0, "trunk", [], None))


class AGitThatFails(unittest.TestCase):
    def test_a_failed_read_refuses_instead_of_listing_nothing(self):
        """Spec 2701: an empty list says "already on the primary", and a release would stamp it."""
        flow = Flow(self)
        flow.spec("plan/11-a", {"a.txt": "1\n"})
        flow.copy(flow.spec("plan/12-b", {"b.txt": "1\n"})["commit"])
        for needles in (("log", "--first-parent"), ("log", "--name-only"), ("cherry",)):
            with self.subTest(git=needles), failing_git(*needles), \
                    self.assertRaises(InventoryRefusal) as caught:
                build_inventory(flow.repo, SELECTIVE, FLOW)
            self.assertEqual(("git-inventory-git-failed", 2),
                             (caught.exception.err["code"], caught.exception.err["exit"]))


if __name__ == "__main__":
    unittest.main()
