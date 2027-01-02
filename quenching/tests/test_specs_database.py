"""`cq specs database`: what it shows, what preparing runs, and what a `cq` of another shape may do."""
import argparse
import json
import pathlib
import shutil
import tempfile
import unittest
import uuid
from dataclasses import replace
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import SECRET, PgRepo, forget

from quenching.specs.backends import open_backend, postgres
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands import database
from quenching.specs.commands.database import cmd_database, proposed_repository

DOCUMENT = "---\ntitle: One\ndate: 2026-01-02\n---\n\n# One\n\n## Problem\n\nx\n"


class Said:
    """The emitter of a command run in this process."""

    def emit(self, as_json, obj, human):
        self.obj, self.code = obj, None

    def emit_err(self, as_json, err):
        self.obj = err
        return err.get("exit", 1)


class Empty(PgRepo):
    """A repository over a database nobody prepared."""

    def setUp(self):
        super().setUp()
        self.empty = f"quenching_{uuid.uuid4().hex[:12]}"
        self.server.run(f"create database {self.empty} encoding 'UTF8' template template0")
        self.addCleanup(self.server.run, f"drop database if exists {self.empty} with (force)", False)
        self.declare(database=self.empty)

    def sql(self, sql: str) -> str:
        return replace(self.server, database=self.empty).ask(sql)

    def shape_tables(self) -> str:
        return self.sql("select count(*) from pg_tables where schemaname = 'quenching'")

    def test_status_reads_and_prepare_shows_before_it_writes(self):
        code, said = self.cq("specs", "database", "status")
        self.assertEqual((1, {"database": 0, "cq": 6}, False), (code, said["shape"], said["registered"]), said)
        self.assertIn("not prepared", said["missing"][0])
        self.assertEqual("sp-pg-unprepared", self.cq("specs", "list")[1]["code"])
        forget()
        shown = self.ok("specs", "database", "prepare")
        self.assertIn("create schema quenching", shown["sql"])
        self.assertIn(self.repository, shown["sql"])
        self.assertEqual("0", self.shape_tables())
        self.assertNotIn(self.server.password, json.dumps([said, shown]))

    def test_a_database_of_the_step_before_is_upgraded(self):
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        for step in (1, 2):
            shutil.copy(postgres.shape_steps()[step], top.name)
        role = f"daily_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {role} login password 'daily-secret'")
        self.addCleanup(self.server.run, f"drop role {role}", False)
        self.addCleanup(self.sql, f"drop owned by {role}")
        with mock.patch.object(postgres, "SHAPE_DIR", pathlib.Path(top.name)):
            self.assertEqual(0, self.run_here()[0])
        # What `--grant` of that version gave: the tables it had.
        self.sql(f"grant usage on schema quenching to {role}; "
                 f"grant select, insert, update, delete on all tables in schema quenching to {role}")
        forget()
        code, said = self.run_here()
        self.assertEqual((0, [3, 4, 5, 6]), (code, said["steps"]), said)
        # The role of before writes nothing until it is granted the new tables.
        user = pathlib.Path(self.top, "user.json")
        before = user.read_text()
        user.write_text(before.replace(f'"user": "{self.server.user}"', f'"user": "{role}"'))
        with mock.patch.dict("os.environ", {SECRET: "daily-secret"}):
            self.assertEqual((2, "sp-pg-denied"),
                             (lambda code, said: (code, said["code"]))(*self.cq("specs", "new", "Uma spec")))
        user.write_text(before)
        self.assertEqual("0", self.sql("select count(*) from quenching.spec"))
        self.assertEqual(0, self.run_here(grant=role)[0])
        user.write_text(before.replace(f'"user": "{self.server.user}"', f'"user": "{role}"'))
        forget()
        with mock.patch.dict("os.environ", {SECRET: "daily-secret"}):
            self.ok("specs", "new", "Uma spec")

    def test_preparing_twice_changes_nothing_the_second_time(self):
        self.assertEqual(([1, 2, 3, 4, 5, 6], True), (lambda done: (done["steps"], done["registers"]))(
            self.ok("specs", "database", "prepare", "--write")))
        before = self.sql("select xmin, name, origin from quenching.repository")
        again = self.ok("specs", "database", "prepare", "--write")
        self.assertEqual(([], False, ""), (again["steps"], again["registers"], again["sql"]))
        self.assertEqual(before, self.sql("select xmin, name, origin from quenching.repository"))
        said = self.ok("specs", "database", "status")
        self.assertEqual(([], True, "open"), (said["missing"], said["registered"], said["state"]))
        self.assertIn(self.origin.as_posix().lower().removesuffix(".git"), before)
        self.ok("specs", "new", "Uma spec")

    def test_the_daily_role_writes_rows_and_nothing_of_the_shape(self):
        self.ok("specs", "database", "prepare", "--write")
        role = f"daily_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {role} login password 'daily-secret'")
        self.addCleanup(self.server.run, f"drop role {role}", False)
        self.addCleanup(self.sql, f"drop owned by {role}")
        self.ok("specs", "database", "prepare", "--write", "--grant", role)
        user = pathlib.Path(self.top, "user.json")
        user.write_text(user.read_text().replace(f'"user": "{self.server.user}"', f'"user": "{role}"'))
        with mock.patch.dict("os.environ", {SECRET: "daily-secret"}):
            self.assertEqual([], self.ok("specs", "database", "status")["missing"])
            self.ok("specs", "new", "Uma spec")
        daily = replace(self.server, database=self.empty, user=role, password="daily-secret")
        for sql in ("create table quenching.mine (a int)", "update quenching.shape set writer = '0'",
                    "delete from quenching.repository", "drop table quenching.spec"):
            with self.subTest(sql):
                self.assertNotEqual(0, daily.run(sql, check=False).returncode)

    def steps(self, second: str):
        """The shape of this `cq` with one step more, which runs `second`."""
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        folder = pathlib.Path(top.name)
        shutil.copytree(postgres.SHAPE_DIR, folder, dirs_exist_ok=True)
        number = max(postgres.shape_steps()) + 1
        (folder / f"{number:04d}-more.sql").write_text(
            f"{second}\ninsert into quenching.shape (step, writer) values ({number}, '0.0.1');\n", encoding="utf-8")
        return mock.patch.object(postgres, "SHAPE_DIR", folder)

    def run_here(self, grant=None):
        said = Said()
        code = cmd_database(argparse.Namespace(database_cmd="prepare", write=True, grant=grant, reader=None, share=False,
                                               with_texts=False, json=True),
                            self.root, said)
        return code, said.obj

    def test_an_upgrade_that_fails_halfway_leaves_the_previous_version_working(self):
        self.ok("specs", "database", "prepare", "--write")
        with self.steps("create table quenching.half (a int);\nselect 1/0;"):
            code, said = self.run_here()
            self.assertEqual((2, "sp-pg-denied"), (code, said["code"]), said)
        self.assertEqual("", self.sql("select to_regclass('quenching.half')"))
        self.assertEqual("6", self.sql("select max(step) from quenching.shape"))
        self.ok("specs", "new", "Uma spec")

    def test_an_older_shape_is_read_and_takes_no_write(self):
        self.ok("specs", "database", "prepare", "--write")
        self.assertEqual({}, open_backend(self.root)[1])
        with self.steps("create table quenching.more (a int);"):
            forget()
            store = open_backend(self.root)[0]
            self.assertEqual([], store.list_specs())
            with self.assertRaises(BackendRefusal) as caught:
                store.create_spec("plans", DOCUMENT)
            self.assertEqual("sp-pg-shape-old", caught.exception.err["code"])
            self.assertIn("database prepare --write", caught.exception.err["message"])
            self.assertEqual("1", self.sql("select next_id from quenching.repository"), "a number was taken")
            self.assertEqual(0, self.run_here()[0])
            forget()
            open_backend(self.root)[0].create_spec("plans", DOCUMENT)

    def test_a_newer_shape_is_taken_while_it_still_takes_this_cq(self):
        self.ok("specs", "database", "prepare", "--write")
        self.sql("insert into quenching.shape (step, writer) values (9, '1.0.0')")
        self.ok("specs", "new", "Uma spec")
        self.sql("update quenching.shape set writer = '999.0.0' where step = 9")
        for argv in (("specs", "list"), ("specs", "new", "Outra"), ("specs", "database", "prepare", "--write")):
            with self.subTest(argv):
                code, said = self.cq(*argv)
                self.assertEqual((2, "sp-pg-cq-too-old"), (code, said["code"]), said)
                self.assertIn("999.0.0", said["message"])

    def test_the_repository_name_is_proposed_from_origin_and_never_guessed(self):
        document = self.declaration(database=self.empty)
        del document["specs"]["store"]["postgres"]["repository"]
        self.declare(document)
        code, said = self.cq("specs", "database", "prepare")
        self.assertEqual((2, "sp-store-invalid", f"{self.top.name}/origin"),
                         (code, said["code"], said["proposed"]), said)
        for url, name in (("git@github.com:acme/widgets.git", "acme/widgets"),
                          ("https://dev.azure.com/org/project/_git/widgets", "project/widgets"),
                          ("widgets", None)):
            self.assertEqual(name, proposed_repository(url))

    def test_an_azure_address_is_proposed_as_project_and_repository(self):
        for url, name in (("https://org@dev.azure.com/org/project/_git/widgets", "project/widgets"),
                          ("https://dev.azure.com/org/_git/widgets", "widgets/widgets"),
                          ("https://org.visualstudio.com/DefaultCollection/project/_git/widgets", "project/widgets"),
                          ("https://dev.azure.com/org/My%20Project/_git/widgets", None)):
            with self.subTest(url):
                self.assertEqual(name, proposed_repository(url))

    def lose(self, step: str, winner):
        """`prepare --write --share` in this process, where `winner` writes just before the script holding
        `step` runs."""
        real, waiting = database.run_script, [winner]

        def run(address, sql):
            if waiting and step in sql:
                waiting.pop()()
            real(address, sql)

        said = Said()
        with mock.patch.object(database, "run_script", run):
            code = cmd_database(argparse.Namespace(database_cmd="prepare", write=True, grant=None, reader=None,
                                                   share=True, with_texts=False, json=True), self.root, said)
        return code, said.obj

    def test_a_prepare_that_lost_the_shape_says_so(self):
        code, said = self.lose("create schema quenching", lambda: self.ok("specs", "database", "prepare", "--write"))
        self.assertEqual((2, "sp-pg-prepare-raced"), (code, said["code"]), said)

    def test_a_name_taken_meanwhile_is_not_answered_as_registered(self):
        self.ok("specs", "database", "prepare", "--write")
        self.sql("delete from quenching.repository")
        forget()
        code, said = self.lose("insert into quenching.repository (name", lambda: self.sql(
            "insert into quenching.repository (name, origin) values "
            f"('{self.repository}', 'https://example.com/other/one')"))
        self.assertEqual((2, "sp-pg-repository-taken"), (code, said.get("code")), said)
        self.assertIn("example.com/other/one", said["message"])

    def test_another_origin_under_the_same_name_is_said(self):
        self.ok("specs", "database", "prepare", "--write")
        self.git("remote", "set-url", "origin", "https://example.com/other/fork.git")
        code, said = self.cq("specs", "database", "status")
        self.assertEqual(1, code)
        self.assertIn("two repositories may be using one name", said["missing"][0])


if __name__ == "__main__":
    unittest.main()
