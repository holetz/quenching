"""A spec on Postgres from its branch to its merged PR, by the real `cq` over a fake `gh`: the claim is a
row, every sync point passes with nothing to send, and no claim or pending ref is ever written."""
from __future__ import annotations

import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import PgRepo
from _tools import fake_tool

BODIES = {"Problem": "The greeting is missing.", "Proposal": "Write it.", "Out of Scope": "Other languages.",
          "Impact": "One file.", "Validation": "`true`", "Design": "A file.",
          "Alternatives Considered": "None.", "Open Decisions": "None.", "Risks": "None.",
          "Tasks": "- [ ] 1.1 Write the greeting\n      files: hello.txt\n      verify: true"}
URL = "https://github.com/org/repo/pull/1"
BRANCH = "feat/1-greet"

# One pull request: its state in a file, merged for real into the bare `origin`.
GH = """import json, pathlib, subprocess, sys
state, origin, work = pathlib.Path({state!r}), {origin!r}, {work!r}
argv = sys.argv[1:]
held = json.loads(state.read_text()) if state.exists() else None
def git(*args, cwd=origin):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
def head():
    return git("rev-parse", "refs/heads/" + held["head"])
if argv[:2] == ["pr", "create"]:
    given = dict(a.split("=", 1) for a in argv if "=" in a)
    state.write_text(json.dumps({{"base": given["--base"], "head": given["--head"], "state": "OPEN"}}))
    print({url!r})
elif argv[:2] == ["pr", "view"]:
    tip = held.get("tip") or head()
    merged = held.get("merged")
    print(json.dumps({{"number": 1, "url": {url!r}, "state": held["state"], "headRefName": held["head"],
                      "baseRefName": held["base"], "headRefOid": tip, "isCrossRepository": False,
                      "mergeStateStatus": "CLEAN", "mergeCommit": {{"oid": merged}} if merged else None}}))
elif argv[:2] == ["pr", "checks"]:
    print(json.dumps([{{"name": "gate", "bucket": "pass"}}]))
elif argv[:2] == ["pr", "merge"]:
    tip = head()
    git("clone", "-q", origin, work, cwd=".")
    git("config", "user.name", "Host", cwd=work)
    git("config", "user.email", "host@example.com", cwd=work)
    git("merge", "-q", "--no-ff", "-m", "Merge pull request #1 from org/" + held["head"], "origin/" + held["head"],
        cwd=work)
    git("push", "-q", "origin", "HEAD:" + held["base"], cwd=work)
    state.write_text(json.dumps({{**held, "state": "MERGED", "tip": tip, "merged": git("rev-parse", "HEAD", cwd=work)}}))
else:
    print("[]")
"""


class Delivery(PgRepo):
    def setUp(self):
        super().setUp()
        fake_tool(self.top / "bin", "gh", GH.format(state=str(self.top / "pr.json"), origin=str(self.origin),
                                                    work=str(self.top / "host"), url=URL))
        env = mock.patch.dict(os.environ, {"PATH": str(self.top / "bin") + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def run_in(self, cwd, *argv, stdin=None) -> dict:
        code, said = self.cq(*argv, cwd=cwd, stdin=stdin)
        self.assertEqual(0, code, (argv, said))
        return said

    def refs(self) -> list[str]:
        return [ref for at in (self.repo, self.origin, self.top / "repo-slot-1") if at.exists()
                for ref in self.git("for-each-ref", "--format=%(refname)", "refs/quenching/", cwd=at).split()]

    def test_branch_build_pr_and_merge(self):
        self.ok("specs", "new", "Greet", "--complexity", "low")
        for heading, body in BODIES.items():
            self.ok("specs", "section", "1", heading, "--write", stdin=body + "\n")
        self.ok("specs", "record", "1", "approved", "--set", "by=orchestrator-forced", "--set", "date=2027-01-01")
        self.assertEqual("store", self.ok("specs", "claim", "acquire", "1", "--session", "s1")["scope"])
        tree = pathlib.Path(self.ok("git", "worktree", "acquire", "--branch", BRANCH, "--base", "main",
                                    "--spec", "1", "--session", "s1", "--no-setup")["path"])
        (tree / "hello.txt").write_text("hello\n", encoding="utf-8")
        done = self.run_in(tree, "git", "commit", "--path", "hello.txt", "--subject", "feat: 1.1 Write the greeting",
                           "--spec", "1", "--task", "1.1", "--renew")
        self.assertEqual((True, True), (done["ticked"], done["claim"]["renewed"]), done)
        self.assertTrue(self.run_in(tree, "git", "push", BRANCH)["specs"]["saved"])
        self.ok("specs", "record", "1", "swept", "--set", "captured=none", "--set", "declined=0",
                "--set", "date=2027-01-01")
        opened = self.run_in(tree, "git", "pr", "create", "--base", "main", "--head", BRANCH, "--title", "Greet",
                             "--spec", "1")
        self.assertEqual((True, True), (opened["pr"]["ok"], opened["specs"]["saved"]), opened)
        merged = self.run_in(tree, "git", "pr", "merge", "--url", URL, "--spec", "1")
        self.assertEqual((True, True), (merged["merge"]["stamped"], merged["specs"]["saved"]), merged)
        self.ok("specs", "section", "1", "Outcome", "--write", stdin="Done: the greeting is there.\n")
        self.assertEqual([], self.refs())
        closed = self.ok("specs", "reconcile", "--write")
        self.assertEqual("store", closed["claims"]["scope"], closed)
        self.assertEqual("archive", self.ok("specs", "status", "1")["phase"])
        self.assertEqual([], self.ok("specs", "claim", "list")["claims"])
        self.assertEqual([], self.refs())
        self.assertFalse(self.has_store_branch())


if __name__ == "__main__":
    unittest.main()
