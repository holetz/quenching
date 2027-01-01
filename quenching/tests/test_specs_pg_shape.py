"""The tables of the Postgres store, the function that lands a write and the one that asks about it."""
import json
import os
import subprocess
import sys
import unittest
import uuid

import _postgres
from _postgres import literal


def spec(ident: int, version: str, sections=(("Problem", 0, "## Problem\n"),), phase="plans", **more) -> dict:
    return {"id": ident, "phase": phase, "version": version, "head": f"# {ident}\n",
            "sections": [list(s) for s in sections], "derived": {"title": f"T{ident}"}, "tasks": [], **more}


class Shape(unittest.TestCase):
    def setUp(self):
        self.pg = _postgres.server()
        self.repository = _postgres.repository()

    def call(self, name: str, *values) -> dict:
        given = ", ".join(literal(json.dumps(v) if isinstance(v, dict) else v) for v in values)
        return json.loads(self.pg.ask(f"select quenching.{name}({literal(self.repository)}, {given})"))

    def write(self, changes: dict, was: dict | None = None, ident: str | None = None) -> dict:
        return self.call("store_write", ident or str(uuid.uuid4()), was or {}, changes)

    def rows(self, table: str, columns: str, order: str) -> list:
        return json.loads(self.pg.ask(
            f"select coalesce(json_agg(json_build_array({columns}) order by {order}), '[]') "
            f"from quenching.{table} where repository = {literal(self.repository)}"))

    def test_a_write_lands_whole_and_moves_the_revision(self):
        said = self.write({
            "specs": [spec(1, "v1", [("Problem", 0, "## Problem\nx\n"), ("Notes", 0, "## Notes\n"),
                                     ("Notes", 1, "## Notes\n2\n")],
                           tasks=[{"label": "1.1", "wave": 1, "state": "open", "text": "do", "files": ["a"],
                                   "after": []}])],
            "files": [{"path": "quenching.json", "version": "f1", "text": "{}"}],
            "logs": [{"path": "l", "lines": [["a", None], [None, "ff41"]]}], "next_id": 2})
        self.assertEqual({"revision": 1}, said)
        self.assertEqual([["Problem", 0, 1], ["Notes", 0, 2], ["Notes", 1, 3]],
                         self.rows("spec_section", "heading, repeat, position", "position"))
        self.assertEqual([[1, "1.1", "open", ["a"]]], self.rows("spec_task", "position, label, state, files", "1"))
        self.assertEqual([[1, 1, "a", None], [2, 1, None, "\\xff41"]],
                         self.rows("store_log", "position, revision, text, damaged", "position"))
        self.assertEqual([["T1", "v1"]], self.rows("spec", "title, version", "id"))
        self.assertEqual("1|2", self.pg.ask("select revision, next_id from quenching.repository "
                                            f"where name = {literal(self.repository)}"))

    def test_sections_are_replaced_moved_and_removed(self):
        self.write({"specs": [spec(1, "v1", [("A", 0, "a"), ("B", 0, "b"), ("C", 0, "c")])]})
        self.write({"specs": [spec(1, "v2", [("C", 0, "c"), ("New", 0, "n"), ("A", 0, "a2")])]})
        self.assertEqual([["C", 1, "c"], ["New", 2, "n"], ["A", 3, "a2"]],
                         self.rows("spec_section", "heading, position, text", "position"))

    def test_lines_are_added_after_the_ones_there(self):
        for line in ("a", "b"):
            self.write({"logs": [{"path": "l", "lines": [[line, None]]}]})
        self.assertEqual([[1, 1, "a"], [2, 2, "b"]], self.rows("store_log", "position, revision, text", "position"))

    def test_what_moved_since_it_was_read_refuses_and_changes_nothing(self):
        self.write({"specs": [spec(1, "v1")], "files": [{"path": "f", "version": "f1", "text": "x"}]})
        change = {"specs": [spec(1, "v2")], "files": [{"path": "g", "version": "g1", "text": "y"}]}
        for was, lost in (({"specs": {"1": "plans:v0"}}, {"specs": [1]}),
                          ({"specs": {"1": "archive:v1"}}, {"specs": [1]}),
                          ({"specs": {"1": None}}, {"specs": [1]}), ({"specs": {"2": "plans:v1"}}, {"specs": [2]}),
                          ({"files": {"f": "f0"}}, {"files": ["f"]}), ({"files": {"f": None}}, {"files": ["f"]}),
                          ({"revision": 0}, {"revision": True})):
            with self.subTest(was):
                self.assertEqual({"lost": lost}, self.write(change, was))
        self.assertEqual([["v1"]], self.rows("spec", "version", "id"))
        self.assertEqual([["f"]], self.rows("store_file", "path", "path"))
        self.assertEqual({"revision": 2}, self.write(change, {
            "revision": 1, "specs": {"1": "plans:v1", "2": None}, "files": {"f": "f1", "g": None}}))

    def test_what_goes_takes_its_parts_with_it(self):
        self.write({"specs": [spec(1, "v1")], "files": [{"path": "f", "version": "f1", "text": "x"}],
                    "logs": [{"path": "l", "lines": [["a", None]]}]})
        self.write({"gone": [1], "gone_files": ["f"], "gone_logs": ["l"]})
        for table in ("spec", "spec_section", "spec_task", "store_file", "store_log"):
            self.assertEqual([], self.rows(table, "1", "1"), table)

    def test_a_write_sent_twice_lands_once(self):
        ident = str(uuid.uuid4())
        change = {"logs": [{"path": "l", "lines": [["a", None]]}]}
        self.assertEqual(self.write(change, ident=ident), self.write(change, ident=ident))
        self.assertEqual([["a"]], self.rows("store_log", "text", "position"))

    def test_asking_about_a_write(self):
        landed, never = str(uuid.uuid4()), str(uuid.uuid4())
        self.write({"next_id": 5}, ident=landed)
        self.assertEqual({"revision": 1}, self.call("store_asked", landed))
        self.assertEqual({"void": True}, self.call("store_asked", never))
        self.assertEqual({"void": True}, self.write({"next_id": 9}, ident=never))       # it came late
        self.assertEqual({"void": True}, self.call("store_asked", never))
        self.assertEqual("1|5", self.pg.ask("select revision, next_id from quenching.repository "
                                            f"where name = {literal(self.repository)}"))

    def test_a_write_is_remembered_for_seven_days(self):
        old = str(uuid.uuid4())
        self.write({}, ident=old)
        self.pg.run("update quenching.store_write set at = now() - interval '8 days' "
                    f"where repository = {literal(self.repository)}")
        self.write({})
        self.assertEqual(0, self.rows("store_write", "id", "at").count([old]))

    def test_a_repository_that_takes_no_write(self):
        self.pg.run(f"update quenching.repository set state = 'moved' where name = {literal(self.repository)}")
        self.assertEqual({"state": "moved"}, self.write({"next_id": 5}))
        self.repository = "nobody"
        self.assertEqual({"state": None}, self.write({"next_id": 5}))
        self.assertEqual({"state": None}, self.call("store_asked", str(uuid.uuid4())))

    def test_two_repositories_share_no_row(self):
        mine, theirs = self.repository, _postgres.repository()
        for self.repository in (mine, theirs):
            self.write({"specs": [spec(1, self.repository)]}, {"specs": {"1": None}})
        self.assertEqual([[theirs]], self.rows("spec", "version", "id"))


class NoServer(unittest.TestCase):
    def outcome(self, required: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith("QUENCHING_TEST_PG")}
        code = ("import unittest, _postgres\n"
                "try: _postgres.server()\n"
                "except unittest.SkipTest: print('skips')\n"
                "except AssertionError: print('fails')\n")
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env={**env, "QUENCHING_TEST_PG_REQUIRED": required},
                              cwd=os.path.dirname(os.path.abspath(__file__)))

    def test_it_skips_and_fails_where_one_is_required(self):
        self.assertEqual("skips", self.outcome("").stdout.strip())
        self.assertEqual("fails", self.outcome("1").stdout.strip())


if __name__ == "__main__":
    unittest.main()
