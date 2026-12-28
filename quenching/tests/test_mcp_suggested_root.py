"""A call an MCP answer suggests repeats the caller's `root`, so that copied as it reads it acts on
the repository the first call named, not on the server's default one. Two invented stores."""

import ast
import io
import json
import os
import re
import unittest
from unittest import mock

import _paths  # noqa: F401
import _ready
import test_specs_backends as canonical
from test_specs_git_backend import _sh
from test_specs_notes import Store
from quenching.mcp import cli as mcp_cli
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend

CALL = re.compile(r'\b(specs_(?:write|external))\((verb=.*?)\)(?=$|[;,`.]| —| again| before)')
TASKS = "### 1. A\n\n- [ ] 1.1 One\n      files: a.py\n      verify: true\n"


class SuggestedRoot(Store):
    def setUp(self):
        super().setUp()
        first, self.remote = self.remote, os.path.join(self.tmp, "other.git")
        _sh(self.tmp, "init", "--quiet", "--bare", self.remote)
        self.d = self.repo("d", [])
        backend = GitBackend(self.d)
        backend.create_spec("plans", canonical._case_doc("Other one"))
        backend.push()
        self.remote = first
        self.surface = mcp_cli.surface()

    def tool(self, name, **args):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "1"}):
            payload, _ = self.surface.call_tool(name, args, self.d, None)
        return payload

    def ok(self, *argv, stdin=""):
        with mock.patch("sys.stdin", io.StringIO(stdin)):
            code, got = self.run_cli(self.a, *argv, "--json")
        self.assertEqual(0, code, got)
        return got

    def suggested(self, text):
        found = []
        for name, inner in CALL.findall(text):
            node = ast.parse(f"f({inner})", mode="eval").body
            found.append((name, {k.arg: ast.literal_eval(k.value) for k in node.keywords}))
        return found

    def milestone_at_stake(self):
        with open(os.path.join(self.a, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git", "specs": {"milestones": [
                {"id": "m1", "name": "One", "due": "2999-01-01"}]}}, handle)
        self.ok("milestone", "1", "m1")

    def test_the_note_hint_writes_into_the_repository_the_call_named(self):
        self.milestone_at_stake()
        got = self.tool("specs_write", verb="discover", spec="1", text="decision: a choice", root=self.a)
        calls = self.suggested(got["noteHint"])
        self.assertEqual(["specs_write", "specs_external"], [name for name, _ in calls], got)
        for name, args in calls:
            if "text" in args:
                args["text"] = "The version needs its own module."
            self.assertTrue(self.tool(name, **args)["ok"])
        self.assertEqual(1, len(self.texts(self.a)))
        self.assertEqual([], self.texts(self.d))

    def test_without_a_root_the_hint_stays_as_it_was(self):
        self.milestone_at_stake()
        self.d = self.a
        got = self.tool("specs_write", verb="discover", spec="1", text="decision: a choice")
        self.assertNotIn("root=", got["noteHint"])
        self.assertIn('specs_external(verb="push").', got["noteHint"].replace(";", "."))

    def test_a_gone_milestone_is_taken_off_in_the_repository_the_call_named(self):
        self.ok("milestone-set", "m9", "--name", "Nine")
        self.push(self.a)
        b = self.repo("b", [])
        self.ok("milestone", "1", "m9")
        self.assertEqual(0, self.run_cli(b, "milestone-set", "m9", "--remove", "--json")[0])
        got = self.tool("specs_external", verb="push", root=self.a)
        self.assertEqual("sp-milestone-gone", got["code"], got)
        calls = self.suggested(got["message"].split("By MCP: ")[1])
        self.assertEqual(2, len(calls), got)
        for name, args in calls:
            self.assertTrue(self.tool(name, **args)["ok"])
        self.assertNotIn("m9", self.remote_file("specs/1.md"))

    def test_a_long_root_is_repeated_whole(self):
        root = os.path.join(self.tmp, "r" * 200)
        os.symlink(self.a, root)
        got = self.tool("specs_write", verb="section_write", spec="1", heading="Design", root=root,
                        body="(omitted: 10 chars, see `rest`)\n")
        self.assertEqual("sp-write-omitted-notice", got["code"], got)
        self.assertIn(f"root={json.dumps(root)})", got["message"])

    def test_a_frozen_tasks_refusal_names_the_repository_the_call_named(self):
        self.ok("section", "1", "Tasks", "--write", stdin=TASKS)
        self.ok("section", "1", ",".join(_ready.headings("Tasks")), "--write",
                stdin=_ready.markdown("Tasks"))
        self.ok("record", "1", "approved", "--set", "by=human-in-context")
        got = self.tool("specs_write", verb="section_write", spec="1", heading="Tasks",
                        body=TASKS.replace("a.py", "a.py, b.py"), root=self.a)
        self.assertEqual("sp-tasks-frozen", got["code"], got)
        self.assertEqual(self.a, got["calls"][0]["root"])
        self.assertIn(f"root={json.dumps(self.a)})", got["message"])

    def test_a_failed_tick_is_retried_in_the_repository_the_call_named(self):
        self.ok("section", "1", "Tasks", "--write", stdin=TASKS)
        _sh(self.a, "checkout", "--quiet", "-b", "plan/1-x")
        hook = os.path.join(self.a, ".git", "hooks", "commit-msg")
        with open(hook, "w") as handle:
            handle.write('#!/bin/sh\necho "plan/1-x: reworded" > "$1"\n')
        os.chmod(hook, 0o755)
        with open(os.path.join(self.a, "a.py"), "w") as handle:
            handle.write("x = 1\n")
        _sh(self.a, "add", "a.py")
        got = self.tool("git_write", verb="commit", subject="plan/1-x: 1.1 One", spec="1",
                        task="1.1", root=self.a)
        self.assertEqual(self.a, got["retryTool"]["root"], got)


if __name__ == "__main__":
    unittest.main()
