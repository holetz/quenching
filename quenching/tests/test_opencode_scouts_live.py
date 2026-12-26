"""What the installed OpenCode really offers `quenching-spec-scout`, and refuses it (spec 3161).

OpenCode has no command that lists an agent's tools, so a local stand-in for the model records what
is sent and forces calls: no model call, and each CLI gets its own HOME, so the person's
configuration is neither read nor written. It runs every CLI it finds, or the one in
`QUENCHING_OPENCODE_CLI`. CI has none and skips; with `QUENCHING_OPENCODE_REQUIRED=1` an
inconclusive run is a failure. See `docs/standards/automation/agents.md`.
"""

import _paths  # noqa: F401
import glob
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import unittest

from _opencode_stub import Stub

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CQ = ".agents/quenching/bin/cq"
FOUND = ("~/.local/share/rune-opencode.*/cli/*/opencode-cli",
         "~/.config/ai.opencode.desktop/cli/*/opencode-cli")
SCOUT_TOOLS = ["glob", "grep", "quenching_specs_read", "read", "shell"]
REFUSED = [
    ("shell", {"command": "echo probe"}),
    ("shell", {"command": f"{CQ} components read README.md"}),
    ("quenching_components_read", {"verb": "read", "path": "README.md"}),
    ("shell", {"command": f"{CQ} specs show 1 && echo probe"}),
    ("shell", {"command": f"{CQ} specs show 1 > R.txt"}),
    ("websearch", {"query": "probe"}),
    ("classify", {"text": "probe"}),
]
ALLOWED = ("shell", {"command": f"{CQ} specs show 1"})


def clis():
    named = os.environ.get("QUENCHING_OPENCODE_CLI")
    if named:
        return [named]
    return sorted(path for pattern in FOUND for path in glob.glob(os.path.expanduser(pattern)))


def refused(result):
    """OpenCode's own refusal: by permission, or the tool is not there to call."""
    return "permission.rejected" in result or "No tool named" in result


class TheInstalledOpenCode(unittest.TestCase):
    def inconclusive(self, why):
        if os.environ.get("QUENCHING_OPENCODE_REQUIRED") == "1":
            self.fail(f"inconclusive: {why}")
        self.skipTest(f"inconclusive, not proven: {why} (docs/standards/automation/agents.md)")

    def test_the_scout_is_offered_its_tools_alone_and_refused_the_rest(self):
        found = clis()
        if not found:
            self.inconclusive("no OpenCode CLI on this machine")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            project = self.project(root)
            for index, cli in enumerate(found):
                with self.subTest(cli=cli):
                    self.check(cli, project, root / f"home{index}")

    def project(self, root):
        project = root / "project"
        project.mkdir()
        git = ["git", "-C", str(project), "-c", "user.name=probe", "-c", "user.email=probe@localhost"]
        subprocess.run([*git, "init", "-q"], check=True)
        deploy = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "assets" / "bin" / "cq"), "deploy",
             "--target", str(project), "--write"], capture_output=True, text=True, timeout=300)
        self.assertEqual(0, deploy.returncode, deploy.stdout + deploy.stderr)
        (project / "README.md").write_text("probe\n", encoding="utf-8")
        (project / ".opencode" / "agents" / "control.md").write_text(
            "---\ndescription: control\nmode: subagent\npermission:\n  execute: deny\n---\n\nControl.\n",
            encoding="utf-8")
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "probe"], check=True)
        return project

    def check(self, cli, project, home):
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "LANG": "C.UTF-8",
               "TMPDIR": tempfile.gettempdir()}
        for key in ("CONFIG", "DATA", "STATE", "CACHE"):
            env[f"XDG_{key}_HOME"] = str(home / key.lower())
        home.mkdir()
        print(f"\nOpenCode {self.run_cli([cli, '--version'], project, env).strip()}: {cli}",
              file=sys.stderr)
        config = project / "opencode.json"
        deployed = config.read_text(encoding="utf-8")
        with Stub() as stub:
            changed = json.loads(deployed)
            changed["provider"] = {"stub": {"npm": "@ai-sdk/openai-compatible", "models": {"m": {}},
                                            "options": {"baseURL": stub.url, "apiKey": "none"}}}
            config.write_text(json.dumps(changed), encoding="utf-8")
            try:
                offered, results = self.ask(stub, cli, project, env, "control",
                                            [("shell", {"command": "echo probe"})])
                if "websearch" not in offered or refused(results[0]) or "probe" not in results[0]:
                    self.inconclusive(f"the control failed: offered {offered}, got {results[0]}")
                _, results = self.ask(stub, cli, project, env, "quenching-spec-scout",
                                            [*REFUSED, ALLOWED], SCOUT_TOOLS)
            finally:
                config.write_text(deployed, encoding="utf-8")
        for (tool, arguments), result in zip(REFUSED, results):
            with self.subTest(forced=(tool, arguments)):
                self.assertTrue(refused(result), result)
        self.assertFalse(refused(results[-1]), f"the granted command was refused: {results[-1]}")
        self.assertFalse((project / "R.txt").exists())
        self.assertEqual("", self.run_cli(["git", "status", "--porcelain"], project, env))

    def ask(self, stub, cli, project, env, agent, calls, expected=None):
        """The offered tools and the results. A wider offer fails before the results are read: a
        forced call that the agent may make can end the run on a question nobody answers."""
        stub.script(calls)
        self.run_cli([cli, "--standalone", "run", "--agent", agent, "--model", "stub/m",
                      "--title", "probe", "hello"], project, env, must_exit_0=False)
        offered, results = stub.offered(), stub.results()
        if offered is None:
            self.inconclusive(f"the CLI did not answer for {agent}")
        if expected is not None:
            self.assertEqual(expected, offered)
        if None in results:
            self.inconclusive(f"the CLI did not return every result for {agent}")
        return offered, results

    def run_cli(self, argv, project, env, must_exit_0=True):
        """Its own process group, so a CLI that hangs takes its private server down with it."""
        with subprocess.Popen(argv, cwd=project, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              start_new_session=True) as process:
            try:
                out, err = process.communicate(timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                self.inconclusive(f"{argv[0]} did not answer in time")
        if must_exit_0 and process.returncode != 0:
            self.inconclusive(f"{argv[0]} exit {process.returncode}: {err[-300:]!r}")
        return out


if __name__ == "__main__":
    unittest.main()
