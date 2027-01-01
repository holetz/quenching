"""Two repositories of one Postgres database, each with a clone of its own under `<owner>/<repo>`.

Not named `test*.py`, therefore never collected as a test."""
from __future__ import annotations

import json
import pathlib

from _pg_repo import PgRepo, forget

import _postgres


class TwoRepositories(PgRepo):
    """`self` is the first, `acme/<a>`; `self.other_dir` the clone of the second, `acme/<b>`. The `origin` of
    each ends in its name, under `stores/`."""

    def setUp(self):
        super().setUp()
        self.other = f"acme/{_postgres.repository()}"
        self.server.run(f"update quenching.repository set name = {_postgres.literal(self.other)} "
                        f"where name = {_postgres.literal(self.other.split('/')[1])}")
        self.other_dir = self.clone("other", self.other)
        # a sibling store on git is looked for beside this `origin`
        mine = self.top / "stores" / f"{self.repository}.git"
        self.git("init", "-q", "--bare", "-b", "main", str(mine), cwd=self.top)
        self.git("remote", "set-url", "origin", str(mine))

    def clone(self, folder: str, repository: str, document: dict | None = None) -> pathlib.Path:
        """A code repository at `<top>/<folder>` whose `origin` is `<top>/stores/<repository>.git`."""
        origin, repo = self.top / "stores" / f"{repository}.git", self.top / folder
        origin.parent.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.top)
        self.git("init", "-q", "-b", "main", str(repo), cwd=self.top)
        for key, value in (("user.name", "Ana"), ("user.email", "ana@example.com")):
            self.git("config", key, value, cwd=repo)
        self.git("remote", "add", "origin", str(origin), cwd=repo)
        (repo / ".agents").mkdir()
        (repo / ".agents" / "quenching.json").write_text(json.dumps(
            document or self.declaration(repository=repository)), encoding="utf-8")
        self.git("add", "-A", cwd=repo)
        self.git("commit", "-q", "-m", "Declare the store", cwd=repo)
        self.git("push", "-q", "origin", "main", cwd=repo)
        return repo

    def at(self, repo: pathlib.Path, *argv) -> dict:
        code, answer = self.cq(*argv, cwd=repo)
        self.assertEqual(0, code, answer)
        return answer

    def there(self, *argv) -> dict:
        """`cq` in the clone of the second repository."""
        return self.at(self.other_dir, *argv)

    def rows(self, repository: str) -> dict:
        """Every row of `repository`, as the database holds it."""
        tables = ("spec", "spec_section", "spec_task", "store_file", "store_log", "claim", "spec_link",
                  "finding", "element", "event")
        held = {table: self.server.ask(
            f"select coalesce(string_agg(to_jsonb(t)::text, '|' order by to_jsonb(t)::text), '') from "
            f"quenching.{table} t where repository = {_postgres.literal(repository)}") for table in tables}
        held["repository"] = self.server.ask("select to_jsonb(r)::text from quenching.repository r where "
                                             f"name = {_postgres.literal(repository)}")
        forget()
        return held
