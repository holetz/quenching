"""Contract: `/quenching-git pr-review` resolves a thread only when its fix is in the PR's remote head."""

import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _paths  # noqa: F401, E402
from quenching.specs.backends.azure import AZ_DEVOPS_RESOURCE_ID  # noqa: E402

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
    return run_git(cwd, *args, check=check).stdout.strip()


def run_git(cwd, *args, check=True):
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
    return subprocess.run(["git", *identity, *args], cwd=cwd, check=check,
                          capture_output=True, text=True, encoding="utf-8")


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

    def test_an_unknown_head_is_reported_apart_from_a_local_fix(self):
        text = flat(step(4))
        self.assertIn("When this clone knows the head, the report says the fix is only local", text)
        self.assertIn("the publication could not be confirmed and names `git fetch", text)
        self.assertIn("how many could not be confirmed", flat(step(5)))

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

    def knows(self, head):
        found = re.search(r"^git branch --all --contains <head sha>$", step(4), re.M)
        self.assertIsNotNone(found, "step 4 never checks that the clone knows the head")
        line = found.group(0).replace("<head sha>", head)
        done = run_git(self.clone, *shlex.split(line)[1:], check=False)
        return done.returncode == 0 and bool(done.stdout.strip())

    def test_a_known_head_without_the_fix_is_only_local(self):
        self.assertTrue(self.knows(git(self.remote, "rev-parse", "refs/heads/work")))

    def test_a_fetch_confirms_a_head_someone_else_pushed(self):
        self.push()
        other = self.clone.with_name("other")
        git(self.clone.parent, "clone", "-q", "-b", "work", str(self.remote), str(other))
        git(other, "commit", "-q", "--allow-empty", "-m", "theirs")
        git(other, "push", "-q", "origin", "work")
        head = git(self.remote, "rev-parse", "refs/heads/work")
        self.assertEqual(self.check(), "")
        self.assertFalse(self.knows(head))
        git(self.clone, "fetch", "-q", "origin")
        self.assertTrue(self.knows(head))
        self.assertIn("work", self.check())


# `az rest` finds the token's resource only for the endpoints of `az cloud show`, never dev.azure.com.
FAKE_AZ = """#!/bin/sh
printf '%s\\n' "$@" > "$AZ_LOG"
while [ $# -gt 0 ]; do
  if [ "$1" = --resource ]; then echo '{"status": "fixed"}'; exit 0; fi
  shift
done
echo "Can't derive appropriate Azure AD resource from --url" >&2
exit 1
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "the fake az is a shell script")
class AzureResolveTests(unittest.TestCase):
    """The documented `az rest` call, run as written against a fake `az`."""

    def test_the_call_names_the_azure_devops_resource(self):
        found = re.search(r"^az rest .*?--output json$", step(4), re.M | re.S)
        self.assertIsNotNone(found, "step 4 resolves no Azure thread")
        command = found.group(0)
        for name, value in {"repository.url": "https://dev.azure.com/o/_apis/git/repositories/r",
                            "pr-id": "7", "thread-id": "9"}.items():
            command = command.replace(f"<{name}>", value)
        with tempfile.TemporaryDirectory() as tmp:
            fake, log = Path(tmp) / "az", Path(tmp) / "log"
            fake.write_text(FAKE_AZ, encoding="utf-8")
            fake.chmod(0o755)
            done = subprocess.run(["sh", "-c", command], capture_output=True, text=True,
                                  env={**os.environ, "AZ_LOG": str(log),
                                       "PATH": tmp + os.pathsep + os.environ["PATH"]})
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            args = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(args, [
            "rest", "--method", "patch", "--resource", AZ_DEVOPS_RESOURCE_ID, "--url",
            "https://dev.azure.com/o/_apis/git/repositories/r/pullRequests/7/threads/9?api-version=7.1",
            "--body", '{"status":"fixed"}', "--output", "json"])


if __name__ == "__main__":
    unittest.main()
