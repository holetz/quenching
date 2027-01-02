"""The views of `quenching_v1` show the open repositories, `repository` tells the state of each, and the step
that brings it takes no view, column or grant from a database that had the views."""
import contextlib
import io
import json
import pathlib
import shutil
import tempfile
import unittest
import uuid
from dataclasses import replace
from unittest import mock

import _paths  # noqa: F401
from _pg_derived import Filled, as_role
from _pg_repo import PgRepo, forget

from quenching.specs import store
from quenching.specs.backends import postgres
from quenching.specs.commands import cli, database

HOW_TO = pathlib.Path(__file__).resolve().parents[2] / "docs" / "how-to" / "keep-specs-in-postgres.md"
#: The views that hold rows of a repository, and no row of one that is not open.
ROWS_OF = tuple(view for view in database.VIEWS + database.TEXT_VIEWS if view != "repository")


class Open(Filled):
    def setUp(self):
        super().setUp()
        self.fill()

    def counts(self, repository: str) -> dict:
        return {view: int(self.sql(f"select count(*) from quenching_v1.{view} where repository = "
                                   f"'{repository}'")) for view in ROWS_OF}

    def mark(self, state: str) -> None:
        self.sql(f"update quenching.repository set state = '{state}' where name = '{self.repository}'")

    def told(self) -> str:
        return self.sql(f"select state from quenching_v1.repository where repository = '{self.repository}'")

    def test_a_repository_that_is_not_open_has_a_state_and_no_rows(self):
        other = f"{self.repository}-other"
        self.sql(f"insert into quenching.repository (name) values ('{other}')")
        self.addCleanup(self.sql, f"delete from quenching.repository where name = '{other}'")
        shown = self.counts(self.repository)
        self.assertTrue(all(shown.values()), shown)
        for state in ("moved", "receiving"):
            with self.subTest(state):
                self.mark(state)
                self.assertEqual({view: 0 for view in ROWS_OF}, self.counts(self.repository))
                self.assertEqual(state, self.told())
                self.assertEqual("open", self.sql("select state from quenching_v1.repository where repository = "
                                                  f"'{other}'"))
        self.mark("open")
        self.assertEqual(shown, self.counts(self.repository))


class Upgrade(PgRepo):
    def setUp(self):
        super().setUp()
        self.empty = f"quenching_{uuid.uuid4().hex[:12]}"
        self.server.run(f"create database {self.empty} encoding 'UTF8' template template0")
        self.addCleanup(self.server.run, f"drop database if exists {self.empty} with (force)", False)
        self.declare(database=self.empty)

    def sql(self, sql: str) -> str:
        return replace(self.server, database=self.empty).ask(sql)

    def shape(self) -> tuple[str, str]:
        """`(columns, grants)` of the views, each as the catalogue lists them."""
        return (self.sql("select json_agg(array[table_name, column_name, data_type, ordinal_position::text] order "
                         "by table_name, ordinal_position) from information_schema.columns where table_schema = "
                         "'quenching_v1'"),
                self.sql("select json_agg(array[table_name, grantee, privilege_type] order by table_name, "
                         "grantee, privilege_type) from information_schema.role_table_grants where table_schema "
                         "= 'quenching_v1'"))

    def role(self, kind: str) -> str:
        name = f"{kind}_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {name} login password 'reader-secret'")
        self.addCleanup(self.server.run, f"drop role {name}", False)
        self.addCleanup(self.sql, f"drop owned by {name}")
        return name

    def test_a_database_of_the_step_before_keeps_every_view_column_and_grant(self):
        before = tempfile.TemporaryDirectory()
        self.addCleanup(before.cleanup)
        for step in (1, 2, 3, 4):
            shutil.copy(postgres.shape_steps()[step], before.name)
        plain, texts = self.role("reader"), self.role("texts")
        views = tuple(view for view in database.VIEWS if view != "repository")
        with mock.patch.object(postgres, "SHAPE_DIR", pathlib.Path(before.name)), \
                mock.patch.object(database, "VIEWS", views):
            for extra in ((), ("--reader", plain), ("--reader", texts, "--with-texts")):
                forget()
                code, said = self.here(*extra)
                self.assertEqual(0, code, said)
        columns, grants = (json.loads(held) for held in self.shape())
        forget()
        code, said = self.here()
        self.assertEqual((0, [5, 6]), (code, said["steps"]), said)
        now_columns, now_grants = (json.loads(held) for held in self.shape())
        self.assertEqual(columns, [row for row in now_columns if row[0] != "repository"])
        self.assertEqual(grants, [row for row in now_grants if row[0] != "repository"])
        forget()
        self.assertEqual(0, self.here("--reader", plain)[0])
        reader = replace(as_role(self.server, plain), database=self.empty)
        self.assertEqual("open", reader.ask("select state from quenching_v1.repository"))

    def test_the_options_of_a_view_are_lost_by_a_step_and_the_how_to_says_it(self):
        before = tempfile.TemporaryDirectory()
        self.addCleanup(before.cleanup)
        for step in (1, 2, 3, 4):
            shutil.copy(postgres.shape_steps()[step], before.name)
        views = tuple(view for view in database.VIEWS if view != "repository")
        with mock.patch.object(postgres, "SHAPE_DIR", pathlib.Path(before.name)), \
                mock.patch.object(database, "VIEWS", views):
            self.assertEqual(0, self.here()[0])
        self.sql("alter view quenching_v1.spec set (security_barrier=true)")
        self.sql("comment on view quenching_v1.spec is 'kept'")
        forget()
        self.assertEqual(0, self.here()[0])
        self.assertEqual("|kept", self.sql("select array_to_string(reloptions, ','), obj_description(oid) from "
                                           "pg_class where oid = 'quenching_v1.spec'::regclass"))
        self.assertIn("security_barrier", HOW_TO.read_text(encoding="utf-8"))

    def test_the_how_to_says_what_the_process_list_shows(self):
        shown = self.declared_address()
        for part in ("host=", "port=", "dbname=", "user="):
            self.assertIn(part, shown)
        self.assertNotIn(self.server.password, shown)
        self.assertIn("whoever lists the processes", HOW_TO.read_text(encoding="utf-8"))

    def declared_address(self) -> str:
        """The argument of `psql` that holds the address."""
        address, _, refusal = store.postgres_address(self.root)
        self.assertFalse(refusal)
        return address.logging_in().conninfo()

    def here(self, *argv) -> tuple[int, dict]:
        """`prepare --write` in this process, where the steps and views of before can be put in its place."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.root, "database", "prepare", "--write", *argv, "--json"])
        return code, json.loads(said.getvalue())


if __name__ == "__main__":
    unittest.main()
