"""Contract: `/quenching-git pr-review` works only on the branch of its PR, and resolves a thread only
when its fix is in the PR's remote head.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this file
keeps is the order of the documented calls, the commands themselves (run as written against real
remotes and fake host CLIs), the PR fields the branch rule reads and the step structure. The
behaviors once pinned as sentences move to evals (spec 2618 task 1.5): an unpublished fix leaves its
thread open and the report tells a local fix (naming `/quenching-git push`) from an unconfirmed
head (naming `git fetch`); the final report counts both; never resolving a thread whose fix is not
in the remote head; being ahead of or behind the PR is fine; a stop reads and edits nothing; a
detached HEAD stops before the PR probe; a fork is fixed and resolved on the host by hand; and the
flow never switches branches. Not judging by the `origin` URL is covered by
`TheBranchIsThePrs.test_the_right_pr_goes_on_and_any_other_stops_under_an_ssh_alias`.
"""

import json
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
from _surface import assert_done_when, assert_heading_order, assert_step_order  # noqa: E402
from quenching.specs.backends.azure import AZ_DEVOPS_RESOURCE_ID  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / "quenching/skills/quenching-git/references/pr-review.md"
HEADS = {"github": "gh pr view <number> --json headRefOid",
         "azure-boards": "--query lastMergeSourceCommit.commitId"}
RESOLVES = {"github": "resolveReviewThread", "azure-boards": '{"status":"fixed"}'}


def step(number):
    text = FLOW.read_text(encoding="utf-8")
    return re.search(rf"^### {number}\. .*?(?=^##)", text, re.M | re.S).group(0)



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

    def test_the_unresolved_paths_name_their_way_out(self):
        # Structure: step 4 names the two flows/commands its report points to, and step 5 reports.
        text = step(4)
        self.assertIn("`/quenching-git push`", text)
        self.assertIn("`git fetch", text)
        assert_step_order(self, FLOW, 4, 5)
        assert_done_when(self, FLOW, 4, 5)

    def test_the_flow_keeps_its_invariants_section(self):
        # Structure: the invariants follow the workflow.
        assert_heading_order(self, FLOW.read_text(encoding="utf-8"), "Workflow", "Invariants")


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


# Each fake answers one PR; `gh` gives only the fields the documented call asks for.
FAKES = {
    "gh": """#!{python}
import json, os, sys
pr, args = json.loads(os.environ["PR"]), sys.argv[1:]
if args[:2] != ["pr", "view"]:
    sys.exit("unexpected: " + " ".join(args))
print(json.dumps({{name: pr[name] for name in args[args.index("--json") + 1].split(",")}}))
""",
    "az": """#!{python}
import json, os, sys
pr, args = json.loads(os.environ["PR"]), sys.argv[1:]
if args[:3] not in (["repos", "pr", "show"], ["repos", "pr", "list"]):
    sys.exit("unexpected: " + " ".join(args))
print(json.dumps([pr] if args[2] == "list" else pr))
"""}
# Only text: nothing here connects, and no host of these URLs is the provider's.
ORIGINS = ("git@github-work:owner/repo.git", "ssh://git@work-alias/owner/old-name.git")


@unittest.skipUnless(os.name == "posix", "the fakes are scripts with a shebang")
class TheBranchIsThePrs(unittest.TestCase):
    """Step 1's documented calls carry what its rule reads, whatever `origin` is called."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin, self.clone = Path(tmp.name) / "bin", Path(tmp.name) / "clone"
        self.bin.mkdir()
        for name, body in FAKES.items():
            (self.bin / name).write_text(body.format(python=sys.executable), encoding="utf-8")
            (self.bin / name).chmod(0o755)
        git(tmp.name, "init", "-q", "-b", "feature-a", str(self.clone))
        git(self.clone, "commit", "-q", "--allow-empty", "-m", "base")
        git(self.clone, "remote", "add", "origin", ORIGINS[0])

    def goes_on(self, provider, number=True, branch="feature-a", fork=False):
        """Run the documented calls, then apply the rule as written."""
        block = re.search(r"```bash\n(.*?)```", step(1), re.S).group(1).replace("\\\n", " ")
        self.assertNotIn("git remote", block)
        self.assertIn("git branch --show-current\n", block)
        start = {("github", True): "gh pr view", ("github", False): "gh pr view",
                 ("azure-boards", True): "az repos pr show",
                 ("azure-boards", False): "az repos pr list --source-branch"}[provider, number]
        call = re.search(rf"^{start}.*$", block, re.M).group(0)
        call = re.sub(r"<\$ARGUMENTS.*?>", "42" if number else "", call).replace("<id>", "42")
        pr = ({"number": 42, "headRefName": branch, "isCrossRepository": fork} if provider == "github" else
              {"pullRequestId": 42, "sourceRefName": f"refs/heads/{branch}",
               "forkSource": {"repository": {"name": "repo"}} if fork else None})
        done = subprocess.run(["bash", "-c", call], cwd=self.clone, capture_output=True, text=True, check=True,
                              env={**os.environ, "PR": json.dumps(pr),
                                   "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"})
        found = json.loads(done.stdout)
        found = found[0] if isinstance(found, list) else found
        head = found.get("headRefName") or found["sourceRefName"].removeprefix("refs/heads/")
        return (git(self.clone, "branch", "--show-current") == head
                and not (found.get("isCrossRepository") or found.get("forkSource")))

    def test_the_right_pr_goes_on_and_any_other_stops_under_an_ssh_alias(self):
        for origin in ORIGINS:
            git(self.clone, "remote", "set-url", "origin", origin)
            for provider in HEADS:
                for name, expected, case in (
                        ("the current branch", True, {}),
                        ("no number", True, {"number": False}),
                        ("another branch", False, {"branch": "feature-b"}),
                        ("a fork with the same branch name", False, {"fork": True})):
                    with self.subTest(name, origin=origin, provider=provider):
                        self.assertEqual(expected, self.goes_on(provider, **case))

    def test_a_detached_head_stops(self):
        git(self.clone, "checkout", "-q", "--detach")
        for provider in HEADS:
            with self.subTest(provider=provider):
                self.assertFalse(self.goes_on(provider))


class TheStopStructureTests(unittest.TestCase):
    def test_the_branch_check_closes_step_1_before_any_thread_is_read(self):
        # Structure: step 1 reads the fields the rule compares and gates step 2's fetch.
        text = step(1)
        for field in ("headRefName", "isCrossRepository", "sourceRefName", "forkSource"):
            self.assertIn(f"`{field}`", text)
        for command in ("gh pr checkout <number>", "az repos pr checkout --id <id>"):
            self.assertIn(command, text)
        assert_step_order(self, FLOW, 1, 2, 3)
        assert_done_when(self, FLOW, 1)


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
