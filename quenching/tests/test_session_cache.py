"""`cache` reads Claude JSONL and the OpenCode database into one shape, never opens content and
never sums across models."""
import contextlib
import io
import json
import os
import pathlib
import random
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session import spec_sessions
from quenching.session.commands.cli import build_parser
from test_session_context import several_repositories

MINUTE = 60_000
START = 1_790_000_000_000
# The directories OpenCode records are absolute in the platform's own form (`C:\repo` on
# Windows), and `--directory` resolves to that form too.
REPO, ELSEWHERE, OTHER = (str(pathlib.Path(p).resolve()) for p in ("/repo", "/elsewhere", "/other"))


def assistant(mid, at, model="opus", inp=0, read=0, write=0, out=1, ttl1h=0):
    usage = {"input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": write,
             "output_tokens": out, "cache_creation": {"ephemeral_1h_input_tokens": ttl1h,
                                                      "ephemeral_5m_input_tokens": write - ttl1h}}
    return {"type": "assistant", "timestamp": at, "message": {"id": mid, "model": model, "usage": usage}}


def run(*argv):
    args = build_parser().parse_args(["cache", *argv])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = args.func(args)
    return code, buf.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.projects = self.root / "projects"
        patcher = mock.patch.dict(os.environ, {"QUENCHING_TRANSCRIPTS_ROOT": str(self.projects)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = self.root / "opencode.db"

    def claude(self):
        project = self.projects / "-p"
        sub = project / "s1" / "subagents"
        sub.mkdir(parents=True)
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in [
            assistant("m1", "2026-10-01T10:00:00Z", write=10000, ttl1h=10000),
            assistant("m2", "2026-10-01T10:30:00Z", read=10000, write=100, ttl1h=100),
            assistant("x", "2026-10-01T10:30:01Z", model="<synthetic>"),
        ]) + "\n")
        (sub / "agent-a.jsonl").write_text("\n".join(json.dumps(r) for r in [
            assistant("s1", "2026-10-01T10:00:00Z", model="sonnet", write=8000),
            assistant("s2", "2026-10-01T10:07:00Z", model="sonnet", write=8000),
        ]) + "\n")
        (sub / "agent-a.meta.json").write_text('{"agentType":"quenching-specs:verifier"}')

    def opencode(self, content="SECRET"):
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);
            CREATE TABLE message (id TEXT, session_id TEXT, time_created INT, data TEXT);
            CREATE TABLE instruction_state (session_id TEXT, current_values TEXT);
            CREATE TABLE instruction_blob (hash TEXT, value TEXT);""")
        db.executemany("INSERT INTO session_v2 VALUES (?,?,?,?)", [
            ("root", None, "build", REPO), ("kid", "root", "quenching-spec-runner", ELSEWHERE),
            ("other", None, "build", OTHER)])
        db.execute("INSERT INTO session VALUES ('old', NULL, 'build', ?)", (REPO,))
        steps = [("root", "assistant", 0, 6000, 0), ("root", "assistant", 1, 100, 6000),
                 ("root", "assistant", 40, 7000, 0), ("kid", "assistant", 0, 9000, 0),
                 ("root", "compaction", 41, 50, 3000), ("other", "assistant", 0, 5000, 0)]
        for n, (sid, kind, minute, inp, read) in enumerate(steps):
            db.execute("INSERT INTO session_message VALUES (?,?,?,?,?)", (
                f"m{n}", sid, kind, n, json.dumps({
                    "time": {"created": START + minute * MINUTE}, "model": {"id": "deepseek"},
                    "content": content,
                    "tokens": {"input": inp, "output": 2, "reasoning": 3, "cache": {"read": read, "write": 0}}})))
        db.execute("INSERT INTO session_message VALUES ('u', 'root', 'user', 9, ?)", (json.dumps({"text": content}),))
        db.execute("INSERT INTO message VALUES ('l', 'old', 1, ?)", (json.dumps({
            "role": "assistant", "modelID": "deepseek", "time": {"created": START},
            "tokens": {"input": 11, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}}}),))
        listing = json.dumps([{"name": "a", "description": "x" * 39}, {"name": "b", "description": "y" * 39}])
        db.execute("INSERT INTO instruction_blob VALUES ('h', ?)", (listing,))
        db.execute("INSERT INTO instruction_state VALUES ('kid', ?)", (json.dumps({"core/skill-guidance": "h"}),))
        db.commit()
        db.close()


class ClaudeTests(Fixture):
    def setUp(self):
        super().setUp()
        self.claude()

    def test_roles_ttl_and_synthetic(self):
        code, out = run("--harness", "claude", "--all", "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        rows = {r["role"]: r for r in data["rows"]}
        self.assertEqual(len(data["rows"]), 2, "a synthetic record is no request")
        self.assertEqual((rows["main"]["requests"], rows["main"]["write1h"]), (2, 10100))
        self.assertEqual((rows["subagent"]["agent"], rows["subagent"]["write5m"]), ("verifier", 16000))

    def test_a_write_is_a_miss(self):
        data = json.loads(run("--harness", "claude", "--all", "--json")[1])
        sub = [g for g in data["gaps"] if g["role"] == "subagent"]
        self.assertEqual([(g["gap"], g["cold"]) for g in sub], [("5-10m", 1)])
        main = [g for g in data["gaps"] if g["role"] == "main"]
        self.assertEqual([(g["gap"], g["cold"]) for g in main], [("30-60m", 0)])


class NestedAgentTests(Fixture):
    """A workflow keeps its agents in `subagents/workflows/<id>/`; the session above `subagents` owns them."""

    def setUp(self):
        super().setUp()
        self.nested = self.projects / "-p" / "s1" / "subagents" / "workflows" / "wf_1"
        self.nested.mkdir(parents=True)
        lines = [{"type": "user", "cwd": ELSEWHERE, "message": {"content": "go"}},
                 assistant("n1", "2026-10-01T10:00:00Z", model="sonnet", write=8000)]
        (self.nested / "agent-n.jsonl").write_text("\n".join(map(json.dumps, lines)) + "\n")
        (self.nested / "agent-n.meta.json").write_text('{"agentType":"workflow-subagent"}')

    def main(self, cwd, request="hello"):
        (self.projects / "-p" / "s1.jsonl").write_text(json.dumps(
            {"type": "user", "cwd": cwd, "message": {"content": request}}) + "\n")

    def test_it_is_a_subagent_row(self):
        rows = json.loads(run("--json", "--all", "--harness", "claude")[1])["rows"]
        self.assertEqual([("subagent", "workflow-subagent", 1)],
                         [(r["role"], r["agent"], r["requests"]) for r in rows])

    def test_its_scope_and_its_spec_are_the_session_s(self):
        from quenching.session.commands.cache import claude_files
        from quenching.session.spec_sessions import claude_spec
        self.main(REPO, "Spec: 77")
        agent = self.nested / "agent-n.jsonl"
        self.assertEqual("77", claude_spec(agent))
        with mock.patch("quenching.session.commands.cache.resolve_project_dirs",
                        return_value=([self.projects / "-p"], "test")):
            self.assertIn(agent, [row[2] for row in claude_files(pathlib.Path(REPO))[0]])
            self.assertEqual([], [row for row in claude_files(pathlib.Path(OTHER))[0]])

    def test_the_agent_finds_itself_by_marker(self):
        from quenching.session.commands.context import find_self
        call = {"type": "assistant", "timestamp": "2026-10-01T10:01:00Z", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "cq components session context --self abc"}}]}}
        agent = self.nested / "agent-n.jsonl"
        with agent.open("a") as fh:
            fh.write(json.dumps(call) + "\n")
        self.assertEqual(agent, find_self(self.projects / "-p" / "s1.jsonl", "abc")[0])


class CopiedRequestTests(Fixture):
    """A resumed or forked session copies the records of the one before it, ids and timestamps included."""

    def session(self, name, records, mtime):
        project = self.projects / "-p"
        project.mkdir(parents=True, exist_ok=True)
        path = project / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        os.utime(path, (mtime, mtime))

    def by_session(self):
        from quenching.session.commands.cache import claude_requests
        found = {}
        for r in claude_requests(None, [])[0]:
            found.setdefault(pathlib.Path(r.session).stem, []).append((r.input, r.output))
        return found

    def test_a_fork_keeps_only_what_it_added(self):
        first = assistant("m1", "2026-10-01T10:00:00Z", inp=7000)
        self.session("a-fork", [first | {"forkedFrom": {"sessionId": "z-original"}},
                                assistant("m2", "2026-10-01T11:00:00Z", inp=20)], 1)
        self.session("z-original", [first], 2)
        self.assertEqual({"a-fork": [(20, 1)], "z-original": [(7000, 1)]}, self.by_session())
        rows = json.loads(run("--json", "--all", "--harness", "claude")[1])["rows"]
        self.assertEqual((2, 7020), (rows[0]["requests"], rows[0]["input"]))

    def test_with_no_fork_mark_the_session_the_record_names_made_it(self):
        first = assistant("m1", "2026-10-01T10:00:00Z", inp=7000) | {"sessionId": "z-original"}
        self.session("a-resumed", [first], 1)
        self.session("z-original", [first], 2)
        self.assertEqual({"z-original": [(7000, 1)]}, self.by_session())

    def test_the_oldest_record_made_it_and_the_final_usage_is_kept(self):
        self.session("a-later", [assistant("m1", "2026-10-01T12:00:00Z", inp=7000, out=9)], 1)
        self.session("z-first", [assistant("m1", "2026-10-01T10:00:00Z", inp=7000, out=2)], 2)
        self.assertEqual({"z-first": [(7000, 9)]}, self.by_session())

    def test_requests_with_no_id_never_merge(self):
        nameless = assistant(None, "2026-10-01T10:00:00Z", inp=5) | {"requestId": "r1"}
        self.session("a", [nameless], 1)
        self.session("b", [nameless], 2)
        self.assertEqual({"a": [(5, 1)], "b": [(5, 1)]}, self.by_session())


class CopiedInflowTests(Fixture):
    """`--inflow` over resumed and forked sessions, against a count made straight from the generator."""

    def write(self, name, records):
        project = self.projects / "-p"
        project.mkdir(parents=True, exist_ok=True)
        (project / f"{name}.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")

    def sessions(self, rng):
        """name -> records; a later session may open with a copy of an earlier one, cut anywhere but
        inside a streamed message."""
        sessions: dict = {}
        clock, serial = 0, 0

        def stamp():
            nonlocal clock
            clock += rng.randint(1, 3)
            return datetime.fromtimestamp(START / 1000 + clock, timezone.utc).isoformat()

        def result(name, tool, sizes):
            return {"type": "user", "sessionId": name, "timestamp": stamp(), "message": {"content": [
                {"type": "tool_result", "tool_use_id": tool, "content": "z" * 4 * sizes[tool]}]}}

        sizes: dict = {}
        for s in range(rng.randint(1, 4)):
            name, records, open_calls = f"s{s}", [], []
            if sessions and rng.random() < 0.8:
                source = sessions[rng.choice(list(sessions))]
                cuts = [i for i in range(1, len(source) + 1)
                        if i == len(source) or source[i].get("message", {}).get("id") is None
                        or source[i]["message"]["id"] != source[i - 1].get("message", {}).get("id")]
                records = source[:rng.choice(cuts)]
                if rng.random() < 0.5:
                    records = [r | {"forkedFrom": {"sessionId": r["sessionId"]}} for r in records]
                for r in records:
                    for b in r["message"]["content"] if isinstance(r["message"]["content"], list) else []:
                        if b["type"] == "tool_use":
                            open_calls.append(b["id"])
                        elif b["tool_use_id"] in open_calls:
                            open_calls.remove(b["tool_use_id"])
            for _ in range(rng.randint(0, 5)):
                if rng.random() < 0.15:
                    records.append({"type": "user", "isCompactSummary": True, "sessionId": name,
                                    "timestamp": stamp(), "message": {"content": "summary"}})
                serial += 1
                for block in range(rng.randint(1, 3)):     # one record per block, as a streamed message is
                    tool = f"t{serial}_{block}"
                    sizes[tool] = rng.randint(1, 50)
                    records.append({"type": "assistant", "sessionId": name, "timestamp": stamp(), "message": {
                        "id": f"m{serial}", "model": "opus", "usage": {"output_tokens": block},
                        "content": [{"type": "tool_use", "id": tool, "name": "Bash",
                                     "input": {"command": f"c{tool}"}}]}})
                    open_calls.append(tool)
                    while open_calls and rng.random() < 0.4:
                        records.append(result(name, open_calls.pop(rng.randrange(len(open_calls))), sizes))
            records += [result(name, tool, sizes) for tool in open_calls if rng.random() < 0.7]
            if records:
                sessions[name] = records
        return sessions

    @staticmethod
    def expected(sessions, since):
        """origin -> (calls, tokens, reread): a request is made by the session its first record names."""
        out: dict = {}
        for records in sessions.values():
            for i, rec in enumerate(records):
                content = rec["message"]["content"]
                if rec["type"] != "user" or not isinstance(content, list):
                    continue
                if since is not None and datetime.fromisoformat(rec["timestamp"]) < since:
                    continue
                tool, size = content[0]["tool_use_id"], len(content[0]["content"]) // 4
                begun = {r["message"].get("id") for r in records[:i]}   # a streamed request began earlier
                later = set()
                for after in records[i + 1:]:
                    if after.get("isCompactSummary"):
                        break
                    if after["type"] == "assistant" and sessions[after["sessionId"]] is records:
                        later.add(after["message"]["id"])
                later -= begun
                row = out.setdefault(f"shell:c{tool}", [1, size, 0])
                row[2] += size * len(later)
        return {key: tuple(row) for key, row in out.items()}

    def test_a_copy_counts_once_and_adds_only_what_it_reread(self):
        seen = {"copy": 0, "compaction": 0}
        for seed in range(150):
            rng = random.Random(seed)
            sessions = self.sessions(rng)
            if not sessions:
                continue
            for old in (self.projects / "-p").glob("*.jsonl"):
                old.unlink()
            for name, records in sessions.items():
                self.write(name, records)
                last = datetime.fromisoformat(records[-1]["timestamp"]).timestamp()
                os.utime(self.projects / "-p" / f"{name}.jsonl", (last, last))     # `--since` skips by mtime
            every = [r for records in sessions.values() for r in records]
            seen["copy"] += len(every) != len({(r["sessionId"], r["timestamp"]) for r in every})
            seen["compaction"] += any(r.get("isCompactSummary") for r in every)
            instants = sorted({datetime.fromisoformat(r["timestamp"]) for r in every})
            for since in (None, rng.choice(instants), rng.choice(instants)):
                extra = () if since is None else ("--since", since.isoformat())
                out = run("--harness", "claude", "--all", "--inflow", "--top", "1000", "--json", *extra)[1]
                got = {r["origin"]: (r["calls"], r["tokens"], r["reread"])
                       for r in json.loads(out).get("inflow", [])}
                self.assertEqual(got, self.expected(sessions, since), (seed, since))
        self.assertTrue(seen["copy"] > 40 and seen["compaction"] > 40, seen)

    def test_a_result_only_the_copy_holds_counts_once_for_the_maker(self):
        ask = {"type": "assistant", "sessionId": "a", "timestamp": "2026-10-01T10:00:00Z", "message": {
            "id": "m1", "model": "opus", "usage": {}, "content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}}
        answer = {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "z" * 400}]}}
        then = {"type": "assistant", "sessionId": "b", "message": {"id": "m2", "usage": {}, "content": []}}
        self.write("a", [ask])
        self.write("b", [ask, answer, then])
        self.write("c", [ask, answer])
        rows = json.loads(run("--harness", "claude", "--all", "--inflow", "--json")[1])["inflow"]
        self.assertEqual([("main", 1, 100, 100)], [(r["agent"], r["calls"], r["tokens"], r["reread"]) for r in rows])


class InflowWithoutCopiesTests(Fixture):
    """Records that miss an id or carry a broken usage: with nothing copied or compacted, every call
    of every transcript counts, as a plain walk over each one counts it."""

    USAGE = ({}, {"output_tokens": 1}, {"output_tokens": "5"}, {"output_tokens": None}, "broken", [1], None)

    def test_unrelated_results_never_merge_and_usage_is_not_needed(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)
        for seed in range(150):
            rng = random.Random(seed)
            for old in project.glob("*.jsonl"):
                old.unlink()
            expected: dict = {}
            for s in range(rng.randint(2, 4)):
                lines, waiting, begun, results = [], [], [], []
                for n in range(rng.randint(1, 5)):
                    kind = rng.choice(["mid", "requestId", "uuid", "none"])
                    key = None if kind == "none" else f"{kind}-{s}-{n}"
                    if key not in begun:
                        begun.append(key)
                    for block in range(rng.randint(1, 3)):
                        # the same short ids in every transcript, or none at all
                        tool = None if rng.random() < 0.15 else f"call_{n}_{block}"
                        msg = {"content": [{"type": "tool_use", "name": "Bash",
                                            "input": {"command": f"c{n}"}} | ({"id": tool} if tool else {})]}
                        usage = rng.choice(self.USAGE)
                        if usage is not None:
                            msg["usage"] = usage
                        rec = {"type": "assistant", "message": msg}
                        if kind == "mid":
                            msg["id"] = key
                        elif kind != "none":
                            rec[kind] = key
                        lines.append(rec)
                        waiting.append((tool, f"shell:c{n}"))
                        if rng.random() < 0.6:
                            tool, origin = waiting.pop()
                            size = rng.randint(1, 50)
                            lines.append({"type": "user", "message": {"content": [
                                {"type": "tool_result", "content": "z" * 4 * size}
                                | ({"tool_use_id": tool} if tool else {})]}})
                            results.append((origin, size, len(begun)))
                (project / f"s{s}.jsonl").write_text("\n".join(map(json.dumps, lines)) + "\n")
                for origin, size, at in results:
                    row = expected.setdefault(origin, [0, 0, 0])
                    row[0] += 1
                    row[1] += size
                    row[2] += size * (len(begun) - at)
            out = run("--harness", "claude", "--all", "--inflow", "--top", "1000", "--json")[1]
            got = {r["origin"]: [r["calls"], r["tokens"], r["reread"]] for r in json.loads(out).get("inflow", [])}
            self.assertEqual(got, expected, seed)

    def test_no_json_type_in_a_field_the_maker_is_read_from_stops_it(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)

        def session(name, field=None, value=None, listed=True):
            ask = {"type": "assistant", "message": {"id": f"ask-{name}", "content": [
                {"type": "tool_use", "id": "call_1", "name": "Bash", "input": {"command": name}}]
                if listed else "text"}}
            if field:
                (ask["message"] if field == "id" else ask)[field] = value
            return [ask, {"type": "user", "message": {"content": [
                        {"type": "tool_result", "tool_use_id": "call_1", "content": "z" * 400}]}},
                    {"type": "assistant", "message": {"id": f"next-{name}", "content": []}}]

        def write(name, *odd):
            (project / f"{name}.jsonl").write_text("\n".join(map(json.dumps, session(name, *odd))) + "\n")

        for field in ("id", "forkedFrom", "timestamp", "sessionId"):
            for value in (None, True, 0, 5, 1.5, "", "x", [], [1], {}, {"a": 1}):
                for listed in (True, False):
                    write("a", field, value, listed)
                    write("b")
                    code, out = run("--harness", "claude", "--all", "--inflow", "--json")
                    rows = {r["origin"]: (r["calls"], r["tokens"], r["reread"]) for r in json.loads(out)["inflow"]}
                    expected = {f"shell:{name}": (1, 100, 100) for name in ("ab" if listed else "b")}
                    self.assertEqual((code, rows), (0, expected), (field, value, listed))

    def test_requests_with_no_message_id_keep_their_results_apart(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)
        for name, size, identity in (("a", 400, {"uuid": "u1"}), ("b", 800, {"requestId": "r2"})):
            (project / f"{name}.jsonl").write_text("\n".join(map(json.dumps, [
                identity | {"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": "call_1", "name": "Bash", "input": {"command": "ls"}}]}},
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "call_1", "content": "z" * size}]}}])) + "\n")
        rows = json.loads(run("--harness", "claude", "--all", "--inflow", "--json")[1])["inflow"]
        self.assertEqual([(2, 300)], [(r["calls"], r["tokens"]) for r in rows])

    def test_a_streamed_request_with_a_text_usage_still_ranks_its_maker(self):
        def ask(output):
            return {"type": "assistant", "message": {"id": "m1", "usage": {"output_tokens": output}, "content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}}
        answer = {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "z" * 400}]}}
        project = self.projects / "-p"
        project.mkdir(parents=True)
        for name in ("a", "b"):
            (project / f"{name}.jsonl").write_text("\n".join(map(json.dumps, [ask(1), ask("5"), answer])) + "\n")
        rows = json.loads(run("--harness", "claude", "--all", "--inflow", "--json")[1])["inflow"]
        self.assertEqual([(1, 100)], [(r["calls"], r["tokens"]) for r in rows])


class OpenCodeTests(Fixture):
    def setUp(self):
        super().setUp()
        self.opencode()
        self.argv = ("--harness", "opencode", "--opencode-db", str(self.db), "--json")

    def test_scope_follows_the_root_session(self):
        data = json.loads(run(*self.argv, "--directory", REPO)[1])
        rows = {(r["role"], r["agent"]): r for r in data["rows"]}
        self.assertEqual(set(rows), {("main", "main"), ("subagent", "spec-runner")})
        self.assertEqual(rows[("main", "main")]["requests"], 5, "v2 steps, the compaction, the legacy row")
        self.assertEqual(rows[("main", "main")]["sessions"], 2)

    def test_reasoning_counts_as_output(self):
        data = json.loads(run(*self.argv, "--directory", REPO)[1])
        kid = next(r for r in data["rows"] if r["role"] == "subagent")
        self.assertEqual((kid["input"], kid["cacheRead"], kid["output"]), (9000, 0, 5))

    def test_input_is_the_miss(self):
        data = json.loads(run(*self.argv, "--directory", REPO)[1])
        cold = {g["gap"]: (g["cold"], g["coldTokens"]) for g in data["gaps"]}
        self.assertEqual(cold["30-60m"], (1, 7000))
        self.assertEqual(cold["<2m"][0], 0)

    def test_skill_listing_is_measured_for_opencode(self):
        data = json.loads(run(*self.argv, "--directory", REPO)[1])
        self.assertEqual(data["skillListing"], [{"harness": "opencode", "role": "subagent", "agent": "spec-runner",
                                                 "sessions": 1, "entriesMedian": 2, "charsMedian": 80,
                                                 "tokensEstimate": 20}])

    def test_content_never_reaches_the_output(self):
        self.assertNotIn("SECRET", run(*self.argv, "--all")[1])

    def test_a_directory_outside_the_scope_is_empty(self):
        code, out = run(*self.argv, "--directory", "/nowhere")
        self.assertNotEqual(code, 0)
        self.assertIn("se-no-usage", out)

    def test_unknown_schema_is_an_anomaly_not_a_crash(self):
        empty = self.root / "empty.db"
        sqlite3.connect(empty).close()
        self.claude()
        code, out = run("--opencode-db", str(empty), "--all", "--json")
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertIn("no OpenCode session tables", data["anomalies"][0]["message"])


class MirrorTests(Fixture):
    """OpenCode running through the Claude harness writes each request into both stores."""

    def setUp(self):
        super().setUp()
        steps = [(0, 6000, 0, 0), (1, 100, 6000, 0), (2, 7000, 0, 2000), (3, 50, 9000, 0)]
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);""")
        db.execute("INSERT INTO session_v2 VALUES ('ses_a', NULL, 'build', ?)", (REPO,))
        records = []
        for n, (minute, inp, read, write) in enumerate(steps):
            db.execute("INSERT INTO session_message VALUES (?, 'ses_a', 'assistant', ?, ?)", (
                f"m{n}", n, json.dumps({"time": {"created": START + minute * MINUTE}, "model": {"id": "opus"},
                                         "tokens": {"input": inp, "output": 5, "reasoning": 0,
                                                    "cache": {"read": read, "write": write}}})))
            # the Claude copy lands two seconds later, with the same token counts
            at = datetime.fromtimestamp((START + minute * MINUTE) / 1000 + 2, timezone.utc)
            records.append(assistant(f"c{n}", at.isoformat().replace("+00:00", "Z"), inp=inp, read=read,
                                     write=write, out=5, ttl1h=0))
        db.commit()
        db.close()
        project = self.projects / "-p"
        project.mkdir(parents=True)
        (project / "mirror.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")
        # a Claude session no OpenCode session produced
        at = datetime.fromtimestamp(START / 1000 + 5000, timezone.utc).isoformat().replace("+00:00", "Z")
        (project / "native.jsonl").write_text(json.dumps(assistant("n0", at, inp=8000, out=3)) + "\n")
        self.argv = ("--opencode-db", str(self.db), "--all", "--json")

    def test_the_claude_mirror_of_an_opencode_session_is_counted_once(self):
        data = json.loads(run(*self.argv)[1])
        counts = {r["harness"]: r["requests"] for r in data["rows"]}
        self.assertEqual(counts, {"claude": 1, "opencode": 4}, "only the native Claude session stays")
        self.assertEqual(data["dedup"], {"sessions": 1, "requests": 4})

    def test_a_claude_session_with_no_counterpart_is_kept(self):
        data = json.loads(run("--harness", "claude", *self.argv[:2], *self.argv[2:])[1])
        self.assertEqual(sum(r["requests"] for r in data["rows"]), 5)
        self.assertEqual(data["dedup"], {"sessions": 0, "requests": 0})


