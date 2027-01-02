"""A repository with specs on its `quenching` branch and a prepared database beside them, for `move-store`.

Not named `test*.py`, therefore never collected as a test."""
from __future__ import annotations

import contextlib
import io
import json

import _paths  # noqa: F401
import _postgres
from _pg_repo import PgRepo, forget

from quenching.specs.backends.git import open_git_to_move
from quenching.specs.backends.postgres import open_postgres_to_move
from quenching.specs.commands import cli

CLOSED = {"moved", "receiving"}


class MoveRepo(PgRepo):
    """`self.repo` declares git and the address of the database, and holds four specs."""

    def setUp(self):
        super().setUp()
        config = self.declaration()
        del config["backend"]
        self.declare(config)
        for number in range(1, 5):
            self.ok("specs", "new", f"Spec {number}", stdin=f"## Problem\n\nação {number}\n")
        self.ok("specs", "section", "4", "Outcome", "--write", stdin="left\n")
        self.ok("specs", "promote", "4", "--to", "archive", "--outcome", "abandoned", "--force")
        self.ok("specs", "milestone-set", "m1", "--name", "First")
        self.ok("specs", "finding-new", "--title", "A finding", "--severity", "low", "--effect", "e",
                "--recommendation", "r", "--stage", "build", "--spec", "1")
        self.ok("specs", "push")

    def here(self, *argv) -> tuple[int, dict]:
        """One `cq specs` verb in this process, where a test may stop it on the way."""
        forget()
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.root, *argv, "--json"])
        forget()
        return code, json.loads(said.getvalue())

    def move(self, to: str, *more, code: int = 0) -> dict:
        got, said = self.here("move-store", "--to", to, *more)
        self.assertEqual(code, got, said)
        return said

    @contextlib.contextmanager
    def opened(self, kind: str):
        store, refusal = (open_git_to_move if kind == "git" else open_postgres_to_move)(self.root)
        self.assertEqual({}, refusal)
        try:
            yield store
        finally:
            if kind == "postgres":
                store.close()

    def whole(self, kind: str):
        with self.opened(kind) as store:
            return store.read_whole()

    def states(self) -> dict:
        return {kind: self.whole(kind).state for kind in ("git", "postgres")}

    def named(self) -> str | None:
        return json.loads((self.repo / ".agents" / "quenching.json").read_text(encoding="utf-8")).get("backend")

    def ask(self, sql: str):
        return self.server.ask(sql.replace("{name}", _postgres.literal(self.repository)))
