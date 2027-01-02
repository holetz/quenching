"""What the installed OpenCode really offers `quenching-spec-scout`, and refuses it (spec 3161).

OpenCode has no command that lists an agent's tools, so a local stand-in for the model records what
is sent and forces calls: no model call, and each CLI gets its own HOME, so the person's
configuration is neither read nor written. It runs every CLI it finds, or the one in
`QUENCHING_OPENCODE_CLI`.

OpenCode may send its first request before an MCP server has answered. So each CLI gets one private
server for the control and the scout: once the control is offered a quenching tool, that server's
MCP has answered, and a scout on it that lacks its own has been refused it (spec 3429).

CI has no OpenCode and skips the live test; with `QUENCHING_OPENCODE_REQUIRED=1` an inconclusive run
is a failure. See `docs/standards/automation/agents.md`.
"""

import _paths  # noqa: F401
import contextlib
import glob
import json
import os
import pathlib
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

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
PAUSE = 3
"""Seconds given to a late MCP server before the same question is asked again."""


def clis():
    named = os.environ.get("QUENCHING_OPENCODE_CLI")
    if named:
        return [named]
    return sorted(path for pattern in FOUND for path in glob.glob(os.path.expanduser(pattern)))


def refused(result):
    """OpenCode's own refusal: by permission, or the tool is not there to call."""
    return "permission.rejected" in result or "No tool named" in result


def only_quenching_missing(offered, expected):
    """True when `offered` is `expected` less some tools of the quenching MCP server, no more."""
    missing = [name for name in expected if name not in offered]
    return (bool(missing) and all(name.startswith("quenching_") for name in missing)
            and sorted([*offered, *missing]) == expected)


def asked_again(ask, late, pause):
    """The answer of `ask()`, an (offered, results) pair, asked at most twice more while `late`."""
    answer = ask()
    for _ in range(2):
        if not late(answer[0]):
            break
        time.sleep(pause)
        answer = ask()
    return answer


class Inconclusive:
    def inconclusive(self, why):
        if os.environ.get("QUENCHING_OPENCODE_REQUIRED") == "1":
            self.fail(f"inconclusive: {why}")
        self.skipTest(f"inconclusive, not proven: {why} (docs/standards/automation/agents.md)")

    def settle(self, ask, expected, answered, pause=PAUSE):
        """The results of an agent offered exactly `expected`. A quenching tool that never comes is
        inconclusive, unless the MCP server had `answered` before; any other difference fails at
        once."""
        offered, results = asked_again(
            ask, lambda names: only_quenching_missing(names, expected), pause)
        if only_quenching_missing(offered, expected) and not answered:
            self.inconclusive(f"the MCP server did not answer: offered {offered}")
        self.assertEqual(expected, offered)
        return results


class TheDecisionOnTheOffer(Inconclusive, unittest.TestCase):
    """`settle` on made-up offers, which needs no OpenCode."""

    LATE = ["glob", "grep", "read", "shell"]

    def settled(self, *offers, answered=False):
        """`offers` are what the agent is offered, ask after ask, the last one from then on."""
        self.asks = 0

        def ask():
            self.asks += 1
            return offers[min(self.asks, len(offers)) - 1], ["result"]

        with mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_REQUIRED": "0"}):
            return self.settle(ask, SCOUT_TOOLS, answered, pause=0)

    def test_the_expected_offer_is_asked_once(self):
        self.assertEqual(["result"], self.settled(SCOUT_TOOLS))
        self.assertEqual(1, self.asks)

    def test_a_late_tool_is_asked_again(self):
        self.assertEqual(["result"], self.settled(self.LATE, self.LATE, SCOUT_TOOLS))
        self.assertEqual(3, self.asks)

    def test_a_tool_that_never_comes_from_a_silent_server_is_inconclusive(self):
        with self.assertRaises(unittest.SkipTest):
            self.settled(self.LATE)
        self.assertEqual(3, self.asks)

    def test_a_tool_that_never_comes_is_a_failure_where_the_result_is_required(self):
        with mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_REQUIRED": "1"}):
            with self.assertRaisesRegex(AssertionError, "inconclusive"):
                self.settle(lambda: (self.LATE, []), SCOUT_TOOLS, False, pause=0)

    def test_a_tool_an_answering_server_never_gives_the_agent_fails(self):
        with self.assertRaises(AssertionError):
            self.settled(self.LATE, answered=True)
        self.assertEqual(3, self.asks)

    def test_any_other_difference_fails_at_once(self):
        for name, offered in (
                ("wider", sorted([*SCOUT_TOOLS, "websearch"])),
                ("wider and late", sorted([*self.LATE, "websearch"])),
                ("another quenching tool", sorted([*SCOUT_TOOLS, "quenching_git_write"])),
                ("a tool of OpenCode missing", ["glob", "grep", "quenching_specs_read", "read"]),
                ("both kinds missing", ["glob", "grep", "read"])):
            with self.subTest(name):
                with self.assertRaises(AssertionError):
                    self.settled(offered, SCOUT_TOOLS)
                self.assertEqual(1, self.asks)


