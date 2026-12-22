"""What a selective promotion does with a spec that has a revert in its history (spec 2734): it is
refused, with the reverts and the way to promote it by hand; and the order and the resume of what it
does copy (spec 2732). Real repositories, on the `Flow` of `test_git_inventory.py`."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import inventory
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

    def main_reverts(self, sha: str) -> str:
        git(self.repo, "checkout", "-q", "main")
        new = self.revert(sha)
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


class Reverts(History):
    def assertRefused(self, specs: dict[str, list[str]], on: str = "develop", listed: tuple = ()) -> dict:
        """Each of `specs` is in `reverted` with these reverts, and no promotion takes it."""
        out = self.inventory()
        self.assertEqual({r["spec"]: [v["sha"] for v in r["reverts"]] for r in out["reverted"]}, specs)
        self.assertEqual({v["on"] for r in out["reverted"] for v in r["reverts"]}, {f"origin/{on}"})
        self.assertEqual(ids(out), list(listed))
        named = {v for shas in specs.values() for v in shas}
        self.assertFalse(named & {u["sha"] for u in out["unowned"]})
        for spec, shas in specs.items():
            code, err = self.cq("promotion-branch", "--specs", ",".join((spec, *listed)),
                                "--name", "promo/no")
            self.assertEqual((code, err["code"], err["unknown"]),
                             (2, "git-promotion-unknown-spec", [spec]))
            row = next(r for r in out["reverted"] if r["spec"] == spec)
            for text in (f"spec {spec} ", "by hand", *(s[:9] for s in shas), *(c["sha"] for c in row["commits"])):
                self.assertIn(text, err["remedy"])
        self.assertEqual(git(self.repo, "branch", "--list", "promo/no"), "")
        return out

    def by_hand(self, files: dict[str, str], left: tuple = ()) -> None:
        """The remedy, followed: one copy with a trailer per listed commit."""
        shas = dict.fromkeys(c["sha"] for r in self.inventory()["reverted"] for c in r["commits"])
        self.flow.hotfix(files, "by hand\n\n" + "\n".join(
            f"(cherry picked from commit {sha})" for sha in shas))
        out = self.inventory()
        self.assertEqual((ids(out), out["reverted"], out["unowned"]), (list(left), [], []))

    def bad_and_ok(self, *more) -> str:
        """Spec 21 lands `bad`, `ok` and `more`; returns the sha of `bad`."""
        shas, _ = self.land("plan/21-y", self.put({"app.txt": "one\nBAD\nthree\n"}),
                            self.put({"ok.txt": "ok\n"}), *more)
        return shas[0]

    # --- on the primary -------------------------------------------------------------------------
    def roll_back(self, trailer: bool = True, task: str = "") -> str:
        """Spec 20 reaches the primary and is taken out there; returns the revert."""
        (commit,), _ = self.land("plan/20-x", lambda branch: self.write_as(
            task or f"{branch}: 1.1 work", {"a.txt": "a\n"}))
        if trailer:
            self.promoted("20")
            self.merge_promotion()
        else:
            self.flow.hotfix({"h.txt": "h\n"})   # else the pick is a fast-forward, not a copy
            self.flow.copy(commit, trailer=False)
        return self.main_reverts("main")

    def write_as(self, subject: str, files: dict[str, str]) -> str:
        for path, text in files.items():
            self.flow.write(path, text)
        return self.flow.commit(subject)

    def test_a_rollback_on_the_primary_is_refused_before_and_after_the_back_merge(self):
        for form, args in (("trailer", {}), ("same subject", {"trailer": False}),
                           ("same patch", {"trailer": False, "task": "tweak"})):
            with self.subTest(form=form):
                self.setUp()
                undo = self.roll_back(**args)
                self.assertRefused({"20": [undo]}, on="main")
                self.land("plan/20-x2", self.put({"b.txt": "b\n"}))
                self.assertRefused({"20": [undo]}, on="main")
                self.flow.back_merge()
                self.assertEqual(self.tree("develop").get("a.txt"), "a\n")
                out = self.assertRefused({"20": [undo]}, on="main")
                self.assertEqual((len(out["reverted"][0]["commits"]), out["reverted"][0]["promotedCommits"]),
                                 (2, []))
                self.by_hand({"a.txt": "a\n", "b.txt": "b\n"})

    def test_a_rollback_of_the_copy_itself_or_undone_since(self):
        self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.promoted("20")
        self.merge_promotion()
        undo = self.main_reverts("main^2")
        self.assertRefused({"20": [undo]}, on="main")
        again = self.main_reverts(undo)
        self.assertEqual(self.inventory()["reverted"], [])   # the primary has it all again
        self.land("plan/20-x2", self.put({"b.txt": "b\n"}))
        out = self.inventory()
        self.assertEqual(ids(out), [])
        self.assertEqual([v["sha"] for v in out["reverted"][0]["reverts"]], [undo])
        self.assertEqual(len(out["reverted"][0]["commits"]), 1)
        self.assertNotEqual(again, undo)

    def test_the_other_specs_are_promoted_as_before(self):
        undo = self.roll_back()
        self.land("plan/30-z", self.put({"z.txt": "z\n"}))
        self.assertRefused({"20": [undo]}, on="main", listed=("30",))
        self.assertEqual(self.promoted("30", name="promo/2"), {**self.APP, "z.txt": "z\n"})

    # --- what reached the primary by a merge, not by a copy (spec 2755) --------------------------
    def merged(self, branch: str, *subjects: str, into: tuple = ("main", "develop"),
               files: tuple = ("m0.txt", "m1.txt")) -> list[str]:
        """`branch`, cut from the primary with one commit per subject, merged into each of `into`."""
        git(self.repo, "checkout", "-q", "-b", branch, "main")
        shas = [self.write_as(subject, {path: "m\n"}) for subject, path in zip(subjects, files)]
        for target in into:
            git(self.repo, "checkout", "-q", target)
            git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
                f"Merge pull request #1 from owner/{branch}", branch)
        self.flow.push()
        return shas

    def test_a_rollback_is_known_by_the_merge_that_brought_the_commit(self):
        for branch, subjects, what in (("plan/20-x", ("tweak",), "merge"),
                                       ("hotfix/20-x", ("fix: tweak",), "merge"),
                                       ("plan/20-x", ("tweak",), "commit"),
                                       ("fix-login", ("plan/20-x: 1.1 work", "tweak"), "commit")):
            with self.subTest(branch=branch, what=what):
                self.setUp()
                *_, commit = self.merged(branch, *subjects)
                undo = self.main_reverts("main" if what == "merge" else commit)
                self.land("plan/20-x2", self.put({"b.txt": "b\n"}))
                self.land("plan/30-z", self.put({"z.txt": "z\n"}))
                self.assertRefused({"20": [undo]}, on="main", listed=("30",))
                self.by_hand({"m0.txt": "m\n", "m1.txt": "m\n", "b.txt": "b\n"}, left=("30",))

    def test_a_merge_of_several_specs_names_none(self):
        """The whole integration went to the primary, where one spec's commit is undone."""
        (tweak,), _ = self.land("plan/20-x", lambda _b: self.write_as("tweak", {"a.txt": "a\n"}))
        self.land("plan/30-z", self.put({"z.txt": "z\n"}))
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge branch 'develop'", "develop")
        undo = self.main_reverts(tweak)
        self.land("plan/20-x2", self.put({"b.txt": "b\n"}))
        self.land("plan/30-z2", self.put({"z2.txt": "z\n"}))
        self.assertRefused({"20": [undo]}, on="main", listed=("30",))

    # --- a trailer that came with the source's message (spec 2755) -------------------------------
    def test_an_inherited_trailer_promotes_nothing_of_the_other_spec(self):
        """Spec 20 takes part of a commit of spec 10 by `cherry-pick -x` and is promoted."""
        self.flow.hotfix({"h.txt": "h\n"})
        (whole,), _ = self.land("plan/10-w", self.put({"part.txt": "m\n", "big.txt": "big\n"}))
        self.merged("plan/20-x", f"plan/20-x: 1.1 part\n\n(cherry picked from commit {whole})",
                    into=("develop",), files=("part.txt",))
        self.promoted("20")
        self.merge_promotion()
        self.assertEqual(ids(self.inventory()), ["10"])
        self.land("plan/10-w2", self.put({"new.txt": "n\n"}))
        everything = {**self.APP, "h.txt": "h\n", "part.txt": "m\n", "big.txt": "big\n", "new.txt": "n\n"}
        self.assertEqual(self.promoted("10", name="promo/2"), everything)
        undo = self.main_reverts("main")   # undoing the copy of 20 undoes nothing of 10
        self.assertRefused({"20": [undo]}, on="main", listed=("10",))

    def borrow(self, subject: str, branch: str, into: tuple) -> str:
        """Spec 10 lands a commit and `branch` takes part of it with `cherry-pick -x`; the commit of 10."""
        self.flow.hotfix({"h.txt": "h\n"})
        (whole,), _ = self.land("plan/10-w", self.put({"part.txt": "m\n", "big.txt": "big\n"}))
        self.merged(branch, f"{subject}\n\n(cherry picked from commit {whole})", into=into,
                    files=("part.txt",))
        return whole

    def test_a_trailer_on_another_spec_s_own_commit_promotes_nothing(self):
        """That commit reaches the primary by its merge, with or without develop having it."""
        for into in (("main", "develop"), ("main",)):
            for subject in ("tweak", "plan/10-w: 1.1 work"):
                with self.subTest(into=into, subject=subject):
                    self.setUp()
                    self.borrow(subject, "hotfix/20-x", into)
                    self.assertEqual(ids(self.inventory()), ["10"])
                    self.assertEqual(self.promoted("10")["big.txt"], "big\n")

    def test_part_of_a_commit_promotes_nothing_whoever_brought_it(self):
        """A squash of the hotfix PR, and a branch that names no spec; once the rest arrives under the
        same trailer, spec 10 leaves the list."""
        for branch, squash in (("hotfix/20-x", True), ("hotfix-login", False), ("plan/10-part", False)):
            with self.subTest(branch=branch, squash=squash):
                self.setUp()
                whole = self.borrow("fix: login", branch, () if squash else ("main",))
                if squash:
                    self.flow.hotfix({"part.txt": "m\n"},
                                     f"fix: login (#3)\n\n(cherry picked from commit {whole})")
                self.assertEqual(ids(self.inventory()), ["10"])
                self.assertEqual(self.promoted("10")["big.txt"], "big\n")
                self.flow.hotfix({"big.txt": "big\n"}, f"the rest\n\n(cherry picked from commit {whole})")
                self.assertEqual(ids(self.inventory()), [])

    def test_part_of_the_lines_of_a_file_promotes_nothing(self):
        text = [f"line {n}\n" for n in range(12)]
        self.flow.hotfix({"f.txt": "".join(text)})
        self.flow.back_merge()
        first, both = ["1st\n", *text[1:]], ["1st\n", *text[1:-1], "last\n"]
        (whole,), _ = self.land("plan/10-w", self.put({"f.txt": "".join(both)}))
        self.flow.hotfix({"f.txt": "".join(first)}, f"part\n\n(cherry picked from commit {whole})")
        self.assertEqual(ids(self.inventory()), ["10"])

    def test_a_promotion_counts_whatever_spec_its_branch_names(self):
        """`plan/300-release-…` of the release spec, which owns no commit here, or `plan/10-promo`: a
        file regenerated, declared or not, and a conflict settled either way; and after the back-merge."""
        branches = ("plan/300-release-2026-12-22", "plan/10-promo")
        for branch, how in ((b, h) for b in branches for h in ("generated", "undeclared", "ours", "both")):
            with self.subTest(branch=branch, how=how):
                self.setUp()
                self.flow.hotfix({"gen.txt": "gen: app\n"})
                self.flow.back_merge()
                self.flow.hotfix({"app.txt": "one\nhot\nthree\n"})
                line = "one\n20\nthree\n" if how in ("ours", "both") else "one\ntwo\nthree\n"
                (ten,), _ = self.land("plan/10-w", self.put({"a.txt": "a\n", "n.txt": "n\n"}))
                (twenty,), _ = self.land("plan/20-x", self.put(
                    {"b.txt": "b\n", "app.txt": line, "gen.txt": "gen: a b\n"}))
                if how == "generated":
                    cfg = {"shared": {"git": {**SELECTIVE["shared"]["git"], "generated": ["gen.txt"]}}}
                    git(self.repo, "checkout", "-q", "develop")
                    self.flow.declare(cfg)
                git(self.repo, "checkout", "-q", "-b", branch, "main")
                git(self.repo, "cherry-pick", "-x", ten)
                self.write_as(f"plan/20-x: 1.1 work\n\n(cherry picked from commit {twenty})", {
                    "b.txt": "b\n",
                    **({"gen.txt": "gen: b\n"} if how != "generated" else {}),   # else as it was
                    **({"app.txt": "one\nhot, 20\nthree\n"} if how == "both" else {})})
                git(self.repo, "checkout", "-q", "main")
                git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
                    f"Merge pull request #9 from owner/{branch}", branch)
                self.flow.push()
                self.assertEqual(ids(self.inventory()), [])
                self.land("plan/30-z", self.put({"z.txt": "z\n"}))
                git(self.repo, "checkout", "-q", "develop")
                git(self.repo, "merge", "-q", "-s", "ours", "--no-verify", "-m", "Merge branch 'main'", "main")
                self.flow.push()
                self.assertEqual(ids(self.inventory()), ["30"])

    def test_a_copy_of_several_commits_counts_them_all_but_the_doubtful(self):
        shas, _ = self.land("plan/20-x", self.put({"a.txt": "a\n"}), self.put({"b.txt": "b\n"}))
        said = [f"(cherry picked from commit {sha})" for sha in shas]
        self.flow.hotfix({"a.txt": "a\n", "b.txt": "b\n"}, "both\n\n" + "\n".join(said))
        self.assertEqual(ids(self.inventory()), [])
        body = "\n".join([*said, f"(cherry picked from commit {'0123456789' * 4})"])
        self.assertEqual(inventory.copied_from(self.repo, body), {"0123456789" * 4})

    # --- on the integration ---------------------------------------------------------------------
    def test_a_reverted_merge_is_refused(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        undo = self.direct(merge)
        out = self.assertRefused({"20": [undo]})
        self.assertEqual(out["reverted"][0]["reverts"][0]["undoes"], [merge])
        self.assertEqual((out["reverted"][0]["merge"], out["unowned"]), (merge, []))

    def test_a_spec_that_came_back_is_refused_whoever_brought_it(self):
        for form in ("its own branch", "with the fix", "on develop", "another spec"):
            with self.subTest(form=form):
                self.setUp()
                _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
                undo = self.direct(merge)
                if form == "on develop":
                    self.direct(undo)
                    self.assertRefused({"20": [undo]})
                elif form == "another spec":
                    (back,), _ = self.land("plan/40-back", self.undo(undo))
                    self.assertRefused({"20": [undo], "40": [back]})
                else:
                    (back,), _ = self.land("plan/20-x2", self.undo(undo, {"fix.txt": "fix\n"}
                                                                  if form == "with the fix" else None))
                    self.assertRefused({"20": [back, undo]})
                self.by_hand({"a.txt": "a\n", **({"fix.txt": "fix\n"} if form == "with the fix" else {})})

    def test_brought_back_by_reverting_the_merge_of_the_revert_pr(self):
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        (undo,), revert_pr = self.land("revert/20", self.undo(merge))
        self.direct(revert_pr)
        self.assertEqual([r["spec"] for r in self.inventory()["reverted"]], ["20"])
        self.assertIn(undo, [v["sha"] for v in self.inventory()["reverted"][0]["reverts"]])

    def test_a_spec_that_came_back_is_reverted_again(self):
        """`revert.md` §The whole spec over a spec that came back: every merge, newest first."""
        _, merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        undo = self.direct(merge)
        self.land("plan/20-x2", self.undo(undo), self.put({"fix.txt": "fix\n"}))
        for target in reversed([m["sha"] for m in self.inventory()["reverted"][0]["merges"]]):
            proc = subprocess.run(["git", "revert", "--no-edit", "-m", "1", target], cwd=self.repo,
                                  capture_output=True, text=True, encoding="utf-8")
            if proc.returncode:   # the first revert had already undone that merge
                self.assertIn("nothing to commit", proc.stdout)
        self.flow.push()
        self.assertEqual(self.tree("develop"), self.APP)
        out = self.inventory()
        self.assertEqual((ids(out), [r["spec"] for r in out["reverted"]]), ([], ["20"]))

    def test_a_commit_reverted_on_the_integration_itself(self):
        undo = self.direct(self.bad_and_ok())
        out = self.assertRefused({"21": [undo]})
        self.assertEqual(out["reverted"][0]["commits"][-1]["sha"], undo)
        self.by_hand({"ok.txt": "ok\n"})

    def test_a_commit_reverted_inside_the_spec_s_own_branch(self):
        self.bad_and_ok(lambda _b: self.revert(self.flow.head("HEAD~1")))
        self.assertRefused({"21": [self.flow.head("develop^2")]})

    def test_a_revert_brought_by_another_spec_refuses_both(self):
        bad = self.bad_and_ok()
        (undo, _), _ = self.land("plan/30-z", self.undo(bad), self.put({"z.txt": "z\n"}))
        out = self.assertRefused({"21": [undo], "30": [undo]})
        self.assertEqual({r["spec"]: r["reverts"][0]["undoesSpec"] for r in out["reverted"]},
                         {"21": True, "30": False})
        texts = [subprocess.run([sys.executable, CQ, "git", *argv], cwd=self.repo, capture_output=True,
                                text=True, encoding="utf-8") for argv in (
            ("inventory",), ("promotion-branch", "--specs", "21,30", "--name", "promo/no"))]
        for text in (texts[0].stdout, texts[1].stderr):   # what a person reads without --json
            self.assertIn(f"spec 21 was reverted by {undo[:9]}", text)
            self.assertIn(f"spec 30 brought the revert {undo[:9]}", text)
            for row in out["reverted"]:
                self.assertIn(" ".join(c["sha"] for c in row["commits"]), text)
        self.by_hand({"ok.txt": "ok\n", "z.txt": "z\n"})

    def test_one_commit_reverting_two_specs_refuses_both(self):
        bad = self.bad_and_ok()
        (c, _), _ = self.land("plan/22-w", self.put({"c.txt": "c\n"}), self.put({"d.txt": "d\n"}))
        git(self.repo, "revert", "--no-commit", bad, c)
        undo = self.flow.commit(f"Revert both\n\nThis reverts commit {bad}.\n\nThis reverts commit {c}.")
        self.flow.push()
        self.assertRefused({"21": [undo], "22": [undo]})

    def test_an_abbreviated_sha_names_its_commit(self):
        bad = self.bad_and_ok()
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "revert", "--no-commit", bad)
        undo = self.flow.commit(f'Revert "bad"\n\nThis reverts commit {bad[:9]} (bad, 2026-12-22).')
        self.flow.push()
        self.assertRefused({"21": [undo]})

    def test_a_promoted_spec_reverted_on_the_integration_says_what_the_primary_has(self):
        (commit,), merge = self.land("plan/20-x", self.put({"a.txt": "a\n"}))
        self.promoted("20")
        self.merge_promotion()
        undo = self.direct(merge)
        row = self.assertRefused({"20": [undo]})["reverted"][0]
        self.assertEqual((row["promotedCommits"], [c["sha"] for c in row["commits"]]), ([commit], [undo]))

    def test_reverting_an_inner_merge_from_outside_is_refused(self):
        def inner(branch: str) -> str:
            git(self.repo, "checkout", "-q", "-b", "side")
            self.put({"side.txt": "s\n"})(branch)
            git(self.repo, "checkout", "-q", branch)
            git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "join side", "side")
            return self.flow.head()
        (merge, _), _ = self.land("plan/20-x", inner, self.put({"a.txt": "a\n"}))
        self.assertRefused({"20": [self.direct(merge)]})

    # --- what no spec owns ----------------------------------------------------------------------
    def test_a_spec_that_reverts_what_no_spec_owns_is_refused_and_named(self):
        """Spec 2736: a hotfix taken to develop by a branch no spec names, reverted by spec 30."""
        self.flow.hotfix({"cfg.txt": "limit=1\n"})
        (brought,), _ = self.land("hotfix/limit", self.put({"cfg.txt": "limit=1\n", "n.txt": "n\n"}))
        (undo, _), _ = self.land("plan/30-z", self.undo(brought), self.put({"proper.txt": "p\n"}))
        out = self.assertRefused({"30": [undo]})
        self.assertEqual(out["reverted"][0]["reverts"][0]["undoes"], [brought])
        self.assertEqual([u["sha"] for u in out["unowned"]], [brought])

    def test_a_spec_that_reverts_a_commit_this_clone_lacks_is_refused(self):
        gone = "0123456789" * 4
        (undo,), _ = self.land("plan/30-z", lambda _b: self.write_as(
            f'Revert "x"\n\nThis reverts commit {gone}.', {"z.txt": "z\n"}))
        self.assertRefused({"30": [undo]})

    def test_a_revert_of_what_no_spec_owns_is_listed(self):
        squash = self.flow.direct({"s.txt": "s\n"}, "squashed work (#5)")
        undo = self.direct(squash)
        fix = self.flow.hotfix({"h.txt": "h\n"})
        self.flow.back_merge()
        out_of_range = self.direct(fix)
        self.assertEqual([u["sha"] for u in self.inventory()["unowned"]],
                         [squash, undo, out_of_range])