class EquivalentCostTests(Fixture):
    """`input + 0.1 x read + 1.25 x write`, per origin row and per spec."""

    def setUp(self):
        super().setUp()
        project = self.projects / "-p"
        sub = project / "s1" / "subagents"
        sub.mkdir(parents=True)
        prompt = {"type": "user", "timestamp": "2026-10-01T09:59:00Z",
                  "message": {"content": [{"type": "text", "text": "Spec: 637. Worktree: none."}]}}
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in [
            prompt,
            assistant("m1", "2026-10-01T10:00:00Z", inp=100, read=1000, write=2000),
            assistant("m2", "2026-10-01T10:01:00Z", inp=50, read=3000, write=0)]) + "\n")
        (sub / "agent-a.jsonl").write_text(json.dumps(
            assistant("s1", "2026-10-01T10:00:30Z", model="sonnet", inp=10, write=400)) + "\n")
        (sub / "agent-a.meta.json").write_text('{"agentType":"quenching-specs:verifier"}')
        branch = assistant("b1", "2026-10-01T11:00:00Z", inp=20, read=100, write=0)
        branch["gitBranch"] = "plan/640-referencias"
        (project / "s2.jsonl").write_text(json.dumps(branch) + "\n")
        (project / "s3.jsonl").write_text(json.dumps(assistant("n1", "2026-10-01T12:00:00Z", inp=1)) + "\n")
        self.data = json.loads(run("--harness", "claude", "--all", "--json")[1])

    def test_each_row_carries_its_equivalent_tokens(self):
        rows = {(r["role"], r["agent"]): r for r in self.data["rows"]}
        self.assertEqual(rows[("subagent", "verifier")]["equivalent"], 10 + 500)
        main = rows[("main", "main")]
        self.assertEqual(main["equivalent"], round(171 + 0.1 * 4100 + 1.25 * 2000))

    def test_a_spec_collects_its_sessions_and_its_subagents(self):
        by = {s["spec"]: s for s in self.data["bySpec"]}
        self.assertEqual(set(by), {"637", "640"}, "a session naming no spec belongs to none")
        self.assertEqual((by["637"]["sessions"], by["637"]["requests"]), (2, 3))
        self.assertEqual(by["637"]["equivalent"], round(160 + 0.1 * 4000 + 1.25 * 2400))
        self.assertEqual(by["640"]["equivalent"], round(20 + 0.1 * 100))

    def test_opencode_takes_the_spec_from_the_first_prompt_and_children_inherit_it(self):
        self.opencode()
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_message SET data = ? WHERE id = 'u'", (
            json.dumps({"text": "Spec: 641. Worktree: none."}),))
        db.commit()
        db.close()
        data = json.loads(run("--harness", "opencode", "--opencode-db", str(self.db), "--all", "--json")[1])
        by = {s["spec"]: s for s in data["bySpec"]}
        self.assertEqual(set(by), {"641"})
        self.assertEqual(by["641"]["sessions"], 2, "the root and its subagent")


