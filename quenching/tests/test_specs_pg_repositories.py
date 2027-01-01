"""Which repository of a Postgres store a clone is: its `origin`, `--share` and `rename-repository`."""
import json
import pathlib
import unittest
import uuid
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import SECRET, PgRepo, forget

from quenching.specs import backends
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.members import compare_origins, origin_address, origin_identity

DOCUMENT = "---\ntitle: One\ndate: 2026-01-02\n---\n\n# One\n\n## Problem\n\nx\n"


class Identity(unittest.TestCase):
    def test_one_identity_for_every_form_of_an_address(self):
        for url in ("git@github.com:Acme/Widgets.git", "https://github.com/acme/widgets",
                    "ssh://git@github.com:22/acme/widgets.git/", "https://github.com:8443/acme/widgets.git",
                    "https://ana:ghp_secret@github.com/acme/widgets?token=secret#x"):
            with self.subTest(url):
                self.assertEqual("github.com/acme/widgets", origin_identity(url))

    def test_the_forms_of_azure_are_one(self):
        for url in ("https://org@dev.azure.com/org/My%20Project/_git/widgets",
                    "git@ssh.dev.azure.com:v3/org/My Project/widgets",
                    "https://org.visualstudio.com/DefaultCollection/My%20Project/_git/widgets",
                    "org@vs-ssh.visualstudio.com:v3/org/My%20Project/widgets"):
            with self.subTest(url):
                self.assertEqual("dev.azure.com/org/my project/widgets", origin_identity(url))
        self.assertEqual("dev.azure.com/org/widgets/widgets",
                         origin_identity("https://dev.azure.com/org/_git/widgets"))

    def test_what_is_kept_holds_no_credential_and_reads_back_the_same(self):
        for url in ("https://ana:ghp_secret@github.com/acme/widgets.git", "git@gh-work:acme/widgets"):
            kept = origin_address(url)
            self.assertNotIn("secret", kept)
            self.assertEqual(origin_identity(url), origin_identity(kept))

    def test_a_relative_path_is_read_from_the_clone(self):
        self.assertEqual("/srv/git/widgets", origin_identity("../git/widgets.git", "/srv/clone"))

    def test_only_an_ssh_alias_of_the_same_path_cannot_be_compared(self):
        kept = "https://github.com/acme/widgets"
        for url, verdict in (("git@github.com:acme/widgets", "same"), ("git@gh:acme/widgets", "alias"),
                             ("git@github.com-work:acme/widgets", "alias"), ("git@gh:other/widgets", "other"),
                             ("https://gh/acme/widgets", "other"), ("git@gitlab.com:acme/widgets", "other"),
                             ("https://github.com/fork/widgets", "other"), ("", "unknown")):
            with self.subTest(url):
                self.assertEqual(verdict, compare_origins(kept, url))
        self.assertEqual("alias", compare_origins(origin_address("git@gh:acme/widgets"), kept))
        self.assertEqual("same", compare_origins(None, kept))


