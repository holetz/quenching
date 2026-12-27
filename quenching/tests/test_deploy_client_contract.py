"""O piso agnóstico: os artefatos que qualquer cliente lê, e que nenhum membro do épico 453 pode
quebrar. Só afirma o que já é verdade — um grupo por evento e matcher, um handler por regra `if`,
uma ponte byte a byte,
uma recusa — e nada que dependa de um cliente em particular."""

import contextlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.common.modules import load_manifest  # noqa: E402
from quenching.components.commands import bridge  # noqa: E402
from quenching.deploy.cli import main as deploy_main  # noqa: E402
from quenching.deploy.settings import MARKER  # noqa: E402

DENY = ["deny-claude-coauthor"]
GUARD = ["guard-shell"]
BOTH = [*DENY, "warn-git-add-all", *GUARD]
SHARED = [*DENY, *GUARD]
EDITS = {None: ["guard-edits"]}
# The handlers of each event: the `if` rule (None for a handler without one) and its bodies.
HANDLERS = {
    "PreToolUse": {"Bash(git *)": BOTH, "PowerShell(git *)": BOTH,
                   "Bash(*git *push*)": GUARD, "Bash(*git *branch*)": GUARD,
                   "PowerShell(*git *push*)": GUARD, "PowerShell(*git *branch*)": GUARD,
                   "Bash(*cq git *)": DENY, "PowerShell(*cq git *)": DENY,
                   "Bash(*nohup *)": GUARD, "Bash(*sleep *)": GUARD, "Bash(*&)": GUARD,
                   "Bash(*worktree add*)": GUARD, "Bash(*.env*)": GUARD,
                   "Bash(env *)": SHARED,
                   "PowerShell(*worktree add*)": GUARD,
                   "Bash(*git.exe *)": SHARED, "Bash(*gh.exe *)": SHARED, "Bash(*az.exe *)": GUARD,
                   r"Bash(*\git *)": SHARED, r"Bash(*\gh *)": SHARED, r"Bash(*\az *)": GUARD,
                   **{f"{tool}({rule})": SHARED for tool in ("Bash", "PowerShell")
                      for rule in ("gh *", "*/git *", "*/gh *")},
                   **{f"{tool}({rule})": GUARD for tool in ("Bash", "PowerShell")
                      for rule in ("az *", "*/az *")}, **EDITS},
    "SessionStart": {None: ["adopt-worktree", "warn-hooks-inactive", "warn-surface-version",
                      "warn-deploy-health", "spec-pointer"]},
    "SubagentStop": {None: ["report-check"]},
}
# The characters bash, PowerShell and cmd each expand; the hook's `-c` code carries none of them.
EXPANSIVE = re.compile(r'[$`"]')


