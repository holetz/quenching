"""The hooks stay cheap: a call that matches nothing reads no file and starts no process — the
end-of-turn bodies (`pending`, `spec-pointer`, `report-check`) included — and `_rules.py` reads
`rules.json` once per process, only when a decision asks for a rule."""

import _paths  # noqa: F401
import builtins
import importlib.util
import json
import os
import pathlib
import socket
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


MODULES = HOOKS.parent / "modules.json"
PROBES = ("ls -la", "echo hello", "python3 -V", "cat README.md")


def hooks_with_if() -> dict:
    """name -> its `if` rules, for every hook `modules.json` declares with one."""
    found = {}
    for module in json.loads(MODULES.read_text(encoding="utf-8"))["modules"]:
        for hook in module.get("owned", {}).get("hooks", []):
            if hook.get("if"):
                found[hook["name"]] = hook["if"]
    return found


def rule_matches(rule: str, command: str) -> bool:
    import fnmatch
    pattern = rule.split("(", 1)[1].rstrip(")") if "(" in rule else "*"
    return fnmatch.fnmatchcase(command, pattern)


class IfIsRefilteredInTheBody(unittest.TestCase):
    """A runtime that ignores `if` (spec 2316: Copilot was never measured) only pays cost: every hook
    that declares one refilters in its own body, so a call its rules do not name gets `{}`."""

    def test_every_hook_with_if_is_covered_by_the_no_match_proof(self):
        declared = set(hooks_with_if())
        self.assertTrue(declared, "modules.json declares no hook with `if`")
        self.assertEqual(set(), declared - set(NO_MATCH),
                         "a hook with `if` in modules.json has no refilter proof in NO_MATCH")

    def test_a_call_no_if_rule_names_gets_nothing_from_the_body_and_no_io(self):
        for name, rules in hooks_with_if().items():
            for command in PROBES:
                self.assertFalse(any(rule_matches(rule, command) for rule in rules),
                                 f"probe {command!r} is named by an `if` rule of {name}")
                body = load(name)
                with self.subTest(body=name, command=command):
                    with mock.patch.object(builtins, "open", side_effect=AssertionError("open")), \
                            mock.patch.object(subprocess, "run", side_effect=AssertionError("run")), \
                            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("popen")):
                        self.assertEqual({}, body.decide(event("Bash", command=command)))


PENDING = HOOKS.parents[2] / "scripts" / "hooks" / "pending.py"


