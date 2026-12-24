"""`cost` counts requests (one per message.id), groups by agentType and model, and never
sums across models."""
import contextlib
import io
import json
import os
import shlex
import shutil
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session.commands.cli import build_parser
from quenching.session.transcript import encode_cwd


def rec(mid, model, out, inp=2, cr=0, cw=0):
    return {"type": "assistant", "uuid": f"{mid}-{out}",
            "message": {"id": mid, "model": model,
                        "usage": {"input_tokens": inp, "cache_read_input_tokens": cr,
                                  "cache_creation_input_tokens": cw, "output_tokens": out}}}


def write(path, records):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def run(*argv):
    args = build_parser().parse_args(["cost", *argv])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = args.func(args)
    return code, buf.getvalue()


class CostTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sub = pathlib.Path(self.tmp.name) / "sess" / "subagents"
        self.sub.mkdir(parents=True)
        # Streamed twice: the same message.id repeats with a growing usage; one request.
        write(self.sub / "agent-a.jsonl", [
            rec("m1", "opus", 8, cw=100), rec("m1", "opus", 50, cw=100),
            rec("m2", "opus", 10, cr=100, cw=30),
            {"type": "user", "uuid": "x"}])
        (self.sub / "agent-a.meta.json").write_text('{"agentType":"Explore"}')
        write(self.sub / "agent-b.jsonl", [rec("m3", "sonnet", 5, cr=7)])
        (self.sub / "agent-b.meta.json").write_text('{"agentType":"Explore"}')
        write(self.sub / "agent-c.jsonl", [rec("m4", "opus", 1)])

    def tearDown(self):
        self.tmp.cleanup()

    def test_groups_dedupe_and_window(self):
        code, out = run("--json", str(self.sub))
        self.assertEqual(code, 0)
        data = json.loads(out)
        rows = {(g["agentType"], g["model"]): g for g in data["groups"]}
        ex = rows[("Explore", "opus")]
        self.assertEqual((ex["requests"], ex["output"], ex["cacheWrite"], ex["cacheRead"]),
                         (2, 60, 130, 100))
        self.assertEqual(ex["maxWindow"], 132)
        self.assertEqual(rows[("Explore", "sonnet")]["requests"], 1)
        self.assertEqual(rows[("unknown", "opus")]["requests"], 1)

    def test_agents_carry_peak_role_budget_and_over_budget(self):
        def windowed(mid, window):
            usage = {"input_tokens": window, "cache_read_input_tokens": 0,
                     "cache_creation_input_tokens": 0, "output_tokens": 1,
                     "iterations": [{"type": "message", "input_tokens": window}]}
            return {"type": "assistant", "message": {"id": mid, "model": "opus", "usage": usage}}
        write(self.sub / "agent-w1.jsonl", [windowed("w1a", 50000), windowed("w1b", 220000)])
        (self.sub / "agent-w1.meta.json").write_text('{"agentType":"quenching-specs:spec-runner"}')
        write(self.sub / "agent-w2.jsonl", [windowed("w2a", 90000)])
        (self.sub / "agent-w2.meta.json").write_text('{"agentType":"quenching-specs:spec-runner"}')
        code, out = run("--json", str(self.sub))
        data = json.loads(out)
        agents = {a["agentId"]: a for a in data["agents"]}
        self.assertEqual((agents["w1"]["role"], agents["w1"]["peakContext"], agents["w1"]["budget"],
                          agents["w1"]["exceeded"]), ("worker", 220000, 200000, True))
        self.assertFalse(agents["w2"]["exceeded"])
        self.assertIsNone(agents["a"]["exceeded"])
        self.assertEqual(data["overBudget"], ["w1"])
        self.assertIn(("Explore", "opus"), {(g["agentType"], g["model"]) for g in data["groups"]})

    def budgeted(self, **agents):
        """A fresh scope of spec-runner agents, one request per `(input, iteration window or None)`."""
        sub = pathlib.Path(self.tmp.name) / "budgeted" / "subagents"
        sub.mkdir(parents=True)
        for aid, requests in agents.items():
            records = []
            for n, (inp, window) in enumerate(requests):
                line = rec(f"{aid}{n}", "opus", 1, inp=inp)
                if window is not None:
                    line["message"]["usage"]["iterations"] = [{"type": "message", "input_tokens": window}]
                records.append(line)
            write(sub / f"agent-{aid}.jsonl", records)
            (sub / f"agent-{aid}.meta.json").write_text('{"agentType":"quenching-specs:spec-runner"}')
        data = json.loads(run("--json", str(sub))[1])
        return data, {a["agentId"]: a for a in data["agents"]}

    def test_a_peak_above_budget_only_in_message_usage_is_not_within(self):
        data, agents = self.budgeted(w1=[(999999, None)])
        self.assertIsNone(data["overBudget"])
        self.assertIn("no peak", data["overBudgetReason"])
        self.assertIsNone(agents["w1"]["exceeded"])

    def test_message_usage_within_budget_is_a_proven_upper_bound(self):
        data, agents = self.budgeted(w1=[(90000, None), (80000, 80000)])
        self.assertEqual((agents["w1"]["exceeded"], agents["w1"]["peakContext"], agents["w1"]["peakSource"]),
                         (False, 90000, "usage-upper-bound"))
        self.assertEqual(data["overBudget"], [])
        self.assertNotIn("overBudgetUnmeasured", data)

    def test_an_observed_iteration_over_budget_counts_despite_partial_coverage(self):
        data, agents = self.budgeted(w1=[(220000, 220000), (10, None)], w2=[(999999, None)])
        self.assertEqual((data["overBudget"], data["overBudgetUnmeasured"]), (["w1"], 1))
        self.assertEqual((agents["w1"]["peakContext"], agents["w1"]["peakSource"]), (220000, "observed-iteration"))
        out = run(str(pathlib.Path(self.tmp.name) / "budgeted" / "subagents"))[1]
        self.assertIn("over budget: w1; 1 budgeted agent(s) not measured", out)

    def test_a_fully_compared_scope_carries_no_new_key(self):
        data, agents = self.budgeted(w1=[(90000, 90000)])
        self.assertEqual(data["overBudget"], [])
        self.assertEqual(set(data) & {"overBudgetReason", "overBudgetUnmeasured"}, set())
        self.assertNotIn("peakSource", agents["w1"])

    def test_an_unreadable_budgeted_agent_under_its_deployed_name_stays_unmeasured(self):
        sub = pathlib.Path(self.tmp.name) / "unreadable" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-w1.jsonl").write_bytes(json.dumps(rec("m1", "opus", 1)).encode() + b"\n\xff\n")
        (sub / "agent-w1.meta.json").write_text('{"agentType":"quenching-spec-runner"}')
        data = json.loads(run("--json", str(sub))[1])
        self.assertEqual((data["agents"][0]["role"], data["agents"][0]["budget"]), ("worker", 200000))
        self.assertIsNone(data["overBudget"])
        self.assertIn("1 budgeted agent(s)", data["overBudgetReason"])

    def test_the_declared_budgets_judge_the_peaks(self):
        root = pathlib.Path(self.tmp.name) / "repo"
        (root / ".agents").mkdir(parents=True)
        (root / ".agents" / "quenching.json").write_text('{"shared":{"contextBudgets":{"worker":50000}}}')
        previous = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, previous)
        data, agents = self.budgeted(w1=[(100005, 100005)])
        self.assertEqual((agents["w1"]["budget"], data["overBudget"]), (50000, ["w1"]))

    def test_usage_without_its_cache_keys_bounds_nothing(self):
        sub = pathlib.Path(self.tmp.name) / "keys" / "subagents"
        sub.mkdir(parents=True)
        line = rec("m1", "opus", 1, inp=10)
        del line["message"]["usage"]["cache_read_input_tokens"]
        write(sub / "agent-w1.jsonl", [line])
        (sub / "agent-w1.meta.json").write_text('{"agentType":"quenching-spec-runner"}')
        data = json.loads(run("--json", str(sub))[1])
        self.assertIsNone(data["agents"][0]["exceeded"])
        self.assertIsNone(data["overBudget"])

    def test_no_agent_with_a_role_budget_is_null_with_the_reason(self):
        data = json.loads(run("--json", str(self.sub))[1])
        self.assertIsNone(data["overBudget"])
        self.assertIn("role budget", data["overBudgetReason"])

    def test_a_workflow_agent_nested_under_the_session_is_read(self):
        nested = pathlib.Path(self.tmp.name) / "flow" / "subagents" / "workflows" / "wf_1"
        nested.mkdir(parents=True)
        write(nested / "agent-n.jsonl", [rec("n1", "opus", 4)])
        (nested / "agent-n.meta.json").write_text('{"agentType":"workflow-subagent"}')
        write(nested / "journal.jsonl", [rec("j1", "opus", 4)])
        code, out = run("--json", str(nested.parents[2]))
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertEqual([("workflow-subagent", 1)], [(g["agentType"], g["requests"]) for g in data["groups"]])
        self.assertEqual(["n"], [a["agentId"] for a in data["agents"]])

    def test_a_directory_above_the_sessions_is_not_one_session(self):
        self.assertEqual(2, run("--json", self.tmp.name)[0])

    def test_a_request_two_agents_carry_counts_once(self):
        write(self.sub / "agent-d.jsonl", [rec("m3", "sonnet", 5, cr=7) | {"forkedFrom": {"sessionId": "x"}}])
        data = json.loads(run("--json", str(self.sub))[1])
        self.assertEqual([("Explore", 1)], [(g["agentType"], g["requests"]) for g in data["groups"]
                                            if g["model"] == "sonnet"])

    def test_never_one_total_across_models(self):
        data = json.loads(run("--json", str(self.sub))[1])
        self.assertEqual({m["model"] for m in data["byModel"]}, {"opus", "sonnet"})
        self.assertNotIn("total", data)

    def test_session_directory_resolves_subagents(self):
        code, _ = run("--json", str(self.sub.parent))
        self.assertEqual(code, 0)

    def test_refuses_without_requests(self):
        empty = pathlib.Path(self.tmp.name) / "none" / "subagents"
        empty.mkdir(parents=True)
        self.assertEqual(run("--json", str(empty))[0], 2)

    def test_unparsable_line_is_a_finding(self):
        with (self.sub / "agent-b.jsonl").open("a") as fh:
            fh.write("{not json\n")
        code, out = run("--json", str(self.sub))
        self.assertEqual(code, 1)
        self.assertEqual(len(json.loads(out)["anomalies"]), 1)

    def test_non_object_line_is_a_finding_per_vector(self):
        for vector in ("[1, 2]", '"text"', "42", "null", "true"):
            with self.subTest(vector=vector):
                with (self.sub / "agent-b.jsonl").open("a") as fh:
                    fh.write(vector + "\n")
                code, out = run("--json", str(self.sub))
                self.assertEqual(code, 1)
                data = json.loads(out)
                self.assertEqual(data["anomalies"][-1]["message"], "record is not a JSON object")
                write(self.sub / "agent-b.jsonl", [rec("m3", "sonnet", 5, cr=7)])

    def test_non_string_agent_type_and_model_do_not_crash(self):
        (self.sub / "agent-b.meta.json").write_text('{"agentType":7}')
        (self.sub / "agent-a.meta.json").write_text("[1]")
        write(self.sub / "agent-c.jsonl", [rec("m4", ["x"], 1)])
        code, out = run("--json", str(self.sub))
        self.assertEqual(code, 0)
        self.assertEqual({g["agentType"] for g in json.loads(out)["groups"]}, {"unknown"})


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sub = pathlib.Path(self.tmp.name) / "subagents"
        self.sub.mkdir()
        for aid, kind, parent in (("orc", "quenching-specs:spec-orchestrator", None),
                                  ("scout", "quenching-specs:spec-scout", None),
                                  ("w1", "quenching-specs:spec-runner", "orc"),
                                  ("v1", "quenching-specs:spec-verifier", "w1")):
            write(self.sub / f"agent-{aid}.jsonl", [rec(f"m-{aid}", "sonnet", 3)])
            meta = {"agentType": kind}
            if parent:
                meta["parentAgentId"] = parent
            (self.sub / f"agent-{aid}.meta.json").write_text(json.dumps(meta))

    def tearDown(self):
        self.tmp.cleanup()

    def types(self, *flags):
        code, out = run("--json", *flags, str(self.sub))
        self.assertEqual(code, 0)
        return {g["agentType"] for g in json.loads(out)["groups"]}

    def test_unscoped_keeps_everything(self):
        self.assertIn("quenching-specs:spec-scout", self.types())

    def test_descendants_exclude_the_orchestrator_and_other_roots(self):
        self.assertEqual(self.types("--descendants-of", "orc"),
                         {"quenching-specs:spec-runner", "quenching-specs:spec-verifier"})

    def test_nested_keeps_only_agents_with_a_parent(self):
        self.assertEqual(self.types("--nested"), {"quenching-specs:spec-runner", "quenching-specs:spec-verifier"})

    def test_empty_scope_refuses(self):
        self.assertEqual(run("--json", "--descendants-of", "nobody", str(self.sub))[0], 2)


