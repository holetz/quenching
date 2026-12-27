"""What the reader asks of OpenCode's database, which can hold gigabytes (spec 3126): no query reads a
message table whole, and a session last changed before the window is not opened.

The tables and indexes are the ones OpenCode 2.6.7 creates, columns the reader does not use left out.
Every row is invented."""
import json
import sqlite3
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session import person
from test_session_extract import DAY, HOUR, Batches

SCHEMA = """
    CREATE TABLE session_v2 (id text PRIMARY KEY, project_id text NOT NULL, parent_id text,
        directory text NOT NULL, metadata text, time_created integer NOT NULL,
        time_updated integer NOT NULL);
    CREATE INDEX session_v2_project_idx ON session_v2 (project_id);
    CREATE INDEX session_v2_parent_time_updated_idx ON session_v2 (parent_id, time_updated);
    CREATE TABLE session_message (id text PRIMARY KEY, session_id text NOT NULL, type text NOT NULL,
        seq integer NOT NULL, time_created integer NOT NULL, time_updated integer NOT NULL,
        data text NOT NULL);
    CREATE UNIQUE INDEX session_message_session_seq_idx ON session_message (session_id, seq);
    CREATE INDEX session_message_session_type_seq_idx ON session_message (session_id, type, seq);
    CREATE INDEX session_message_session_time_created_id_idx
        ON session_message (session_id, time_created, id);
    CREATE INDEX session_message_time_created_idx ON session_message (time_created);
    CREATE TABLE session_part (message_id text NOT NULL, session_id text NOT NULL,
        ordinal integer NOT NULL, type text NOT NULL, call_id text, time_created integer NOT NULL,
        time_updated integer NOT NULL, data text NOT NULL,
        CONSTRAINT session_part_pk PRIMARY KEY (message_id, ordinal));
    CREATE INDEX session_part_session_message_idx ON session_part (session_id, message_id, ordinal);
"""


class Store(Batches):
    """`new` has two turns, the answer between them still in its parts; `old` was last changed a day
    before the window, and `edge` at its first instant."""

    def setUp(self):
        super().setUp()
        self.path = self.home / "none.db"      # where the fixture points the reader
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(SCHEMA)
        self.seq = 0
        window = self.now - person.WINDOW_MS
        self.stored("new", self.now - HOUR, ("first", self.now - 3 * DAY), None, ("second", self.now - DAY))
        self.stored("old", window - 1, ("long ago", window - DAY))
        self.stored("edge", window, ("just in", window))
        self.db.commit()

    def stored(self, sid, updated, *turns):
        """`turns` are `(text, time)` of the person, or None for an answer kept in `session_part`."""
        self.db.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?)",
                        (sid, "remote-id", None, str(self.repo), None, updated - DAY, updated))
        for turn in turns:
            self.seq += 1
            mid = f"m{self.seq}"
            data = {"content": []} if turn is None else {"text": turn[0], "time": {"created": turn[1]}}
            self.db.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)", (
                mid, sid, "user" if turn else "assistant", self.seq, 0, 0, json.dumps(data)))
            if turn is None:
                self.db.execute("INSERT INTO session_part VALUES (?,?,0,'text',NULL,0,0,?)", (
                    mid, sid, json.dumps({"type": "text", "text": "an invented answer"})))

    def asked(self, *argv):
        """`(answer, statements)`: what the verb said, and each query it ran, its values in place."""
        statements, connect = [], sqlite3.connect

        def traced(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(statements.append)
            return db
        with mock.patch.object(person.sqlite3, "connect", traced):
            answer = self.ok(*argv)
        return answer, statements

    def test_no_query_reads_a_message_table_whole(self):
        _, statements = self.asked("unread")
        plans = {" ".join(sql.split()): [row[3] for row in self.db.execute("EXPLAIN QUERY PLAN " + sql)]
                 for sql in statements}
        for table in ("session_message", "session_part"):
            steps = [step for sql, plan in plans.items() if f"FROM {table} " in sql for step in plan]
            self.assertTrue(steps, f"no query of {table} ran")
            for step in steps:
                with self.subTest(table=table):
                    self.assertRegex(step, rf"\ASEARCH {table} USING (?:COVERING )?INDEX ")

    def test_a_session_last_changed_before_the_window_is_not_opened(self):
        for verb in ("unread", "extract"):
            with self.subTest(verb=verb):
                answer, statements = self.asked(verb)
                row = answer["harnesses"][1]
                self.assertEqual({"older": 1}, row["leftOut"]["sessions"])
                self.assertEqual((3, 2, {}), (row["turns"], row["sessions"], row["leftOut"]["turns"]))
                self.assertTrue([sql for sql in statements if "'new'" in sql])
                self.assertEqual([], [sql for sql in statements if "'old'" in sql])


del Batches      # it has no test of its own, and would be collected as a class


if __name__ == "__main__":
    unittest.main()