class Repositories(PgRepo):
    """Over a database of each test, prepared by the command."""

    def setUp(self):
        super().setUp()
        self.database = f"quenching_{uuid.uuid4().hex[:12]}"
        self.server.run(f"create database {self.database} encoding 'UTF8' template template0")
        self.addCleanup(self.server.run, f"drop database if exists {self.database} with (force)", False)
        self.repository = "acme/widgets"
        self.declare(database=self.database)
        self.git("remote", "set-url", "origin", "git@github.com:acme/widgets.git")
        self.ok("specs", "database", "prepare", "--write")

    def sql(self, sql: str) -> str:
        from dataclasses import replace
        return replace(self.server, database=self.database).ask(sql)

    def origin_is(self, url: str) -> None:
        self.git("remote", "set-url", "origin", url)
        forget()

    def test_the_same_repository_by_another_transport_writes(self):
        self.assertEqual("ssh://github.com/acme/widgets", self.sql("select origin from quenching.repository"))
        for url in ("https://ana:secret@github.com/Acme/Widgets", "ssh://git@github.com:22/acme/widgets"):
            self.origin_is(url)
            done = self.raw("specs", "new", "One", "--json")
            self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_a_fork_reads_and_does_not_write(self):
        self.ok("specs", "new", "One")
        self.origin_is("https://github.com/fork/widgets")
        done = self.raw("specs", "list", "--json")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("github.com/fork/widgets", done.stderr)
        for argv in (("specs", "new", "Two"), ("specs", "claim", "acquire", "1"),
                     ("specs", "database", "rebuild", "--write")):
            with self.subTest(argv):
                code, said = self.cq(*argv)
                self.assertEqual((2, "sp-pg-repository-origin"), (code, said["code"]), said)
        self.assertEqual("1|0", self.sql("select (select count(*) from quenching.spec), "
                                         "(select count(*) from quenching.claim)"))
        code, said = self.cq("specs", "doctor")
        self.assertIn("sp-pg-repository-origin", [f["code"] for f in said["findings"]], said)

    def test_a_long_lived_process_keeps_refusing_the_fork(self):
        self.origin_is("https://github.com/fork/widgets")
        for _ in range(2):
            store = backends.open_backend(self.root)[0]
            with self.assertRaises(BackendRefusal) as caught:
                store.create_spec("plans", DOCUMENT)
            self.assertEqual("sp-pg-repository-origin", caught.exception.err["code"])
            backends.reset_listing_cache()

    def test_an_alias_and_a_clone_with_no_origin_are_warned_and_write(self):
        self.origin_is("git@gh-work:acme/widgets.git")
        done = self.raw("specs", "new", "One", "--json")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("alias", done.stderr)
        self.git("remote", "remove", "origin")
        forget()
        done = self.raw("specs", "new", "Two", "--json")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("no `origin`", done.stderr)

    def test_a_person_accepts_the_new_address(self):
        self.origin_is("https://gitlab.com/acme/widgets")
        shown = self.ok("specs", "database", "rename-repository", "acme/widgets", "acme/widgets")
        self.assertEqual({"kept": "github.com/acme/widgets", "becomes": "gitlab.com/acme/widgets"}, shown["origin"])
        self.assertEqual("ssh://github.com/acme/widgets", self.sql("select origin from quenching.repository"))
        self.ok("specs", "database", "rename-repository", "acme/widgets", "acme/widgets", "--write")
        self.ok("specs", "new", "One")

    def test_a_second_repository_is_added_with_share_alone(self):
        self.repository = "acme/gadgets"
        self.declare(database=self.database)
        self.origin_is("https://github.com/acme/gadgets")
        code, said = self.cq("specs", "database", "prepare", "--write")
        self.assertEqual((2, "sp-pg-shared", ["acme/widgets"]), (code, said["code"], said["repositories"]), said)
        self.assertEqual("1", self.sql("select count(*) from quenching.repository"))
        self.ok("specs", "database", "prepare", "--write", "--share")
        self.ok("specs", "database", "prepare", "--write")
        self.repository = "Acme/Widgets"
        self.declare(database=self.database)
        forget()
        code, said = self.cq("specs", "database", "prepare", "--write", "--share")
        self.assertEqual((2, "sp-pg-repository-case"), (code, said["code"]), said)

    def test_a_rename_carries_every_row_and_lists_who_cites_the_old_name(self):
        self.ok("specs", "new", "One")
        self.ok("specs", "claim", "acquire", "1")
        self.sql("insert into quenching.repository (name) values ('acme/other'); "
                 "insert into quenching.spec (repository, id, phase, version, head) "
                 "values ('acme/other', 7, 'plans', 'x', 'after acme/widgets#1\n')")
        tables = ("spec", "spec_section", "store_file", "store_log", "store_write", "event", "claim")
        count = "select " + ", ".join(f"(select count(*) from quenching.{t} where repository = '{{0}}')"
                                      for t in tables)
        before = self.sql(count.format("acme/widgets"))
        shown = self.ok("specs", "database", "rename-repository", "acme/widgets", "acme/tools")
        self.assertEqual([{"repository": "acme/other", "id": 7}], shown["cite"], shown)
        self.assertEqual(before, self.sql(count.format("acme/widgets")), "shown and not applied")
        self.ok("specs", "database", "rename-repository", "acme/widgets", "acme/tools", "--write")
        self.assertEqual(before, self.sql(count.format("acme/tools")))
        self.assertEqual("acme/other\nacme/tools", self.sql("select name from quenching.repository order by name"))
        self.repository = "acme/tools"
        self.declare(database=self.database)
        forget()
        self.assertEqual(["One"], [s["title"] for s in self.ok("specs", "list")["specs"]])
        self.assertEqual("2", str(self.ok("specs", "new", "Two")["id"]))

    def test_a_rename_is_not_taken_over_another_name(self):
        self.sql("insert into quenching.repository (name) values ('acme/other')")
        for argv, refused in ((("acme/widgets", "Acme/Other"), "sp-pg-repository-taken"),
                              (("acme/none", "acme/new"), "sp-pg-repository-unknown"),
                              (("acme/widgets", "a$rename$/b"), "sp-pg-repository-name")):
            with self.subTest(argv):
                code, said = self.cq("specs", "database", "rename-repository", *argv, "--write")
                self.assertEqual((2, refused), (code, said["code"]), said)

    def test_the_daily_role_renames_nothing(self):
        self.ok("specs", "new", "One")
        role = f"daily_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {role} login password 'daily-secret'")
        self.addCleanup(self.server.run, f"drop role {role}", False)
        self.addCleanup(self.sql, f"drop owned by {role}")
        self.ok("specs", "database", "prepare", "--write", "--grant", role)
        user = pathlib.Path(self.top, "user.json")
        held = json.loads(user.read_text())
        held["specs"]["credential"]["postgres"]["user"] = role
        user.write_text(json.dumps(held))
        forget()
        self.git("remote", "set-url", "origin", "https://github.com/fork/widgets")
        with mock.patch.dict("os.environ", {SECRET: "daily-secret"}):
            for new in ("acme/tools", "acme/widgets"):
                code, said = self.cq("specs", "database", "rename-repository", "acme/widgets", new, "--write")
                self.assertEqual((2, "sp-pg-denied"), (code, said["code"]), said)
        self.assertEqual("acme/widgets|ssh://github.com/acme/widgets|1", self.sql(
            "select name, origin, (select count(*) from quenching.spec) from quenching.repository"))


if __name__ == "__main__":
    unittest.main()
