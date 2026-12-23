"""A promote undone on the primary (spec 2816): its commits stay ancestors of the primary and leave
`release..integration`, so `cq git inventory` names them apart, over real throwaway repositories."""
from __future__ import annotations

import os
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git.inventory import InventoryRefusal, _human
from test_git_inventory import Flow, failing_git, git

MERGE = {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main",
                            "promotion": "merge"}}}


class Undone(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.a = self.flow.spec("plan/101-a", {"a.txt": "a\n"})
        self.b = self.flow.spec("plan/102-b", {"b.txt": "b\n"})

    def promote(self, branch: str = "develop", subject: str = "Merge pull request #2 from x/develop") -> str:
        git(self.flow.repo, "checkout", "-q", "main")
        git(self.flow.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", subject, branch)
        self.flow.push()
        return self.flow.head()

    def revert(self, sha: str, *extra: str, on: str = "main") -> str:
        git(self.flow.repo, "checkout", "-q", on)
        git(self.flow.repo, "revert", "--no-edit", *extra, sha)
        self.flow.push()
        return self.flow.head()

    def amend(self, message: str) -> str:
        git(self.flow.repo, "commit", "-q", "--amend", "--no-verify", "-m", message)
        self.flow.push()
        return self.flow.head()

    def read(self, cfg: dict = MERGE) -> tuple[dict, list, list]:
        out = self.flow.inventory(cfg)
        undone = {r["spec"]: [c["sha"] for c in r["commits"]] for r in out["undone"]}
        return undone, [(r["sha"], r["specs"]) for r in out["undoneDoubtful"]], out

    def both(self) -> dict:
        return {"101": [self.a["commit"]], "102": [self.b["commit"]]}

    def test_a_reverted_promote_is_undone_by_spec_in_json_and_text(self):
        revert = self.revert(self.promote(), "-m", "1")
        for cfg in (MERGE, None):
            with self.subTest(cfg=bool(cfg)):
                undone, doubtful, out = self.read(cfg)
                self.assertEqual((self.both(), [], []), (undone, doubtful, out["specs"]))
                self.assertEqual([revert], [r["sha"] for r in out["undone"][0]["reverts"]])
                text = _human(out)
                self.assertIn("undone: spec 101", text)
                self.assertIn(f"git revert {revert}", text)
                self.assertNotIn("nothing on the integration branch", text)

    def test_the_remedy_promotes_it_again(self):
        revert = self.revert(self.promote(), "-m", "1")
        self.revert(revert)
        self.assertEqual(({}, []), self.read()[:2])

    def test_a_revert_reverted_three_times_stands(self):
        first = self.revert(self.promote(), "-m", "1")
        self.revert(self.revert(first))
        self.assertEqual(self.both(), self.read()[0])

    def test_the_declaration_of_the_remedy_settles_it(self):
        self.revert(self.promote(), "-m", "1")
        git(self.flow.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "settle",
            "-m", f"(cherry picked from commit {self.a['commit']})")
        self.flow.push()
        self.assertEqual({"102": [self.b["commit"]]}, self.read()[0])

    def test_a_revert_of_one_commit_undoes_one_spec(self):
        self.promote()
        self.revert(self.a["commit"])
        self.assertEqual({"101": [self.a["commit"]]}, self.read()[0])

    def test_of_two_promotes_only_the_reverted_one(self):
        first = self.promote()
        c = self.flow.spec("plan/103-c", {"c.txt": "c\n"})
        self.promote(subject="Merge pull request #3 from x/develop")
        self.revert(first, "-m", "1")
        self.assertEqual(self.both(), self.read()[0])
        self.assertNotIn(c["commit"], str(self.read()[0]))

    def test_a_revert_back_merged_into_the_integration_is_still_undone(self):
        self.revert(self.promote(), "-m", "1")
        self.flow.back_merge()
        self.assertEqual((self.both(), []), self.read()[:2])

    def test_a_fast_forward_back_merge_too(self):
        self.revert(self.promote(), "-m", "1")
        git(self.flow.repo, "checkout", "-q", "develop")
        git(self.flow.repo, "merge", "-q", "--ff-only", "main", check=False)
        git(self.flow.repo, "reset", "-q", "--hard", "main")
        self.flow.push()
        self.assertEqual(self.both(), self.read()[0])

    def test_a_revert_merged_into_the_primary_by_its_own_pr(self):
        promote = self.promote()
        git(self.flow.repo, "checkout", "-q", "-b", "revert-2-develop", "main")
        git(self.flow.repo, "revert", "--no-edit", "-m", "1", promote)
        self.promote("revert-2-develop", "Merge pull request #4 from x/revert-2-develop")
        self.flow.back_merge()
        self.assertEqual((self.both(), []), self.read()[:2])

    def test_a_revert_the_integration_authored_and_promoted_is_not_undone(self):
        self.promote()
        self.revert(self.a["commit"], on="develop")
        self.promote(subject="Merge pull request #3 from x/develop")
        self.assertEqual(({}, []), self.read()[:2])

    def test_a_squash_merged_promote_reverted_is_never_done(self):
        git(self.flow.repo, "checkout", "-q", "main")
        git(self.flow.repo, "merge", "-q", "--squash", "develop")
        self.flow.commit("Promote develop (#2)")
        self.flow.push()
        self.revert("HEAD")
        out = self.read()[2]
        self.assertEqual(["101", "102"], [r["spec"] for r in out["specs"] + out["reverted"]])

    def test_a_hotfix_reverted_has_nothing_to_do_with_the_promote(self):
        self.promote()
        fix = self.flow.hotfix({"h.txt": "h\n"})
        self.flow.back_merge()
        self.revert(fix)
        self.assertEqual(({}, []), self.read()[:2])

    def test_a_path_git_would_quote_does_not_hide_a_revert(self):
        names = ["ção.md", 'a "quoted".md', "a\ttab.md"]
        c = self.flow.spec("plan/103-c", dict.fromkeys(names, "c\n"))
        self.assertEqual(sorted(names), self.flow.inventory(MERGE)["specs"][-1]["paths"])
        self.revert(self.promote(), "-m", "1")
        for message in ("take the release back", 'Revert "part of it"'):
            with self.subTest(message=message):
                edited = self.amend(message)
                self.assertEqual([(edited, ["101", "102", "103"])], self.read()[1])
        self.assertTrue(c)

    def test_a_control_byte_in_a_message_breaks_no_read(self):
        revert = self.revert(self.promote(), "-m", "1")
        self.amend(f"take\x1e it\x1f back\x1d\n\nThis reverts commit {self.flow.head('HEAD^1')}.")
        self.flow.hotfix({"h.txt": "h\n"}, "fix: a\x1eb")
        undone, _, out = self.read()
        self.assertEqual(self.both(), undone)
        self.assertNotEqual(revert, out["undone"][0]["reverts"][0]["sha"])

    def test_a_git_before_2_31_answers_the_same(self):
        self.revert(self.promote(), "-m", "1")
        edited = self.amend("take the release back")
        self.flow.back_merge()
        with failing_git("--diff-merges"):
            self.assertEqual([(edited, ["101", "102"])], self.read()[1])

    def run_the_printed_revert(self, remedy: str) -> None:
        """On a branch cut from the primary, the command exactly as printed, then its PR."""
        command = re.search(r"`git (revert [^`]+)`", remedy)[1]
        git(self.flow.repo, "checkout", "-q", "-B", "again", "main")
        git(self.flow.repo, *command.split(), env={**os.environ, "GIT_EDITOR": "true"})
        self.promote("again", "Merge pull request #9 from x/again")

    def test_the_printed_command_runs_when_the_revert_prs_merge_repeats_the_line(self):
        promote = self.promote()
        git(self.flow.repo, "checkout", "-q", "-b", "undo", "main")
        git(self.flow.repo, "revert", "--no-edit", "-m", "1", promote)
        inner = self.flow.head()
        self.promote("undo", f"Merge pull request #4 from x/undo\n\nThis reverts commit {promote}.")
        undone, _, out = self.read()
        self.assertEqual(self.both(), undone)
        self.assertEqual([inner], [r["sha"] for r in out["undone"][0]["reverts"]])
        self.run_the_printed_revert(out["undone"][0]["remedy"])
        self.assertEqual(({}, []), self.read()[:2])

    def test_the_printed_command_runs_when_only_the_merge_names_the_commit(self):
        promote = self.promote()
        git(self.flow.repo, "checkout", "-q", "-b", "undo", "main")
        git(self.flow.repo, "revert", "--no-edit", "-m", "1", promote)
        self.amend_local("take the release back")
        self.promote("undo", f"Merge pull request #4 from x/undo\n\nThis reverts commit {promote}.")
        out = self.read()[2]
        self.assertIn("git revert -m 1 ", out["undone"][0]["remedy"])
        self.run_the_printed_revert(out["undone"][0]["remedy"])
        self.assertEqual(({}, []), self.read()[:2])

    def amend_local(self, message: str) -> None:
        git(self.flow.repo, "commit", "-q", "--amend", "--no-verify", "-m", message)

    def test_a_revert_that_names_no_commit_is_a_doubt(self):
        self.revert(self.promote(), "-m", "1")
        for message in ('Revert "Merge pull request #2 from x/develop"', "take the release back",
                        "rollback\n\nThis reverts commit 0123456789abcdef0123456789abcdef01234567."):
            with self.subTest(message=message):
                edited = self.amend(message)
                undone, doubtful, out = self.read()
                self.assertEqual(({}, [(edited, ["101", "102"])]), (undone, doubtful))
                self.assertIn("doubtful undone: " + edited[:9], _human(out))

    def test_a_message_that_names_the_wrong_commit_is_a_doubt(self):
        fix = self.flow.hotfix({"h.txt": "h\n"})
        self.flow.back_merge()
        self.revert(self.promote(), "-m", "1")
        edited = self.amend(f"rollback\n\nThis reverts commit {fix}.")
        self.assertEqual([(edited, ["101", "102"])], self.read()[1])

    def test_a_revert_copied_from_a_hotfix_branch_is_still_undone(self):
        promote = self.promote()
        git(self.flow.repo, "checkout", "-q", "-b", "undo", "main")
        git(self.flow.repo, "revert", "--no-edit", "-m", "1", promote)
        undo = self.flow.head()
        git(self.flow.repo, "checkout", "-q", "main")
        self.flow.hotfix({"m.txt": "m\n"})
        git(self.flow.repo, "cherry-pick", "-x", undo)
        self.flow.push()
        self.assertEqual(self.both(), self.read()[0])

    def test_a_partial_revert_by_hand_that_says_so_is_a_doubt(self):
        self.promote()
        self.flow.hotfix({"a.txt": "a but less\n"}, "Revert part of the release")
        self.assertEqual(["101"], self.read()[1][0][1])

    def test_a_doubt_is_settled_by_declaring_it(self):
        self.revert(self.promote(), "-m", "1")
        edited = self.amend("take the release back")
        git(self.flow.repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "settle",
            "-m", f"(cherry picked from commit {edited})")
        self.flow.push()
        self.assertEqual([], self.read()[1])

    def test_a_failed_read_refuses_instead_of_reading_no_revert(self):
        self.revert(self.promote(), "-m", "1")
        self.amend("take the release back")   # the diffs are read only for what no message explains
        for needle in ("diff-tree", "--topo-order", "--first-parent"):
            with self.subTest(needle=needle), failing_git(needle):
                with self.assertRaises(InventoryRefusal):
                    self.flow.inventory(MERGE)


if __name__ == "__main__":
    unittest.main()
