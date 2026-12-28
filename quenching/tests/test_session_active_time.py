import _paths  # noqa: F401
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"))

from quenching.session import active_time  # noqa: E402
from quenching.session.opencode_transcript import opencode_jobs, opencode_timeline  # noqa: E402
from quenching.session.transcript import claude_timeline  # noqa: E402


class ActiveTimeTests(unittest.TestCase):
    def test_a_wait_for_a_person_is_not_counted(self):
        # A 12-minute message that asked a question and waited 10 minutes for the answer.
        got = active_time.active([(0, 720)], [("question", 60, 660), ("shell", 700, 710)])
        self.assertEqual(active_time.minutes(got), 2.0)

    def test_a_call_that_runs_tests_counts_and_one_that_waits_for_a_subagent_does_not(self):
        self.assertEqual(active_time.minutes(active_time.active([], [("Bash", 0, 600)])), 10.0)
        self.assertEqual(active_time.minutes(active_time.active([(0, 660)], [("Task", 60, 660)])), 1.0)
        self.assertEqual(active_time.minutes(active_time.active([], [("mcp__opencode__question", 0, 600)])), 0.0)

    def test_two_sessions_at_once_weigh_more_than_the_clock(self):
        one, two = active_time.active([(0, 600)], []), active_time.active([(300, 900)], [])
        self.assertEqual(active_time.minutes(one) + active_time.minutes(two), 20.0)
        self.assertEqual(active_time.minutes(active_time.merge(one + two)), 15.0)


class TimelineTests(unittest.TestCase):
    def test_opencode_reads_names_and_instants_only(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT);
            CREATE TABLE session_part (session_id TEXT, data TEXT);""")
        inline = {"type": "tool", "name": "shell", "time": {"ran": 5000, "completed": 9000}}
        db.execute("INSERT INTO session_message VALUES ('a', 's', 'assistant', ?)",
                   (json.dumps({"time": {"created": 1000, "completed": 2000}, "content": [inline]}),))
        db.execute("INSERT INTO session_message VALUES ('b', 's', 'assistant', ?)",
                   (json.dumps({"time": {"created": 3000}, "content": []}),))
        db.executemany("INSERT INTO session_part VALUES ('s', ?)", [
            (json.dumps({"type": "tool", "name": "question", "time": {"created": 10000, "completed": 12000}}),),
            (json.dumps({"type": "tool", "name": "read", "time": {"created": 13000}}),),
            (json.dumps({"type": "text"}),),
            (json.dumps({"type": "tool", "name": "execute", "time": {"ran": 20000, "completed": 90000},
                         "state": {"status": "error", "error": {"type": "aborted"}}}),)])
        db.execute("INSERT INTO session_message VALUES ('c', 's', 'assistant', ?)", (json.dumps(
            {"time": {"created": 20000, "completed": 90000}, "error": {"type": "aborted"}}),))
        messages, tools = opencode_timeline(db, {"session_message", "session_part"}, "s")
        self.assertEqual(messages, [(1.0, 2.0)])
        self.assertEqual(sorted(tools), [("aborted", 20.0, 90.0), ("question", 10.0, 12.0), ("shell", 5.0, 9.0)])

    def test_an_aborted_question_is_cut_from_a_message_not_marked_aborted(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE session_message (session_id TEXT, type TEXT, data TEXT)")
        call = {"type": "tool", "name": "question", "time": {"created": 60_000, "completed": 3_600_000},
                "state": {"status": "error", "error": {"type": "aborted"}}}
        db.execute("INSERT INTO session_message VALUES ('s', 'assistant', ?)",
                   (json.dumps({"time": {"created": 1, "completed": 3_600_000}, "content": [call]}),))
        got = active_time.active(*opencode_timeline(db, {"session_message"}, "s"))
        self.assertEqual(active_time.minutes(got), 1.0)

    def test_claude_names_the_calls_whose_approval_wait_it_cannot_see(self):
        def result(second, **decision):
            return {"type": "user", "timestamp": f"2026-10-01T10:00:{second:02d}Z",
                    "message": {"content": [{"type": "tool_result", "tool_use_id": str(second)}]}, **decision}

        records = [{"type": "assistant", "timestamp": "2026-10-01T10:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": str(n), "name": name}
            for n, name in ((1, "Auto"), (2, "Approved"), (3, "Unrecorded"))]}},
            result(1, permissionDecision={"decision": "accept", "source": "config"}),
            result(2, permissionDecision={"decision": "accept", "source": "user_temporary"}),
            result(3)]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "s.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
            unseen: list = []
            claude_timeline(path, unseen)
        self.assertEqual(unseen, ["Approved", "Unrecorded"])

    def test_opencode_takes_a_background_job_to_its_result_and_leaves_one_open(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE session_message (session_id TEXT, type TEXT, data TEXT)")

        def call(shell, ran, status="running"):
            return {"type": "tool", "name": "shell", "time": {"ran": ran, "completed": ran + 10},
                    "state": {"metadata": {"shellID": shell, "status": status}}}

        def result(shell, at, source="shell"):
            return ("s", "synthetic", json.dumps({"metadata": {"source": source, "shellID": shell},
                                                  "time": {"created": at}}))

        db.execute("INSERT INTO session_message VALUES ('s', 'assistant', ?)", (json.dumps(
            {"content": [call("a", 1000), call("b", 2000), call("c", 3000, "completed")]}),))
        db.executemany("INSERT INTO session_message VALUES (?, ?, ?)", [result("a", 61_000), result("b", 5000, "x")])
        self.assertEqual(opencode_jobs(db, {"session_message"}, "s"), {"a": (1.0, 61.0), "b": (2.0, None)})

    def test_claude_takes_a_background_job_to_its_notification_and_leaves_one_open(self):
        def record(kind, minute, **rest):
            return {"type": kind, "timestamp": f"2026-10-01T10:{minute:02d}:00Z", **rest}

        def started(minute, task):
            return [record("assistant", minute, message={"content": [{"type": "tool_use", "id": task, "name": "Bash"}]}),
                    record("user", minute, message={"content": [{"type": "tool_result", "tool_use_id": task}]},
                           toolUseResult={"backgroundTaskId": task})]

        told = "<task-notification>\n<task-id>{}</task-id>\n{}</task-notification>"
        records = [*started(0, "a"), *started(1, "b"),
                   record("queue-operation", 5, content=told.format("b", "<event>line</event>")),
                   record("queue-operation", 10, content=told.format("a", "<status>completed</status>")),
                   record("user", 12, message={"content": told.format("a", "<status>completed</status>")})]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "s.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
            jobs: dict = {}
            claude_timeline(path, jobs=jobs)
        first, second = jobs["a"], jobs["b"]
        self.assertEqual((first[1] - first[0], second[1]), (600.0, None))

    def test_claude_skips_the_pause_before_a_prompt(self):
        def record(kind, second, content, **msg):
            return {"type": kind, "timestamp": f"2026-10-01T10:{second // 60:02d}:{second % 60:02d}Z",
                    "message": {"content": content, **msg}}

        records = [record("user", 0, "go"),
                   record("assistant", 30, [{"type": "tool_use", "id": "t", "name": "AskUserQuestion"}]),
                   record("user", 630, [{"type": "tool_result", "tool_use_id": "t"}]),
                   record("assistant", 660, [{"type": "text", "text": "done"}]),
                   record("user", 3000, "more"),
                   record("assistant", 3060, [])]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "s.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
            messages, tools = claude_timeline(path)
        self.assertEqual(active_time.minutes(active_time.active(messages, tools)), 2.0)


if __name__ == "__main__":
    unittest.main()