class WindowTests(unittest.TestCase):
    """Two orchestrators in one session: --nested alone sums both, --since cuts the second's window."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sub = pathlib.Path(self.tmp.name) / "subagents"
        self.sub.mkdir()
        for aid, parent, ts in (("orc1", None, "2026-10-12T01:00:00Z"), ("orc2", None, "2026-10-12T03:00:00Z"),
                                ("w1", "orc1", "2026-10-12T01:30:00Z"), ("w2", "orc2", "2026-10-12T03:30:00Z")):
            r = rec(f"m-{aid}", "sonnet", 3)
            r["timestamp"] = ts
            write(self.sub / f"agent-{aid}.jsonl", [r])
            meta = {"agentType": "quenching-specs:spec-runner" if parent else "quenching-specs:spec-orchestrator"}
            if parent:
                meta["parentAgentId"] = parent
            (self.sub / f"agent-{aid}.meta.json").write_text(json.dumps(meta))

    def tearDown(self):
        self.tmp.cleanup()

    def requests(self, *flags):
        code, out = run("--json", "--nested", *flags, str(self.sub))
        self.assertEqual(code, 0)
        return sum(g["requests"] for g in json.loads(out)["groups"])

    def test_nested_alone_counts_every_orchestrators_descendants(self):
        self.assertEqual(self.requests(), 2)

    def test_latest_orchestrator_resolves_the_window_alone(self):
        code, out = run("--json", "--latest-orchestrator", str(self.sub))
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(sum(g["requests"] for g in data["groups"]), 1)
        self.assertEqual({g["agentType"] for g in data["groups"]}, {"quenching-specs:spec-runner"})

    def test_latest_orchestrator_refuses_without_one(self):
        for f in self.sub.glob("agent-orc*"):
            f.unlink()
        self.assertEqual(run("--json", "--latest-orchestrator", str(self.sub))[0], 2)

    def test_since_keeps_only_the_window(self):
        self.assertEqual(self.requests("--since", "2026-10-12T03:00:00Z"), 1)

    def test_since_everything_before_refuses_as_empty(self):
        self.assertEqual(run("--json", "--nested", "--since", "2026-10-13T00:00:00Z", str(self.sub))[0], 2)

    def test_bad_since_is_a_refusal(self):
        self.assertEqual(run("--json", "--since", "yesterday", str(self.sub))[0], 2)

    def test_request_without_timestamp_is_a_finding_not_counted(self):
        write(self.sub / "agent-w2.jsonl", [rec("m-x", "sonnet", 3)])
        code, out = run("--json", "--nested", "--since", "2026-10-12T00:00:00Z", str(self.sub))
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(sum(g["requests"] for g in data["groups"]), 1)
        self.assertEqual(len(data["anomalies"]), 1)


class SelfWindowTests(unittest.TestCase):
    """Two orchestrator trees interleaved in one session: --self gives each caller its own window,
    even when the other one started later."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sub = pathlib.Path(self.tmp.name) / "sess" / "subagents"
        self.sub.mkdir(parents=True)
        for aid, parent, ts in (("orc1", None, "2026-10-12T01:00:00Z"), ("orc2", None, "2026-10-12T03:00:00Z"),
                                ("w1", "orc1", "2026-10-12T04:00:00Z"), ("w2", "orc2", "2026-10-12T03:30:00Z")):
            r = rec(f"m-{aid}", "opus" if aid == "w1" else "sonnet", 3)
            r["timestamp"] = ts
            records = [r]
            if not parent:
                records.append(self.call(aid, ts))
            write(self.sub / f"agent-{aid}.jsonl", records)
            meta = {"agentType": "quenching-specs:spec-runner" if parent else "quenching-specs:spec-orchestrator"}
            if parent:
                meta["parentAgentId"] = parent
            (self.sub / f"agent-{aid}.meta.json").write_text(json.dumps(meta))

    @staticmethod
    def call(aid, ts):
        command = f'cq components session cost "$ID" --self orchestrator-{aid} --json'
        return {"type": "assistant", "timestamp": ts, "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}

    def tearDown(self):
        self.tmp.cleanup()

    def window(self, marker):
        code, out = run("--json", "--self", marker, str(self.sub))
        self.assertEqual(code, 0)
        data = json.loads(out)
        return {g["model"] for g in data["groups"]}, {a["agentId"] for a in data["agents"]}

    def test_each_orchestrator_gets_its_own_window(self):
        self.assertEqual(self.window("orchestrator-orc1"), ({"opus"}, {"w1"}))
        self.assertEqual(self.window("orchestrator-orc2"), ({"sonnet"}, {"w2"}))

    def test_latest_orchestrator_still_picks_the_later_started(self):
        code, out = run("--json", "--latest-orchestrator", str(self.sub))
        self.assertEqual({g["model"] for g in json.loads(out)["groups"]}, {"sonnet"})

    def test_unknown_marker_refuses(self):
        self.assertEqual(run("--json", "--self", "orchestrator-nobody", str(self.sub))[0], 2)

    def test_mcp_call_gives_each_orchestrator_its_own_window(self):
        for aid, ts in (("orc1", "2026-10-12T01:00:00Z"), ("orc2", "2026-10-12T03:00:00Z")):
            block = {"type": "tool_use", "name": "mcp__quenching__components_read", "input": {
                "verb": "session_cost", "transcript": "sess", "self_marker": f"orchestrator-{aid}"}}
            write(self.sub / f"agent-{aid}.jsonl",
                  [{"type": "assistant", "timestamp": ts, "message": {"content": [block]}}])
        self.assertEqual(self.window("orchestrator-orc1"), ({"opus"}, {"w1"}))
        self.assertEqual(self.window("orchestrator-orc2"), ({"sonnet"}, {"w2"}))

    def test_unknown_marker_refusal_names_the_shell_line(self):
        code, out = run("--json", "--usd", "--since", "2026-10-12T00:00:00Z", "--self", "orchestrator-x", str(self.sub))
        self.assertEqual(code, 2)
        self.assertEqual(shlex.split(json.loads(out)["cli"]),
                         ["cq", "components", "session", "cost", str(self.sub), "--json",
                          "--since=2026-10-12T00:00:00Z", "--usd", "--self=orchestrator-x"])

    def test_marker_with_an_apostrophe_gets_advice_and_no_shell_line(self):
        code, out = run("--json", "--self", "it's", str(self.sub))
        self.assertEqual(code, 2)
        self.assertNotIn("cli", json.loads(out))
        self.assertIn("without an apostrophe", json.loads(out)["message"])

    def test_marker_carried_by_two_with_the_same_stamp_refuses(self):
        write(self.sub / "agent-orc2.jsonl", [self.call("orc1", "2026-10-12T01:00:00Z")])
        self.assertEqual(run("--json", "--self", "orchestrator-orc1", str(self.sub))[0], 2)


class SessionChoiceTests(unittest.TestCase):
    """Without an argument the verb never picks between sessions by mtime in silence."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # Resolved: the verb looks up `Path.cwd().resolve()`, and a temp root that is not canonical
        # (a symlink, a Windows 8.3 name or junction) would encode to a different project dir.
        base = pathlib.Path(self.tmp.name).resolve()
        self.cwd = base / "work"
        self.cwd.mkdir()
        self.proj = base / "root" / encode_cwd(self.cwd)
        self.proj.mkdir(parents=True)
        for sid, out in (("sessA", 3), ("sessB", 9)):
            (self.proj / f"{sid}.jsonl").write_text("{}\n")
            write(self.proj / f"{sid}.jsonl", [{"type": "system", "cwd": str(self.cwd)}])
            sub = self.proj / sid / "subagents"
            sub.mkdir(parents=True)
            write(sub / "agent-1.jsonl", [rec(sid, "opus", out)])
        self.env = mock.patch.dict(os.environ, {"QUENCHING_TRANSCRIPTS_ROOT": str(base / "root")})
        self.env.start()
        os.environ.pop("OPENCODE_SESSION_ID", None)   # a running OpenCode session would pick its tree instead
        self.old = os.getcwd()
        os.chdir(self.cwd)

    def tearDown(self):
        os.chdir(self.old)
        self.env.stop()
        self.tmp.cleanup()

    def test_two_sessions_refuse_and_name_them(self):
        code, out = run("--json")
        self.assertEqual(code, 2)
        data = json.loads(out)
        self.assertEqual(data["code"], "se-ambiguous-session")
        self.assertIn("sessA", data["message"])
        self.assertIn("sessB", data["message"])

    def test_session_id_picks_that_session(self):
        for sid, out in (("sessA", 3), ("sessB", 9)):
            code, text = run("--json", sid)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(text)["groups"][0]["output"], out)

    def test_single_session_still_resolves(self):
        shutil.rmtree(self.proj / "sessB" / "subagents")
        os.utime(self.proj / "sessB.jsonl", (1_000_000_000, 1_000_000_000))
        code, text = run("--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["groups"][0]["output"], 3)

    def test_older_session_with_subagents_is_not_the_current_one(self):
        """The only session with subagents is older than the current one: refuse, never cost it."""
        shutil.rmtree(self.proj / "sessB" / "subagents")
        os.utime(self.proj / "sessA.jsonl", (1_000_000_000, 1_000_000_000))
        code, out = run("--json")
        self.assertEqual(code, 2)
        data = json.loads(out)
        self.assertEqual(data["code"], "se-no-subagents")
        self.assertIn("sessB", data["message"])
        self.assertIn("sessA", data["message"])


if __name__ == "__main__":
    unittest.main()