class WriteSplitTests(Fixture):
    """A cache write is new content or a rewrite, and the prefix is the session's first write."""

    def test_new_content_and_the_two_causes_of_a_rewrite(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in [
            assistant("m1", "2026-10-01T10:00:00Z", write=10000),
            assistant("m2", "2026-10-01T10:01:00Z", read=10000, write=500),
            assistant("m3", "2026-10-01T10:12:00Z", write=10700),
            assistant("m4", "2026-10-01T10:13:00Z", read=6000, write=5000)]) + "\n")
        row = json.loads(run("--harness", "claude", "--all", "--json")[1])["rows"][0]
        self.assertEqual((row["writeNew"], row["writeRewriteExpired"], row["writeRewritePrefix"]),
                         (10000 + 500 + 200 + 300, 10500, 4700))
        self.assertEqual(row["writeNew"] + row["writeRewriteExpired"] + row["writeRewritePrefix"],
                         row["cacheWrite"], "the split loses no token")
        self.assertEqual(row["prefixMedian"], 10000)

    def test_a_session_that_never_wrote_has_its_first_input_as_prefix(self):
        self.opencode()
        data = json.loads(run("--harness", "opencode", "--opencode-db", str(self.db), "--directory", REPO,
                              "--json")[1])
        kid = next(r for r in data["rows"] if r["role"] == "subagent")
        self.assertEqual((kid["prefixMedian"], kid["writeNew"]), (9000, 0))


