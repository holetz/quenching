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
            inventory.copied_from(self.repo, body, strict=True)
        absent = f"(cherry picked from commit {'1' * 40})\n(cherry picked from commit {'2' * 40})"
        self.assertEqual(inventory.copied_from(self.repo, absent, strict=True),
                         inventory.copied_from(self.repo, absent))


if __name__ == "__main__":
    unittest.main()