class ClientContract(unittest.TestCase):
    """One real deploy, read as a client reads it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.target = pathlib.Path(cls.tmp.name)
        subprocess.run(["git", "-C", str(cls.target), "init", "-q"], check=True,
                       capture_output=True)
        xdg = pathlib.Path(tempfile.mkdtemp(dir=cls.tmp.name, prefix="xdg-"))
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg), "OPENCODE_CONFIG": ""})
        env.start()
        cls.addClassCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        cls.addClassCleanup(precompile.stop)
        # A target's own skill, so the bridge has one file to prove: the deploy-generated
        # skills are the deploy's, and the bridge never expects or orphans them.
        own = cls.target / ".agents" / "skills" / "target-own" / "SKILL.md"
        own.parent.mkdir(parents=True)
        own.write_text("---\nname: target-own\ndescription: A target's own skill.\n---\n\nBody.\n",
                       encoding="utf-8")
        cls.code, cls.payload = cls.deploy("--modules", "all", "--write")

    @classmethod
    def deploy(cls, *argv) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(cls.target), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def read(self, rel: str):
        return json.loads((self.target / rel).read_text(encoding="utf-8"))

    def test_one_quenching_entry_in_the_mcp_file(self):
        self.assertEqual(0, self.code, self.payload)
        servers = self.read(".mcp.json")["mcpServers"]
        self.assertIn("quenching", servers)
        self.assertEqual(["mcp"], servers["quenching"]["args"][-1:])
        self.assertTrue(servers["quenching"]["command"])
        self.assertEqual("stdio", servers["quenching"]["type"])

    def test_the_settings_file_approves_the_server_by_name(self):
        settings = self.read(".claude/settings.json")
        self.assertIn("quenching", settings["enabledMcpjsonServers"])
        self.assertNotIn("quenching", settings.get("disabledMcpjsonServers") or [])

    def test_one_hook_group_per_event_and_matcher_runs_the_marker_without_an_expansive_character(self):
        hooks = self.read(".claude/settings.json")["hooks"]
        pairs = [(event, group.get("matcher", "")) for event, groups in hooks.items()
                 for group in groups]
        self.assertEqual(len(pairs), len(set(pairs)), pairs)
        self.assertEqual(sorted(HANDLERS), sorted(hooks))
        for event, expected in HANDLERS.items():
            ours = [hook for group in hooks[event] for hook in group["hooks"]
                    if hook.get("type") == "command" and MARKER in hook["command"]]
            self.assertEqual(sorted(map(str, expected)),
                             sorted(str(hook.get("if")) for hook in ours), event)
            for hook in ours:
                code, _, tail = hook["command"].partition(' -I -c "')[2].partition('"')
                self.assertIsNone(EXPANSIVE.search(code), code)
                self.assertIsNone(EXPANSIVE.search(tail), tail)
                self.assertEqual([f"--deadline={hook['timeout'] - 5}", *expected[hook.get("if")]],
                                 tail.split(), event)
        self.assertEqual("startup|resume|clear|compact",
                         hooks["SessionStart"][0].get("matcher"))
        self.assertEqual(300, hooks["SessionStart"][0]["hooks"][0]["timeout"])

    def test_the_guard_s_sidecar_lists_what_the_deploy_generates_and_nothing_of_the_target_s(self):
        listed = self.read(".agents/quenching/assets/hooks/rules.json")["generated"]
        for prefix in (".agents/quenching/", ".agents/skills/quenching-specs/",
                       ".claude/skills/quenching-specs/", ".claude/skills/target-own/"):
            self.assertIn(prefix, listed["prefixes"])
        self.assertNotIn(".agents/skills/target-own/", listed["prefixes"])
        self.assertIn(".claude/agents/quenching-spec-runner.md", listed["files"])
        for rel in ("AGENTS.md", ".agents/quenching.json", ".claude/settings.json", ".mcp.json"):
            self.assertNotIn(rel, listed["files"])

        def answer(rel):
            event = {"tool_name": "Write", "tool_input": {"file_path": rel, "content": "x"},
                     "cwd": str(self.target)}
            body = self.target / ".agents/quenching/assets/hooks/guard-edits.py"
            done = subprocess.run([sys.executable, "-I", str(body)], input=json.dumps(event),
                                  capture_output=True, text=True, check=True)
            return json.loads(done.stdout)

        self.assertIn("hookSpecificOutput", answer(".claude/skills/target-own/SKILL.md"))
        self.assertEqual({}, answer(".agents/skills/target-own/SKILL.md"))

    def test_the_bridge_owns_the_targets_skills_and_not_the_deploys(self):
        expected = bridge.expected_tree(self.target)
        self.assertEqual({"target-own/SKILL.md"}, set(expected))
        result = bridge.plan(self.target)
        self.assertEqual([], result["changes"])
        self.assertEqual([], result["conflicts"])

    def test_the_claude_skills_copy_is_byte_identical_to_the_source(self):
        expected = bridge.expected_tree(self.target)
        self.assertTrue(expected)
        for rel, data in expected.items():
            path = self.target / bridge.DESTINATION / rel
            self.assertTrue(path.is_file(), rel)
            self.assertEqual(data, bridge._canonical(path), rel)
        self.assertTrue((self.target / bridge.MANIFEST).is_file())

    def test_a_bridge_write_after_the_deploy_leaves_the_marker_byte_identical(self):
        """Two writers of one file must write the same bytes, or each flips the other's."""
        marker = self.target / bridge.MANIFEST
        before = marker.read_bytes()
        bridge.write(self.target, bridge.plan(self.target))
        self.assertEqual(before.decode("utf-8"), marker.read_text(encoding="utf-8"))

    def test_the_deploy_refuses_a_copilot_harness(self):
        code, payload = self.deploy("--harness", "copilot")
        self.assertEqual(2, code)
        self.assertEqual("ct-deploy-harness", payload["code"])

    def test_without_the_key_no_client_projection_is_written(self):
        self.assertFalse((self.target / ".github").exists())


