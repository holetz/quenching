"""Contract: `/quenching-git pr-review` resolves a thread only when its fix is in the PR's remote head."""

from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / "quenching/skills/quenching-git/references/pr-review.md"
HEADS = {"github": "gh pr view <number> --json headRefOid",
         "azure-boards": "--query lastMergeSourceCommit.commitId"}
RESOLVES = {"github": "resolveReviewThread", "azure-boards": '{"status":"fixed"}'}


def step(number):
    text = FLOW.read_text(encoding="utf-8")
    return re.search(rf"^### {number}\. .*?(?=^##)", text, re.M | re.S).group(0)


def flat(text):
    return re.sub(r"\s+", " ", text)


def git(cwd, *args, check=True):
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
    return subprocess.run(["git", *identity, *args], cwd=cwd, check=check,
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


class PrReviewProseTests(unittest.TestCase):
    def test_order_is_commit_push_check_resolve_on_both_providers(self):
        text = step(4)
        for provider in HEADS:
            with self.subTest(provider=provider):
                marks = ("/quenching-git commit", "/quenching-git push", HEADS[provider],
                         "git branch --all --contains", RESOLVES[provider])
                for mark in marks:
                    self.assertIn(mark, text)
                places = [text.index(mark) for mark in marks]
                self.assertEqual(places, sorted(places))

    def test_a_denied_push_leaves_the_threads_open(self):
        text = flat(step(4))
        self.assertIn("No branch printed, or an error → resolve nothing for that fix: its thread stays open", text)
        self.assertIn("the fix is only local and names `/quenching-git push`", text)
        self.assertIn("how many fixes are only local", flat(step(5)))

    def test_invariant_forbids_resolving_an_unpublished_fix(self):
        self.assertIn("- Never resolve a thread whose fix is not in the PR's remote head.",
                      FLOW.read_text(encoding="utf-8"))


class HeadCheckTests(unittest.TestCase):
    """The documented `git branch` line, run as written over a real remote."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.remote, self.clone = (Path(tmp.name) / name for name in ("remote.git", "clone"))
        git(tmp.name, "init", "-q", "--bare", str(self.remote))
        git(tmp.name, "init", "-q", "-b", "work", str(self.clone))
        git(self.clone, "remote", "add", "origin", str(self.remote))
        self.commit("base")
        self.push()
        self.fix = self.commit("fix")

    def commit(self, subject):
        git(self.clone, "commit", "-q", "--allow-empty", "-m", subject)
        return git(self.clone, "rev-parse", "HEAD")

    def push(self):
        git(self.clone, "push", "-q", "origin", "refs/heads/work:refs/heads/work")

    def check(self, head=None):
        head = head or git(self.remote, "rev-parse", "refs/heads/work")
        found = re.search(r"^git branch --all --contains .*$", step(4), re.M)
        self.assertIsNotNone(found, "step 4 checks no remote head")
        line = found.group(0).replace("<fix sha>", self.fix).replace("<head sha>", head)
        return git(self.clone, *shlex.split(line)[1:], check=False)

    def test_a_local_fix_prints_nothing(self):
        self.assertEqual(self.check(), "")

    def test_a_published_fix_prints_the_branch(self):
        self.push()
        self.assertIn("work", self.check())

    def test_a_published_fix_under_a_later_commit_still_counts(self):
        self.commit("later")
        self.push()
        self.assertIn("work", self.check())

    def test_a_head_this_clone_does_not_know_prints_nothing(self):
        self.assertEqual(self.check("f" * 40), "")


if __name__ == "__main__":
    unittest.main()