class SourcesTests(Fixture):
    def test_a_missing_store_does_not_hide_the_other(self):
        self.claude()
        data = json.loads(run("--opencode-db", str(self.root / "absent.db"), "--all", "--json")[1])
        self.assertIn("no OpenCode database", data["unavailable"]["opencode"])
        self.assertTrue(data["rows"])

    def test_models_never_sum(self):
        self.claude()
        self.opencode()
        data = json.loads(run("--opencode-db", str(self.db), "--all", "--json")[1])
        self.assertEqual({r["model"] for r in data["rows"]}, {"opus", "sonnet", "deepseek"})
        self.assertNotIn("total", data)

    def test_bad_since_is_refused(self):
        self.assertIn("se-bad-since", run("--since", "ontem", "--json")[1])

    def test_boundary_needs_a_real_sample(self):
        from quenching.session.commands.cache import Req, summarize
        from datetime import datetime, timedelta, timezone
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def req(minute, inp, read):
            return Req("h", "s", "main", "main", "m", base + timedelta(minutes=minute), inp, read, 0, 0, 0, 1)
        few = summarize([req(0, 9000, 0), req(7, 9000, 0)])[2]
        self.assertEqual(few[0]["coldFromGap"], None)
        many = [req(n * 7, 9000, 0) for n in range(11)]
        self.assertEqual(summarize(many)[2][0]["coldFromGap"], "5-10m")


