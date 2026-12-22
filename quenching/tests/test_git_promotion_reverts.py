"""What a selective promotion carries of a spec that has reverts (spec 2729): its net effect on the
integration branch, compared as the resulting tree and driven through `cq git promotion-branch`, or
a refusal with a remedy. Real repositories, on the `Flow` of `test_git_inventory.py`."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_git_inventory import CQ, SELECTIVE, Flow, git, ids


class History(unittest.TestCase):
    """The history a test builds on develop, and how it reads the promotion."""

    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.flow.declare(SELECTIVE)
        git(self.repo, "add", ".agents/quenching.json")
        self.flow.write("app.txt", "one\ntwo\nthree\n")
        self.flow.commit("declare")
        git(self.repo, "branch", "-f", "develop", "main")
        self.flow.push()

    # --- building the history -------------------------------------------------------------------
    def put(self, files: dict[str, str], subject: str = "work"):
        """A step of `land`: one commit writing `files`."""
        def step(branch: str) -> str:
            for path, text in files.items():
                self.flow.write(path, text)
            return self.flow.commit(f"{branch}: 1.1 {subject}")
        return step

    def undo(self, sha: str, extra: dict[str, str] | None = None):
        """A step of `land`: `git revert` of a commit or a merge, amended with `extra`."""
        def step(_branch: str) -> str:
            return self.revert(sha, extra)
        return step

    def revert(self, sha: str, extra: dict[str, str] | None = None) -> str:
        parents = git(self.repo, "rev-list", "--parents", "-n", "1", sha).split()
        git(self.repo, "revert", "--no-edit", *(["-m", "1"] if len(parents) > 2 else []), sha)
        if extra:
            for path, text in extra.items():
                self.flow.write(path, text)
            git(self.repo, "commit", "-q", "--amend", "--no-edit", "--no-verify")
        return self.flow.head()

    def land(self, branch: str, *steps) -> tuple[list[str], str]:
        """`(commit of each step, merge)` of a branch cut from develop and merged into it."""
        git(self.repo, "checkout", "-q", "-b", branch, "develop")
        shas = [step(branch) for step in steps]
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            f"Merge pull request #1 from owner/{branch}", branch)
        self.flow.push()
        return shas, self.flow.head()

    def direct(self, sha: str, extra: dict[str, str] | None = None) -> str:
        """The same revert committed straight on develop."""
        git(self.repo, "checkout", "-q", "develop")
        new = self.revert(sha, extra)
        self.flow.push()
        return new

    # --- reading the promotion ------------------------------------------------------------------
    def cq(self, *argv: str) -> tuple[int, dict]:
        git(self.repo, "checkout", "-q", "develop")
        proc = subprocess.run([sys.executable, CQ, "git", *argv, "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, json.loads(proc.stdout)

    def inventory(self) -> dict:
        code, out = self.cq("inventory")
        self.assertEqual(code, 0, out)
        return out

    def tree(self, ref: str = "HEAD") -> dict[str, str]:
        names = git(self.repo, "ls-tree", "-r", "--name-only", ref).splitlines()
        return {n: git(self.repo, "show", f"{ref}:{n}") for n in names
                if n not in ("README.md", ".agents/quenching.json")}

    def promoted(self, *specs: str, name: str = "promo/1") -> dict[str, str]:
        """The tree of the promotion branch, beyond what the seed of the primary holds."""
        code, out = self.cq("promotion-branch", "--specs", ",".join(specs), "--name", name)
        self.assertEqual(code, 0, out)
        return self.tree()

    def merge_promotion(self, name: str = "promo/1") -> None:
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "promotion", name)
        self.flow.push()

    APP = {"app.txt": "one\ntwo\nthree\n"}
    OK = {**APP, "ok.txt": "ok\n"}


class Reverts(History):
    # --- a merge reverted, and brought back -----------------------------------------------------
    def test_a_reverted_merge_is_refused_with_the_way_back(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        undo = self.direct(merge)
        out = self.inventory()
        self.assertEqual((ids(out), out["unowned"], out["blocked"]), ([], [], []))
        self.assertEqual([(r["spec"], r["merge"], r["revertedBy"], r["promotedCommits"])
                          for r in out["reverted"]], [("20", merge, [undo], [])])
        self.assertIn("revert the revert", out["reverted"][0]["remedy"])
        code, err = self.cq("promotion-branch", "--specs", "20", "--name", "promo/1")
        self.assertEqual((code, err["code"]), (2, "git-promotion-unknown-spec"))
        self.assertIn("spec 20 is reverted: to bring it back, revert the revert", err["remedy"])

    def test_the_way_back_revert_md_prescribes(self):
        """The first case reported: the whole-spec revert by PR, then its revert plus a fix."""
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n", "app.txt": "one\n2\nthree\n"}))
        (undo,), _ = self.land("revert/20", self.undo(merge))
        self.assertEqual([r["spec"] for r in self.inventory()["reverted"]], ["20"])
        self.land("plan/20-x2", self.undo(undo), self.put({"fix.txt": "fix\n"}))
        self.assertEqual(self.promoted("20"),
                         {"a.txt": "a\n", "app.txt": "one\n2\nthree\n", "fix.txt": "fix\n"})
        self.merge_promotion()
        out = self.inventory()
        self.assertEqual((ids(out), out["reverted"], out["unowned"]), ([], [], []))

    def test_brought_back_with_nothing_more_or_with_the_fix_in_the_same_commit(self):
        for n, extra in (("1", None), ("2", {"a.txt": "a fixed\n"})):
            with self.subTest(extra=extra):
                _, merge = self.land(f"plan/2{n}-x", self.put({f"{n}.txt": "a\n"}))
                undo = self.direct(merge)
                self.land(f"plan/2{n}-x2", self.undo(undo, extra))
                self.assertEqual(self.promoted(f"2{n}", name=f"promo/{n}"),
                                 {**self.APP, f"{n}.txt": "a\n", **(extra or {})})

    def test_brought_back_by_a_revert_made_on_the_integration_itself(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.direct(self.direct(merge))
        self.assertEqual(self.promoted("20"), {**self.APP, "a.txt": "a\n"})

    def test_brought_back_by_reverting_the_merge_of_the_revert_pr(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        _, revert_pr = self.land("revert/20", self.undo(merge))
        self.direct(revert_pr)
        self.assertEqual(self.promoted("20"), {**self.APP, "a.txt": "a\n"})

    def test_brought_back_by_another_spec(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        undo = self.direct(merge)
        self.land("plan/40-back", self.undo(undo), self.put({"d.txt": "d\n"}))
        self.assertEqual(self.promoted("20"), {**self.APP, "a.txt": "a\n"})
        self.assertEqual(self.promoted("40", name="promo/2"), {**self.APP, "d.txt": "d\n"})

    def test_a_spec_that_came_back_is_reverted_again(self):
        """`revert.md` §The whole spec over a spec that came back: every merge, newest first."""
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        undo = self.direct(merge)
        self.land("plan/20-x2", self.undo(undo), self.put({"fix.txt": "fix\n"}))
        for target in reversed([m["sha"] for m in self.inventory()["specs"][0]["merges"]]):
            proc = subprocess.run(["git", "revert", "--no-edit", "-m", "1", target], cwd=self.repo,
                                  capture_output=True, text=True, encoding="utf-8")
            if proc.returncode:   # the first revert had already undone that merge
                self.assertIn("nothing to commit", proc.stdout)
        self.flow.push()
        self.assertEqual(self.tree("develop"), self.APP)
        out = self.inventory()
        self.assertEqual((ids(out), [r["spec"] for r in out["reverted"]]), ([], ["20"]))

    # --- one commit reverted --------------------------------------------------------------------
    def bad_and_ok(self, *more) -> str:
        """Spec 21 lands `bad`, `ok` and `more`; returns the sha of `bad`."""
        shas, _ = self.land("plan/21-y", self.put({"app.txt": "one\nBAD\nthree\n"}),
                            self.put({"ok.txt": "ok\n"}), *more)
        return shas[0]

    def test_a_commit_reverted_on_the_integration_itself(self):
        """The second case reported."""
        undo = self.direct(self.bad_and_ok())
        out = self.inventory()
        self.assertEqual((out["unowned"], out["reverted"]), ([], []))
        self.assertEqual(out["specs"][0]["commits"][-1]["sha"], undo)
        self.assertEqual(self.promoted("21"), self.OK)

    def test_a_commit_reverted_inside_the_spec_s_own_branch(self):
        self.bad_and_ok(lambda _b: self.revert(self.flow.head("HEAD~1")))
        self.assertEqual(self.promoted("21"), self.OK)

    def test_a_commit_reverted_by_the_merge_of_another_spec(self):
        bad = self.bad_and_ok()
        self.land("plan/30-z", self.undo(bad), self.put({"z.txt": "z\n"}))
        self.assertEqual(self.promoted("21"), self.OK)
        self.assertEqual(self.promoted("30", name="promo/2"), {**self.APP, "z.txt": "z\n"})
        self.assertEqual(self.promoted("30", "21", name="promo/3"), {**self.OK, "z.txt": "z\n"})

    def test_an_abbreviated_sha_names_its_commit(self):
        bad = self.bad_and_ok()
        git(self.repo, "config", "revert.reference", "true")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "revert", "--no-commit", bad)
        self.flow.commit(f'Revert "bad"\n\nThis reverts commit {bad[:9]} (bad, 2026-12-22).')
        self.flow.push()
        self.assertEqual(self.promoted("21"), self.OK)

    def test_a_commit_reverted_and_brought_back_after_the_promotion(self):
        """The patch of a returned commit is the original's: only the trailer tells them apart."""
        bad = self.bad_and_ok()
        self.promoted("21")
        self.merge_promotion()
        self.assertEqual(ids(self.inventory()), [])
        undo = self.direct(bad)
        self.assertEqual(self.promoted("21", name="promo/2"), self.OK)
        self.merge_promotion("promo/2")
        self.direct(undo)
        self.assertEqual(self.promoted("21", name="promo/3"),
                         {**self.OK, "app.txt": "one\nBAD\nthree\n"})

    def test_a_promoted_spec_reverted_whole_says_the_primary_still_has_it(self):
        (commit,), merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.promoted("20")
        self.merge_promotion()
        self.direct(merge)
        row = self.inventory()["reverted"][0]
        self.assertEqual(row["promotedCommits"], [commit])
        self.assertIn(f"the primary still carries {commit}", row["remedy"])

    # --- what cannot be copied for one spec -----------------------------------------------------
    def assertBlocked(self, *specs: str) -> dict:
        out = self.inventory()
        self.assertEqual([b["spec"] for b in out["blocked"]], list(specs))
        self.assertFalse(set(ids(out)) & set(specs))
        for spec in specs:
            code, err = self.cq("promotion-branch", "--specs", spec, "--name", "promo/no")
            self.assertEqual((code, err["code"]), (2, "git-promotion-unknown-spec"))
            self.assertIn(f"spec {spec} is blocked: copy the net change of", err["remedy"])
        self.assertEqual(git(self.repo, "branch", "--list", "promo/no"), "")
        return out

    def test_a_revert_with_another_spec_s_content_blocks_both_until_copied_by_hand(self):
        bad = self.bad_and_ok()
        self.land("plan/30-z", self.undo(bad, {"z.txt": "z\n"}))
        out = self.assertBlocked("21", "30")
        self.assertIn("spec 21 and spec 30", out["blocked"][0]["remedy"])
        # the remedy, followed: one copy by hand with a trailer per commit
        shas = list(dict.fromkeys(c["sha"] for b in out["blocked"] for c in b["commits"]))
        self.flow.hotfix({"ok.txt": "ok\n", "z.txt": "z\n"}, "specs 21 and 30 by hand\n\n" + "\n".join(
            f"(cherry picked from commit {sha})" for sha in shas))
        out = self.inventory()
        self.assertEqual((ids(out), out["blocked"], out["reverted"]), ([], [], []))

    def test_a_direct_revert_with_content_of_its_own_blocks(self):
        for form, extra in (("another spec's file", {"b.txt": "b changed\n"}),
                            ("a new file", {"new.txt": "n\n"})):
            with self.subTest(form=form):
                self.setUp()
                self.land("plan/93-b", self.put({"b.txt": "b\n"}))
                self.promoted("93")
                self.merge_promotion()
                (a, _), _ = self.land("plan/94-a", self.put({"a.txt": "a\n"}),
                                      self.put({"k.txt": "k\n"}))
                undo = self.direct(a, extra)
                out = self.assertBlocked("94")
                self.assertEqual((out["blocked"][0]["reason"], out["blocked"][0]["reverts"]),
                                 ("mixed-revert", [undo]))
                self.assertEqual((out["unowned"], out["reverted"]), ([], []))

    def test_a_direct_revert_resolved_by_hand_blocks(self):
        """A resolution cannot be told apart from added content."""
        bad = self.bad_and_ok()
        self.land("plan/22-w", self.put({"app.txt": "one\nBAD, edited\nthree\n"}))
        proc = subprocess.run(["git", "revert", "--no-edit", bad], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.flow.write("app.txt", "one\ntwo, edited\nthree\n")
        git(self.repo, "-c", "core.editor=true", "revert", "--continue")
        self.flow.push()
        self.assertEqual(ids(self.assertBlocked("21")), ["22"])

    def test_one_commit_reverting_two_specs_blocks_both(self):
        bad = self.bad_and_ok()
        (c, _), _ = self.land("plan/22-w", self.put({"c.txt": "c\n"}), self.put({"d.txt": "d\n"}))
        git(self.repo, "revert", "--no-commit", bad, c)
        self.flow.commit(f"Revert both\n\nThis reverts commit {bad}.\n\nThis reverts commit {c}.")
        self.flow.push()
        self.assertBlocked("21", "22")

    def test_reverting_the_merge_that_carried_another_spec_s_revert(self):
        bad = self.bad_and_ok()
        _, merge = self.land("plan/30-z", self.undo(bad), self.put({"z.txt": "z\n"}))
        self.direct(merge)
        self.assertEqual([r["spec"] for r in self.assertBlocked("21")["reverted"]], ["30"])

    def test_reverting_an_inner_merge_from_outside_blocks(self):
        def inner(branch: str) -> str:
            git(self.repo, "checkout", "-q", "-b", "side")
            self.put({"side.txt": "s\n"})(branch)
            git(self.repo, "checkout", "-q", branch)
            git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "join side", "side")
            return self.flow.head()
        (merge, _), _ = self.land("plan/20-x", inner, self.put({"a.txt": "a\n"}))
        self.direct(merge)
        self.assertBlocked("20")

    # --- what no spec owns ----------------------------------------------------------------------
    def test_a_revert_of_what_no_spec_owns_is_listed(self):
        squash = self.flow.direct({"s.txt": "s\n"}, "squashed work (#5)")
        undo = self.direct(squash)
        fix = self.flow.hotfix({"h.txt": "h\n"})
        self.flow.back_merge()
        out_of_range = self.direct(fix)
        self.assertEqual([u["sha"] for u in self.inventory()["unowned"]],
                         [squash, undo, out_of_range])

    def test_a_reverted_spec_lists_what_its_revert_added(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        undo = self.direct(merge, {"extra.txt": "e\n"})
        out = self.inventory()
        self.assertEqual([r["spec"] for r in out["reverted"]], ["20"])
        self.assertEqual([(u["sha"], u["reason"]) for u in out["unowned"]],
                         [(undo, "revert-with-changes")])


class DevelopOrder(History):
    """Spec 2732: the copies follow develop's own order, and each commit is handled once."""

    def main_reverts(self, sha: str) -> None:
        git(self.repo, "checkout", "-q", "main")
        self.revert(sha)
        self.flow.push()

    def resume(self, *specs: str, name: str = "promo/1") -> tuple[int, dict]:
        """`--resume` from wherever the checkout stands: a conflict may be in progress."""
        proc = subprocess.run([sys.executable, CQ, "git", "promotion-branch", "--specs", ",".join(specs),
                               "--name", name, "--resume", "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, json.loads(proc.stdout)

    def assertUnchanged(self, *specs: str) -> None:
        before = self.flow.head()
        code, out = self.resume(*specs)
        self.assertEqual((code, out.get("applied"), self.flow.head()), (0, [], before), out)

    def test_resume_never_redoes_a_copy_that_came_out_empty(self):
        """The first case reported: the empty copy of the revert, redone, would take a.txt out."""
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.promoted("20")
        self.merge_promotion()
        undo = self.direct(merge)
        self.main_reverts(self.flow.head("main^2"))
        self.flow.hotfix({"app.txt": "one\nhot\nthree\n"})
        self.land("plan/20-x2", self.undo(undo), self.put({"app.txt": "one\nfix\nthree\n"}))
        code, err = self.cq("promotion-branch", "--specs", "20", "--name", "promo/2")
        self.assertEqual((code, err["code"]), (2, "git-promotion-conflict"))
        self.flow.write("app.txt", "one\nhot, fix\nthree\n")
        code, out = self.resume("20", name="promo/2")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.tree(), {"a.txt": "a\n", "app.txt": "one\nhot, fix\nthree\n"})
        head = self.flow.head()
        self.assertEqual(self.resume("20", name="promo/2")[1]["applied"], [])
        self.assertEqual(self.flow.head(), head)

    def test_resume_never_brings_back_what_the_revert_took(self):
        """The reverse: the commit came out empty and its revert did not."""
        self.flow.hotfix({"a.txt": "a\n", "h.txt": "h\n"})
        (a, _), _ = self.land("plan/21-y", self.put({"a.txt": "a\n"}), self.put({"ok.txt": "ok\n"}))
        self.direct(a)
        self.assertEqual(self.promoted("21"), {**self.OK, "h.txt": "h\n"})
        self.assertUnchanged("21")

    def test_a_revert_of_another_spec_s_promoted_commit_goes_with_the_spec_that_brings_it(self):
        """The second case reported, by either spec, and undone by a third one."""
        (c10,), _ = self.land("plan/10-w", self.put({"app.txt": "one\nTEN\nthree\n"}))
        self.promoted("10")
        self.merge_promotion()
        (undo, _), _ = self.land("plan/20-x", self.undo(c10), self.put({"b.txt": "b\n"}))
        self.assertEqual(self.promoted("20", name="promo/2"), {**self.APP, "b.txt": "b\n"})
        self.land("plan/50-back", self.undo(undo), self.put({"e.txt": "e\n"}))
        ten = {"app.txt": "one\nTEN\nthree\n"}
        self.assertEqual(self.promoted("20", name="promo/3"), {**ten, "b.txt": "b\n"})
        self.assertEqual(self.promoted("50", name="promo/4"), {**ten, "e.txt": "e\n"})

    def test_a_spec_that_came_back_is_copied_where_develop_has_it(self):
        """The third case reported: 20, its revert, 30, and 20 again over the line of 30."""
        _, merge = self.land("plan/20-x", self.put({"app.txt": "one\n20\nthree\n"}))
        undo = self.direct(merge)
        self.land("plan/30-z", self.put({"app.txt": "one\n30\nthree\n"}))
        self.land("plan/20-x2", self.put({"app.txt": "one\n30 and 20\nthree\n"}))
        deps = {r["spec"]: [d["spec"] for d in r["probableDependencies"]]
                for r in self.inventory()["specs"]}
        self.assertEqual(deps, {"20": ["30"], "30": ["20"]})
        self.assertEqual(self.promoted("20", "30"), {"app.txt": "one\n30 and 20\nthree\n"})
        self.assertIn(undo, git(self.repo, "log", "--format=%B", "origin/main..HEAD"))

    def test_a_revert_that_came_out_empty_is_never_copied_again_without_the_way_back(self):
        """The primary had dropped a.txt by hand, so only the way back left a trailer there."""
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.promoted("20")
        self.merge_promotion()
        git(self.repo, "rm", "-q", "a.txt")
        self.flow.commit("drop a.txt")
        self.flow.push()
        self.direct(self.direct(merge))
        self.assertEqual(self.promoted("20", name="promo/2"), {**self.APP, "a.txt": "a\n"})
        self.merge_promotion("promo/2")
        self.assertEqual(self.promoted("20", name="promo/3"), {**self.APP, "a.txt": "a\n"})

    def test_the_remedy_of_a_reverted_spec_sees_the_primary_follow_it(self):
        """The fourth case reported, whether the primary reverts the copy or the promotion's merge."""
        for target in ("main^2", "main"):
            with self.subTest(reverted=target):
                self.setUp()
                (commit,), merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
                self.promoted("20")
                self.merge_promotion()
                self.direct(merge)
                self.assertIn(f"still carries {commit}", self.inventory()["reverted"][0]["remedy"])
                self.main_reverts(self.flow.head(target))
                row = self.inventory()["reverted"][0]
                self.assertEqual(row["promotedCommits"], [])
                self.assertNotIn("still carries", row["remedy"])

    # --- a state nobody recorded ----------------------------------------------------------------
    def assertRefused(self, *specs: str) -> None:
        before = self.flow.head(), git(self.repo, "status", "--porcelain")
        code, err = self.resume(*specs)
        self.assertEqual((code, err["code"]), (2, "git-promotion-state-unknown"), err)
        self.assertIn("--name", err["remedy"])
        self.assertEqual((self.flow.head(), git(self.repo, "status", "--porcelain")), before)

    def test_without_the_record_resume_copies_nothing_more(self):
        self.flow.hotfix({"a.txt": "a\n", "h.txt": "h\n"})
        (a, _), _ = self.land("plan/21-y", self.put({"a.txt": "a\n"}), self.put({"ok.txt": "ok\n"}))
        self.direct(a)
        self.promoted("21")
        pathlib.Path(self.repo, ".git", "quenching-promotion", "promo%2F1").unlink()
        self.assertRefused("21")

    def test_resume_refuses_specs_that_do_not_continue_the_branch(self):
        self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.land("plan/30-z", self.put({"z.txt": "z\n"}))
        self.promoted("30")
        self.assertRefused("20", "30")   # develop has 20 before what was copied
        self.assertRefused("20")         # the branch carries 30
        self.land("plan/40-w", self.put({"w.txt": "w\n"}))
        git(self.repo, "checkout", "-q", "promo/1")
        self.assertEqual(self.resume("30", "40")[0], 0)
        self.assertEqual(self.tree(), {**self.APP, "z.txt": "z\n", "w.txt": "w\n"})


if __name__ == "__main__":
    unittest.main()
