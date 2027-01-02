import _paths  # noqa: F401
import contextlib
import datetime
import io
import itertools
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"))

from quenching.mcp import catalog  # noqa: E402
from quenching.specs.backends.memory import MemoryBackend  # noqa: E402
from quenching.session import spec_sessions, transcript  # noqa: E402
from quenching.specs.commands import agent_time, cli  # noqa: E402
from quenching.specs.commands import effort as effort_command  # noqa: E402
from quenching.specs.parse.fields import drop_frontmatter_record, set_frontmatter_record  # noqa: E402
from quenching.specs.schema import canonical_headings  # noqa: E402

MINUTE = 60_000


def document(title: str) -> str:
    parts = ["---", f"title: {title}", "date: 2026-12-01", "outcome: done", "---", ""]
    for heading in canonical_headings():
        parts += [f"## {heading}", "", "- none — fixture", ""]
    return "\n".join(parts) + "\n"


class AgentTimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.repo, self.db = root / "repo", root / "opencode.db"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.backend = MemoryBackend()
        self.ids = []
        for name in ("built", "unbuilt"):
            self.backend.create_spec("archive", document(name))
            self.ids.append(str(max(self.backend.docs)))
        patches = [mock.patch.object(agent_time, "open_backend", return_value=(self.backend, None)),
                   mock.patch.dict(os.environ, {"QUENCHING_TRANSCRIPTS_ROOT": str(root / "projects")})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.store([(0, 10), (5, 15)])

    def store(self, spans, first=0):
        self.db.unlink(missing_ok=True)     # one call is one machine's whole store
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT, project_id TEXT, title TEXT);
            CREATE TABLE session_message (session_id TEXT, type TEXT, seq INT, data TEXT);""")
        for n, (start, end) in enumerate(spans, first):
            db.execute("INSERT INTO session_v2 VALUES (?, NULL, 'build', ?, 'p', ?)",
                       (f"s{n}", str(self.repo), f"Build spec {self.ids[0]}"))
            db.execute("INSERT INTO session_message VALUES (?, 'assistant', 1, ?)", (f"s{n}", json.dumps(
                {"time": {"created": 1 + start * MINUTE, "completed": 1 + end * MINUTE}})))
        db.commit()
        db.close()

    def run_verb(self, *argv):
        parser, _ = cli.build_parser()
        args = parser.parse_args(["agent-time", *argv, "--opencode-db", str(self.db), "--json"])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = agent_time.cmd_agent_time(args, str(self.repo), agent_time.Emitter())
        return code, json.loads(buffer.getvalue())

    def stored(self, sid):
        return self.backend.read_specs([sid])[sid]["frontmatter"].get("agentTime")

    def test_parallel_sessions_make_total_larger_than_elapsed(self):
        code, got = self.run_verb("--all", "--write")
        self.assertEqual((code, got["written"]), (0, 1), got)
        self.assertEqual(got["unmeasured"], {"no-session": [self.ids[1]]})
        rec = self.stored(self.ids[0])
        self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"], rec["runtime"], rec["scope"]),
                         ("20.0", "15.0", "2", "opencode", "build"))
        self.assertIsNone(self.stored(self.ids[1]))

    def test_one_spec_reads_no_opencode_tree_last_written_before_its_date(self):
        db = sqlite3.connect(self.db)
        db.execute("ALTER TABLE session_v2 ADD COLUMN time_updated INTEGER")
        before = int((agent_time.cutoff("2026-12-01") - 60) * 1000)
        db.execute("UPDATE session_v2 SET time_updated = iif(id = 's0', ?, ?)", (before, before + 2 * MINUTE))
        db.commit()
        db.close()
        code, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((0, 1), (code, got["written"]), got)
        self.assertEqual("1", self.stored(self.ids[0])["sessions"])

    def jobs(self, *jobs, at=0):
        """`(session, shell id, start, end or None)` in minutes, added to the stored sessions."""
        db = sqlite3.connect(self.db)
        for session, shell, start, end in jobs:
            db.execute("INSERT INTO session_message VALUES (?, 'assistant', 2, ?)", (session, json.dumps(
                {"content": [{"type": "tool", "name": "shell", "time": {"ran": 1 + start * MINUTE},
                              "state": {"metadata": {"shellID": shell, "status": "running"}}}]})))
            if end is not None:
                db.execute("INSERT INTO session_message VALUES (?, 'synthetic', 3, ?)", (session, json.dumps(
                    {"metadata": {"source": "shell", "shellID": shell}, "time": {"created": 1 + end * MINUTE}})))
        db.commit()
        db.close()

    def test_background_time_counts_once_outside_the_active_time(self):
        self.jobs(("s0", "a", 5, 30), ("s1", "b", 20, 40))
        _, got = self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual((rec["total"], rec["elapsed"], rec["background"]), ("20.0", "15.0", "25.0"), got)
        self.assertNotIn("backgroundOpen", rec)
        self.assertEqual(got["measured"][0]["background"], 25.0)

    def test_an_open_job_is_counted_never_a_zero_and_its_result_is_added_later(self):
        self.jobs(("s0", "a", 5, None))
        self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual(rec["backgroundOpen"], "1")
        self.assertNotIn("background", rec)
        self.store([(0, 10), (5, 15)])
        self.jobs(("s0", "a", 5, 25))
        self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual(rec["background"], "10.0")
        self.assertNotIn("backgroundOpen", rec)

    def test_a_record_from_before_gains_the_background_fields_without_moving_its_numbers(self):
        self.run_verb(self.ids[0], "--write")
        info = self.backend.read_specs([self.ids[0]])[self.ids[0]]
        old = {k: v for k, v in self.stored(self.ids[0]).items() if not k.startswith("background")}
        self.backend.write_spec(info, set_frontmatter_record(
            drop_frontmatter_record(info["text"], "agentTime"), "agentTime", old))
        self.run_verb(self.ids[0], "--write")
        self.assertNotIn("background", self.stored(self.ids[0]))
        self.jobs(("s0", "a", 5, 30))
        self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual({k: rec[k] for k in old}, old)
        self.assertEqual(rec["background"], "15.0")

    def test_active_time_that_comes_in_later_takes_its_overlap_out_of_the_background(self):
        self.jobs(("s0", "a", 5, 45))
        self.run_verb(self.ids[0], "--write")
        self.assertEqual(self.stored(self.ids[0])["background"], "30.0")
        self.store([(0, 10), (5, 15), (20, 30)])
        self.jobs(("s0", "a", 5, 45))
        self.run_verb(self.ids[0], "--write")
        self.assertEqual(self.stored(self.ids[0])["background"], "20.0")

    def test_a_second_run_changes_nothing(self):
        self.run_verb("--all", "--write")
        before = dict(self.backend.docs)
        for extra in ((), ("--replace",)):
            _, got = self.run_verb("--all", "--write", *extra)
            self.assertEqual((got["written"], [k["id"] for k in got["kept"]]), (0, [self.ids[0]]), got)
        self.assertEqual(before, self.backend.docs)

    def test_a_second_machine_adds_its_sessions_and_a_second_run_counts_nothing_twice(self):
        self.run_verb(self.ids[0], "--write")
        self.store([(100, 102)], first=2)
        for _ in range(2):
            self.run_verb(self.ids[0], "--write")
            rec = self.stored(self.ids[0])
            self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"]), ("22.0", "17.0", "3"))
        self.assertNotIn("s0", rec["bySession"])
        self.assertNotIn(str(self.repo), rec["bySession"])

    def test_a_plain_write_grows_a_session_and_only_replace_lowers_or_drops_it(self):
        self.run_verb(self.ids[0], "--write")
        self.store([(0, 12)])
        self.run_verb(self.ids[0], "--write")
        self.assertEqual(self.stored(self.ids[0])["total"], "22.0")
        for spans in ([(0, 3)], [(0, 0)]):
            self.store(spans)
            _, got = self.run_verb(self.ids[0], "--write")
            self.assertEqual((got["written"], got["kept"][0]["why"], got["kept"][0]["held"]),
                             (0, "session-read-shorter", 1), got)
            self.assertEqual(self.stored(self.ids[0])["total"], "22.0")
        self.store([(0, 3), (5, 15)])
        self.run_verb(self.ids[0], "--write", "--replace")
        self.assertEqual(self.stored(self.ids[0])["total"], "13.0")

    def test_a_session_another_record_holds_is_not_counted_again(self):
        self.run_verb(self.ids[0], "--write")
        held = self.stored(self.ids[0])
        self.old_record_of(self.ids[1], held)
        info = self.backend.read_specs([self.ids[0]])[self.ids[0]]
        self.backend.write_spec(info, drop_frontmatter_record(info["text"], "agentTime"))
        _, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((got["written"], got["unmeasured"], got["elsewhere"]),
                         (1, {"held-elsewhere": [self.ids[0]]},
                          [{"id": self.ids[0], "sessions": 2, "in": [self.ids[1]]}]), got)

    def planned_then_built(self):
        """s0, a child with no signal of its own, takes s1's spec (the second) and is counted in its
        record; then s0 claims the first."""
        self.titled(self.ids[1], "s1")
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_v2 SET parent_id = 's1', title = '' WHERE id = 's0'")
        db.commit()
        db.close()
        self.run_verb(self.ids[1], "--write")
        self.assertEqual(self.stored(self.ids[1])["sessions"], "2")
        self.claim("s0", self.ids[0])

    def titled(self, spec, *sids):
        db = sqlite3.connect(self.db)
        for sid in sids:
            db.execute("UPDATE session_v2 SET title = ? WHERE id = ?", (f"Build spec {spec}", sid))
        db.commit()
        db.close()

    def claim(self, sid, spec):
        db = sqlite3.connect(self.db)
        db.execute("CREATE TABLE IF NOT EXISTS session_part (session_id TEXT, data TEXT)")
        db.execute("INSERT INTO session_part VALUES (?, ?)", (sid, json.dumps(
            {"type": "tool", "name": "quenching_specs_external",
             "state": {"status": "completed", "input": {"verb": "claim_acquire", "claim_id": spec}}})))
        db.commit()
        db.close()

    def test_direct_evidence_takes_a_session_back_from_another_record(self):
        self.planned_then_built()
        _, got = self.run_verb(self.ids[0])
        self.assertEqual((got["written"], self.stored(self.ids[1])["sessions"]), (0, "2"), got)
        _, got = self.run_verb(self.ids[0], "--write")
        built, planned = self.stored(self.ids[0]), self.stored(self.ids[1])
        self.assertEqual((got["written"], got["elsewhere"], got["moved"]),
                         (2, [], [{"from": self.ids[1], "to": self.ids[0], "sessions": 1,
                                  "was": "20.0", "total": 10.0}]), got)
        # s1 keeps the share it had: the minutes s0 covered are not counted to it.
        self.assertEqual((built["total"], built["elapsed"], planned["total"], planned["elapsed"]),
                         ("10.0", "10.0", "10.0", "5.0"))
        _, again = self.run_verb("--all", "--write")
        self.assertEqual((again["written"], again["moved"]), (0, []), again)

    def test_a_take_back_leaves_every_kept_entry_and_reads_no_new_clock(self):
        self.planned_then_built()
        kept = self.stored(self.ids[1])
        # The kept session s1 went on working, and no longer names the spec.
        self.store([(0, 10), (5, 45)])
        self.titled(self.ids[1], "s0")
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_v2 SET title = '' WHERE id = 's1'")
        db.commit()
        db.close()
        self.claim("s0", self.ids[0])
        self.run_verb(self.ids[0], "--write")
        entry = next(e for e in kept["bySession"].split() if e.split(":")[2] == "300")
        self.assertEqual(self.stored(self.ids[1]),
                         {**kept, "total": "10.0", "elapsed": "5.0", "sessions": "1", "bySession": entry,
                          "backgroundBySession": f"{entry.split(':')[0]}:0:0"})

    def test_a_dry_run_lists_every_field_the_write_changes(self):
        for extra in ((), ("--all",)):
            with self.subTest(extra):
                self.setUp()
                self.planned_then_built()
                target = extra or (self.ids[0],)
                before = {sid: self.stored(sid) or {} for sid in self.ids}
                _, dry = self.run_verb(*target)
                _, done = self.run_verb(*target, "--write")
                after = {sid: self.stored(sid) or {} for sid in self.ids}
                diff = {sid: {k: {"was": before[sid].get(k), "now": after[sid].get(k)}
                              for k in {**before[sid], **after[sid]}
                              if before[sid].get(k) != after[sid].get(k)} for sid in self.ids}
                self.assertEqual(dry["changes"], done["changes"], dry)
                self.assertEqual({c["id"]: c["fields"] for c in dry["changes"]}, diff)
                self.assertEqual((done["written"], done["moved"]), (dry["written"] + 2, dry["moved"]))

    def test_the_text_of_a_dry_run_lists_the_fields_old_and_new(self):
        self.planned_then_built()
        parser, _ = cli.build_parser()
        args = parser.parse_args(["agent-time", self.ids[0], "--opencode-db", str(self.db)])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            agent_time.cmd_agent_time(args, str(self.repo), agent_time.Emitter())
        for line in ("agentTime.total: 20.0 -> 10.0", "agentTime.sessions: 2 -> 1",
                     "agentTime.total: - -> 10.0", "would write: 2;"):
            self.assertIn(line, buffer.getvalue())

    def test_a_later_measure_takes_from_the_holder_a_session_the_taker_already_holds(self):
        """A take-back whose holder write was refused and dropped: both records count s0."""
        self.planned_then_built()
        before = self.stored(self.ids[1])
        self.run_verb(self.ids[0], "--write")
        taker = self.stored(self.ids[0])
        self.old_record_of(self.ids[1], before)
        _, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((got["written"], [m["from"] for m in got["moved"]]), (1, [self.ids[1]]), got)
        self.assertEqual((self.stored(self.ids[0]), self.stored(self.ids[1])["sessions"]), (taker, "1"))

    def test_a_holder_measured_in_the_same_run_reports_what_it_had_stored(self):
        self.planned_then_built()
        self.store([(0, 10), (5, 15), (100, 102)])
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_v2 SET parent_id = 's1', title = '' WHERE id = 's0'")
        db.commit()
        db.close()
        self.titled(self.ids[1], "s1", "s2")
        self.claim("s0", self.ids[0])
        _, got = self.run_verb("--all", "--write")
        holder = next(m for m in got["measured"] if m["id"] == self.ids[1])
        self.assertEqual((holder["was"]["total"], holder["was"]["sessions"], holder["total"], holder["sessions"]),
                         ("20.0", "2", 12.0, 2), got)
        self.assertEqual(self.stored(self.ids[1])["total"], "12.0")
        self.assertEqual([(m["was"], m["total"]) for m in got["moved"]], [("20.0", 12.0)], got)
        fields = next(c["fields"] for c in got["changes"] if c["id"] == self.ids[1])
        self.assertEqual(fields["total"], {"was": "20.0", "now": "12.0"})

    def test_a_session_grown_outside_the_record_gets_no_more_elapsed_than_its_seconds(self):
        self.store([(0, 20)])
        self.run_verb(self.ids[0], "--write")
        self.store([(0, 50), (60, 61)])
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_v2 SET title = '' WHERE id = 's0'")
        db.commit()
        db.close()
        _, dry = self.run_verb(self.ids[0])
        _, done = self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"]), ("21.0", "21.0", "2"))
        self.assertEqual(dry["changes"], done["changes"])

    def test_a_take_back_sums_no_more_elapsed_than_the_kept_seconds(self):
        self.old_record_of(self.ids[0], {"total": "2.0", "elapsed": "6.0", "sessions": "2",
                                         "bySession": "a:60:300:o0 b:60:60:o0"})
        info = self.backend.read_specs([self.ids[0]])[self.ids[0]]
        _, rest = agent_time.give_up(info, info["text"], {"b"})
        self.assertEqual((rest["total"], rest["elapsed"]), (1.0, 1.0))

    def test_a_record_left_with_no_session_is_dropped(self):
        self.store([(0, 10)])
        self.titled(self.ids[1], "s0")
        self.run_verb(self.ids[1], "--write")
        self.claim("s0", self.ids[0])
        self.run_verb("--all", "--write")
        self.assertEqual((self.stored(self.ids[0])["total"], self.stored(self.ids[1])), ("10.0", None))

    def test_a_shorter_reading_leaves_the_session_where_it_is(self):
        self.planned_then_built()
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_message SET data = ? WHERE session_id = 's0'",
                   (json.dumps({"time": {"created": 1, "completed": 1 + 3 * MINUTE}}),))
        db.commit()
        db.close()
        _, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((got["written"], got["moved"], got["unmeasured"]),
                         (1, [], {"held-elsewhere": [self.ids[0]]}), got)

    def test_nothing_is_taken_when_the_taking_record_is_kept(self):
        self.planned_then_built()
        self.old_record_of(self.ids[0], {"total": "1.0", "sessions": "1"})
        _, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((got["written"], got["moved"], self.stored(self.ids[1])["sessions"]),
                         (0, [], "2"), got)
        self.assertEqual(got["elsewhere"], [{"id": self.ids[0], "sessions": 1, "in": [self.ids[1]]}])

    def test_a_claude_session_is_taken_back_by_its_own_call(self):
        self.db.unlink()
        path = self.repo.parent / "projects" / "p" / "c0.jsonl"
        path.parent.mkdir(parents=True)

        def line(second, **content):
            return json.dumps({"type": "assistant", "cwd": str(self.repo), "sessionId": "c0",
                               "timestamp": f"2026-12-01T10:{second:02}:00.000Z",
                               "message": {"role": "assistant", "id": f"m{second}", **content}})

        opening = json.dumps({"type": "user", "cwd": str(self.repo), "sessionId": "c0",
                              "timestamp": "2026-12-01T10:00:00.000Z",
                              "message": {"role": "user", "content": f"Spec: {self.ids[1]}"}})
        lines = [opening, line(5, content=[{"type": "text", "text": "plan"}])]
        path.write_text("\n".join(lines) + "\n")
        self.run_verb(self.ids[1], "--write")
        self.assertIsNotNone(self.stored(self.ids[1]))
        lines.append(line(10, content=[{"type": "tool_use", "id": "t", "name": "Bash", "input": {
            "command": f"cq specs claim acquire {self.ids[0]}"}}]))
        path.write_text("\n".join(lines) + "\n")
        _, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual(([m["from"] for m in got["moved"]], self.stored(self.ids[1])), ([self.ids[1]], None), got)
        self.assertIsNotNone(self.stored(self.ids[0]))

    def transcript(self, name, hour, written, spec=None, request=None):
        """A Claude Code transcript of one minute at `hour`, last written on `written`."""
        path = self.repo.parent / "projects" / "p" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        common = {"cwd": str(self.repo), "sessionId": name.partition("/")[0]}
        lines = [{**common, "type": "user", "timestamp": f"2026-12-01T{hour:02}:00:00.000Z",
                  "message": {"role": "user", "content": f"Spec: {spec}" if spec else "go on"}},
                 {**common, "type": "assistant", "timestamp": f"2026-12-01T{hour:02}:01:00.000Z",
                  "message": {"role": "assistant", "id": request or name, "model": "m", "content": [],
                              "usage": {"input_tokens": 5000, "output_tokens": 9}}}]
        path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        at = datetime.datetime.fromisoformat(f"{written}T12:00:00+00:00").timestamp()
        os.utime(path, (at, at))
        return path

    def old_and_mirrored(self):
        """An old session, a subagent older than the spec under a newer session, and a mirror."""
        spec = self.ids[0]
        old = self.transcript("old", 2, "2026-11-01")
        parent = self.transcript("live", 3, "2026-12-02", spec=spec)
        child = self.transcript("live/subagents/agent-a", 4, "2026-11-01")
        mirror = self.transcript("mirror", 5, "2026-12-02", spec=spec)
        db = sqlite3.connect(self.db)
        at = datetime.datetime.fromisoformat("2026-12-01T05:01:00+00:00").timestamp() * 1000
        db.execute("INSERT INTO session_message VALUES ('s0', 'assistant', 2, ?)", (json.dumps(
            {"model": {"id": "m"}, "time": {"created": at, "completed": at},
             "tokens": {"input": 5000, "output": 9, "cache": {"read": 0, "write": 0}}}),))
        db.commit()
        db.close()
        return old, parent, child, mirror

    def test_one_spec_skips_the_sessions_older_than_it_and_reads_the_same_numbers(self):
        old, parent, child, mirror = self.old_and_mirrored()
        opened = []
        read = pathlib.Path.open

        def spy(path, *args, **kwargs):
            opened.append(path)
            return read(path, *args, **kwargs)

        _, every = self.run_verb("--all")
        with mock.patch.object(agent_time.spec_sessions, "_READ", {}), \
                mock.patch.object(agent_time.spec_sessions, "claude_spec",
                                  wraps=agent_time.spec_sessions.claude_spec) as asked:
            _, one = self.run_verb(self.ids[0])
        self.assertEqual(one["measured"], [m for m in every["measured"] if m["id"] == self.ids[0]])
        judged = {call.args[0] for call in asked.call_args_list}
        self.assertIn(child, judged)
        self.assertNotIn(old, judged)
        with mock.patch.object(pathlib.Path, "open", spy):
            self.run_verb(self.ids[0])
        with mock.patch.object(agent_time.cache, "claude_timeline_requests",
                               wraps=agent_time.cache.claude_timeline_requests) as timed:
            self.run_verb(self.ids[0])
        self.assertEqual(sorted(call.args[0] for call in timed.call_args_list), sorted([parent, child, mirror]))
        # The parent and child under `live`, two OpenCode sessions; the mirror and the old one are out.
        self.assertEqual(one["measured"][0]["sessions"], 4, one)

    def test_only_the_asked_spec_is_timed_and_a_spec_with_no_date_reads_everything(self):
        other = self.transcript("other", 6, "2026-12-02", spec=self.ids[1])
        with mock.patch.object(agent_time.cache, "claude_timeline_requests",
                               wraps=agent_time.cache.claude_timeline_requests) as timed:
            self.run_verb(self.ids[0])
        self.assertNotIn(other, [call.args[0] for call in timed.call_args_list])
        self.assertEqual((agent_time.cutoff(None), agent_time.cutoff("soon")), (0, 0))
        self.assertEqual(agent_time.cutoff("2026-12-02"),
                         datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc).timestamp())

    def old_record_of(self, sid, record):
        info = self.backend.read_specs([sid])[sid]
        self.backend.write_spec(info, set_frontmatter_record(info["text"], "agentTime", record))

    def verifier(self, start, end, sid="v"):
        db = sqlite3.connect(self.db)
        db.execute("INSERT INTO session_v2 VALUES (?, NULL, 'quenching-spec-verifier', ?, 'p', ?)",
                   (sid, str(self.repo), "Verify"))
        db.execute("INSERT INTO session_message VALUES (?, 'assistant', 1, ?)", (sid, json.dumps(
            {"time": {"created": 1 + start * MINUTE, "completed": 1 + end * MINUTE}})))
        db.commit()
        db.close()

    def with_stored_verifier(self):
        """A record written when the verifier still counted: 0-10, 5-15 and a verifier 2-12."""
        self.verifier(2, 12)
        found = [("opencode", sid, [(a * 60, b * 60)], False, [])
                 for sid, a, b in (("s0", 0, 10), ("v", 2, 12), ("s1", 5, 15))]
        self.old_record_of(self.ids[0], agent_time.record(agent_time.entries(found)[0]))

    def test_a_stored_session_no_longer_read_still_covers_its_clock(self):
        self.with_stored_verifier()
        before = dict(self.backend.docs)
        _, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((got["written"], before), (0, self.backend.docs), got)

    def test_a_new_session_adds_only_the_clock_nobody_covered(self):
        self.with_stored_verifier()
        self.store([(0, 10), (5, 15), (11, 17)])
        self.verifier(2, 12)
        self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"]), ("36.0", "17.0", "4"))

    def test_a_malformed_row_is_skipped_and_counted(self):
        db = sqlite3.connect(self.db)
        db.execute("INSERT INTO session_message VALUES ('s0', 'assistant', 2, '{broken')")
        db.commit()
        db.close()
        code, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((code, got["written"], got["unavailable"], got["skipped"]), (0, 1, {}, 1), got)

    def test_two_copies_of_one_session_are_one_session(self):
        one = ("claude", "s", [(0, 600)], False, [(0, 600)])
        longer = ("claude", "s", [(0, 900)], False, [(0, 900)])
        for copies, total in (([one, one], 10.0), ([one, longer], 15.0)):
            rec = agent_time.record(agent_time.entries(copies)[0])
            self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"]), (total, total, 1))

    def old_record(self, body):
        info = self.backend.read_specs([self.ids[0]])[self.ids[0]]
        text = drop_frontmatter_record(info["text"], "agentTime")
        self.backend.write_spec(info, text.replace("outcome: done", f"outcome: done\nagentTime: {body}"))

    def test_a_record_without_detail_is_rewritten_when_reproduced_or_named(self):
        # Another machine's: as many sessions as this one holds, other numbers.
        self.old_record("{total: 90.0, elapsed: 90.0, sessions: 2, runtime: opencode}")
        for extra, why in (((), "no-detail"), (("--replace",), "not-reproduced")):
            _, got = self.run_verb(self.ids[0], "--write", *extra)
            row = got["kept"][0]
            self.assertEqual((got["written"], row["why"], row["total"], row["here"]["total"],
                              row["permissionWait"]), (0, why, "90.0", 20.0, "unknown"), got)
        _, got = self.run_verb(self.ids[0], "--write", "--overwrite", self.ids[0])
        self.assertEqual((got["written"], got["measured"][0]["was"]["total"]), (1, "90.0"), got)

    def test_replace_rewrites_a_record_this_machine_reproduces(self):
        self.old_record("{total: 20.0, elapsed: 15.0, sessions: 2, runtime: opencode}")
        _, got = self.run_verb(self.ids[0], "--write", "--replace")
        self.assertEqual(got["written"], 1, got)
        self.assertIn("bySession", self.stored(self.ids[0]))

    def test_two_disjoint_copies_of_one_session_add_up_under_one_key(self):
        copies = [("claude", "s", [span], False, [span]) for span in ((0, 600), (900, 1200))]
        rec = agent_time.record(agent_time.entries(copies)[0])
        self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"]), (15.0, 15.0, 1))

    def text(self, *argv):
        args = cli.build_parser()[0].parse_args(["agent-time", *argv, "--opencode-db", str(self.db)])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            agent_time.cmd_agent_time(args, str(self.repo), agent_time.Emitter())
        return buffer.getvalue()

    def test_every_reason_a_record_is_kept_has_its_text(self):
        sid, other = self.ids
        seen = set()

        def why(*argv, expect):
            _, got = self.run_verb(*argv)
            self.assertEqual(got["kept"][0]["why"], expect, got)
            if expect != "unchanged":
                self.assertIn(agent_time.KEPT[expect], self.text(*argv))
            seen.add(expect)

        self.run_verb(sid, "--write")
        why(sid, expect="unchanged")
        self.store([(0, 1), (5, 15)])
        why(sid, expect="session-read-shorter")
        info = self.backend.read_specs([other])[other]
        self.backend.write_spec(info, info["text"].replace(
            "outcome: done", "outcome: done\nagentTime: {total: 1.0, sessions: 1, bySession: junk}"))
        why(other, expect="unreadable-detail")
        self.old_record("{total: 90.0, elapsed: 90.0, sessions: 2, runtime: opencode}")
        why(sid, expect="no-detail")
        why(sid, "--replace", expect="not-reproduced")
        self.store([])
        why(sid, expect="no-session-here")
        why(sid, "--time-limit", "0.000001", expect="time-limit")
        self.db.write_bytes(b"not a database" * 100)
        why(sid, expect="unreadable-source")
        self.assertEqual(seen, set(agent_time.KEPT))

    def test_replace_says_what_it_lowered_or_removed(self):
        self.run_verb(self.ids[0], "--write")
        self.store([(0, 3), (5, 5)])
        self.assertIn("was 20.0 min total, 15.0 min elapsed, 2 session(s); lowered 1, removed 1",
                      self.text(self.ids[0], "--replace"))
        self.store([(0, 3), (5, 15)])
        _, got = self.run_verb(self.ids[0], "--replace")
        self.assertEqual((got["measured"][0]["was"]["lowered"], got["measured"][0]["was"]["removed"]), (1, 0))

    def test_overwrite_says_what_it_did_or_why_it_was_ignored(self):
        sid, other = self.ids
        _, got = self.run_verb("--all", "--overwrite", other)
        self.assertEqual(got["overwrite"], [{"id": other, "ignored": "no-record"}])
        self.run_verb(sid, "--write")
        self.assertIn("--overwrite ignored: " + agent_time.IGNORED["has-detail"],
                      self.text(sid, "--overwrite", sid))
        self.old_record("{total: 90.0, elapsed: 90.0, sessions: 9, runtime: opencode}")
        self.assertIn("would discard the stored numbers  (was 90.0 min total", self.text(sid, "--overwrite", sid))

    def test_the_mcp_tool_does_not_publish_overwrite(self):
        props = catalog.schema(catalog.resolve(catalog.CATALOG["specs_agent_time"]))["properties"]
        self.assertEqual(("replace" in props, "overwrite" in props), (True, False))

    def test_an_opencode_call_leaves_the_permission_wait_declared(self):
        self.run_verb(self.ids[0], "--write")
        self.assertEqual(self.stored(self.ids[0])["permissionWait"], "none")
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_message SET data = json_set(data, '$.content', json(?)) "
                   "WHERE session_id = 's0'", (json.dumps([{"type": "tool", "name": "shell", "time": {
                       "created": 1, "completed": MINUTE}}]),))
        db.commit()
        db.close()
        self.run_verb(self.ids[0], "--write")
        self.assertEqual(self.stored(self.ids[0])["permissionWait"], "not-discounted")

    def test_one_spec_stores_why_it_has_no_time_and_a_later_measure_replaces_it(self):
        _, got = self.run_verb(self.ids[0], "--write", "--time-limit", "0.000001")
        self.assertEqual((got["written"], self.stored(self.ids[0])["reason"]), (1, "time-limit"), got)
        _, got = self.run_verb(self.ids[0], "--write", "--time-limit", "0.000001")
        self.assertEqual(got["written"], 0, got)
        _, got = self.run_verb(self.ids[0], "--write")
        rec = self.stored(self.ids[0])
        self.assertEqual((got["written"], rec["total"], "reason" in rec), (1, "20.0", False), got)

    def test_a_reason_never_replaces_a_measure_and_all_stores_none(self):
        self.run_verb("--all", "--write")
        before = dict(self.backend.docs)
        self.store([])
        self.run_verb(self.ids[0], "--write")
        self.run_verb("--all", "--write")
        self.assertEqual(before, self.backend.docs)
        _, got = self.run_verb(self.ids[1], "--write")
        self.assertEqual((got["written"], self.stored(self.ids[1])["reason"]), (1, "no-session"), got)

    def test_coverage_counts_by_builder_and_month_and_lists_what_is_recoverable_here(self):
        for sid, owner in zip(self.ids, ("ana", "bia")):
            info = self.backend.read_specs([sid])[sid]
            text = info["text"].replace("outcome: done", f"outcome: done\nowner: {owner}\n"
                                        "reviewed: {date: 2026-12-02}")
            self.backend.write_spec(info, text)
        before = dict(self.backend.docs)
        code, got = self.run_verb("--coverage")
        self.assertEqual((code, got["recoverable"]), (0, [self.ids[0]]), got)
        self.assertEqual(got["coverage"], [
            {"builder": who, "month": "2026-12", "done": 1, "measured": 0} for who in ("ana", "bia")])
        self.assertEqual(before, self.backend.docs)
        self.run_verb(self.ids[0], "--write")
        self.run_verb(self.ids[1], "--write")
        _, got = self.run_verb("--coverage")
        self.assertEqual(got["recoverable"], [], got)
        self.assertEqual([(r["measured"], r.get("reasons")) for r in got["coverage"]],
                         [(1, None), (0, {"no-session": 1})])

    def test_coverage_says_what_it_could_not_read_and_takes_no_other_scope(self):
        code, got = self.run_verb("--coverage", "--time-limit", "0.000001")
        self.assertEqual((code, got["recoverable"]), (1, None), got)
        self.assertIn("time-limit", got["unavailable"])
        for extra in ((self.ids[0],), ("--write",)):
            code, got = self.run_verb("--coverage", *extra)
            self.assertEqual((code, got["code"]), (2, "sp-agent-time-scope"))

    def test_without_write_nothing_is_stamped(self):
        _, got = self.run_verb(self.ids[0])
        self.assertEqual((got["written"], got["measured"][0]["total"]), (0, 20.0))
        self.assertIsNone(self.stored(self.ids[0]))

    def test_an_unreadable_store_leaves_the_spec_unmeasured_with_the_reason(self):
        self.db.write_bytes(b"not a database" * 100)
        code, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((code, got["written"]), (1, 1), got)
        self.assertEqual(got["unmeasured"], {"unreadable-source": [self.ids[0]]})
        self.assertEqual(self.stored(self.ids[0])["reason"], "unreadable-source")

    def test_only_the_session_trees_of_the_repository_are_read(self):
        """A tree of another repository is left alone; a child launched elsewhere is still read."""
        db = sqlite3.connect(self.db)
        for sid, parent, where in (("other", None, "/elsewhere"), ("child", "s0", "/elsewhere")):
            db.execute("INSERT INTO session_v2 VALUES (?, ?, 'build', ?, 'q', '')", (sid, parent, where))
            db.execute("INSERT INTO session_message VALUES (?, 'user', 1, ?)",
                       (sid, json.dumps({"text": f"Spec: {self.ids[1]}"})))
        db.commit()
        db.close()
        read = []
        real = spec_sessions.opencode_specs

        def spy(db, tables, parents, root, only, **more):
            read.append(only)
            return real(db, tables, parents, root, only, **more)

        with mock.patch.object(spec_sessions, "opencode_specs", spy):
            _, got = self.run_verb(self.ids[0])
        self.assertEqual(read, [{"s0", "s1", "child"}])
        # The child works another spec, so its parent is a conductor: the scope keeps that.
        self.assertEqual((got["measured"][0]["total"], got["measured"][0]["sessions"]), (10.0, 1))

    def test_a_time_limit_reached_writes_nothing_and_says_so(self):
        code, got = self.run_verb(self.ids[0], "--write", "--time-limit", "0.000001")
        self.assertEqual((code, got["written"], got["measured"]), (1, 1, []), got)
        self.assertEqual(got["unmeasured"], {"time-limit": [self.ids[0]]})
        self.assertIn("not measured", got["unavailable"]["time-limit"])
        self.assertNotIn("total", self.stored(self.ids[0]))

    def test_the_time_limit_keeps_a_stored_record(self):
        self.run_verb(self.ids[0], "--write")
        before = dict(self.backend.docs)
        _, got = self.run_verb(self.ids[0], "--write", "--replace", "--time-limit", "0.000001")
        self.assertEqual([k["why"] for k in got["kept"]], ["time-limit"], got)
        self.assertEqual(before, self.backend.docs)

    def test_no_time_limit_measures(self):
        _, got = self.run_verb(self.ids[0], "--time-limit", "0")
        self.assertEqual(got["measured"][0]["total"], 20.0)

    def typed(self, session, *minutes, kind="user"):
        """Messages of the person in one session, at these minutes."""
        db = sqlite3.connect(self.db)
        for n, at in enumerate(minutes):
            db.execute("INSERT INTO session_message VALUES (?, ?, ?, ?)", (session, kind, 10 + n, json.dumps(
                {"text": "a private sentence", "time": {"created": 1 + at * MINUTE}})))
        db.commit()
        db.close()

    def human(self, sid):
        return self.backend.read_specs([sid])[sid]["frontmatter"].get("humanTime")

    def test_the_person_is_engaged_across_pauses_of_fifteen_minutes_at_most(self):
        self.typed("s0", 0, 5, 45, 60)      # 5 min, a 40 min pause, 15 min
        self.typed("s1", 100)               # one lone message is no time
        _, got = self.run_verb(self.ids[0], "--write")
        rec = self.human(self.ids[0])
        self.assertEqual((rec["minutes"], rec["scope"]), ("20.0", "session"), got)
        self.assertEqual(sorted(item.split(":")[1] for item in rec["bySession"].split()),
                         ["0+300+2400+900", "6000+0"])
        self.assertNotIn("private", self.backend.read_specs([self.ids[0]])[self.ids[0]]["text"])
        _, again = self.run_verb(self.ids[0], "--write")
        self.assertEqual(again["changes"], [])

    def test_a_child_session_holds_no_message_of_the_person(self):
        db = sqlite3.connect(self.db)
        db.execute("UPDATE session_v2 SET parent_id = 's0' WHERE id = 's1'")
        db.commit()
        db.close()
        self.typed("s1", 0, 10)
        self.run_verb(self.ids[0], "--write")
        self.assertIsNone(self.human(self.ids[0]))

    def read_effort(self, sid, *argv):
        args = cli.build_parser()[0].parse_args(["effort", sid, *argv])
        buffer = io.StringIO()
        with mock.patch.object(effort_command, "open_backend", return_value=(self.backend, None)), \
                contextlib.redirect_stdout(buffer):
            effort_command.cmd_effort(args, str(self.repo), agent_time.Emitter())
        return buffer.getvalue()

    def test_after_a_session_of_two_specs_the_read_of_each_says_not_measured(self):
        self.store([(0, 10)])
        self.typed("s0", 0, 10)
        self.claim("s0", self.ids[0])
        self.claim("s0", self.ids[1])
        for sid in self.ids:
            self.run_verb(sid, "--write")
            got = json.loads(self.read_effort(sid, "--json"))["attention"]
            self.assertEqual((got["measured"], got["minutes"], got["reason"]), (False, None, "no-session"))
            text = self.read_effort(sid)
            self.assertIn("attention in the sessions: not measured (no-session)", text)
            self.assertNotIn("0 min (those only", text)

    def test_one_lone_message_is_a_measured_zero(self):
        self.store([(0, 10)])
        self.typed("s0", 0)
        self.run_verb(self.ids[0], "--write")
        got = json.loads(self.read_effort(self.ids[0], "--json"))["attention"]
        self.assertEqual((got["measured"], got["minutes"]), (True, 0.0))
        self.assertIn("attention in the sessions: 0 min (those only", self.read_effort(self.ids[0]))

    def test_a_session_that_works_two_specs_gives_neither_its_attention(self):
        self.typed("s0", 0, 10)
        self.typed("s1", 30, 34)
        self.claim("s0", self.ids[0])
        self.claim("s0", self.ids[1])
        self.run_verb(self.ids[0], "--write")
        self.assertEqual(self.human(self.ids[0])["minutes"], "4.0")
        self.assertIsNone(self.human(self.ids[1]))

    def test_a_new_measure_keeps_what_another_machine_stored_and_the_outside_minutes(self):
        self.typed("s0", 0, 10)
        self.run_verb(self.ids[0], "--write")
        info = self.backend.read_specs([self.ids[0]])[self.ids[0]]
        self.backend.write_spec(info, set_frontmatter_record(
            info["text"], "humanTime", {**self.human(self.ids[0]), "outside": 30}))
        self.store([(20, 30)], first=2)         # another machine's store
        self.typed("s2", 40, 43)
        self.run_verb(self.ids[0], "--write")
        rec = self.human(self.ids[0])
        self.assertEqual((rec["minutes"], rec["outside"]), ("13.0", "30"))

    def attention(self, moments, *argv, spans=((0, 60), (0, 60))):
        """The minutes stored after one run over sessions `s<n>` with these moments; None is a session
        that is not on this machine."""
        held = [n for n in range(len(spans)) if moments.get(f"s{n}") is not None]
        self.store([])
        db = sqlite3.connect(self.db)
        for n in held:
            db.execute("INSERT INTO session_v2 VALUES (?, NULL, 'build', ?, 'p', ?)",
                       (f"s{n}", str(self.repo), f"Build spec {self.ids[0]}"))
            db.execute("INSERT INTO session_message VALUES (?, 'assistant', 1, ?)", (f"s{n}", json.dumps(
                {"time": {"created": 1 + spans[n][0] * MINUTE, "completed": 1 + spans[n][1] * MINUTE}})))
        db.commit()
        db.close()
        for n in held:
            self.typed(f"s{n}", *moments[f"s{n}"])
        self.run_verb(self.ids[0], "--write", *argv)
        return (self.human(self.ids[0]) or {}).get("minutes")

    def forget(self, record=None):
        info = self.backend.read_specs([self.ids[0]])[self.ids[0]]
        text = drop_frontmatter_record(info["text"], "humanTime")
        self.backend.write_spec(info, set_frontmatter_record(text, "humanTime", record) if record else text)

    def test_a_later_run_that_reads_other_moments_counts_no_minute_twice(self):
        first = {"s0": (10, 20, 30, 40), "s1": (5, 15, 25)}
        for before, after, right in (
                (first, {**first, "s0": (10, 20, 28)}, "35.0"),
                (first, {**first, "s1": None}, "35.0"),
                ({**first, "s1": (30, 40, 55)}, {"s0": (10, 20), "s1": (30, 40, 55)}, "45.0"),
                ({"s0": first["s0"]}, {**first, "s1": (5, 15, 25, 35, 40)}, "35.0")):
            with self.subTest(before=before, after=after):
                self.forget()
                self.attention(before)
                self.assertEqual(self.attention(after), right)
                stored = self.human(self.ids[0])
                self.assertEqual((self.attention(after), self.human(self.ids[0])), (right, stored))

    def test_every_order_of_arrival_gives_the_same_total_within_the_clock(self):
        spans = ((0, 60),) * 3
        # Two partial copies of s0, and sessions that overlap them.
        readings = [{"s0": (0, 10, 20)}, {"s0": (20, 30, 50)}, {"s1": (5, 15, 25)}, {"s2": (28, 40, 52)}]
        found = set()
        for order in itertools.permutations(readings):
            self.forget()
            for reading in (*order, order[0]):
                last = self.attention(reading, spans=spans)
            found.add((last, self.human(self.ids[0])["bySession"]))
        self.assertEqual({minutes for minutes, _ in found}, {"52.0"})
        self.assertEqual(len(found), 1)

    def test_replace_measures_again_what_is_read_and_keeps_the_rest_and_the_outside_minutes(self):
        self.attention({"s0": (10, 20, 30, 40), "s1": (5, 15, 25)})
        self.forget({**self.human(self.ids[0]), "outside": 30})
        self.assertEqual(self.attention({"s0": (30, 35)}, "--replace"), "25.0")
        self.assertEqual(self.human(self.ids[0])["outside"], "30")
        # Read here with no moment of the person left: only s1, of another machine, stays.
        self.assertEqual(self.attention({"s0": ()}, "--replace"), "20.0")

    def test_a_record_of_shares_keeps_its_numbers_until_every_session_is_read(self):
        first = {"s0": (10, 20, 30, 40), "s1": (5, 15, 25)}
        self.attention(first)
        s0, s1 = (agent_time.session_key("opencode", sid) for sid in ("s0", "s1"))
        old = {"minutes": "35.0", "scope": "session", "date": "2026-12-28",
               "bySession": " ".join(sorted((f"{s0}:900", f"{s1}:1200"))), "outside": "7"}
        self.forget(old)
        for reading in ({**first, "s1": None}, {**first, "s0": (10, 20)}):
            self.attention(reading)
            self.assertEqual(self.human(self.ids[0]), old)
        self.assertEqual(json.loads(self.read_effort(self.ids[0], "--json"))["attention"]["minutes"], 35.0)
        self.assertEqual(self.attention({**first, "s0": (10, 20, 30, 40, 50)}), "45.0")
        self.assertEqual(self.human(self.ids[0])["outside"], "7")
        self.assertNotIn(":900", self.human(self.ids[0])["bySession"])

    def test_unreadable_attention_is_left_as_it_is(self):
        self.attention({"s0": (10, 20)})
        for detail in ("nonsense", "a:1+2+3", "a:5+-2", "a:x+1"):
            bad = {"minutes": "9.0", "scope": "session", "date": "2026-12-28", "bySession": detail}
            self.forget(bad)
            self.attention({"s0": (10, 20)}, "--replace")
            self.assertEqual(self.human(self.ids[0]), bad)

    def test_a_record_typed_by_the_harness_is_not_the_person(self):
        typed = {"type": "user", "timestamp": "2026-12-02T10:00:00Z", "message": {"content": "go on"}}
        self.assertIsNotNone(transcript.person_moment(typed))
        self.assertIsNotNone(transcript.person_moment(
            {**typed, "message": {"content": "<command-name>/x</command-name>"}}))
        for other in ({"isMeta": True}, {"isCompactSummary": True}, {"origin": {"kind": "task-notification"}},
                      {"message": {"content": "<system-reminder>x</system-reminder>"}},
                      {"message": {"content": [{"type": "tool_result"}]}}):
            self.assertIsNone(transcript.person_moment({**typed, **other}), other)

    def test_one_id_or_all_is_required(self):
        for argv in ((), (self.ids[0], "--all")):
            code, got = self.run_verb(*argv)
            self.assertEqual((code, got["code"]), (2, "sp-agent-time-scope"))


if __name__ == "__main__":
    unittest.main()