class HostAndTtlTests(Fixture):
    def setUp(self):
        super().setUp()
        self.project = self.projects / "-p"
        self.sub = self.project / "s1" / "subagents"
        self.sub.mkdir(parents=True)

    def write(self, path, records):
        path.write_text("\n".join(json.dumps(r) for r in records) + "\n")

    def rows(self):
        return json.loads(run("--harness", "claude", "--all", "--json")[1])["rows"]

    def test_host_comes_from_the_entrypoint_and_subagent_without_meta_is_unknown(self):
        first = assistant("m1", "2026-10-01T10:00:00Z", write=6000)
        first["entrypoint"] = "claude-desktop"
        self.write(self.project / "s1.jsonl", [first])
        self.write(self.sub / "agent-a.jsonl", [assistant("s1", "2026-10-01T10:00:00Z", write=6000)])
        rows = {r["role"]: r for r in self.rows()}
        self.assertEqual(rows["main"]["host"], "claude-desktop")
        self.assertEqual((rows["subagent"]["agent"], rows["subagent"]["host"]), ("unknown", ""))

    def test_a_repeated_message_id_counts_once_and_a_missing_split_is_not_a_crash(self):
        bare_usage = {"type": "assistant", "timestamp": "2026-10-01T10:00:00Z", "message": {
            "id": "m1", "model": "opus", "usage": {"input_tokens": 1, "cache_creation_input_tokens": 500,
                                                   "output_tokens": 1}}}
        grown = json.loads(json.dumps(bare_usage))
        grown["message"]["usage"]["output_tokens"] = 9
        self.write(self.project / "s1.jsonl", [bare_usage, grown])
        row = self.rows()[0]
        self.assertEqual((row["requests"], row["cacheWrite"], row["write5m"], row["write1h"]), (1, 500, 0, 0))
        self.assertEqual(row["ttl"]["writeNow"], row["ttl"]["writeAll5m"], "an unsplit write prices at 5 minutes")

    def test_the_other_ttl_is_priced_and_the_pauses_are_counted(self):
        self.write(self.project / "s1.jsonl", [
            assistant("a", "2026-10-01T10:00:00Z", write=10000, ttl1h=10000),
            assistant("b", "2026-10-01T10:20:00Z", read=10000, write=100, ttl1h=100)])
        row = self.rows()[0]
        self.assertEqual(row["ttl"]["writeNow"], row["ttl"]["writeAll1h"])
        self.assertGreater(row["ttl"]["writeAll1h"], row["ttl"]["writeAll5m"])
        self.assertEqual((row["readAfterGap5m"], row["missedAfterGap5to60"]), (10000, 100))


