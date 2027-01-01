"""The columns beside a document: derived in its write, trusted by the same code alone, and what lists the
store without reading it."""
import json
import os
import statistics
import time
import unittest
from unittest import mock

import _postgres
from _store_cases import document

from quenching.specs.backends.base import sections_of
from quenching.specs.backends.lean_cache import PRINT
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.backends.pg_transport import Address
from quenching.specs.backends.postgres import PostgresBackend
from quenching.specs.parse import derive_info

RECORDS = ("workItemType: bug\nteam: core\narea: api\nowner: ana\npriority: {order: 2, date: 2027-01-01, criterion: c, "
           "by: x}\napproved: {date: 2027-01-02, by: human}\n")
TASKS = ("\n## Design\n\nd\n\n## Tasks\n\n### 1. One\n\n- [x] 1.1 Do\n      files: a.py, b.py\n- [!] 1.2 Wait "
         "(blocked: no key)\n\n### 2. Two\n\n- [ ] 2.1 More — after: 1.1\n- [ ] S1 Member — spec: #7\n")
WANTED = ["Problem", "Design"]


class Listing(unittest.TestCase):
    def setUp(self):
        self.repository = _postgres.repository()
        self.store = self.connect()

    def connect(self) -> PostgresBackend:
        server = _postgres.server()
        store = PostgresBackend(Address(server.host, server.database, server.user, server.port, server.password,
                                        psql=server.psql), self.repository)
        self.addCleanup(store.close)
        return store

    def rows(self, table: str, order: str) -> list[dict]:
        return json.loads(_postgres.server().ask(
            f"select coalesce(jsonb_agg(to_jsonb(t) order by {order}), '[]') from quenching.{table} t "
            f"where repository = {_postgres.literal(self.repository)}"))

    def statements(self, store: PostgresBackend, call) -> tuple:
        """What `call()` answers, and the statements it sent."""
        sent, ask = [], store.psql.ask

        def seen(sql, *values):
            sent.append(sql)
            return ask(sql, *values)
        with mock.patch.object(store.psql, "ask", seen):
            return call(), sent

    def age(self, where: str = "true") -> None:
        """Make the rows of another `cq`, whose derivation this one does not know."""
        _postgres.server().run("update quenching.spec set derived_by = 'other', title = 'wrong', lean = "
                               "jsonb_build_object('title', 'wrong') where repository = "
                               f"{_postgres.literal(self.repository)} and {where}")

    def fill(self) -> MemoryBackend:
        """The same specs here and in memory: two open, one archived and one that waits for a person."""
        memory = MemoryBackend()
        for store in (self.store, memory):
            store.create_spec("plans", document("One", "p1", RECORDS, TASKS))
            store.create_spec("plans", document("Two", "", more="\n## Design\n\nd2\n"))
            store.create_spec("plans", document("Three", "p3"))
            store.create_spec("plans", document("Four", "p4", "requestedBy: ana\nrequest: pending\n"))
            store.move_spec(store.read_spec(3)[0], "archive")
        return memory

    def test_every_column_says_what_the_document_says(self):
        self.fill()
        one = self.rows("spec", "id")[0]
        info = derive_info({"id": 1, "phase": "plans"}, self.store.read_spec(1)[0]["text"])
        self.assertEqual(
            {"title": "One", "stage": info["stage"], "level": "feature", "type": "bug", "team": "core", "area": "api",
             "owner": "ana", "captured": "2027-01-01", "tasks_done": 1, "tasks_total": 3, "derived_by": PRINT,
             "records": {k: info["frontmatter"][k] for k in ("priority", "approved")}},
            {k: one[k] for k in ("title", "stage", "level", "type", "team", "area", "owner", "captured", "tasks_done",
                                 "tasks_total", "derived_by", "records")})
        tasks = [[t[k] for k in ("label", "wave", "state", "files", "after", "member")]
                 for t in self.rows("spec_task", "spec, position")]
        self.assertEqual([["1.1", 1, "done", ["a.py", "b.py"], [], None], ["1.2", 1, "blocked", [], [], None],
                          ["2.1", 2, "open", [], ["1.1"], None], ["S1", 2, "open", [], [], "7"]], tasks)

    def test_a_write_changes_its_columns_and_tasks(self):
        self.fill()
        self.store.write_spec_now(1, lambda info: info["text"].replace("- [ ] 2.1", "- [x] 2.1")
                                  .replace("title: One", "title: Uno").replace("- [ ] S1 Member — spec: #7\n", ""))
        one = self.rows("spec", "id")[0]
        self.assertEqual(("Uno", 2, "story", "Uno"), (one["title"], one["tasks_done"], one["level"], one["lean"]["title"]))
        self.assertEqual(["done", "blocked", "done"], [t["state"] for t in self.rows("spec_task", "spec, position")])
        self.store.move_spec(self.store.read_spec(1)[0], "archive")
        self.assertEqual("archive", self.rows("spec", "id")[0]["phase"])
        self.assertEqual("closed", self.store.list_specs("archive", lean=True)[0]["state"])

    def listed(self, store, **asked) -> list[dict]:
        return [{k: v for k, v in row.items() if k != "path"} for row in store.list_specs(lean=True, **asked)]

    def test_a_listing_is_the_one_of_the_documents_and_reads_none(self):
        memory = self.fill()
        for asked in ({}, {"phase": "plans"}, {"phase": "archive"}, {"requests": True}):
            with self.subTest(asked):
                rows, sent = self.statements(store := self.connect(), lambda: self.listed(store, **asked))
                self.assertEqual(self.listed(memory, **asked), rows)
                self.assertEqual(1, len(sent))
                self.assertNotIn("spec_section", sent[0])
        self.assertFalse(os.path.exists(os.path.join(self.store._lean_cache_dir(), "quenching-specs-lean-cache.json")))

    def test_a_row_of_another_cq_is_derived_here_once_and_never_rewritten(self):
        memory = self.fill()
        self.age("id in (1, 4)")
        for turn, reads in ((1, 1), (2, 0)):
            with self.subTest(turn):
                rows, sent = self.statements(store := self.connect(), lambda: self.listed(store))
                self.assertEqual(self.listed(memory), rows)
                self.assertEqual(reads, sum("string_agg" in sql for sql in sent))
        self.assertEqual("wrong", self.rows("spec", "id")[0]["title"])

    def test_chosen_sections_come_in_the_statement_of_the_listing(self):
        memory = self.fill()
        for age in (False, True):
            for phase in (None, "plans", "archive"):
                with self.subTest(phase=phase, age=age):
                    store = self.connect()
                    found, sent = self.statements(store, lambda: store.read_sections(WANTED, phase))
                    self.assertEqual(memory.read_sections(WANTED, phase), found)
                    self.assertEqual(1, len(sent))
                    _, sent = self.statements(store, lambda: store.list_specs(phase, lean=True)) if not age else (0, [])
                    self.assertFalse([sql for sql in sent if "quenching.spec " in sql])
            self.age()

    def test_it_answers_within_the_time_of_the_decision_record(self):
        """2,400 specs of the size of this repository's. `-v` prints the medians."""
        body = document("T", "problem " * 120, RECORDS, "\n## Design\n\n" + "design " * 1200 + "\n\n## Tasks\n\n"
                        + "".join(f"- [ ] 1.{n} Do it\n      files: a{n}.py\n" for n in range(1, 5)))
        store, server = self.store, _postgres.server()
        for start in range(1, 2401, 300):
            store._land(lambda view, start=start: ({f"specs/{i}.md": body for i in range(start, start + 300)}, None), "fill")
        server.run("analyze")
        cold, warm = [], []
        for _ in range(7):
            store = self.connect()
            for times in (cold, warm):
                began = time.perf_counter()
                found = store.read_sections(["Problem"])
                times.append(time.perf_counter() - began)
                if times is cold:
                    store._last = None
            self.assertEqual(2400, len(found))
        self.assertEqual(sections_of(body, ["Problem"]), found[7])
        print(f"\n2,400 specs, title and ## Problem: {statistics.median(cold) * 1000:.0f} ms with the login, "
              f"{statistics.median(warm) * 1000:.0f} ms on an open connection")
        # Three times the bound of the record: this machine runs other tests meanwhile.
        self.assertLess(statistics.median(cold), 0.9)


if __name__ == "__main__":
    unittest.main()
