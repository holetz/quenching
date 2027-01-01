"""A Postgres repository with one of each thing the views answer for, written through the real `cq`.

Not named `test*.py`, therefore never collected as a test."""
from __future__ import annotations

from dataclasses import replace

from _pg_repo import PgRepo

#: The derived rows of one repository, table by table, in an order of their own.
ROWS = {"spec_link": "spec, position", "finding": "path", "element": "path", "event": "path, position",
        "spec_task": "spec, position"}


class Filled(PgRepo):
    def sql(self, sql: str) -> str:
        return self.server.ask(sql)

    def rows(self) -> dict[str, str]:
        return {table: self.sql(f"select jsonb_agg(to_jsonb(t) order by {order}) from quenching.{table} t "
                                f"where repository = '{self.repository}'") for table, order in ROWS.items()} | {
            "spec": self.sql("select jsonb_agg(to_jsonb(s) order by id) from (select id, title, stage, level, "
                             "records, lean, tasks_done, tasks_total, derived_by from quenching.spec where "
                             f"repository = '{self.repository}') s")}

    def fill(self) -> None:
        self.first = str(self.ok("specs", "new", "The epic", "--level", "epic")["id"])
        self.second = str(self.ok("specs", "new", "A member")["id"])
        self.third = str(self.ok("specs", "new", "What it waits for")["id"])
        self.ok("specs", "section", self.second, "Problem", "--write", stdin="a secret of the text\n")
        self.ok("specs", "link", "add", self.first, self.second)
        self.ok("specs", "depends", self.second, "--add", self.third)
        found = self.ok("specs", "finding-new", "--title", "The list is slow", "--severity", "low", "--effect",
                        "whoever lists waits for a minute", "--recommendation", "read the rows once", "--stage",
                        "build", "--spec", self.second, "--theme", "cost")
        self.finding = found["finding"]["id"] if "finding" in found else found["id"]
        closed = self.ok("specs", "finding-new", "--title", "Another thing entirely", "--severity", "high",
                         "--effect", "the person loses what was typed", "--recommendation", "keep the draft",
                         "--stage", "session")
        self.closed = closed["finding"]["id"] if "finding" in closed else closed["id"]
        self.ok("specs", "finding-set", self.closed, "--dismiss", "not seen again", "--by", "human-in-context")
        self.ok("specs", "milestone-set", "m1", "--name", "First release", "--due", "2001-01-02")
        self.ok("specs", "okr-set", "o1", "--name", "Answer in SQL", "--start", "2027-01-01", "--end",
                "2027-03-31")
        self.ok("specs", "project-set", "p1", "--name", "The views")
        self.ok("specs", "step-set", "s1", "--name", "Create the role", "--add", self.second, "--due",
                "2027-02-01")


def as_role(server, role: str):
    return replace(server, user=role, password="reader-secret")
