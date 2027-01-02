"""Which repository of a Postgres store a clone is: its `origin`, `--share` and `rename-repository`."""
import json
import os
import pathlib
import subprocess
import sys
import time
import unittest
import uuid
from dataclasses import replace
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import CQ, SECRET, PgRepo, forget

from quenching.specs import backends
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.postgres import shape_steps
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

    def test_an_ipv6_host_keeps_its_brackets(self):
        for url in ("ssh://git@[2001:db8::1]:22/acme/widgets.git", "git@[2001:db8::1]:acme/widgets",
                    "https://[2001:db8::1]:8443/acme/widgets"):
            with self.subTest(url):
                self.assertEqual("[2001:db8::1]/acme/widgets", origin_identity(url))
                self.assertEqual("same", compare_origins(origin_address(url), url))

    def test_a_relative_path_is_read_from_the_clone(self):
        self.assertEqual("/srv/git/widgets", origin_identity("../git/widgets.git", "/srv/clone"))

    def verdicts(self, verdict, kept, *urls):
        for url in urls:
            with self.subTest(url):
                self.assertEqual(verdict, compare_origins(kept, url))

    def test_the_same_path_on_another_host_cannot_be_compared(self):
        kept = "https://github.com/acme/widgets"
        self.verdicts("alias", kept, "ssh://git@ssh.github.com:443/acme/widgets.git",
                      "https://www.github.com/acme/widgets", "git@gitlab.com:acme/widgets", "https://gh/acme/widgets")
        self.verdicts("alias", "https://gitlab.com/acme/widgets",
                      "ssh://git@altssh.gitlab.com:443/acme/widgets.git")
        self.verdicts("alias", "https://bitbucket.org/acme/widgets",
                      "ssh://git@altssh.bitbucket.org:443/acme/widgets.git")

    def test_a_path_below_a_prefix_is_the_same_path(self):
        kept = "ssh://git.acme.io/acme/widgets"
        self.verdicts("alias", kept, "https://git.acme.io/scm/acme/widgets.git",
                      "https://git.acme.io/gitlab/acme/widgets", "https://ana@web.acme.io/a/b/acme/widgets")
        self.verdicts("alias", "https://git.acme.io/scm/acme/widgets", "ssh://git@git.acme.io:7999/acme/widgets.git")
        self.verdicts("alias", "http://git.acme.io/scm/acme/widgets", "ssh://git.acme.io/acme/widgets")

    def test_an_ssh_alias_of_the_same_path_cannot_be_compared(self):
        kept = "https://github.com/acme/widgets"
        self.verdicts("alias", kept, "git@gh:acme/widgets", "git@github.com-work:acme/widgets")
        self.assertEqual("alias", compare_origins(origin_address("git@gh:acme/widgets"), kept))

    def test_what_was_the_same_stays_silent(self):
        kept = "https://github.com/acme/widgets"
        self.verdicts("same", kept, "git@github.com:acme/widgets", "ssh://ana@github.com:22/acme/widgets",
                      "https://GitHub.com/Acme/Widgets.git/")
        self.assertEqual("same", compare_origins(None, kept))
        self.verdicts("unknown", kept, "")

    def test_another_path_is_another_repository(self):
        kept = "https://github.com/acme/widgets"
        self.verdicts("other", kept, "https://github.com/other/widgets", "git@gh:other/widgets",
                      "https://github.com/acme/gadgets", "https://github.com/fork/widgets",
                      "https://www.github.com/widgets", "https://gitlab.com/group/widgets",
                      "https://gitlab.com/xacme/widgets", "https://gitlab.com/acme/widgets/more", "/acme/widgets",
                      "/srv/git/acme/widgets")

    def test_a_local_path_and_an_azure_one_are_compared_whole(self):
        self.verdicts("other", "/srv/git/acme/widgets", "/mnt/git/acme/widgets", "/acme/widgets",
                      "https://github.com/acme/widgets", "https://github.com/srv/git/acme/widgets")
        azure = "https://dev.azure.com/org/one/_git/widgets"
        self.verdicts("other", azure, "https://dev.azure.com/org/two/_git/widgets",
                      "git@myazure:v3/org/one/widgets", "https://gh/org/one/widgets")
        self.verdicts("same", azure, "git@ssh.dev.azure.com:v3/org/one/widgets")

    def registered(self, verdict, *pairs):
        """Each `(registered, here)`, the first one kept as `prepare` keeps it."""
        for kept, url in pairs:
            with self.subTest(kept=kept, here=url):
                self.assertEqual(verdict, compare_origins(origin_address(kept), url))

    def test_a_longer_path_over_one_transport_is_another_repository(self):
        at = "@"
        self.registered("other", ("https://gitlab.com/acme/widgets", "https://gitlab.com/group/acme/widgets.git"),
                        (f"ssh://git{at}gitlab.com/group/acme/widgets.git", f"git{at}gitlab.com:acme/widgets.git"),
                        ("http://gitlab.com/acme/widgets", "https://gitlab.com/group/acme/widgets"),
                        ("git://git.acme.io/scm/acme/widgets", "ssh://git.acme.io/acme/widgets"),
                        ("ssh://git.acme.io/acme/widgets", "git://git.acme.io/scm/acme/widgets"))
    def test_an_address_of_azure_that_cannot_be_read_is_compared_whole(self):
        at = "@"
        self.registered("other", (f"ssh://one{at}one.visualstudio.com:22/proj/_ssh/widgets",
                                  f"ssh://two{at}two.visualstudio.com:22/proj/_ssh/widgets"),
                        ("https://dev.azure.com/org/widgets", "https://gh/org/widgets"),
                        ("https://gh/org/widgets", "git://ssh.dev.azure.com/org/widgets"))

    def test_a_file_address_with_a_host_is_a_local_path(self):
        self.registered("other", ("file://localhost/srv/git/acme/widgets.git", "https://github.com/acme/widgets"),
                        ("https://github.com/acme/widgets", "file://localhost/acme/widgets"),
                        ("file://server/acme/widgets", "file://other/acme/widgets"))
        self.registered("same", ("file://localhost/srv/git/acme/widgets", "file://localhost/srv/git/acme/widgets"))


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

    def test_another_door_of_the_host_writes_and_says_it(self):
        for number, url in enumerate(("ssh://git@ssh.github.com:443/acme/widgets.git",
                                      "https://www.github.com/acme/widgets",
                                      "https://git.acme.io/scm/acme/widgets.git"), 1):
            with self.subTest(url):
                self.origin_is(url)
                done = self.raw("specs", "new", f"Spec {number}", "--json")
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(1, done.stderr.count("warning:"), done.stderr)
                self.assertNotIn("an ssh alias", done.stderr)
                code, said = self.cq("specs", "database", "status")
                self.assertEqual(1, code, said)
                self.assertNotIn("an ssh alias", " ".join(said["missing"]))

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

    def clone(self, repository: str) -> pathlib.Path:
        """A clone of its own that declares `repository` in the database of the test."""
        repo = self.top / f"clone-{uuid.uuid4().hex[:8]}"
        self.git("init", "-q", "-b", "main", str(repo), cwd=self.top)
        (repo / ".agents").mkdir()
        (repo / ".agents" / "quenching.json").write_text(json.dumps(self.declaration(
            database=self.database, repository=repository)), encoding="utf-8")
        return repo

    def at_once(self, *names: str, share: bool = True) -> list[tuple[int, dict]]:
        """One `prepare --write` of each name, all past their checks before any writes: a lock that lets
        them read holds their inserts until every one of them waits."""
        clones = [self.clone(name) for name in names]
        where = replace(self.server, database=self.database)
        env = {**os.environ, "PGPASSWORD": where.password}
        holder = subprocess.Popen([where.psql, "-X", "-q", "-w", "-d", f"host={where.host} port={where.port} "
                                   f"user={where.user} dbname={where.database}"], stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, env=env, text=True)
        self.addCleanup(holder.kill)
        holder.stdin.write("begin; lock table quenching.repository in exclusive mode;\n")
        holder.stdin.flush()
        self.until("select count(*) from pg_locks where mode = 'ExclusiveLock' and granted and relation = "
                   "'quenching.repository'::regclass", 1)
        argv = [sys.executable, CQ, "specs", "database", "prepare", "--write", "--json"]
        children = [subprocess.Popen(argv + (["--share"] if share else []), cwd=at, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True) for at in clones]
        for child in children:
            self.addCleanup(child.kill)
        self.until("select count(*) from pg_locks where not granted and relation = "
                   "'quenching.repository'::regclass", len(names))
        holder.communicate("commit;\n", timeout=30)
        done = []
        for child in children:
            out, err = child.communicate(timeout=120)
            done.append((child.returncode, json.loads(out or err)))
        return done

    def until(self, query: str, count: int) -> None:
        stop = time.monotonic() + 60
        while self.sql(query) != str(count):
            self.assertLess(time.monotonic(), stop, query)
            time.sleep(0.05)

    def test_two_prepares_at_once_register_one_of_two_names_that_differ_in_case(self):
        done = self.at_once("acme/twin", "Acme/Twin")
        self.assertEqual([0, 2], sorted(code for code, _ in done), done)
        self.assertEqual(["sp-pg-repository-case"], [said["code"] for code, said in done if code], done)
        self.assertEqual("1", self.sql("select count(*) from quenching.repository where lower(name) = 'acme/twin'"))

    def test_two_prepares_at_once_without_share_add_one_repository(self):
        self.sql("delete from quenching.repository")
        done = self.at_once("acme/one", "acme/two", share=False)
        self.assertEqual([0, 2], sorted(code for code, _ in done), done)
        self.assertEqual(["sp-pg-shared"], [said["code"] for code, said in done if code], done)
        self.assertEqual("1", self.sql("select count(*) from quenching.repository"))

    def test_the_database_refuses_the_second_of_two_names_that_differ_in_case(self):
        done = replace(self.server, database=self.database).run(
            "insert into quenching.repository (name) values ('Acme/Widgets')", check=False)
        self.assertIn(b"repository_name_lower", done.stderr)

    def test_a_database_that_holds_twins_is_refused_unchanged_until_one_is_renamed(self):
        self.sql("drop view quenching_v1.repository; drop index quenching.repository_name_lower; "
                 "delete from quenching.shape where step >= 4; "
                 "insert into quenching.repository (name) values ('Acme/Widgets')")
        held = "select (select string_agg(name, ',' order by name collate \"C\") from quenching.repository), " \
               "(select max(step) from quenching.shape)"
        before = self.sql(held)
        code, said = self.cq("specs", "database", "prepare", "--write")
        self.assertEqual((2, "sp-pg-repository-case"), (code, said["code"]), said)
        self.assertIn("rename-repository", said["message"])
        self.assertEqual(before, self.sql(held))
        self.ok("specs", "database", "rename-repository", "Acme/Widgets", "acme/second", "--write")
        self.ok("specs", "database", "prepare", "--write")
        self.assertEqual("acme/second,acme/widgets|6", self.sql(held))

    def twins_at_shape(self, step: int) -> None:
        """The database as the `cq` of shape `step` left it, with two names that differ in case alone."""
        self.sql("drop schema if exists quenching_v1 cascade; drop schema quenching cascade")
        for number, path in shape_steps().items():
            if number <= step:
                self.sql(path.read_text(encoding="utf-8"))
        for repository, count in (("Acme/T", 1), ("acme/t", 2)):
            self.sql(f"insert into quenching.repository (name, next_id) values ('{repository}', {count + 1})")
            for number in range(1, count + 1):
                self.sql("insert into quenching.spec (repository, id, phase, version, head) values "
                         f"('{repository}', {number}, 'plans', 'x', '{DOCUMENT}')")

    def leave_the_twins_from(self, step: int) -> None:
        self.twins_at_shape(step)
        code, said = self.cq("specs", "database", "prepare", "--write")
        self.assertEqual((2, "sp-pg-repository-case"), (code, said["code"]), said)
        held = "select string_agg(repository || '=' || n, ',' order by repository collate \"C\") from (select " \
               "repository, count(*) as n from quenching.spec group by repository) c"
        self.assertEqual("Acme/T=1,acme/t=2", self.sql(held))
        self.ok("specs", "database", "rename-repository", "Acme/T", "acme/t-old", "--write")
        self.assertEqual("acme/t=2,acme/t-old=1", self.sql(held))
        clones = [self.clone(name) for name in ("acme/t", "acme/t-old")]
        code, said = self.cq("specs", "database", "prepare", "--write", cwd=clones[0])
        self.assertEqual(0, code, said)
        for clone in clones:
            code, said = self.cq("specs", "new", "After", cwd=clone)
            self.assertEqual(0, code, said)
        self.assertEqual("acme/t=3,acme/t-old=2", self.sql(held))

    def test_the_way_out_works_from_shape_1(self):
        self.leave_the_twins_from(1)

    def test_the_way_out_works_from_shape_2(self):
        self.leave_the_twins_from(2)

    def test_the_way_out_works_from_shape_3(self):
        self.leave_the_twins_from(3)

    def test_a_rename_in_case_alone(self):
        self.sql("update quenching.repository set name = 'Acme/Widgets'")
        self.repository = "Acme/Widgets"
        self.declare(database=self.database)
        self.ok("specs", "new", "One")
        self.ok("specs", "database", "rename-repository", "Acme/Widgets", "acme/widgets", "--write")
        self.assertEqual("acme/widgets|1", self.sql(
            "select name, (select count(*) from quenching.spec where repository = r.name) "
            "from quenching.repository r"))

    def test_the_old_name_after_a_rename_is_not_sent_to_register_an_empty_one(self):
        self.ok("specs", "database", "rename-repository", "acme/widgets", "acme/tools", "--write")
        for argv in (("specs", "list"), ("specs", "database", "status")):
            with self.subTest(argv):
                done = self.raw(*argv, "--json")
                self.assertIn("was renamed", done.stdout + done.stderr)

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
