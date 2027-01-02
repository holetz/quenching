"""The views of `quenching_v1` agree with `cq`, and a reader gets them and nothing else."""
import json
import unittest
import uuid

from _pg_derived import Filled, as_role
from _pg_repo import forget


class Views(Filled):
    def setUp(self):
        super().setUp()
        self.fill()

    def view(self, sql: str) -> list:
        return json.loads(self.sql(f"select coalesce(jsonb_agg(to_jsonb(q)), '[]') from ({sql}) q"))

    def of(self, name: str, order: str) -> list:
        return self.view(f"select * from quenching_v1.{name} where repository = '{self.repository}' order by {order}")

    def test_specs_and_findings_agree_with_cq(self):
        listed = {row["id"]: row for row in self.ok("specs", "list", "--full")["specs"]}
        for row in self.of("spec", "id"):
            said = listed.pop(row["id"])
            self.assertEqual([said["title"], said["phase"], said["stage"], said["level"]],
                             [row["title"], row["phase"], row["stage"], row["level"]])
        self.assertEqual({}, listed)
        found = {f["id"]: f for f in self.ok("specs", "findings", "--closed")["findings"]}
        for row in self.of("finding", "id"):
            said = found.pop(row["id"])
            self.assertEqual(
                [said["status"]["state"], said["severity"], said["theme"], said["source"]["spec"]],
                [row["state"], row["severity"], row["theme"], row["spec"]])
            self.assertEqual(said["ageDays"], row["age_days"])
        self.assertEqual({}, found)

    def test_composition_dependencies_and_what_depends_on_the_day(self):
        member = self.of("composition", "spec")[0]
        self.assertEqual([int(self.first), self.second, "plans"],
                         [member["spec"], member["member"], member["member_phase"]])
        self.assertEqual([1], [row["members"] for row in self.of("member_count", "spec")])
        self.assertEqual([self.third], [row["depends_on"] for row in self.of("dependency", "spec")])
        self.assertEqual(["past"], [row["state"] for row in self.of("milestone", "id")])
        self.assertTrue(self.of("activity", "at"))
        for name in ("section", "task", "objective", "project", "step"):
            self.of(name, "repository")

    def role(self) -> str:
        name = f"reader_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {name} login password 'reader-secret'")
        self.addCleanup(self.server.run, f"drop role {name}", False)
        self.addCleanup(self.sql, f"drop owned by {name}")
        return name

    def test_a_reader_reads_the_views_and_writes_nothing(self):
        role = self.role()
        self.ok("specs", "database", "prepare", "--write", "--reader", role)
        reader = as_role(self.server, role)
        self.assertEqual("3", reader.ask(f"select count(*) from quenching_v1.spec where repository = "
                                         f"'{self.repository}'"))
        refused = ("select * from quenching.spec", "select * from quenching_v1.section_text",
                   "select * from quenching_v1.task_text", "update quenching_v1.spec set title = 'x'",
                   "delete from quenching_v1.finding", "insert into quenching_v1.section (spec) values (1)",
                   "create view quenching_v1.mine as select 1")
        for sql in refused:
            with self.subTest(sql):
                self.assertNotEqual(0, reader.run(sql, check=False).returncode)
        forget()
        self.ok("specs", "database", "prepare", "--write", "--reader", role, "--with-texts")
        self.assertIn("a secret of the text", reader.ask("select string_agg(text, '') from "
                                                         "quenching_v1.section_text"))
        self.assertNotEqual(0, reader.run("select * from quenching.spec_section", check=False).returncode)
        forget()
        self.ok("specs", "database", "prepare", "--write", "--reader", role)
        self.assertNotEqual(0, reader.run("select * from quenching_v1.section_text", check=False).returncode)

    def test_a_reader_that_already_reads_the_tables_is_said(self):
        role = self.role()
        self.assertEqual([], self.ok("specs", "database", "prepare", "--write", "--reader", role)["alreadyReads"])
        self.sql(f"grant usage on schema quenching to {role}")
        self.sql(f"grant select on quenching.spec_section to {role}")
        self.sql(f"grant select (title) on quenching.spec to {role}")
        forget()
        for argv in ((), ("--write",)):
            said = self.ok("specs", "database", "prepare", "--reader", role, *argv)
            self.assertEqual(["quenching.spec", "quenching.spec_section"], said["alreadyReads"], said)

    def test_a_role_that_writes_is_no_reader(self):
        role = self.role()
        self.ok("specs", "database", "prepare", "--write", "--grant", role)
        for argv, code in ((("--reader", role), "sp-pg-reader-writes"),
                           (("--reader", self.server.user), "sp-pg-reader-writes"),
                           (("--reader", "public"), "sp-pg-role-name"),
                           (("--with-texts",), "sp-pg-reader")):
            with self.subTest(argv):
                exit_, said = self.cq("specs", "database", "prepare", "--write", *argv)
                self.assertEqual((2, code), (exit_, said["code"]), said)


if __name__ == "__main__":
    unittest.main()
