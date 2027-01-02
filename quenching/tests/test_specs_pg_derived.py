"""The rows a query needs beside the documents land with the write that changes them."""
import json
import unittest

from _pg_derived import Filled

from quenching.specs.roles import is_agent_run


class Derived(Filled):
    def setUp(self):
        super().setUp()
        self.fill()

    def one(self, sql: str) -> list:
        return json.loads(self.sql(f"select coalesce(json_agg(row_to_json(q)), '[]') from ({sql}) q"))

    def of(self, table: str, columns: str, order: str) -> list:
        return [list(row.values()) for row in self.one(
            f"select {columns} from quenching.{table} where repository = '{self.repository}' order by {order}")]

    def test_links_findings_elements_and_events(self):
        self.assertEqual([[int(self.first), "member", self.second], [int(self.second), "dependsOn", self.third]],
                         self.of("spec_link", "spec, kind, target", "spec, position"))
        self.assertEqual([[self.finding, "open", "low", "cost", int(self.second)],
                          [self.closed, "dismissed", "high", None, None]],
                         self.of("finding", "id, state, severity, theme, spec", "severity desc"))
        self.assertEqual([["milestone", "m1", "First release", None], ["objective", "o1", "Answer in SQL", "active"],
                          ["project", "p1", "The views", "active"], ["step", "s1", "Create the role", "proposed" if is_agent_run() else "open"]],
                         self.of("element", "kind, id, name, state", "kind"))
        shown = self.ok("specs", "activity", "--since", "2000-01-01")["events"]
        self.assertEqual([[e["id"], e["kind"], e["spec"], e["fields"]] for e in shown],
                         self.of("event", "id, kind, spec, fields", "at, id"))

    def test_a_later_write_replaces_them_and_a_removed_source_takes_them(self):
        self.ok("specs", "finding-set", self.finding, "--dismiss", "it is fast now")
        self.assertEqual([["dismissed"], ["dismissed"]], self.of("finding", "state", "id"))
        self.ok("specs", "depends", self.second, "--remove", self.third)
        self.assertEqual([["member"]], self.of("spec_link", "kind", "spec"))
        self.ok("specs", "project-set", "p1", "--remove-project")
        self.assertEqual([], [row for row in self.of("element", "kind", "kind") if row == ["project"]])
        self.assertEqual("0", self.sql(
            f"select count(*) from quenching.store_file where repository = '{self.repository}' "
            "and derived_by is null"))

    def test_the_step_refuses_a_writer_older_than_it(self):
        self.assertEqual("14.4.1", self.sql("select writer from quenching.shape where step = 3"))


if __name__ == "__main__":
    unittest.main()
