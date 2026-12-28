"""A trailer on a copy that brought only part of the commit it names (spec 2776): the spec is in
doubt, listed with the paths left out, never dropped and never put back in the plain list. Real
repositories, on the `Flow` of `test_git_inventory.py`."""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import inventory
from test_git_inventory import CQ, SELECTIVE, Flow, failing_git, git, ids

FILE = "".join(f"line {n}\n" for n in range(1, 21))
BLOCK = "def verb(\n    help=None,\n):\n    return help\n"


class Partial(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.flow.declare(SELECTIVE)
        git(self.repo, "add", ".agents/quenching.json")
        self.flow.write("app.txt", "one\ntwo\nthree\n")
        self.flow.write("long.txt", FILE)
        self.flow.commit("declare")
        git(self.repo, "branch", "-f", "develop", "main")
        self.flow.push()

    # --- building -------------------------------------------------------------------------------
    def ten(self, files: dict[str, str] | None = None) -> str:
        return self.flow.spec("plan/10-a", files or {"a.txt": "a\n", "b.txt": "b\n"})["commit"]

    def take(self, sha: str, drop: str, branch: str) -> None:
        """A branch off the primary that takes `sha` with `-x` and leaves `drop` out."""
        git(self.repo, "checkout", "-q", "-b", branch, "main")
        git(self.repo, "cherry-pick", "-x", "-n", sha)
        git(self.repo, "rm", "-q", "-f", drop)
        body = git(self.repo, "log", "-1", "--format=%B", sha).strip()
        git(self.repo, "commit", "-q", "--no-verify", "-m", body, "-m",
            f"(cherry picked from commit {sha})")

    def land_on_main(self, branch: str, squash: bool = False) -> None:
        git(self.repo, "checkout", "-q", "main")
        if squash:
            message = git(self.repo, "log", "-1", "--format=%B", branch)
            git(self.repo, "merge", "-q", "--squash", branch)
            git(self.repo, "commit", "-q", "--no-verify", "-m", f"hotfix (#2)\n\n{message}")
        else:
            git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
                f"Merge pull request #2 from o/{branch}", branch)
        self.flow.push()

    def pick(self, sha: str) -> str:
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "cherry-pick", "-x", sha)
        self.flow.push()
        return self.flow.head()

    def two_commit_spec(self) -> tuple[list[str], str]:
        """A spec of two commits merged by one PR: `(commits, merge)`."""
        git(self.repo, "checkout", "-q", "-b", "plan/10-a", "develop")
        commits = []
        for n, path in enumerate(("a.txt", "b.txt"), 1):
            self.flow.write(path, f"{path}\n")
            commits.append(self.flow.commit(f"plan/10-a: 1.{n} work"))
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #1 from owner/plan/10-a", "plan/10-a")
        merge = self.flow.head()
        self.flow.push()
        return commits, merge

    def copy_merge(self, merge: str, drop: str | None = None) -> None:
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "cherry-pick", "-m", "1", "-x", merge)
        if drop:
            git(self.repo, "rm", "-q", drop)
            git(self.repo, "commit", "-q", "--no-verify", "--amend", "--no-edit")
        self.flow.push()

    # --- reading --------------------------------------------------------------------------------
    def cq(self, *argv: str) -> tuple[int, str]:
        git(self.repo, "checkout", "-q", "develop")
        proc = subprocess.run([sys.executable, CQ, "git", *argv], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout

    def inventory(self) -> dict:
        code, out = self.cq("inventory", "--json")
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def assertDoubt(self, sha: str, paths: list[str], spec: str = "10") -> dict:
        out = self.inventory()
        self.assertNotIn(spec, ids(out))
        row = next(r for r in out["doubtful"] if r["spec"] == spec)
        self.assertEqual([(d["sha"], d["paths"]) for d in row["doubts"]], [(sha, paths)])
        for path in paths:
            self.assertIn(path, row["remedy"] + self.cq("inventory")[1])
        self.assertIn(f"(cherry picked from commit {sha})", self.cq("inventory", "--doubts")[1])
        return row

    def assertGone(self) -> None:
        out = self.inventory()
        self.assertEqual((ids(out), out["doubtful"], out["reverted"], out["unowned"],
                          out["unownedDoubtful"]), ([], [], [], [], []))

    def follow(self, remedy: str) -> None:
        """Run the `git commit` commands of the remedy as printed, on the primary."""
        git(self.repo, "checkout", "-q", "main")
        for command in remedy.split("`"):
            if command.startswith("git commit "):
                git(self.repo, *shlex.split(command)[1:])
        self.flow.push()

    # --- a trailer that names the merge (spec 3257) ----------------------------------------------
    def test_a_whole_copy_of_the_merge_proves_the_commits_it_brought(self):
        _commits, merge = self.two_commit_spec()
        self.copy_merge(merge)
        self.assertGone()

    def test_a_copy_of_the_merge_that_left_a_path_out_keeps_its_commits_in_doubt(self):
        commits, merge = self.two_commit_spec()
        self.copy_merge(merge, drop="b.txt")
        out = self.inventory()
        self.assertNotIn("10", ids(out))
        row = next(r for r in out["doubtful"] if r["spec"] == "10")
        self.assertEqual([(d["sha"], d["paths"]) for d in row["doubts"]],
                         [(sha, ["b.txt"]) for sha in commits])
        self.follow(row["remedy"])
        self.assertGone()

    # --- the four ways in ------------------------------------------------------------------------
    def test_another_spec_takes_part_with_cherry_pick(self):
        sha = self.ten()
        self.take(sha, "b.txt", "plan/20-x")
        self.land_on_main("plan/20-x")
        row = self.assertDoubt(sha, ["b.txt"])
        code, out = self.cq("promotion-branch", "--specs", "10", "--name", "promo/1", "--json")
        self.assertEqual((code, json.loads(out)["code"]), (2, "git-promotion-doubtful-spec"))
        self.follow(row["remedy"])
        self.assertGone()

    def test_a_squashed_hotfix_pr(self):
        sha = self.ten()
        self.take(sha, "b.txt", "hotfix/20-x")
        self.land_on_main("hotfix/20-x", squash=True)
        self.assertDoubt(sha, ["b.txt"])

    def test_a_hotfix_branch_with_no_id(self):
        sha = self.ten()
        self.take(sha, "b.txt", "hotfix/urgent")
        self.land_on_main("hotfix/urgent")
        self.assertDoubt(sha, ["b.txt"])

    def test_a_conflict_left_a_part_out(self):
        sha = self.ten({"app.txt": "one\nTEN\nthree\n", "b.txt": "b\n"})
        self.flow.hotfix({"app.txt": "one\nHOT\nthree\n"})
        self.assertNotEqual(subprocess.run(["git", "cherry-pick", "-x", sha], cwd=self.repo,
                                           capture_output=True).returncode, 0)
        git(self.repo, "checkout", "HEAD", "--", "app.txt")
        git(self.repo, "commit", "-q", "--no-edit", "--no-verify")
        self.flow.push()
        self.assertDoubt(sha, ["app.txt"])

    # --- whole copies ----------------------------------------------------------------------------
    def test_a_copy_that_differs_only_by_context_is_whole(self):
        sha = self.ten({"long.txt": FILE.replace("line 10\n", "line ten\n")})
        self.flow.hotfix({"long.txt": "new head\n" + FILE.replace("line 7\n", "line seven\n")})
        self.pick(sha)
        self.assertGone()

    def test_an_old_commit_that_repeats_a_block_is_whole_on_a_later_primary(self):
        """The shape of 7eaa9a287: what it adds is already elsewhere in the file."""
        self.flow.hotfix({"cli.py": f"{BLOCK}\n\nEND = 1\n"})
        self.flow.back_merge()
        sha = self.ten({"cli.py": f"{BLOCK}\n\n{BLOCK}\n\nEND = 1\n"})
        self.flow.hotfix({"cli.py": f"import os\n\n\n{BLOCK}\n\nEND = 1\nMORE = 2\n"})
        self.pick(sha)
        self.assertGone()

    def test_a_deleted_file_and_a_missing_newline_are_whole(self):
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", "plan/10-a")
        git(self.repo, "rm", "-q", "app.txt")
        self.flow.write("long.txt", FILE.rstrip("\n"))
        sha = self.flow.commit("plan/10-a: 1.1 drop")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #1 from owner/plan/10-a", "plan/10-a")
        self.flow.push()
        self.flow.hotfix({"app.txt": "one\ntwo\nthree\nfour\n"})
        self.assertNotEqual(subprocess.run(["git", "cherry-pick", "-x", sha], cwd=self.repo,
                                           capture_output=True).returncode, 0)
        git(self.repo, "rm", "-q", "app.txt")
        git(self.repo, "commit", "-q", "--no-edit", "--no-verify")
        self.flow.push()
        self.assertGone()

    def test_two_copies_add_up(self):
        sha = self.ten()
        self.take(sha, "b.txt", "hotfix/urgent")
        self.land_on_main("hotfix/urgent")
        self.flow.hotfix({"b.txt": "b\n"}, f"the rest\n\n(cherry picked from commit {sha})")
        self.assertGone()

    def test_one_copy_of_two_commits_counts_their_net_effect(self):
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", "plan/10-a")
        self.flow.write("app.txt", "one\nfirst\nthree\n")
        first = self.flow.commit("plan/10-a: 1.1 first")
        self.flow.write("app.txt", "one\nsecond\nthree\n")
        second = self.flow.commit("plan/10-a: 1.2 second")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #1 from owner/plan/10-a", "plan/10-a")
        self.flow.push()
        self.flow.hotfix({"app.txt": "one\nsecond\nthree\n"},
                         f"by hand\n\n(cherry picked from commit {first})\n"
                         f"(cherry picked from commit {second})")
        self.assertGone()

    def test_a_generated_file_is_not_compared(self):
        cfg = {"shared": {"git": {**SELECTIVE["shared"]["git"], "generated": ["gen/**"]}}}
        git(self.repo, "checkout", "-q", "main")
        self.flow.declare(cfg)
        git(self.repo, "add", ".agents/quenching.json")
        self.flow.commit("generated")
        self.flow.push()
        self.flow.back_merge()
        sha = self.ten({"a.txt": "a\n", "gen/all.txt": "a\nb\n"})
        self.flow.hotfix({"a.txt": "a\n", "gen/all.txt": "a\n"},
                         f"copy\n\n(cherry picked from commit {sha})")
        self.assertGone()

    # --- nothing left to promote -----------------------------------------------------------------
    def test_a_left_out_path_that_is_the_same_at_both_tips_raises_no_doubt(self):
        sha = self.ten()
        self.take(sha, "b.txt", "hotfix/urgent")
        self.land_on_main("hotfix/urgent")
        self.assertDoubt(sha, ["b.txt"])
        self.flow.hotfix({"b.txt": "b\n"}, "the rest, with no trailer")
        self.assertGone()

    def test_a_part_missing_on_both_sides_after_a_revert_is_still_reverted(self):
        landed = self.flow.spec("plan/10-a", {"a.txt": "a\n", "b.txt": "b\n"})
        self.take(landed["commit"], "b.txt", "hotfix/urgent")
        self.land_on_main("hotfix/urgent")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "revert", "--no-edit", "-m", "1", landed["merge"])
        self.flow.push()
        out = self.inventory()
        self.assertEqual(([r["spec"] for r in out["reverted"]], out["doubtful"]), (["10"], []))

    # --- one copy of several commits -------------------------------------------------------------
    def two_commits(self, first: dict[str, str], second: dict[str, str]) -> tuple[str, str]:
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", "plan/10-a")
        shas = []
        for at, files in enumerate((first, second)):
            for path, text in files.items():
                self.flow.write(path, text)
            shas.append(self.flow.commit(f"plan/10-a: 1.{at + 1} work"))
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #1 from owner/plan/10-a", "plan/10-a")
        self.flow.push()
        return shas[0], shas[1]

    def squashed_on_main(self, files: dict[str, str], *shas: str) -> None:
        self.flow.hotfix(files, "squash\n\n" + "\n".join(
            f"(cherry picked from commit {sha})" for sha in shas))

    def test_only_the_commit_that_owns_a_lacked_line_is_in_doubt(self):
        first, second = self.two_commits({"x.txt": "v1\n", "y.txt": "a\n"},
                                         {"x.txt": "v2\n", "y.txt": "a\nb\n"})
        self.squashed_on_main({"x.txt": "v2\n", "y.txt": "a\n"}, first, second)
        self.assertDoubt(second, ["y.txt"])   # the first counts as promoted

    # --- what does not count as whole ------------------------------------------------------------
    def test_a_dropped_move_beside_another_change_is_a_part_left_out(self):
        moved = FILE.replace("line 3\n", "").replace("line 18\n", "line 18\nline 3\n")
        sha = self.ten({"long.txt": moved.replace("line 10\n", "line ten\n")})
        self.flow.hotfix({"long.txt": FILE.replace("line 10\n", "line ten\n")},
                         f"copy\n\n(cherry picked from commit {sha})")
        self.assertDoubt(sha, ["long.txt"])

    def test_an_empty_merge_declares_nothing(self):
        sha = self.ten()
        git(self.repo, "checkout", "-q", "-b", "side", "main")
        git(self.repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", "nothing")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            f"Merge side\n\n(cherry picked from commit {sha})", "side")
        self.flow.push()
        self.assertDoubt(sha, ["a.txt", "b.txt"])

    def test_a_generated_glob_that_hides_everything_warns(self):
        self.assertNotIn("warnings", self.inventory())
        for glob in ("*", "**"):
            with self.subTest(glob=glob):
                git(self.repo, "checkout", "-q", "develop")
                self.flow.declare({"shared": {"git": {**SELECTIVE["shared"]["git"],
                                                      "generated": [glob, "gen/**"]}}})
                out = self.inventory()
                self.assertEqual(out["warnings"][0]["globs"], [glob])
                self.assertIn("warning: shared.git.generated", self.cq("inventory")[1])
                git(self.repo, "checkout", "-q", "--", ".agents")

    def test_release_status_sees_the_same_undone_specs_as_the_inventory(self):
        sha = self.ten()

        def promote() -> None:
            git(self.repo, "checkout", "-q", "main")
            git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "promotion", "develop")
            self.flow.push()

        promote()
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "rm", "-q", "a.txt", "b.txt")
        self.flow.commit("plan/20-drop: 1.1 drop")
        git(self.repo, "checkout", "-q", "-b", "side")
        git(self.repo, "cherry-pick", "-n", sha)
        middle = self.flow.commit(f"fix: back\n\n(cherry picked from commit {sha})")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", "plan/30-back")
        git(self.repo, "cherry-pick", "-x", middle)
        back = self.flow.head()
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m",
            "Merge pull request #3 from owner/plan/30-back", "plan/30-back")
        promote()
        git(self.repo, "revert", "--no-edit", back)
        self.flow.push()
        self.flow.direct({"later.txt": "l\n"}, "plan/40-later: 1.1 waiting")
        undone = sorted(r["spec"] for r in self.inventory()["undone"])
        self.assertEqual(undone, ["10", "30"])
        status = json.loads(self.cq("release", "status", "--json")[1])
        seen = next(s["signal"] for s in status["stages"] if s["name"] == "promote")
        self.assertEqual(sorted(seen["undone"]), undone)

    # --- the rows --------------------------------------------------------------------------------
    def test_a_spec_with_other_work_pending_stays_listed_with_the_doubt(self):
        sha = self.ten()
        self.take(sha, "b.txt", "hotfix/urgent")
        self.land_on_main("hotfix/urgent")
        self.flow.spec("plan/10-a2", {"c.txt": "c\n"})
        out = self.inventory()
        row = next(r for r in out["specs"] if r["spec"] == "10")
        self.assertEqual(([d["sha"] for d in row["doubts"]], len(row["commits"])), ([sha], 2))

    def test_a_sha_another_listed_one_cites_is_declared_on_its_own(self):
        first = self.ten()
        second = self.flow.spec("plan/10-a2", {"c.txt": "c\n", "d.txt": "d\n"},
                                task=f"1.2 more\n\n(cherry picked from commit {first})")["commit"]
        self.take(first, "b.txt", "hotfix/one")
        self.land_on_main("hotfix/one")
        self.take(second, "d.txt", "hotfix/two")
        self.land_on_main("hotfix/two")
        row = next(r for r in self.inventory()["doubtful"] if r["spec"] == "10")
        self.assertEqual({d["sha"] for d in row["doubts"]}, {first, second})
        self.follow(row["remedy"])
        self.assertGone()

    def test_a_reverted_copy_with_only_an_inherited_trailer_reverts_the_spec(self):
        sha = self.ten()
        git(self.repo, "checkout", "-q", "-b", "side", "main")
        git(self.repo, "cherry-pick", "-n", sha)
        # a subject that names no spec: only the trailers can tell whose this was
        middle = self.flow.commit(f"fix: taken\n\n(cherry picked from commit {sha})")
        second = self.pick(middle)
        git(self.repo, "revert", "--no-edit", second)
        self.flow.push()
        out = self.inventory()
        self.assertEqual(([r["spec"] for r in out["reverted"]], ids(out)), (["10"], []))

    # --- the limits of the change ----------------------------------------------------------------
    def test_merge_mode_trusts_the_trailer_as_before(self):
        sha = self.ten()
        self.take(sha, "b.txt", "hotfix/urgent")
        self.land_on_main("hotfix/urgent")
        cfg = {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}}
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "main"}
        out = inventory.build_inventory(self.repo, cfg, flow)
        self.assertEqual((out["specs"], out["doubtful"]), ([], []))

    def test_a_source_git_cannot_read_refuses(self):
        body = "(cherry picked from commit %s)\n(cherry picked from commit %s)" % (
            self.flow.head(), self.flow.head("main~1"))
        with failing_git("--format=%B"), self.assertRaises(inventory.InventoryRefusal):
            inventory.copied_from(self.repo, body)
        absent = f"(cherry picked from commit {'1' * 40})\n(cherry picked from commit {'2' * 40})"
        self.assertEqual(inventory.copied_from(self.repo, absent), {"2" * 40})

    def test_merge_mode_refuses_when_a_source_cannot_be_read(self):
        """It used to discount the trailers and list a promoted spec as waiting, with exit 0."""
        sha = self.ten()
        self.flow.hotfix({"a.txt": "a\n"}, f"both\n\n(cherry picked from commit {sha})\n"
                                           f"(cherry picked from commit {self.flow.head('main')})")
        cfg = {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}}
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "main"}
        with failing_git("-1", "--format=%B"), self.assertRaises(inventory.InventoryRefusal):
            inventory.build_inventory(self.repo, cfg, flow)


if __name__ == "__main__":
    unittest.main()
