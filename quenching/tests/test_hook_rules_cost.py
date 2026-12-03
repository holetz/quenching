"""The hooks stay cheap: a call that matches nothing reads no file and starts no process, and
`_rules.py` reads `rules.json` once per process, only when a decision asks for a rule."""

import builtins
import importlib.util
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from _hook_rules import install

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks"


def load(name: str):
    spec = importlib.util.spec_from_file_location("cost_" + name.replace("-", "_"),
                                                  HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def event(tool: str, **args) -> str:
    return json.dumps({"tool_name": tool, "tool_input": args, "cwd": os.getcwd()})


NO_MATCH = {
    "guard-shell": event("Bash", command="ls -la"),
    "deny-claude-coauthor": event("Bash", command="ls -la"),
    "warn-git-add-all": event("Bash", command="ls -la"),
    "guard-edits": event("Read", file_path="README.md"),
}


class NoMatchPath(unittest.TestCase):
    def test_a_call_that_matches_nothing_reads_no_file_and_starts_no_process(self):
        for name, raw in NO_MATCH.items():
            body = load(name)
            with self.subTest(body=name):
                with mock.patch.object(builtins, "open", side_effect=AssertionError("open")), \
                        mock.patch.object(subprocess, "run", side_effect=AssertionError("run")), \
                        mock.patch.object(subprocess, "Popen", side_effect=AssertionError("popen")):
                    self.assertEqual({}, body.decide(raw))


class RulesReader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.rules = load("_rules")

    def test_the_file_is_read_once_however_many_decisions_ask(self):
        install(self.root, git={"branchPattern": "^plan/"})
        real = builtins.open
        reads = []

        def counting(path, *args, **kwargs):
            reads.append(str(path))
            return real(path, *args, **kwargs)

        with mock.patch.object(builtins, "open", counting):
            for _ in range(3):
                self.assertEqual({"branchPattern": "^plan/"}, self.rules.git(self.root))
                self.rules.generated(str(self.root))
        self.assertEqual(1, sum(path.endswith("rules.json") for path in reads), reads)

    def test_an_absent_or_malformed_file_answers_empty_and_a_malformed_one_is_listed(self):
        self.assertEqual({}, self.rules.git(self.root))
        self.assertEqual({}, self.rules.generated(str(self.root)))
        path = install(self.root)
        path.write_text("{", encoding="utf-8")
        self.assertEqual({}, self.rules.git(self.root))
        self.assertEqual([str(path)], self.rules.unreadable())

    def test_the_git_keys_are_the_nearest_repository_s_and_never_a_distant_one_s(self):
        install(self.root, git={"releaseBranch": "main"})
        inner = self.root / "inner"
        (inner / "deep").mkdir(parents=True)
        self.assertEqual({"releaseBranch": "main"}, self.rules.git(inner / "deep"))
        self.assertEqual({}, self.rules.git(None))


if __name__ == "__main__":
    unittest.main()
