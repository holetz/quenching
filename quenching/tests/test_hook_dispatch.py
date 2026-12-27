"""`dispatch.py` — every hook of one matcher in one process, combined, failing open."""

import _paths  # noqa: F401
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from _hook_rules import rules

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HOOKS = PLUGIN_ROOT / "assets" / "hooks"
BODIES = ("deny-claude-coauthor", "warn-git-add-all")


def payload(command):
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})


class TheDispatcher(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ("dispatch", "_rules", *BODIES):
            shutil.copy(HOOKS / f"{name}.py", self.dir)
        (self.dir / "rules.json").write_text(json.dumps({"constants": rules.CONSTANTS}))

    def run_it(self, raw, *names):
        done = subprocess.run([sys.executable, "-I", str(self.dir / "dispatch.py"), *names],
                              input=raw, capture_output=True, text=True)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_one_process_combines_a_deny_and_a_warning(self):
        out = self.run_it(payload('git add -A && git commit -m x -m "Co-Authored-By: Claude '
                                  '<noreply@anthropic.com>"'), *BODIES)
        inner = out["hookSpecificOutput"]
        self.assertEqual("deny", inner["permissionDecision"])
        self.assertIn("co-authorship", inner["permissionDecisionReason"])
        self.assertIn("git add -A", inner["additionalContext"])
        self.assertIn("/quenching-git commit", out["systemMessage"])
        self.assertEqual("PreToolUse", inner["hookEventName"])

    def test_each_body_alone_answers_as_it_did_standalone(self):
        for command in ("git add .", "git commit --no-verify -m wip", "ls"):
            with self.subTest(command=command):
                alone = json.loads(subprocess.run(
                    [sys.executable, str(self.dir / "warn-git-add-all.py")], input=payload(command),
                    capture_output=True, text=True).stdout)
                self.assertEqual(alone, self.run_it(payload(command), *BODIES))

    def test_nothing_matched_prints_an_empty_object(self):
        self.assertEqual({}, self.run_it(payload("git status"), *BODIES))
        self.assertEqual({}, self.run_it(payload("git add -A")))

    def test_a_missing_or_unsafe_body_is_skipped(self):
        (self.dir / "deny-claude-coauthor.py").unlink()
        out = self.run_it(payload("git add -A"), "deny-claude-coauthor", "../x", "dispatch",
                          "warn-git-add-all")
        self.assertIn("/quenching-git commit", out["systemMessage"])

    def test_a_body_that_raises_is_skipped_and_the_others_still_answer(self):
        (self.dir / "broken.py").write_text("def decide(raw):\n    raise RuntimeError('boom')\n")
        (self.dir / "noisy.py").write_text("raise ImportError('at import')\n")
        out = self.run_it(payload("git add -A"), "broken", "noisy", "warn-git-add-all")
        self.assertIn("/quenching-git commit", out["systemMessage"])

    def test_input_that_is_not_json_fails_open(self):
        self.assertEqual({}, self.run_it("not json", *BODIES))
        out = self.run_it("git add -A co-authored-by noreply@anthropic", *BODIES)
        self.assertNotIn("permissionDecision", out.get("hookSpecificOutput", {}))

    def test_a_body_that_calls_sys_exit_is_skipped_and_the_others_still_answer(self):
        (self.dir / "quits.py").write_text("import sys\ndef decide(raw):\n    sys.exit(3)\n")
        (self.dir / "quits_at_import.py").write_text("raise SystemExit(1)\n")
        out = self.run_it(payload("git add -A"), "quits", "quits_at_import", "warn-git-add-all")
        self.assertIn("/quenching-git commit", out["systemMessage"])


DEADLINE_CHILD = """
import json, subprocess, sys
proc = subprocess.Popen([sys.executable, "-I", sys.argv[1], "--deadline=1", *sys.argv[2:]],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
print(json.dumps({"pid": proc.pid}), flush=True)
out = proc.stdout.readline()
code = proc.wait(timeout=20)
print(json.dumps({"out": out.decode(), "code": code}), flush=True)
"""


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        done = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in done.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie the parent has not reaped yet is not alive
    status = pathlib.Path(f"/proc/{pid}/status")
    return not (status.is_file() and "\nState:\tZ" in status.read_text())


def answered(decision=None, reason="", notice=None):
    out = {}
    if decision:
        out["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                     "permissionDecisionReason": reason}
    if notice:
        out["systemMessage"] = notice
    return out


class TheSharedHandler(unittest.TestCase):
    """The one handler of a shell pair (spec 3245): which bodies it loads and what a slow one costs."""

    TRAILER = "Co-Authored" + "-By: Claude <noreply@anthropic" + ".com>"

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ("dispatch", "_rules", "guard-shell", *BODIES):
            shutil.copy(HOOKS / f"{name}.py", self.dir)
        self.dispatch = load_module(self.dir / "dispatch.py", "shared_dispatch")

    def selected(self, command, names, tool="Bash", filters=None, merged="PreToolUse", claude=True):
        (self.dir / "rules.json").write_text(json.dumps({"dispatch": {"PreToolUse": filters or {}}}))
        raw = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
        env = {"CLAUDE_CODE_ENTRYPOINT": "cli"} if claude else {}
        with mock.patch.dict(os.environ, env):
            if not claude:
                os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
            return self.dispatch.selected(raw, list(names), str(self.dir), merged)

    def test_the_guard_s_precheck_is_its_own_fast(self):
        guard = load_module(HOOKS / "guard-shell.py", "shared_guard")
        self.assertEqual(guard.FAST.pattern, self.dispatch.PRECHECKS["guard-shell"])

    def test_the_guard_is_loaded_only_for_a_command_its_fast_matches(self):
        self.assertEqual([], self.selected("ls -la", ["guard-shell"]))
        for command in ("git status", "gi\\\nt push -f", "gi\rt push -f", "echo a &", "cat .env"):
            with self.subTest(command=command):
                self.assertEqual(["guard-shell"], self.selected(command, ["guard-shell"]))
        self.assertEqual(["guard-shell"], self.dispatch.selected("not json", ["guard-shell"], str(self.dir), None))

    def test_a_repository_body_is_skipped_only_when_no_rule_of_it_can_match(self):
        body, rule = "tools/x.py", {"if": ["Bash(pytest *)", "Bash(*cq git *)"]}
        def loads(command, **kwargs):
            return self.selected(command, [body], filters={body: rule}, **kwargs) == [body]
        for command in ("pytest -q", "cd a && pytest", "py''test x", "py\\test", "FOO=1 pytest",
                        "echo $(date)", "x=`cq git`", "cat <<E\nE", "echo 'unclosed", ".venv/bin/pytest"):
            with self.subTest(command=command):
                self.assertTrue(loads(command))
        for command in ("ls -la", "git status"):
            with self.subTest(command=command):
                self.assertFalse(loads(command))
        self.assertFalse(loads("pytest", tool="PowerShell"))  # a Bash rule never starts there
        self.assertTrue(loads("ls", tool="bash"))             # another harness' tool name
        self.assertTrue(loads("ls", claude=False))            # a harness that may ignore `if`
        self.assertTrue(loads("ls", merged=None))

    def test_a_selection_that_fails_loads_every_body(self):
        with mock.patch.object(self.dispatch, "selected", side_effect=TypeError("bad sidecar")):
            out = self.dispatch.run(payload("git add -A"), ["warn-git-add-all"], str(self.dir), "PreToolUse")
        self.assertIn("/quenching-git commit", out["systemMessage"])

    def test_a_program_rule_is_not_widened_by_a_substitution(self):
        self.assertTrue(self.dispatch.surely_unmatched("Bash(pytest *)", "Bash", "echo $(date)"))
        self.assertFalse(self.dispatch.surely_unmatched("Bash(*pytest*)", "Bash", "echo $(date)"))
        self.assertFalse(self.dispatch.surely_unmatched("Bash(npm test:*)", "Bash", "npm test"))
        self.assertFalse(self.dispatch.surely_unmatched("PowerShell(rm *)", "PowerShell", "Remove-Item x"))
        self.assertFalse(self.dispatch.surely_unmatched("PowerShell(Remove-Item *)", "PowerShell", "rm x"))

    def test_a_body_of_one_shell_is_skipped_on_the_other(self):
        rule = {"tools": ["bash"]}
        self.assertEqual([], self.selected("ls", ["tools/x.py"], tool="PowerShell", filters={"tools/x.py": rule}))
        self.assertEqual(["tools/x.py"], self.selected("ls", ["tools/x.py"], filters={"tools/x.py": rule}))

    def run_slow_first(self, *arguments):
        (self.dir / "slow.py").write_text("import time\ndef decide(raw):\n    time.sleep(60)\n")
        (self.dir / "rules.json").write_text(json.dumps({"constants": rules.CONSTANTS}))
        raw = payload("git push --force origin main; git commit -m x -m \"" + self.TRAILER + "\"")
        done = subprocess.run([sys.executable, "-I", str(self.dir / "dispatch.py"), "--deadline=3", *arguments],
                              input=raw, capture_output=True, text=True, timeout=30)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_a_slow_body_takes_no_denial_of_the_others(self):
        out = self.run_slow_first("--merged=PreToolUse", "slow", "deny-claude-coauthor", "guard-shell")
        inner = out["hookSpecificOutput"]
        self.assertEqual("deny", inner["permissionDecision"])
        self.assertIn("co-authorship", inner["permissionDecisionReason"])
        self.assertIn("force", inner["permissionDecisionReason"])

    def test_the_answers_in_before_the_deadline_are_printed(self):
        out = self.run_slow_first("guard-shell", "slow", "deny-claude-coauthor")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertNotIn("co-authorship", out["hookSpecificOutput"]["permissionDecisionReason"])


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TheCombination(unittest.TestCase):
    def of(self, *outputs):
        found = importlib.util.spec_from_file_location("combined_dispatch", HOOKS / "dispatch.py")
        module = importlib.util.module_from_spec(found)
        found.loader.exec_module(module)
        return module.combine(list(outputs))

    def test_an_ask_alone_is_forwarded(self):
        out = self.of(answered("ask", "sure?"))["hookSpecificOutput"]
        self.assertEqual(("ask", "sure?"), (out["permissionDecision"], out["permissionDecisionReason"]))

    def test_a_deny_beats_an_ask_in_either_order(self):
        pair = (answered("ask", "a"), answered("deny", "d"))
        for outputs in (pair, pair[::-1]):
            out = self.of(*outputs)["hookSpecificOutput"]
            self.assertEqual(("deny", "d"), (out["permissionDecision"], out["permissionDecisionReason"]))

    def test_an_ask_beats_a_notice_and_keeps_it(self):
        out = self.of(answered(notice="n"), answered("ask", "a"), answered("ask", "b"))
        self.assertEqual("ask", out["hookSpecificOutput"]["permissionDecision"])
        self.assertEqual("a b", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual("n", out["systemMessage"])


class TheDeadline(unittest.TestCase):
    """The dispatcher ends itself past `--deadline`, however stuck the stdin or a body is."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ("dispatch", *BODIES):
            shutil.copy(HOOKS / f"{name}.py", self.dir)

    def launch(self, *names):
        """The dispatcher under a parent that keeps its stdin open and never writes to it."""
        started = time.monotonic()
        done = subprocess.run([sys.executable, "-c", DEADLINE_CHILD, str(self.dir / "dispatch.py"),
                               *names], capture_output=True, text=True, timeout=30)
        lines = [json.loads(line) for line in done.stdout.splitlines()]
        return lines[0]["pid"], lines[1], time.monotonic() - started

    def test_a_stdin_that_never_closes_prints_an_empty_object_and_exits(self):
        pid, result, took = self.launch(*BODIES)
        self.assertEqual("{}\n", result["out"])
        self.assertEqual(0, result["code"])
        self.assertLess(took, 15)
        self.assertFalse(alive(pid))

    def test_a_body_that_hangs_is_cut_at_the_deadline(self):
        (self.dir / "slow.py").write_text("import time\ndef decide(raw):\n    time.sleep(60)\n")
        started = time.monotonic()
        done = subprocess.run([sys.executable, "-I", str(self.dir / "dispatch.py"), "--deadline=1",
                               "slow", "warn-git-add-all"],
                              input=payload("git add -A"), capture_output=True, text=True,
                              timeout=30)
        self.assertEqual(0, done.returncode)
        self.assertEqual({}, json.loads(done.stdout))
        self.assertLess(time.monotonic() - started, 15)

    def test_no_deadline_waits_for_the_bodies(self):
        done = subprocess.run([sys.executable, "-I", str(self.dir / "dispatch.py"),
                               "warn-git-add-all"], input=payload("git add -A"),
                              capture_output=True, text=True, timeout=30)
        self.assertIn("/quenching-git commit", json.loads(done.stdout)["systemMessage"])


class TheRepositoryBodies(unittest.TestCase):
    """A `.py` path relative to the project root runs in the same process as quenching's bodies."""

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.hooks = self.root / ".agents" / "quenching" / "assets" / "hooks"
        self.hooks.mkdir(parents=True)
        for name in ("dispatch", *BODIES):
            shutil.copy(HOOKS / f"{name}.py", self.hooks)
        (self.root / "tools" / "hooks").mkdir(parents=True)
        self.body = self.root / "tools" / "hooks" / "deny-rm.py"
        self.body.write_text(
            "import json\n"
            "def decide(raw):\n"
            "    command = json.loads(raw).get('tool_input', {}).get('command', '')\n"
            "    if 'rm -rf' not in command:\n"
            "        return {}\n"
            "    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',\n"
            "            'permissionDecision': 'deny', 'permissionDecisionReason': 'no rm -rf'}}\n")

    def run_it(self, raw, *names):
        done = subprocess.run([sys.executable, "-I", str(self.hooks / "dispatch.py"), *names],
                              input=raw, capture_output=True, text=True, cwd=tempfile.gettempdir())
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_a_declared_body_decides_the_same_alone_and_in_the_dispatcher(self):
        spec = importlib.util.spec_from_file_location("deny_rm", self.body)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for command in ("rm -rf build", "ls"):
            with self.subTest(command=command):
                self.assertEqual(module.decide(payload(command)),
                                 self.run_it(payload(command), "tools/hooks/deny-rm.py"))

    def test_it_combines_with_quenching_bodies(self):
        out = self.run_it(payload("git add -A && rm -rf x"), "tools/hooks/deny-rm.py", *BODIES)
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("/quenching-git commit", out["systemMessage"])

    def test_a_blocking_body_blocks_the_end_of_turn_and_the_reasons_join(self):
        for name, reason in (("block-a", "a"), ("block-b", "b")):
            (self.root / "tools" / "hooks" / f"{name}.py").write_text(
                "def decide(raw):\n"
                f"    return {{'decision': 'block', 'reason': '{reason}'}}\n")
        (self.root / "tools" / "hooks" / "quiet.py").write_text("def decide(raw):\n    return {}\n")
        out = self.run_it("{}", "tools/hooks/block-a.py", "tools/hooks/quiet.py",
                          "tools/hooks/block-b.py")
        self.assertEqual({"decision": "block", "reason": "a b"}, out)
        self.assertEqual({}, self.run_it("{}", "tools/hooks/quiet.py"))

    def test_a_path_outside_the_root_is_skipped(self):
        outside = self.root.parent / f"{self.root.name}-outside.py"
        outside.write_text(self.body.read_text())
        self.addCleanup(outside.unlink)
        names = [f"../{outside.name}", str(outside)]
        try:
            (self.root / "tools" / "link.py").symlink_to(outside)
            names.append("tools/link.py")
        except OSError:  # Windows without the symlink privilege
            pass
        for name in names:
            with self.subTest(name=name):
                self.assertEqual({}, self.run_it(payload("rm -rf x"), name))


if __name__ == "__main__":
    unittest.main()