def load_pending():
    spec = importlib.util.spec_from_file_location("cost_pending", PENDING)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class QuietBodies(unittest.TestCase):
    """`pending`, `spec-pointer` and `report-check` swallow every exception into `{}`, so each
    costly call is recorded rather than raised, and the record must stay empty."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        (self.root / ".git").mkdir()

    def assert_quiet(self, decide, raw):
        calls = []

        def record(name):
            def call(*args, **kwargs):
                calls.append((name, args))
                raise AssertionError(name)
            return call

        with mock.patch.object(builtins, "open", record("open")), \
                mock.patch.object(subprocess, "run", record("run")), \
                mock.patch.object(subprocess, "Popen", record("popen")), \
                mock.patch.object(os, "makedirs", record("makedirs")), \
                mock.patch.object(os, "remove", record("remove")):
            self.assertEqual({}, decide(raw))
        self.assertEqual([], calls)

    def test_pending_reads_writes_and_starts_nothing_for_a_shell_call_or_a_stop_with_no_marker(self):
        decide = load_pending().decide
        cwd = str(self.root)
        for raw in (json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                "tool_input": {"command": "ls -la"}, "cwd": cwd}),
                    json.dumps({"hook_event_name": "Stop", "cwd": cwd})):
            with self.subTest(raw=raw):
                self.assert_quiet(decide, raw)

    def test_spec_pointer_reads_nothing_outside_a_compaction(self):
        decide = load("spec-pointer").decide
        for source in ("startup", "resume", "clear"):
            with self.subTest(source=source):
                self.assert_quiet(decide, json.dumps({"source": source, "cwd": str(self.root)}))

    def test_test_required_writes_and_starts_nothing_for_a_stop_with_no_marker(self):
        decide = load("test-required").decide
        self.assert_quiet(decide, json.dumps({"hook_event_name": "Stop", "cwd": str(self.root)}))

    def test_report_check_reads_nothing_for_another_agent_or_its_own_redo(self):
        decide = load("report-check").decide
        for raw in (json.dumps({"agent_type": "general-purpose", "last_assistant_message": "x"}),
                    json.dumps({"agent_type": "spec-runner", "stop_hook_active": True,
                                "last_assistant_message": "x"}),
                    json.dumps({"agent_type": "spec-verifier"})):
            with self.subTest(raw=raw):
                self.assert_quiet(decide, raw)


class GuardEditsReadsRulesOnlyForDotPaths(unittest.TestCase):
    """The generated surface lives under dot directories, so an edit anywhere else never opens
    `rules.json`, and an edit on the surface is still denied."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        (self.root / ".git").mkdir()
        install(self.root, generated={"prefixes": [".agents/quenching/"],
                                      "files": [".claude/agents/quenching-spec-runner.md"]})
        self.body = load("guard-edits")

    def decide(self, rel: str):
        real = builtins.open
        reads = []

        def counting(path, *args, **kwargs):
            reads.append(str(path))
            return real(path, *args, **kwargs)

        raw = json.dumps({"tool_name": "Edit", "cwd": str(self.root), "tool_input": {
            "file_path": str(self.root / rel), "old_string": "a", "new_string": "b"}})
        with mock.patch.object(builtins, "open", counting):
            out = self.body.decide(raw)
        return out, [path for path in reads if path.endswith("rules.json")]

    def test_an_edit_outside_the_dot_directories_reads_no_rules_json(self):
        for rel in ("README.md", "quenching/assets/hooks/guard-edits.py", "docs/index.md"):
            with self.subTest(rel=rel):
                self.assertEqual(({}, []), self.decide(rel))

    def test_an_edit_on_the_generated_surface_is_still_denied(self):
        out, reads = self.decide(".claude/agents/quenching-spec-runner.md")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertLessEqual(len(reads), 1)


class SlotHolderCost(unittest.TestCase):
    """The slot-holder check reads nothing unless the event carries a session id and the edited path
    is in a primary checkout; then it is one listing of `worktrees/` and one read per slot lock."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        (self.root / ".git" / "worktrees" / "s1").mkdir(parents=True)
        (self.root / ".git" / "worktrees" / "s1" / "locked").write_text(
            f"quenching: 2425 · ses_a · {socket.gethostname()} · 2026-12-12", encoding="utf-8")
        (self.root / ".git" / "worktrees" / "s2").mkdir()
        self.body = load("guard-edits")

    def lookups(self, event):
        real_open, real_list = builtins.open, os.listdir
        seen = []

        def opening(path, *args, **kwargs):
            seen.append(("open", str(path)))
            return real_open(path, *args, **kwargs)

        def listing(path="."):
            seen.append(("list", str(path)))
            return real_list(path)

        with mock.patch.object(builtins, "open", opening), mock.patch.object(os, "listdir", listing):
            out = self.body.decide(json.dumps(event))
        return out, [item for item in seen if "worktrees" in item[1]]

    def event(self, **extra):
        return {"tool_name": "Edit", "cwd": str(self.root), "tool_input": {
            "file_path": str(self.root / "README.md"), "old_string": "a", "new_string": "b"}, **extra}

    def test_no_session_id_reads_no_lock(self):
        out, seen = self.lookups(self.event())
        self.assertEqual(({}, []), (out, seen))

    def test_a_session_id_costs_one_listing_and_one_read_per_lock(self):
        out, seen = self.lookups(self.event(session_id="ses_b"))
        self.assertEqual({}, out)
        self.assertEqual(1, sum(kind == "list" for kind, _ in seen))
        self.assertEqual(2, sum(kind == "open" for kind, _ in seen))  # s1 read, s2 has no lock file

    def test_the_holder_is_denied(self):
        out, _ = self.lookups(self.event(session_id="ses_a"))
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])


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
