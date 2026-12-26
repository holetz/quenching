import _paths  # noqa: F401
import contextlib
import io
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
from quenching.session import spec_sessions  # noqa: E402
from quenching.specs.commands import agent_time, cli  # noqa: E402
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
                         (0, {"held-elsewhere": [self.ids[0]]},
                          [{"id": self.ids[0], "sessions": 2, "in": [self.ids[1]]}]), got)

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

    def test_without_write_nothing_is_stamped(self):
        _, got = self.run_verb(self.ids[0])
        self.assertEqual((got["written"], got["measured"][0]["total"]), (0, 20.0))
        self.assertIsNone(self.stored(self.ids[0]))

    def test_an_unreadable_store_leaves_the_spec_unmeasured_with_the_reason(self):
        self.db.write_bytes(b"not a database" * 100)
        code, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((code, got["written"]), (1, 0), got)
        self.assertEqual(got["unmeasured"], {"unreadable-source": [self.ids[0]]})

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

        def spy(db, tables, parents, root, only):
            read.append(only)
            return real(db, tables, parents, root, only)

        with mock.patch.object(spec_sessions, "opencode_specs", spy):
            _, got = self.run_verb(self.ids[0])
        self.assertEqual(read, [{"s0", "s1", "child"}])
        # The child works another spec, so its parent is a conductor: the scope keeps that.
        self.assertEqual((got["measured"][0]["total"], got["measured"][0]["sessions"]), (10.0, 1))

    def test_a_time_limit_reached_writes_nothing_and_says_so(self):
        code, got = self.run_verb(self.ids[0], "--write", "--time-limit", "0.000001")
        self.assertEqual((code, got["written"], got["measured"]), (1, 0, []), got)
        self.assertEqual(got["unmeasured"], {"time-limit": [self.ids[0]]})
        self.assertIn("not measured", got["unavailable"]["time-limit"])
        self.assertIsNone(self.stored(self.ids[0]))

    def test_the_time_limit_keeps_a_stored_record(self):
        self.run_verb(self.ids[0], "--write")
        before = dict(self.backend.docs)
        _, got = self.run_verb(self.ids[0], "--write", "--replace", "--time-limit", "0.000001")
        self.assertEqual([k["why"] for k in got["kept"]], ["time-limit"], got)
        self.assertEqual(before, self.backend.docs)

    def test_no_time_limit_measures(self):
        _, got = self.run_verb(self.ids[0], "--time-limit", "0")
        self.assertEqual(got["measured"][0]["total"], 20.0)

    def test_one_id_or_all_is_required(self):
        for argv in ((), (self.ids[0], "--all")):
            code, got = self.run_verb(*argv)
            self.assertEqual((code, got["code"]), (2, "sp-agent-time-scope"))


if __name__ == "__main__":
    unittest.main()
