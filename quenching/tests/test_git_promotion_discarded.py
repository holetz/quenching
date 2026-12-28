"""A copy emptied after a conflict in a source file (spec 3299): `cq git promotion-branch` reports it
as discarded and never declares it, whatever route emptied it. Real repositories."""
from __future__ import annotations

import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_git_promotion_branch as branch
from quenching.git.promotion import PromotionStop, promote
from test_git_inventory import FLOW, SELECTIVE, Flow, git, ids
from test_git_promotion_branch import GEN, trailers


class Case(unittest.TestCase):
    promote = branch.PromotionBranch.promote
    _generator = branch.PromotionBranch._generator

    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo

    def resume(self, specs=("101",), cfg=None, **answer) -> dict:
        return promote(self.repo, cfg or SELECTIVE, FLOW, list(specs), "promo/1", resume=True, **answer)

    def stopped(self, code: str, call, *args, **kwargs) -> dict:
        with self.assertRaises(PromotionStop) as ctx:
            call(*args, **kwargs)
        self.assertEqual(ctx.exception.err["code"], code, ctx.exception.err)
        return ctx.exception.err

    def conflict(self, *beside: str) -> str:
        """Spec 101 stopped on a conflict with a hotfix, `beside` chosen with it; returns its commit."""
        a = self.flow.spec("plan/101-a", {"app.txt": "one\nfeature\n"})
        for spec in beside:
            self.flow.spec(f"plan/{spec}-b", {f"{spec}.txt": "b\n"})
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        self.stopped("git-promotion-conflict", self.promote, ["101", *beside])
        return a["commit"]

    def ours(self) -> None:
        git(self.repo, "checkout", "--ours", "--", "app.txt")
        git(self.repo, "add", "app.txt")

    def land(self) -> list[str]:
        """The promotion branch reaches the primary; the specs still listed after it."""
        git(self.repo, "push", "-q", "origin", "promo/1:main")
        git(self.repo, "fetch", "-q", "origin")
        return ids(self.flow.inventory())

    def rows(self, out: dict) -> list[tuple]:
        return [(s["source"], s["reason"], "declared" in s) for s in out["skipped"]]


class Discarded(Case):
    def test_a_discarded_spec_is_never_declared_and_stays_listed(self):
        """The reproduction of the finding: `git checkout --ours`, then `--resume`."""
        a = self.conflict("102")
        self.ours()
        out = self.resume(["101", "102"])
        self.assertEqual((self.rows(out), out["discarded"]), ([(a, "discarded", False)], ["101"]))
        self.assertNotIn(a, trailers(self.repo, "origin/main..promo/1"))
        head = self.flow.head()
        again = self.resume(["101", "102"])
        self.assertEqual((again["discarded"], self.flow.head()), (["101"], head))
        self.assertEqual(self.land(), ["101"])

    def test_every_route_to_an_empty_copy_is_discarded(self):
        def whole_tree(_a):
            git(self.repo, "checkout", "HEAD", "--", "app.txt")

        def other_words(_a):
            self.flow.write("app.txt", "one\nhotfix\n")

        def aborted_then_written_by_hand(_a):
            git(self.repo, "cherry-pick", "--abort")
            self.flow.write("app.txt", "one\nfeature\n")
            self.flow.commit("fix: by hand")

        def skipped_then_written_by_hand(_a):
            git(self.repo, "cherry-pick", "--skip")
            self.flow.write("app.txt", "one\nfeature\n")
            self.flow.commit("fix: by hand")

        for route in (whole_tree, other_words, aborted_then_written_by_hand, skipped_then_written_by_hand):
            with self.subTest(route=route.__name__):
                self.setUp()
                a = self.conflict()
                route(a)
                self.assertEqual(self.rows(self.resume()), [(a, "discarded", False)])

    def test_an_empty_commit_made_by_hand_stops_the_run(self):
        a = self.conflict()
        self.ours()
        git(self.repo, "commit", "-q", "--no-verify", "--allow-empty", "--no-edit")
        head = self.flow.head()
        for _ in range(2):
            err = self.stopped("git-promotion-discarded", self.resume)
            self.assertEqual(err["discarded"], [{"spec": "101", "source": a, "commit": head}])
            self.assertEqual(self.flow.head(), head)

    def test_a_resolution_rerere_staged_by_itself_is_seen(self):
        git(self.repo, "config", "rerere.enabled", "true")
        git(self.repo, "config", "rerere.autoupdate", "true")
        a = self.conflict()
        self.ours()
        git(self.repo, "rerere")
        self.resume()
        out = self.promote(["101"], name="promo/2")   # the conflict never stops this run
        self.assertEqual(self.rows(out), [(a, "discarded", False)])

    def test_a_conflict_the_run_did_not_start_is_seen(self):
        a = self.flow.spec("plan/101-a", {"app.txt": "one\nfeature\n"})["commit"]
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        git(self.repo, "checkout", "-q", "-b", "promo/1", "origin/main")
        git(self.repo, "cherry-pick", "-x", a, check=False)
        self.stopped("git-promotion-conflict", self.resume)
        self.ours()
        self.assertEqual(self.rows(self.resume()), [(a, "discarded", False)])

    def test_a_resolution_the_generator_empties_is_discarded(self):
        self._generator()
        a = self.flow.spec("plan/101-a", {"app.txt": "feature\n", "gen/all.txt": "stale\n"})["commit"]
        self.flow.hotfix({"app.txt": "hotfix\n"})
        self.stopped("git-promotion-conflict", self.promote, ["101"], GEN)
        self.ours()
        self.assertEqual(self.rows(self.resume(cfg=GEN)), [(a, "discarded", False)])


class StillDeclared(Case):
    """What the primary already has is declared by the run, beside a conflict too."""

    def test_an_empty_copy_after_a_resolved_conflict_of_another_is_declared(self):
        a = self.flow.spec("plan/101-a", {"app.txt": "one\nfeature\n"})["commit"]
        b = self.flow.spec("plan/102-b", {"b.txt": "b\n"})["commit"]
        self.flow.hotfix({"app.txt": "one\nhotfix\n", "b.txt": "b\n"})
        self.stopped("git-promotion-conflict", self.promote, ["101", "102"])
        self.flow.write("app.txt", "one\nhotfix\nfeature\n")
        out = self.resume(["101", "102"])
        self.assertEqual([x["source"] for x in out["applied"]], [a])
        self.assertEqual((self.rows(out), "discarded" in out), ([(b, "empty", True)], False))

    def test_a_conflict_in_generated_files_alone_is_declared(self):
        self._generator()
        self.flow.spec("plan/101-a", {"gen/all.txt": "hand edit\n"})
        self.flow.hotfix({"gen/all.txt": "base\nother\n", "src/other.txt": "other\n"})
        out = self.promote(["101"], GEN)
        self.assertEqual([(s["reason"], "declared" in s) for s in out["skipped"]], [("empty", True)])


if __name__ == "__main__":
    unittest.main()