class DevelopOrder(History):
    """Spec 2732: the copies follow develop's own order, and each commit is handled once."""

    def resume(self, *specs: str, name: str = "promo/1") -> tuple[int, dict]:
        """`--resume` from wherever the checkout stands: a conflict may be in progress."""
        proc = subprocess.run([sys.executable, CQ, "git", "promotion-branch", "--specs", ",".join(specs),
                               "--name", name, "--resume", "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, json.loads(proc.stdout)

    def empty_then_changed(self, *more) -> None:
        """Spec 20 writes a.txt, which the primary has (an empty copy), then changes it."""
        self.flow.hotfix({"a.txt": "a\n", "h.txt": "h\n"})
        self.land("plan/20-x", self.put({"a.txt": "a\n"}), self.put({"a.txt": "a2\n"}), *more)

    def test_resume_never_redoes_a_copy_that_came_out_empty(self):
        self.empty_then_changed(self.put({"app.txt": "one\nfix\nthree\n"}))
        self.flow.hotfix({"app.txt": "one\nhot\nthree\n"})
        code, err = self.cq("promotion-branch", "--specs", "20", "--name", "promo/1")
        self.assertEqual((code, err["code"]), (2, "git-promotion-conflict"))
        self.flow.write("app.txt", "one\nhot, fix\nthree\n")
        code, out = self.resume("20")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.tree(), {"a.txt": "a2\n", "h.txt": "h\n", "app.txt": "one\nhot, fix\nthree\n"})
        head = self.flow.head()
        self.assertEqual((self.resume("20")[1]["applied"], self.flow.head()), ([], head))

    def test_a_spec_with_two_merges_is_copied_where_develop_has_it(self):
        """20, then 30, then 20 again over the line of 30."""
        self.land("plan/20-x", self.put({"app.txt": "one\n20\nthree\n"}))
        self.land("plan/30-z", self.put({"app.txt": "one\n30\nthree\n"}))
        self.land("plan/20-x2", self.put({"app.txt": "one\n30 and 20\nthree\n"}))
        deps = {r["spec"]: [d["spec"] for d in r["probableDependencies"]]
                for r in self.inventory()["specs"]}
        self.assertEqual(deps, {"20": ["30"], "30": ["20"]})
        self.assertEqual(self.promoted("20", "30"), {"app.txt": "one\n30 and 20\nthree\n"})

    # --- a state nobody recorded ----------------------------------------------------------------
    def assertRefused(self, *specs: str) -> None:
        before = self.flow.head(), git(self.repo, "status", "--porcelain")
        code, err = self.resume(*specs)
        self.assertEqual((code, err["code"]), (2, "git-promotion-state-unknown"), err)
        self.assertIn("--name", err["remedy"])
        self.assertEqual((self.flow.head(), git(self.repo, "status", "--porcelain")), before)

    def test_without_the_record_resume_copies_nothing_more(self):
        self.empty_then_changed()
        self.promoted("20")
        pathlib.Path(self.repo, ".git", "quenching-promotion", "promo%2F1").unlink()
        self.assertRefused("20")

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
