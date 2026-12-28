"""Recorded context windows and exposure are separate, including in public CLI output."""
import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.session import spec_sessions
from quenching.session.commands.cli import build_parser
from quenching.session.model import bare_agent
from quenching.session.transcript import encode_cwd

CQ = Path(__file__).resolve().parents[1] / "assets/bin/cq"


def usage(inp, windows=None, **extra):
    value = {"input_tokens": inp, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0, "output_tokens": 1, **extra}
    if windows is not None:
        value["iterations"] = [{"type": "message", "input_tokens": window} for window in windows]
    return value


def request(mid, tokens):
    return {"type": "assistant", "message": {"id": mid, "usage": tokens}}


def run(*argv):
    args = build_parser().parse_args(["context", "--json", *map(str, argv)])
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = args.func(args)
    return code, json.loads(output.getvalue())


_SESSION_SELECTORS = ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID")


def session_env(**values):
    """Patch the environment with only the session selectors this case names.

    `mock.patch.dict` adds keys and keeps the rest, and this repository is developed inside a host
    that exports `OPENCODE_SESSION_ID`: a test that left it visible would measure the operator's
    live session instead of its own fixture. The copy keeps `PATH` and `XDG_*`, which
    `resolve_transcript` needs, and clears the two selectors first.
    """
    environment = {key: value for key, value in os.environ.items() if key not in _SESSION_SELECTORS}
    environment.update(values)
    return mock.patch.dict(os.environ, environment, clear=True)


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.path = self.base / "session.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, *records, path=None):
        target = path or self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(json.dumps(record) for record in records) + "\n")
        return target

    def test_streaming_final_usage_and_multiexecutor_peak(self):
        self.write(request("a", usage(12, [12], output_tokens=1)),
                   request("a", usage(240000, [140000, 100000], output_tokens=8)),
                   request("a", usage(12, [12], output_tokens=1)),
                   request("a", None), request("b", usage(90000, [90000])))
        code, data = run(self.path)
        self.assertEqual(code, 0)
        self.assertEqual((data["peakContext"], data["peakUpperBound"], data["turns"], data["integral"]),
                         (140000, 240000, 2, 330000))
        self.assertEqual((data["role"], data["budget"], data["remaining"]), ("main", 200000, 60000))
        self.assertFalse(data["currentTurnIncluded"])

    def test_exact_boundary_and_above(self):
        for peak, code in ((200000, 0), (200001, 1)):
            self.write(request("a", usage(peak, [peak])))
            actual, data = run(self.path)
            self.assertEqual(actual, code)
            self.assertEqual(data["exceeded"], code == 1)
            self.assertEqual(data["remaining"], 200000 - peak)

    def test_advisor_iterations_are_excluded_and_cache_counts(self):
        tokens = usage(100, [100])
        tokens["cache_read_input_tokens"] = 1000
        tokens["cache_creation_input_tokens"] = 2000
        tokens["iterations"][0].update(cache_read_input_tokens=1000, cache_creation_input_tokens=2000)
        tokens["iterations"].append({"type": "advisor", "input_tokens": 999999})
        self.write(request("a", tokens), {"isCompactSummary": True, **request("b", usage(999999, [999999]))})
        code, data = run(self.path)
        self.assertEqual(code, 0)
        self.assertEqual((data["peakContext"], data["integral"], data["turns"]), (3100, 3100, 1))

    def test_missing_and_partial_iterations_never_claim_a_peak(self):
        for records, coverage in (([request("a", usage(120000))], "none"),
                                  ([request("a", usage(120000)), request("b", usage(10, [10]))], "partial")):
            self.write(*records)
            code, data = run(self.path)
            self.assertEqual(code, 2)
            self.assertIsNone(data["peakContext"])
            self.assertEqual(data["peakUpperBound"], 120000)
            self.assertIsNone(data["remaining"])
            self.assertIsNone(data["exceeded"])
            self.assertEqual(data["iterationCoverage"], coverage)

    def test_agent_roles_come_from_metadata_and_unknown_refuses(self):
        for kind, role, budget in (("quenching-specs:spec-runner", "worker", 200000),
                                    ("quenching-specs:spec-orchestrator", "conductor", 150000),
                                    ("quenching-specs:spec-orchestrator", "conductor", 150000),
                                    ("quenching:autopilot", "conductor", 150000),
                                    ("Explore", "unknown", None), (7, "unknown", None)):
            agent = self.base / "session/subagents/agent-worker.jsonl"
            self.write(request("a", usage(170000, [170000])), path=agent)
            agent.with_suffix(".meta.json").write_text(json.dumps({"agentType": kind}))
            code, data = run(agent)
            self.assertEqual((data["role"], data["budget"]), (role, budget))
            self.assertEqual(code, 2 if budget is None else 1 if role == "conductor" else 0)

    def test_deployed_agent_name_keeps_its_role(self):
        self.assertEqual(bare_agent("quenching-spec-runner"), "spec-runner")
        self.assertEqual(bare_agent("quenching-specs:spec-runner"), "spec-runner")
        self.assertEqual(bare_agent("quenching:orchestrator"), "orchestrator")
        self.assertEqual(bare_agent("quenching-spec-orchestrator"), "spec-orchestrator")
        self.assertEqual(bare_agent("quenching-specs:spec-orchestrator"), "spec-orchestrator")

    def test_missing_or_invalid_agent_metadata_refuses(self):
        agent = self.base / "session/subagents/agent-a.jsonl"
        self.write(request("a", usage(1, [1])), path=agent)
        self.assertEqual(run(agent)[0], 2)
        for raw in ("{invalid", "[]"):
            agent.with_suffix(".meta.json").write_text(raw)
            self.assertEqual(run(agent)[0], 2)

    def test_empty_unsupported_and_unreadable_refuse(self):
        for records in ([], [{"type": "event_msg", "payload": {"type": "token_count"}}],
                        [request("a", None)], [request("a", {})]):
            self.write(*records)
            code, data = run(self.path)
            self.assertEqual(code, 2)
            self.assertIsNone(data["peakContext"])
        self.assertEqual(run(self.base / "missing.jsonl")[0], 2)
        self.path.write_bytes(b'\xff')
        self.assertEqual(run(self.path)[0], 2)

    def test_malformed_line_prevents_green_partial_measurement(self):
        self.write(request("a", usage(10, [10])))
        with self.path.open("a") as stream:
            stream.write("{broken\n")
        code, data = run(self.path)
        self.assertEqual(code, 2)
        self.assertEqual(data["anomalies"][0]["code"], "se-unparsed-line")
        self.assertEqual(data["observedIterationPeak"], 10)
        self.assertIsNone(data["peakContext"])

    def test_invalid_usage_never_becomes_zero(self):
        for bad in (-1, True, "12", None):
            for field in ("input_tokens", "cache_read_input_tokens", "output_tokens"):
                tokens = usage(10, [10])
                tokens[field] = bad
                self.write(request("a", tokens))
                code, data = run(self.path)
                self.assertEqual(code, 2, (field, bad))
                self.assertTrue(data["anomalies"])
        tokens = usage(10, [10])
        tokens["iterations"][0]["input_tokens"] = True
        self.write(request("a", tokens))
        self.assertEqual(run(self.path)[0], 2)

    def test_iteration_larger_than_request_is_an_inconclusive_misread(self):
        self.write(request("a", usage(10, [20])))
        code, data = run(self.path)
        self.assertEqual(code, 2)
        self.assertEqual(data["anomalies"][0]["code"], "se-invalid-executor-iteration")
        self.assertIsNone(data["peakContext"])

    def test_non_object_and_bad_message_are_named(self):
        for record in ([], 42, {"type": "assistant", "message": []},
                       {"type": "assistant", "message": {"id": 42, "usage": usage(1, [1])}}):
            self.write(record)
            code, data = run(self.path)
            self.assertEqual(code, 2)
            self.assertTrue(data["anomalies"])

    def test_no_selector_never_picks_latest_session(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(run()[1]["code"], "se-no-live-session")

    def test_no_selector_refusal_names_the_shell_command(self):
        """The MCP server lacks the harness's session variable; the refusal names the shell line."""
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(run()[1]["cli"], "cq components session context --json")
            self.assertEqual(run("--self", "orchestrator-9")[1]["cli"],
                             "cq components session context --json --self orchestrator-9")
            self.assertEqual(run("--agent", "a1")[1]["cli"],
                             "cq components session context --json --agent a1")

    def test_the_refusal_command_of_a_dash_led_marker_runs_as_printed(self):
        with session_env():
            words = shlex.split(run("--self=-orchestrator-9")[1]["cli"])
        self.assertEqual("cq", words[0])
        call = request("a", usage(10, [10]))
        call["timestamp"] = "2026-11-20T10:00:00Z"
        call["message"]["content"] = [{"type": "tool_use", "name": "Bash",
                                       "input": {"command": shlex.join(words)}}]
        self.write(call)
        with session_env(CLAUDE_CODE_SESSION_ID=str(self.path)):
            ran = subprocess.run([sys.executable, str(CQ), *words[1:]], capture_output=True,
                                 text=True, check=False)
        self.assertEqual(0, ran.returncode, ran.stdout + ran.stderr)
        self.assertEqual(10, json.loads(ran.stdout)["peakContext"])

    def test_no_selector_refusal_quotes_hostile_marker_and_agent(self):
        """A marker or agent id is one shell word, never a second argument or command."""
        import shlex
        with mock.patch.dict(os.environ, {}, clear=True):
            for hostile in ("a b", "x; touch /tmp/pwn", "$(id)"):
                for flag in ("--self", "--agent"):
                    words = shlex.split(run(flag, hostile)[1]["cli"])
                    self.assertEqual(words[-2:], [flag, hostile])

    def test_environment_and_explicit_precedence(self):
        self.write(request("a", usage(1, [1])))
        other = self.write(request("b", usage(2, [2])), path=self.base / "other.jsonl")
        with session_env(CLAUDE_CODE_SESSION_ID=str(self.path)):
            self.assertEqual(run()[1]["peakContext"], 1)
            self.assertEqual(run(other)[1]["peakContext"], 2)

    def test_session_env_ignores_the_host_selector(self):
        """The host's own OPENCODE_SESSION_ID never wins over the selector the case names."""
        self.write(request("a", usage(1, [1])))
        with mock.patch.dict(os.environ, {"OPENCODE_SESSION_ID": "ses_host"}):
            with session_env(CLAUDE_CODE_SESSION_ID=str(self.path)):
                self.assertEqual(run()[1]["peakContext"], 1)
                self.assertEqual(run()[1]["transcript"], str(self.path))

    def test_session_id_and_agent_id_resolution(self):
        cwd = Path.cwd().resolve()
        # The harness encoding, never a partial copy: on Windows `C:\x` stays absolute and the
        # join would land the fixture in the cwd itself, outside the temp directory.
        project = self.base / "projects" / encode_cwd(cwd)
        self.write(request("main", usage(1, [1])), path=project / "live.jsonl")
        agent = project / "live/subagents/agent-a.jsonl"
        self.write(request("agent", usage(2, [2])), path=agent)
        agent.with_suffix(".meta.json").write_text('{"agentType":"quenching-specs:spec-runner"}')
        with session_env(CLAUDE_CODE_SESSION_ID="live", QUENCHING_TRANSCRIPTS_ROOT=str(project.parent)):
            self.assertEqual(run()[1]["peakContext"], 1)
            self.assertEqual(run("--agent", "a")[1]["role"], "worker")
            self.assertEqual(run("--agent", "../a")[0], 2)
            self.assertEqual(run("--agent", "missing")[0], 2)

    def call(self, stamp, command, *, path):
        """Append a recorded Bash call, the way the host writes an in-flight tool use."""
        record = {"type": "assistant", "timestamp": stamp, "message": {
            "id": f"call-{stamp}", "usage": usage(5, [5]),
            "content": [{"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")

    def self_session(self):
        project = self.base / "projects" / "-home-checkout"
        main = self.write(request("main", usage(1, [1])), path=project / "live.jsonl")
        agents = {}
        for name in ("w1", "w2"):
            agent = self.write(request(name, usage(2, [2])), path=project / f"live/subagents/agent-{name}.jsonl")
            agent.with_suffix(".meta.json").write_text('{"agentType":"quenching-specs:spec-runner"}')
            agents[name] = agent
        return project, main, agents

    def test_self_marker_selects_the_caller_transcript(self):
        project, main, agents = self.self_session()
        self.call("2026-10-17T10:00:00Z", "cq components session context --self 1632 --json", path=agents["w1"])
        self.call("2026-10-17T10:05:00Z", "cq components session context --self 1700 --json", path=agents["w2"])
        self.call("2026-10-17T10:06:00Z", "grep -- '--self 1632' notes.md", path=main)
        with session_env(CLAUDE_CODE_SESSION_ID="live",
                         QUENCHING_TRANSCRIPTS_ROOT=str(project.parent)):
            code, data = run("--self", "1632")
            self.assertEqual(data["transcript"], str(agents["w1"]))
            self.assertEqual((data["role"], data["budget"]), ("worker", 200000))
            self.assertIn("self marker", data["resolvedBy"])
            self.assertEqual(run("--self", "999")[1]["code"], "se-self-not-found")
            self.assertEqual(run("--self", "163")[1]["code"], "se-self-not-found")
            self.call("2026-10-17T10:00:00Z", "cq components session context --self 1632", path=agents["w2"])
            self.assertEqual(run("--self", "1632")[1]["code"], "se-self-ambiguous")
            self.call("2026-10-17T10:09:00Z", "cq components session context --self 1632", path=main)
            code, data = run("--self", "1632")
            self.assertEqual((data["transcript"], data["role"]), (str(main), "main"))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run("--self", "1632", "--agent", "w1")

    def mcp_call(self, stamp, *, path, name="mcp__quenching__components_read", **inp):
        """Append a recorded MCP call, the way Claude Code writes an in-flight tool use."""
        record = {"type": "assistant", "timestamp": stamp, "message": {
            "id": f"mcp-{stamp}", "usage": usage(5, [5]),
            "content": [{"type": "tool_use", "name": name, "input": inp}]}}
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")

    def live(self, project):
        return session_env(CLAUDE_CODE_SESSION_ID="live", QUENCHING_TRANSCRIPTS_ROOT=str(project.parent))

    def test_self_marker_of_an_mcp_call_selects_the_caller(self):
        """Two orchestrators with their own markers, one transcript each, whichever path they took."""
        project, main, agents = self.self_session()
        self.mcp_call("2026-12-16T10:00:00Z", path=agents["w1"], verb="session_context",
                      self_marker="orchestrator-1", transcript="live")
        self.mcp_call("2026-12-16T10:05:00Z", path=agents["w2"], verb="session_context",
                      self_marker="orchestrator-2", transcript="live")
        with self.live(project):
            self.assertEqual(run("--self", "orchestrator-1")[1]["transcript"], str(agents["w1"]))
            self.assertEqual(run("--self", "orchestrator-2")[1]["transcript"], str(agents["w2"]))
            self.assertEqual(run("--self", "orchestrator")[1]["code"], "se-self-not-found")
            self.call("2026-12-16T10:09:00Z", "cq components session context --self orchestrator-1", path=main)
            self.assertEqual(run("--self", "orchestrator-1")[1]["transcript"], str(main))
            self.mcp_call("2026-12-16T10:10:00Z", path=agents["w1"], self_marker="orchestrator-1",
                          name="mcp__quenching__components_session_context")
            self.assertEqual(run("--self", "orchestrator-1")[1]["transcript"], str(agents["w1"]))

    def test_marker_outside_the_call_field_never_counts(self):
        """Quoted in text, in another tool, under another verb or in another field: not a call."""
        project, main, agents = self.self_session()
        quoted = 'components_read(verb="session_context", self_marker="orchestrator-1") --self orchestrator-1'
        self.mcp_call("2026-12-16T10:00:00Z", path=agents["w1"], name="Agent", prompt=quoted)
        self.mcp_call("2026-12-16T10:01:00Z", path=agents["w1"], name="mcp__other__components_read",
                      verb="session_context", self_marker="orchestrator-1")
        self.mcp_call("2026-12-16T10:02:00Z", path=agents["w1"], verb="session_cost", self_marker="orchestrator-1")
        self.mcp_call("2026-12-16T10:03:00Z", path=agents["w1"], verb="session_context", transcript=quoted)
        self.write(request("a", usage(1, [1])), {"type": "assistant", "timestamp": "2026-12-16T10:04:00Z",
                   "message": {"id": "t", "usage": usage(1, [1]), "content": [{"type": "text", "text": quoted}]}},
                   path=agents["w2"])
        with self.live(project):
            self.assertEqual(run("--self", "orchestrator-1")[1]["code"], "se-self-not-found")

    def test_unfound_marker_refusal_names_a_shell_line_that_recovers(self):
        project, main, agents = self.self_session()
        for marker in ("orchestrator-1", "a b"):
            with self.live(project):
                code, data = run("live", "--self", marker)
                self.assertEqual((code, data["code"]), (2, "se-self-not-found"))
                self.call("2026-12-16T10:00:00Z", data["cli"], path=agents["w1"])
                self.assertEqual(run("live", "--self", marker)[1]["transcript"], str(agents["w1"]))

    def test_lines_that_are_not_objects_are_skipped(self):
        project, main, agents = self.self_session()
        self.mcp_call("2026-12-16T10:00:00Z", path=agents["w1"], verb="session_context", self_marker="orchestrator-1")
        with agents["w2"].open("a", encoding="utf-8") as stream:
            for line in ("self_marker", ["self_marker"], "--self", ["--self"]):
                stream.write(json.dumps(line) + "\n")
        with self.live(project):
            self.assertEqual(run("--self", "orchestrator-1")[1]["transcript"], str(agents["w1"]))
            self.assertEqual(run("--self", "orchestrator-2")[1]["code"], "se-self-not-found")

    def test_refusal_cli_parses_back_to_a_marker_that_opens_with_a_dash(self):
        project, main, agents = self.self_session()
        with self.live(project):
            cli = run("live", "--self=-x")[1]["cli"]
            args = build_parser().parse_args(shlex.split(cli)[3:])
            self.assertEqual((args.transcript, args.self_marker), ("live", "-x"))
            self.call("2026-12-16T10:00:00Z", cli, path=agents["w1"])
            self.assertEqual(run("live", "--self=-x")[1]["transcript"], str(agents["w1"]))

    def test_marker_with_an_apostrophe_gets_advice_and_no_shell_line(self):
        project, main, agents = self.self_session()
        with self.live(project):
            code, data = run("live", "--self", "it's")
        self.assertEqual((code, data["code"]), (2, "se-self-not-found"))
        self.assertNotIn("cli", data)
        self.assertIn("without an apostrophe", data["message"])

    def test_over_budget_orchestrator_is_measured_through_the_mcp_server(self):
        from quenching.mcp.cli import surface
        project, main, agents = self.self_session()
        agents["w1"].with_suffix(".meta.json").write_text('{"agentType":"quenching-specs:spec-orchestrator"}')
        self.write(request("big", usage(160000, [160000])), path=agents["w1"])
        args = {"verb": "session_context", "self_marker": "orchestrator-1", "transcript": "live"}
        self.mcp_call("2026-12-16T10:00:00Z", path=agents["w1"], **args)
        root = self.base / "checkout"
        root.mkdir()
        with self.live(project):
            os.environ.pop("CLAUDE_CODE_SESSION_ID")
            data, failed = surface().call_tool("components_read", args, str(root), None)
        self.assertFalse(failed, data)
        self.assertEqual((data["peakContext"], data["budget"], data["exceeded"]), (160000, 150000, True))

    def test_bare_session_id_resolves_from_a_sibling_worktree(self):
        root = self.base / "projects"
        target = self.write(request("main", usage(7, [7])), path=root / "-home-checkout" / "live.jsonl")
        with session_env(CLAUDE_CODE_SESSION_ID="live", QUENCHING_TRANSCRIPTS_ROOT=str(root)):
            code, data = run()
            self.assertEqual((code, data["transcript"]), (0, str(target)))
            self.assertEqual(data["resolvedBy"], "session id across project dirs")
            self.write(request("x", usage(1, [1])), path=root / "-home-other" / "live.jsonl")
            self.assertEqual(run()[1]["code"], "se-no-transcript")

    def test_public_cq_route_json_at_both_levels(self):
        self.write(request("a", usage(3, [3])))
        for argv in (["components", "session", "context", str(self.path), "--json"],
                     ["components", "session", "--json", "context", str(self.path)]):
            proc = subprocess.run(["python3", str(CQ), *argv], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["peakContext"], 3)



class OpenCodeContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "opencode.db"
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);""")
        db.executemany("INSERT INTO session_v2 VALUES (?,?,?,?)", [
            ("ses_root", None, "build", "/r"), ("ses_kid", "ses_root", "quenching-spec-runner", "/r"),
            ("ses_odd", "ses_root", "explore", "/r")])
        steps = [("ses_root", 1000, 500), ("ses_kid", 40000, 60000), ("ses_kid", 1000, 210000), ("ses_odd", 5, 5)]
        for n, (sid, inp, read) in enumerate(steps):
            db.execute("INSERT INTO session_message VALUES (?,?,'assistant',?,?)", (f"m{n}", sid, n, json.dumps({
                "time": {"created": 1_790_000_000_000}, "model": {"id": "deepseek"},
                "tokens": {"input": inp, "output": 1, "reasoning": 0, "cache": {"read": read, "write": 0}}})))
        db.commit()
        db.close()
        patcher = mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_DB": str(self.db)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def live(self, session, *argv):
        with mock.patch.dict(os.environ, {"OPENCODE_SESSION_ID": session, "CLAUDE_CODE_SESSION_ID": "claude"}):
            return run(*argv)

    def test_worker_over_budget_measures_itself_and_the_marker_is_not_needed(self):
        code, out = self.live("ses_kid", "--self", "2149")
        self.assertEqual(code, 1)
        self.assertEqual((out["role"], out["peakContext"], out["budget"], out["exceeded"], out["turns"]),
                         ("worker", 211000, 200000, True, 2))
        self.assertEqual(out["measurement"], "recorded-OpenCode-usage")

    def test_main_session_is_within_budget(self):
        code, out = self.live("ses_root")
        self.assertEqual((code, out["role"], out["peakContext"]), (0, "main", 1500))

    def test_child_is_selected_by_agent(self):
        self.assertEqual(self.live("ses_root", "--agent", "ses_kid")[1]["role"], "worker")

    def test_explicit_session_id_needs_no_environment(self):
        self.assertEqual(run("ses_kid")[1]["peakContext"], 211000)

    def test_unknown_role_and_unknown_session_are_unmeasured(self):
        self.assertEqual(self.live("ses_odd")[0], 2)
        code, out = self.live("ses_none")
        self.assertEqual((code, out["code"]), (2, "se-context-inconclusive"))

    def test_missing_database_refuses(self):
        with mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_DB": str(self.db) + ".none"}):
            code, out = self.live("ses_root")
        self.assertEqual((code, out["code"]), (2, "se-no-transcript"))


REPO, ELSEWHERE, OTHER = (str(Path(p).resolve()) for p in ("/repo", "/elsewhere", "/other"))


def several_repositories(path):
    """Sessions of several repositories: `deep` is inside REPO, `kid` ran elsewhere under a REPO root,
    `stray` ran in REPO under a root of OTHER, and `far` shares no tree with REPO."""
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);
        CREATE TABLE instruction_state (session_id TEXT, current_values TEXT);
        CREATE TABLE instruction_blob (hash TEXT, value TEXT);""")
    db.executemany("INSERT INTO session_v2 VALUES (?,?,?,?)", [
        ("ses_root", None, "build", REPO), ("ses_kid", "ses_root", "quenching-spec-runner", ELSEWHERE),
        ("ses_deep", None, "build", str(Path(REPO) / "sub")), ("ses_other", None, "build", OTHER),
        ("ses_stray", "ses_other", "explore", REPO), ("ses_far", None, "build", ELSEWHERE)])
    prompts = {"ses_root": "Spec: 641.", "ses_other": "Spec: 700.", "ses_far": "Spec: 800."}
    steps = [("ses_root", 0, 6000), ("ses_kid", 0, 9000), ("ses_deep", 0, 4000), ("ses_other", 0, 8000),
             ("ses_stray", 1, 7000), ("ses_far", 0, 3000), ("ses_root", 40, 7000), ("ses_kid", 3, 500),
             ("ses_far", 70, 9000), ("ses_deep", 12, 6000)]
    for n, (sid, minute, inp) in enumerate(steps):
        tool = {"type": "tool", "name": "read", "state": {
            "status": "completed", "input": {"path": f"/r/references/{sid}.md"},
            "content": [{"type": "text", "text": "z" * (400 * (n + 1))}]}}
        db.execute("INSERT INTO session_message VALUES (?,?,'assistant',?,?)", (f"m{n}", sid, n, json.dumps({
            "time": {"created": 1_790_000_000_000 + minute * 60_000}, "model": {"id": "deepseek"},
            "content": [tool], "tokens": {"input": inp, "output": 2, "reasoning": 1,
                                          "cache": {"read": 100 * n, "write": 0}}})))
    db.execute("INSERT INTO session_message VALUES ('c', 'ses_deep', 'compaction', 50, ?)", (json.dumps({
        "time": {"created": 1_790_000_000_000}, "model": {"id": "deepseek"},
        "tokens": {"input": 50, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}}}),))
    for sid, text in prompts.items():
        db.execute("INSERT INTO session_message VALUES (?,?,'user',-1,?)", (f"u{sid}", sid, json.dumps({"text": text})))
    db.execute("INSERT INTO instruction_blob VALUES ('h', ?)", (json.dumps([{"name": "a", "description": "x" * 39}]),))
    db.executemany("INSERT INTO instruction_state VALUES (?, ?)", [
        (sid, json.dumps({"core/skill-guidance": "h"})) for sid in ("ses_kid", "ses_far")])
    db.commit()
    db.close()


class SeveralRepositoriesContextTests(unittest.TestCase):
    """Spec 3141: limiting the read to the session measured changes no answer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "opencode.db"
        several_repositories(self.db)
        patcher = mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_DB": str(self.db)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def answers(self):
        out = {}
        for sid in ("ses_root", "ses_kid", "ses_deep", "ses_stray", "ses_far", "ses_none"):
            code, data = run(sid)
            data.pop("transcript", None)
            out[sid] = (code, data)
        return out

    def test_the_answers_are_the_ones_of_the_whole_store_read(self):
        """Every payload was captured from the reader that read the whole store."""
        base = {"anomalies": [], "currentTurnIncluded": False, "measurement": "recorded-OpenCode-usage",
                "limitations": ["The request currently in flight is absent from this snapshot."],
                "resolvedBy": "OpenCode session id"}
        inconclusive = {"ok": False, "code": "se-context-inconclusive", "message":
                        "no reliable context verdict: inspect usage, iteration coverage and agent metadata"}

        def measured(peak, turns, integral, role, agent):
            budget = None if role == "unknown" else 200000
            return {**base, "peakContext": peak, "peakUpperBound": peak, "observedIterationPeak": peak,
                    "turns": turns, "measuredTurns": turns, "integral": integral, "role": role,
                    "agentType": agent, "budget": budget, "remaining": budget - peak if budget else None,
                    "exceeded": False if budget else None, **({"ok": True} if budget else inconclusive)}

        self.assertEqual(self.answers(), {
            "ses_root": (0, measured(7600, 2, 13600, "main", "main")),
            "ses_kid": (0, measured(9100, 2, 10300, "worker", "spec-runner")),
            "ses_deep": (0, measured(6900, 3, 11150, "main", "main")),
            "ses_stray": (2, measured(7400, 1, 7400, "unknown", "explore")),
            "ses_far": (0, measured(9800, 2, 13300, "main", "main")),
            "ses_none": (2, measured(None, 0, None, "unknown", None))})

    def test_only_the_session_measured_is_read_and_no_spec_is_derived(self):
        with mock.patch.object(spec_sessions, "scoped", wraps=spec_sessions.scoped) as limit, \
                mock.patch.object(spec_sessions, "opencode_specs") as attribution:
            run("ses_kid")
        self.assertEqual(limit.call_args_list, [mock.call("session_id", {"ses_kid"})])
        attribution.assert_not_called()


if __name__ == "__main__":
    unittest.main()