class TheInstalledOpenCode(Inconclusive, unittest.TestCase):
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
               "TMPDIR": tempfile.gettempdir(), "OPENCODE_PASSWORD": secrets.token_hex(16)}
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
                with self.server(cli, project, env) as url:
                    def ask(agent, calls):
                        return self.ask(stub, cli, url, project, env, agent, calls)

                    offered, results = asked_again(
                        lambda: ask("control", [("shell", {"command": "echo probe"})]),
                        lambda names: "quenching_specs_read" not in names, PAUSE)
                    if ("websearch" not in offered or None in results or refused(results[0])
                            or "probe" not in results[0]):
                        self.inconclusive(f"the control failed: offered {offered}, got {results}")
                    results = self.settle(
                        lambda: ask("quenching-spec-scout", [*REFUSED, ALLOWED]), SCOUT_TOOLS,
                        "quenching_specs_read" in offered)
                    if None in results:
                        self.inconclusive("the CLI did not return every result for the scout")
            finally:
                config.write_text(deployed, encoding="utf-8")
        for (tool, arguments), result in zip(REFUSED, results):
            with self.subTest(forced=(tool, arguments)):
                self.assertTrue(refused(result), result)
        self.assertFalse(refused(results[-1]), f"the granted command was refused: {results[-1]}")
        self.assertFalse((project / "R.txt").exists())
        self.assertEqual("", self.run_cli(["git", "status", "--porcelain"], project, env))

    @contextlib.contextmanager
    def server(self, cli, project, env):
        """The URL of a private server of `cli`, in its own process group, killed on the way out."""
        log = pathlib.Path(env["HOME"]) / "serve.log"
        with log.open("w", encoding="utf-8") as out, subprocess.Popen(
                [cli, "serve", "--hostname", "127.0.0.1", "--port", "0"], cwd=project, env=env,
                stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True) as process:
            try:
                deadline = time.monotonic() + 120
                while True:
                    text = log.read_text(encoding="utf-8", errors="replace")
                    listening = re.search(r"listening on (http://\S+)\s", text)
                    if listening:
                        break
                    if process.poll() is not None or time.monotonic() > deadline:
                        self.inconclusive(f"{cli} serve did not listen: {text[-300:]!r}")
                    time.sleep(0.1)
                yield listening.group(1)
            finally:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)

    def ask(self, stub, cli, url, project, env, agent, calls):
        """The offered tools and the results. The offer is judged before the results are read: a
        forced call that the agent may make can end the run on a question nobody answers."""
        stub.script(calls)
        self.run_cli([cli, "--server", url, "run", "--agent", agent, "--model", "stub/m",
                      "--title", "probe", "hello"], project, env, must_exit_0=False)
        offered = stub.offered()
        if offered is None:
            self.inconclusive(f"the CLI did not answer for {agent}")
        return offered, stub.results()

    def run_cli(self, argv, project, env, must_exit_0=True):
        """Its own process group, so a CLI that hangs is killed with all it started."""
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