class TheTestReminder(unittest.TestCase):
    """`test-required` is wired only where the repository declares a test scope."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name) / "target"
        self.target.mkdir()
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True, capture_output=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(pathlib.Path(tmp.name) / "xdg"),
                                           "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, *argv) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return deploy_main(["--target", str(self.target), "--modules", "specs",
                                "--harness", "claude", *argv, "--json"])

    def wired(self) -> dict:
        hooks = json.loads((self.target / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]
        return {event: sorted(str(hook.get("if")) for group in groups for hook in group["hooks"]
                              if "test-required" in hook["command"])
                for event, groups in hooks.items()}

    def test_the_release_reader_of_the_manifest_accepts_the_declaration(self):
        declared = [hook for module in load_manifest(PLUGIN_ROOT.parent)["modules"]
                    for hook in module["owned"].get("hooks", []) if hook["name"] == "test-required"]
        self.assertEqual(["PreToolUse", "PostToolUse", "Stop"], [hook["event"] for hook in declared])

    def test_no_scope_wires_nothing_and_a_declared_one_wires_the_three_events(self):
        self.assertEqual(0, self.deploy("--write"))
        self.assertFalse(any(self.wired().values()))
        path = self.target / ".agents/quenching.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["proof"] = {"cost": {"scopes": {"task": "npm test -- <path>", "ci": "make check"}}}
        path.write_text(json.dumps(document), encoding="utf-8")
        self.assertEqual(0, self.deploy("--write"))
        wired = self.wired()
        self.assertEqual(sorted(f"{tool}({rule})" for tool in ("Bash", "PowerShell")
                                for rule in ("*cq*proof*run*", "*test*", "*check*")), wired["PreToolUse"])
        self.assertEqual(["None"], wired["PostToolUse"])
        self.assertEqual(["None"], wired["Stop"])
        self.assertTrue((self.target / ".agents/quenching/assets/hooks/guard-shell.py").is_file())
        self.assertEqual(0, self.deploy("--check"))


class TheClientProjection(unittest.TestCase):
    """`shared.projections: ["github"]`: the Copilot subagents, from the same source, opt-in."""

    ALIASES = {"read", "search", "edit", "execute", "agent", "web", "todo"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        xdg = pathlib.Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="xdg-"))
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg), "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, projections, name="target"):
        target = self.tmp / name
        target.mkdir()
        subprocess.run(["git", "-C", str(target), "init", "-q"], check=True, capture_output=True)
        document = {} if projections is None else {"shared": {"projections": projections}}
        path = target / ".agents/quenching.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(target), "--modules", "all", "--write", "--json"])
        return code, json.loads(out.getvalue() or "{}"), target

    def frontmatter(self, path: pathlib.Path) -> dict[str, str]:
        body = path.read_text(encoding="utf-8").split("---", 2)[1]
        return {line.split(":", 1)[0]: line.split(":", 1)[1].strip()
                for line in body.splitlines() if ":" in line}

    def test_the_five_agents_carry_the_native_format(self):
        code, payload, target = self.deploy(["github"])
        self.assertEqual(0, code, payload)
        agents = sorted((target / ".github/agents").glob("quenching-*.agent.md"))
        self.assertEqual(5, len(agents), agents)
        self.assertFalse((target / ".github/instructions").exists())
        setup = target / ".github/workflows/copilot-setup-steps.yml"
        self.assertTrue(setup.is_file(), setup)
        self.assertIn("  copilot-setup-steps:\n", setup.read_text(encoding="utf-8"))
        for path in agents:
            fields = self.frontmatter(path)
            self.assertTrue(fields["description"])
            self.assertEqual("true", fields["include-custom-instructions"])
            self.assertEqual("github-copilot", fields["target"])
            self.assertIn("Claude ", fields["model"])
            self.assertNotIn("haiku", fields["model"].lower())
            tools = fields["tools"].strip("[]").split(", ")
            self.assertTrue(tools)
            for tool in tools:
                self.assertTrue(tool in self.ALIASES or tool.startswith("quenching/"), tool)
            for claude in ("Bash(", "Read", "Grep", "Glob", "Skill", "*"):
                self.assertNotIn(claude, fields["tools"])

    def test_an_unknown_projection_is_refused_and_writes_nothing(self):
        code, payload, target = self.deploy(["copilot"])
        self.assertEqual((2, "ct-deploy-projection"), (code, payload["code"]))
        self.assertFalse((target / ".agents/.quenching-deploy.json").exists())
        self.assertFalse((target / ".github").exists())

    def test_removing_the_key_removes_the_projection(self):
        code, payload, target = self.deploy(["github"])
        self.assertEqual(0, code, payload)
        (target / ".agents/quenching.json").write_text(json.dumps({}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(target), "--modules", "all", "--write", "--json"])
        self.assertEqual(0, code, json.loads(out.getvalue() or "{}"))
        self.assertFalse((target / ".github/agents").exists())


if __name__ == "__main__":
    unittest.main()