class InflowTests(Fixture):
    def claude(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)
        ref = "x" * 8000

        def call(mid, tool_id, name, args):
            return {"type": "assistant", "message": {"id": mid, "model": "opus", "usage": {},
                                                     "content": [{"type": "tool_use", "id": tool_id,
                                                                  "name": name, "input": args}]}}

        def result(tool_id, text):
            return {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": tool_id, "content": text}]}}
        records = [call("m1", "t1", "Read", {"file_path": "C:\\r\\quenching\\references\\execute.md"}),
                   result("t1", ref),
                   call("m2", "t2", "Bash", {"command": "cq components read refs/questions.md --sections x"}),
                   result("t2", [{"type": "text", "text": "y" * 400}]),
                   call("m3", "t3", "Bash", {"command": "ls"}), result("t3", "ok"),
                   call("m4", "t4", "Bash", {"command": "ls"})]
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")

    def test_origin_size_and_reread_for_claude(self):
        self.claude()
        data = json.loads(run("--harness", "claude", "--all", "--inflow", "--json")[1])
        top = {r["origin"]: r for r in data["inflow"]}
        execute = top["references/execute.md"]
        self.assertEqual((execute["kind"], execute["tokens"], execute["reread"]), ("reference", 2000, 2000 * 3))
        sections = top["references/questions.md"] if "references/questions.md" in top else top["refs/questions.md"]
        self.assertEqual((sections["kind"], sections["tokens"], sections["reread"]), ("cq-read-sections", 100, 200))
        self.assertEqual(data["inflow"][0]["origin"], "references/execute.md", "ranked by what was re-read")

    def test_since_counts_claude_records_from_that_instant(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)

        def pair(mid, asked, answered, command, size):
            return [{"type": "assistant", "timestamp": asked, "message": {"id": mid, "model": "opus", "usage": {},
                     "content": [{"type": "tool_use", "id": "t" + mid, "name": "Bash", "input": {"command": command}}]}},
                    {"type": "user", "timestamp": answered, "message": {"content": [
                        {"type": "tool_result", "tool_use_id": "t" + mid, "content": "z" * size}]}}]
        old, new = "2026-10-01T10:00:00Z", "2026-10-02T10:00:00Z"
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in
            pair("m1", old, old, "git log", 4000) + pair("m2", old, new, "rg x", 800)
            + pair("m3", new, new, "ls", 400) + pair("m4", None, None, "make", 4000)
            + pair("m5", new, new, "pwd", 40)) + "\n")

        def rows(*extra):
            code, out = run("--harness", "claude", "--all", "--inflow", "--json", *extra)
            data = json.loads(out)
            return code, {r["origin"]: (r["tokens"], r["reread"]) for r in data["inflow"]}, data["anomalies"]
        code, windowed, anomalies = rows("--since", "2026-10-02T00:00:00Z")
        self.assertEqual(set(windowed), {"shell:rg", "shell:ls", "shell:pwd"})
        self.assertEqual(windowed["shell:ls"], (100, 200), "as without --since")
        self.assertEqual(windowed["shell:rg"], (200, 600), "asked before the instant, answered after it")
        self.assertEqual((code, [a["line"] for a in anomalies]), (1, [7, 8]))
        code, whole, anomalies = rows()
        self.assertEqual((code, anomalies, len(whole)), (0, [], 5))
        self.assertEqual(whole["shell:ls"], (100, 200))

    def test_since_does_not_split_a_streaming_request(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)

        def use(at, mid, tool_id=None, command=None):
            content = [{"type": "tool_use", "id": tool_id, "name": "Bash", "input": {"command": command}}] \
                if tool_id else [{"type": "text", "text": "ok"}]
            return {"type": "assistant", "timestamp": f"2026-10-01T{at}Z",
                    "message": {"id": mid, "model": "opus", "usage": {}, "content": content}}

        def result(at, tool_id):
            return {"type": "user", "timestamp": f"2026-10-01T{at}Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": tool_id, "content": "z" * 400}]}}
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in [
            use("10:00:00", "m1", "a", "ls"), result("10:02:00", "a"), use("10:03:00", "m1", "b", "rg x"),
            result("10:04:00", "b"), use("10:05:00", "m2")]) + "\n")
        for extra in ((), ("--since", "2026-10-01T10:01:00Z")):
            data = json.loads(run("--harness", "claude", "--all", "--inflow", "--json", *extra)[1])
            self.assertEqual({r["origin"]: r["reread"] for r in data["inflow"]},
                             {"shell:ls": 100, "shell:rg": 100}, extra)

    def test_since_never_changes_the_reread_of_a_result_in_the_window(self):
        from quenching.session.commands.inflow import claude_file
        path = self.root / "s.jsonl"

        def at(second):
            return None if second is None else datetime.fromtimestamp(START / 1000 + second, timezone.utc)

        for seed in range(150):
            rng = random.Random(seed)
            records, waiting, clock = [], [], 0
            for n in range(rng.randint(1, 6)):
                for block in range(rng.randint(1, 3)):     # one record per block, as a streamed message is
                    tool_id = f"c{n}_{block}"
                    records.append(("request", f"m{n}", tool_id))
                    waiting.append(tool_id)
                    while waiting and rng.random() < 0.4:
                        records.append(("result", waiting.pop(rng.randrange(len(waiting))), None))
            rng.shuffle(waiting)
            records += [("result", tool_id, None) for tool_id in waiting]
            times, lines = [], []
            for kind, key, tool_id in records:
                clock += rng.randint(0, 2)
                second = rng.choice([clock] * 8 + [None, max(0, clock - 3)])
                times.append(second)
                stamp = {} if second is None else {"timestamp": at(second).isoformat()}
                if kind == "request":
                    lines.append({"type": "assistant", **stamp, "message": {"id": key, "content": [
                        {"type": "tool_use", "id": tool_id, "name": tool_id, "input": {}}]}})
                else:
                    lines.append({"type": "user", **stamp, "message": {"content": [
                        {"type": "tool_result", "tool_use_id": key, "content": "z" * 40}]}})
            path.write_text("\n".join(json.dumps(r) for r in lines) + "\n")

            first: dict = {}    # request id -> index of its first record
            for i, (kind, key, _) in enumerate(records):
                if kind == "request":
                    first.setdefault(key, i)
            direct = {key: sum(1 for j in first.values() if j > i)
                      for i, (kind, key, _) in enumerate(records) if kind == "result"}
            answered = {key: times[i] for i, (kind, key, _) in enumerate(records) if kind == "result"}

            for since in [None, *range(clock + 2)]:
                anomalies: list = []
                calls, steps = claude_file(path, anomalies, at(since))

                def inside(second):
                    return since is None or (second is not None and second >= since)
                self.assertEqual({origin[1]: steps - position for origin, _, position in calls},
                                 {key: count for key, count in direct.items() if inside(answered[key])},
                                 (seed, since))
                self.assertEqual(steps, sum(inside(times[i]) for i in first.values()), (seed, since))
                undated = [] if since is None else sorted(
                    i + 1 for i, (kind, key, _) in enumerate(records)
                    if times[i] is None and (kind == "result" or first[key] == i))
                self.assertEqual([a["line"] for a in anomalies], undated, (seed, since))

    def test_a_compaction_ends_the_rereading(self):
        project = self.projects / "-p"
        project.mkdir(parents=True)

        def use(mid, tool_id=None):
            content = [{"type": "tool_use", "id": tool_id, "name": "Bash", "input": {"command": tool_id}}] \
                if tool_id else []
            return {"type": "assistant", "message": {"id": mid, "content": content}}

        def result(tool_id):
            return {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": tool_id, "content": "z" * 400}]}}
        summary = {"type": "user", "isCompactSummary": True, "message": {"content": "summary"}}
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in [
            use("m1", "ls"), result("ls"), use("m2"), use("m3", "rg"), summary, result("rg"),
            use("m4"), use("m5")]) + "\n")
        data = json.loads(run("--harness", "claude", "--all", "--inflow", "--json")[1])
        self.assertEqual({r["origin"]: r["reread"] for r in data["inflow"]},
                         {"shell:ls": 200, "shell:rg": 200}, "the result that arrived after it stays in context")

    def test_an_opencode_compaction_ends_the_rereading(self):
        self.opencode_db()
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_message SET seq = seq * 10")
        db.execute("INSERT INTO session_message VALUES ('c', 'root', 'compaction', 5, '{}')")
        db.commit()
        db.close()
        for extra in ((), ("--since", "2026-01-01T00:00:00Z")):
            data = json.loads(run("--harness", "opencode", "--opencode-db", str(self.db), "--all",
                                  "--inflow", "--json", *extra)[1])
            self.assertEqual((data["inflow"][0]["tokens"], data["inflow"][0]["reread"]), (500, 0), extra)

    def test_content_never_reaches_the_output(self):
        self.claude()
        self.assertNotIn("xxxx", run("--harness", "claude", "--all", "--inflow")[1])

    def test_shell_output_is_split_by_command_family_and_agent(self):
        from quenching.session.commands.inflow import family
        self.assertEqual([family(c) for c in (
            "cd /r && git log --oneline | head", "FOO=1 python3 -m pytest -q", "python3 quenching/assets/bin/cq specs status 1",
            "/usr/bin/rg x", "ls", "")], ["git", "python3", "cq", "rg", "ls", "shell"])
        project = self.projects / "-p"
        sub = project / "s1" / "subagents"
        sub.mkdir(parents=True)

        def pair(mid, tool_id, command, size):
            return [{"type": "assistant", "message": {"id": mid, "model": "opus", "usage": {}, "content": [
                        {"type": "tool_use", "id": tool_id, "name": "Bash", "input": {"command": command}}]}},
                    {"type": "user", "message": {"content": [
                        {"type": "tool_result", "tool_use_id": tool_id, "content": "z" * size}]}}]
        (project / "s1.jsonl").write_text("\n".join(json.dumps(r) for r in pair("m1", "t1", "git status", 400)
                                                    + pair("m2", "t2", "git diff", 800)) + "\n")
        (sub / "agent-a.jsonl").write_text("\n".join(json.dumps(r) for r in pair("s1", "u1", "git log", 400)) + "\n")
        (sub / "agent-a.meta.json").write_text('{"agentType":"quenching-specs:verifier"}')
        data = json.loads(run("--harness", "claude", "--all", "--inflow", "--json")[1])
        rows = {(r["agent"], r["origin"]): r for r in data["inflow"]}
        self.assertEqual(set(rows), {("main", "shell:git"), ("verifier", "shell:git")})
        self.assertEqual((rows[("main", "shell:git")]["calls"], rows[("main", "shell:git")]["tokens"]), (2, 300))
        self.assertEqual(rows[("verifier", "shell:git")]["tokens"], 100)

    def test_opencode_tool_entries_are_read(self):
        self.opencode_db()
        data = json.loads(run("--harness", "opencode", "--opencode-db", str(self.db), "--all",
                              "--inflow", "--json")[1])
        row = data["inflow"][0]
        self.assertEqual((row["harness"], row["kind"], row["origin"], row["tokens"], row["reread"]),
                         ("opencode", "reference", "references/develop.md", 500, 500))

    def opencode_db(self):
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);""")
        db.execute("INSERT INTO session_v2 VALUES ('root', NULL, 'build', '/repo')")
        tool = {"type": "tool", "name": "read", "state": {"status": "completed",
                "input": {"path": "/r/references/develop.md"}, "content": [{"type": "text", "text": "z" * 2000}]}}
        for n, content in enumerate([[tool], []]):
            db.execute("INSERT INTO session_message VALUES (?, 'root', 'assistant', ?, ?)", (
                f"m{n}", n, json.dumps({"time": {"created": START + n}, "content": content})))
        db.commit()
        db.close()


class SeveralRepositoriesTests(Fixture):
    """Spec 3141: limiting the reads to a directory's sessions changes no answer. Every expected value
    was captured from the reader that read the whole store."""

    def setUp(self):
        super().setUp()
        several_repositories(self.db)
        self.argv = ("--harness", "opencode", "--opencode-db", str(self.db), "--directory", REPO, "--json")

    def answer(self, *extra):
        code, out = run(*self.argv, *extra)
        data = json.loads(out)
        self.assertEqual((code, data.pop("scope")), (0, REPO))
        return data

    def test_the_cache_answer_of_a_directory(self):
        def row(role, agent, sessions, requests, inp, read, output, gap, missed, equivalent, hit, first,
                peak, prefix):
            return {"harness": "opencode", "host": "opencode", "model": "deepseek", "role": role, "agent": agent,
                    "sessions": sessions, "requests": requests, "input": inp, "cacheRead": read, "cacheWrite": 0,
                    "write5m": 0, "write1h": 0, "output": output, "readAfterGap5m": gap,
                    "missedAfterGap5to60": missed, "writeNew": 0, "writeRewriteExpired": 0,
                    "writeRewritePrefix": 0, "equivalent": equivalent, "hitRate": hit,
                    "ttl": {"writeNow": 0, "writeAll5m": 0, "writeAll1h": 0}, "firstRequestMedian": first,
                    "peakMedian": peak, "prefixMedian": prefix}

        def spec(spec, sessions, requests, inp, read, output, equivalent):
            return {"spec": spec, "sessions": sessions, "requests": requests, "input": inp, "cacheRead": read,
                    "cacheWrite": 0, "output": output, "equivalent": equivalent}

        def gap(label, tokens):
            return {"harness": "opencode", "model": "deepseek", "role": "main", "gap": label, "requests": 1,
                    "cold": 1, "coldTokens": tokens, "coldRate": 1.0}

        data = self.answer()
        self.assertEqual(data.pop("sources"), {"opencode": str(self.db)})
        self.assertEqual(data, {
            "ok": True, "unavailable": {}, "dedup": {"sessions": 0, "requests": 0}, "anomalies": [],
            "rows": [row("main", "main", 2, 5, 23050, 1700, 13, 1500, 13000, 23220, 0.0687, 5100, 7250, 5000),
                     row("subagent", "explore", 1, 1, 7000, 400, 3, 0, 0, 7040, 0.0541, 7400, 7400, 7000),
                     row("subagent", "spec-runner", 1, 2, 9500, 800, 6, 0, 0, 9580, 0.0777, 9100, 9100, 9000)],
            "gaps": [gap("10-30m", 6000), gap("30-60m", 7000)],
            "boundaries": [{"harness": "opencode", "model": "deepseek", "role": "main", "coldFromGap": None}],
            "skillListing": [{"harness": "opencode", "role": "subagent", "agent": "spec-runner", "sessions": 1,
                              "entriesMedian": 1, "charsMedian": 40, "tokensEstimate": 10}],
            "bySpec": [spec("641", 2, 4, 22500, 1400, 12, 22640), spec("700", 1, 1, 7000, 400, 3, 7040)]})

    def test_the_inflow_answer_of_a_directory(self):
        def row(agent, sid, calls, tokens, reread):
            return {"harness": "opencode", "agent": agent, "kind": "reference",
                    "origin": f"references/{sid}.md", "calls": calls, "tokens": tokens, "reread": reread}

        self.assertEqual(self.answer("--inflow"), {
            "ok": True, "unit": "tokens, characters / 4", "unavailable": {}, "anomalies": [],
            "inflow": [row("main", "ses_deep", 2, 1300, 300), row("spec-runner", "ses_kid", 2, 1000, 200),
                       row("main", "ses_root", 2, 800, 100), row("explore", "ses_stray", 1, 500, 0)]})

    def reads(self, *argv):
        """The sessions each limited query asked for, and the ones attribution was given."""
        with mock.patch.object(spec_sessions, "scoped", wraps=spec_sessions.scoped) as limit, \
                mock.patch.object(spec_sessions, "opencode_specs", wraps=spec_sessions.opencode_specs) as specs:
            self.assertEqual(run("--harness", "opencode", "--opencode-db", str(self.db), "--json", *argv)[0], 0)
        return [c.args[1] for c in limit.call_args_list], [c.kwargs.get("only") for c in specs.call_args_list]

    def test_a_directory_reads_only_its_sessions_and_their_trees(self):
        here = {"ses_root", "ses_kid", "ses_deep", "ses_stray"}
        trees = here | {"ses_other"}
        limits, attributed = self.reads("--directory", REPO)
        self.assertEqual(attributed, [trees])
        self.assertIn(here, limits, "the request read")
        for sids in limits:
            self.assertLessEqual(sids, trees)
        self.assertEqual(self.reads("--directory", REPO, "--inflow"), ([here], []))

    def test_all_reads_the_whole_store(self):
        limits, attributed = self.reads("--all")
        self.assertEqual((set(limits), attributed), ({None}, [None]))
        self.assertEqual(self.reads("--all", "--inflow"), ([None], []))


if __name__ == "__main__":
    unittest.main()
