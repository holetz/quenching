"""A copy emptied after a conflict in a source file (spec 3299): `cq git promotion-branch` reports it
as discarded and never declares it, whatever route emptied it. Real repositories."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_git_promotion_branch as branch
from quenching.git import promotion
from quenching.git.promotion import PromotionStop, promote
from test_git_inventory import CQ, FLOW, SELECTIVE, Flow, git, ids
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


class Answer(Case):
    """Only a person counts a discarded spec as delivered, by its id."""
    PERSON = {"delivered": ["101"], "by": "human-in-context"}

    def discard(self) -> str:
        a = self.conflict()
        self.ours()
        self.resume()
        return a

    def test_the_answer_declares_the_spec_and_the_commit_says_why(self):
        a = self.discard()
        out = self.resume(**self.PERSON)
        self.assertEqual((self.rows(out), "discarded" in out), ([(a, "discarded", True)], False))
        self.assertEqual(trailers(self.repo, "origin/main..promo/1"), [a])
        self.assertIn("discarded in a conflict", git(self.repo, "log", "-1", "--format=%B"))
        head = self.flow.head()
        self.resume(**self.PERSON)   # the same answer twice, and a resume without it
        self.assertNotIn("discarded", self.resume())
        self.assertEqual(self.flow.head(), head)
        self.assertEqual(self.land(), [])

    def test_the_answer_settles_an_empty_commit_made_by_hand(self):
        self.conflict()
        self.ours()
        git(self.repo, "commit", "-q", "--no-verify", "--allow-empty", "--no-edit")
        head = self.flow.head()
        self.stopped("git-promotion-discarded", self.resume)
        self.assertEqual(self.resume(**self.PERSON)["skipped"][0]["reason"], "discarded")
        self.assertEqual((self.flow.head(), self.land()), (head, []))

    def test_a_branch_built_again_under_its_name_needs_a_new_answer(self):
        a = self.discard()
        self.resume(**self.PERSON)
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "branch", "-q", "-D", "promo/1")
        self.stopped("git-promotion-conflict", self.promote, ["101"])
        self.ours()
        self.assertEqual(self.rows(self.resume()), [(a, "discarded", False)])

    def test_an_agent_cannot_answer_alone(self):
        self.discard()
        head = self.flow.head()
        with mock.patch.object(promotion, "is_agent_run", return_value=True):
            self.stopped("git-promotion-needs-person", self.resume, delivered=["101"])
        self.assertEqual((self.resume()["discarded"], self.flow.head()), (["101"], head))
        with mock.patch.object(promotion, "is_agent_run", return_value=False):
            self.assertNotIn("discarded", self.resume(delivered=["101"]))

    def test_an_answer_for_what_was_not_reported_is_refused(self):
        a = self.flow.spec("plan/101-a", {"app.txt": "one\nfeature\n"})["commit"]
        self.flow.spec("plan/102-b", {"b.txt": "b\n"})
        self.flow.hotfix({"app.txt": "one\nhotfix\n"})
        git(self.repo, "checkout", "-q", "develop")
        self.stopped("git-promotion-not-discarded", promote, self.repo, SELECTIVE, FLOW,
                     ["101", "102"], "promo/1", **self.PERSON)   # in advance: nothing is cut
        self.assertEqual(git(self.repo, "branch", "--list", "promo/1"), "")
        self.stopped("git-promotion-conflict", self.promote, ["101", "102"])
        self.ours()
        self.stopped("git-promotion-not-discarded", self.resume, ["101", "102"], **self.PERSON)
        self.resume(["101", "102"])
        err = self.stopped("git-promotion-not-discarded", self.resume, ["101", "102"],
                           delivered=["101", "102"], by="human-in-context")
        self.assertEqual((err["unknown"], err["discarded"]), (["102"], ["101"]))
        self.assertEqual(self.rows(self.resume(["101", "102"]))[0], (a, "discarded", False))

    def test_the_cli_reports_the_discard_and_takes_the_answer(self):
        self.flow.declare(SELECTIVE)
        git(self.repo, "add", ".agents")
        self.flow.commit("config")
        git(self.repo, "branch", "-f", "develop", "main")
        self.flow.push()
        self.conflict()
        self.ours()

        def cq(*argv: str) -> tuple[int, str]:
            proc = subprocess.run([sys.executable, CQ, "git", "promotion-branch", "--specs", "101",
                                   "--name", "promo/1", "--resume", *argv], cwd=self.repo,
                                  capture_output=True, text=True, encoding="utf-8",
                                  env={**os.environ, "QUENCHING_AGENT": "1"})
            return proc.returncode, proc.stdout + proc.stderr

        code, said = cq()
        self.assertEqual(code, 0, said)
        self.assertIn("not delivered: spec 101", said)
        self.assertIn("--delivered 101 --by human-in-context", said)
        code, said = cq("--delivered", "101", "--json")
        self.assertEqual((code, json.loads(said)["code"]), (2, "git-promotion-needs-person"))
        code, said = cq("--delivered", "101", "--by", "human-in-context", "--json")
        self.assertEqual((code, bool(json.loads(said)["skipped"][0]["declared"])), (0, True), said)


class OlderRecord(Case):
    """Release 14.0.0 wrote `empty` and no conflict mark (spec 3304)."""

    def empty_by_resolution(self, **keys) -> str:
        """The branch and record of a run that skipped spec 101's copy, `keys` added to the record."""
        a = self.conflict()
        git(self.repo, "cherry-pick", "--skip")
        record = {"cut": self.flow.head("origin/main"), "empty": [a], "unfinished": None, **keys}
        with open(promotion._record_path(self.repo, "promo/1"), "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return a

    def test_its_empty_copy_is_never_declared_until_a_person_answers(self):
        a = self.empty_by_resolution()
        for _ in range(2):   # the mark survives the rewrite of the record
            out = self.resume()
            self.assertEqual((self.rows(out), out["discarded"]), ([(a, "discarded", False)], ["101"]))
        out = self.resume(delivered=["101"], by="human-in-context")
        self.assertEqual(self.rows(out), [(a, "discarded", True)])
        self.assertIn("was not recorded", git(self.repo, "log", "-1", "--format=%B"))

    def stopped_by_the_older_run(self) -> str:
        """The conflict of spec 101 as 14.0.0 leaves it: nothing noted, no conflict mark."""
        a = self.conflict()
        record = {"cut": self.flow.head("origin/main"), "empty": [], "unfinished": None}
        with open(promotion._record_path(self.repo, "promo/1"), "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        return a

    def test_an_empty_copy_it_never_noted_is_held(self):
        def committed(_a):
            self.ours()
            git(self.repo, "commit", "-q", "--no-verify", "--allow-empty", "--no-edit")

        def continued(_a):
            self.ours()
            git(self.repo, "-c", "core.editor=true", "cherry-pick", "--continue", check=False)

        def picked_again_by_hand(a):
            git(self.repo, "cherry-pick", "--abort")
            git(self.repo, "cherry-pick", "-x", a, check=False)
            committed(a)

        def resumed_once_while_unresolved(a):
            self.stopped("git-promotion-conflict", self.resume)
            committed(a)

        for route in (committed, continued, picked_again_by_hand, resumed_once_while_unresolved):
            with self.subTest(route=route.__name__):
                self.setUp()
                a = self.stopped_by_the_older_run()
                route(a)
                for _ in range(2):   # the second resume reads the record the first one rewrote
                    try:
                        out = self.resume()
                    except PromotionStop as stop:
                        self.assertEqual(stop.err["code"], "git-promotion-discarded", stop.err)
                        self.assertEqual([d["source"] for d in stop.err["discarded"]], [a])
                    else:
                        self.assertEqual((self.rows(out), out["discarded"]),
                                         ([(a, "discarded", False)], ["101"]))
                self.resume(delivered=["101"], by="human-in-context")
                self.assertEqual(self.land(), [])

    def test_a_copy_this_code_finds_empty_under_it_is_declared(self):
        a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})["commit"]
        b = self.flow.spec("plan/102-b", {"app.txt": "one\nfeature\n"})["commit"]
        self.flow.hotfix({"a.txt": "a\n", "app.txt": "one\nhotfix\n"})
        self.stopped("git-promotion-conflict", self.promote, ["101", "102"])
        git(self.repo, "cherry-pick", "--abort")
        git(self.repo, "reset", "-q", "--hard", "origin/main")   # 14.0.0 stopped before 101
        with open(promotion._record_path(self.repo, "promo/1"), "w", encoding="utf-8") as fh:
            json.dump({"cut": self.flow.head("origin/main"), "empty": [], "unfinished": None}, fh)
        self.stopped("git-promotion-conflict", self.resume, ["101", "102"])
        self.ours()
        out = self.resume(["101", "102"])
        self.assertEqual((self.rows(out), out["discarded"]),
                         ([(a, "empty", True), (b, "discarded", False)], ["102"]))

    def test_a_record_with_no_conflict_still_declares(self):
        a = self.empty_by_resolution(conflicted=[])
        self.assertEqual(self.rows(self.resume()), [(a, "empty", True)])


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
