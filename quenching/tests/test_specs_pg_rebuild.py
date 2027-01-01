"""`cq specs database rebuild` derives every row again from the documents, and `doctor` says when."""
import unittest
from unittest import mock

from _pg_derived import Filled
from _pg_repo import forget

from quenching.specs.backends import postgres


class Rebuild(Filled):
    def setUp(self):
        super().setUp()
        self.fill()

    def lose(self) -> None:
        where = f"where repository = '{self.repository}'"
        for table in ("spec_link", "finding", "element", "event", "spec_task"):
            self.sql(f"delete from quenching.{table} {where}")
        for table in ("store_file", "store_log"):
            self.sql(f"update quenching.{table} set derived_by = null {where}")
        self.sql("update quenching.spec set derived_by = 'older', lean = null, title = 'stale', records = null "
                 f"{where}")

    def stale(self) -> list:
        return [f for f in self.ok("specs", "doctor")["findings"] if f["code"] == "sp-pg-derived-stale"]

    def test_the_rows_come_back_the_same(self):
        before = self.rows()
        self.assertEqual([], self.stale())
        self.lose()
        said = self.stale()
        self.assertEqual(1, len(said), said)
        self.assertIn("cq specs database rebuild --write", said[0]["remedy"])
        shown = self.ok("specs", "database", "rebuild")
        self.assertEqual((False, 3), (shown["write"], shown["stale"]["specs"]))
        self.assertNotEqual(before, self.rows())
        documents = self.sql(f"select md5(string_agg(version, '' order by id)) from quenching.spec "
                             f"where repository = '{self.repository}'")
        done = self.ok("specs", "database", "rebuild", "--write")["rebuilt"]
        self.assertEqual(3, done["specs"])
        self.assertEqual(before, self.rows())
        self.assertEqual([], self.stale())
        self.assertEqual(documents, self.sql(f"select md5(string_agg(version, '' order by id)) from quenching.spec "
                                             f"where repository = '{self.repository}'"))

    def test_in_batches_smaller_than_the_store(self):
        before = self.rows()
        self.lose()
        forget()
        store = postgres.open_postgres_backend(self.root)[0]
        with mock.patch.object(postgres, "REBUILD_BATCH", 2):
            store.rebuild()
        self.assertEqual(before, self.rows())

    def test_a_marked_repository_takes_no_rebuild(self):
        self.sql(f"update quenching.repository set state = 'moved' where name = '{self.repository}'")
        code, said = self.cq("specs", "database", "rebuild", "--write")
        self.assertEqual(2, code, said)


if __name__ == "__main__":
    unittest.main()
