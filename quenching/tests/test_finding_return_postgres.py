"""`cq specs finding-return` from a repository that keeps its specs in Postgres, where nothing waits to be
sent (finding 20270101-b81e20c0). Quenching is a local bare repository, and `gh` is a script of this test."""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import PgRepo, forget

from quenching.specs import claims
from quenching.specs import finding_return as model
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli


class FromPostgres(PgRepo):
    def setUp(self):
        super().setUp()
        self.home, seat, tools = self.top / "home.git", self.top / "seat", self.top / "tools"
        self.git("init", "-q", "--bare", str(self.home), cwd=self.top)
        self.git("clone", "-q", str(self.home), str(seat), cwd=self.top)
        for key, value in (("user.name", "Rui"), ("user.email", "rui@example.com")):
            self.git("config", key, value, cwd=seat)
        GitBackend(str(seat)).create_spec("plans", "---\ntitle: Q\ndate: 2026-01-02\n---\n\n# Q\n\n## Problem\n\nx\n")
        tools.mkdir()
        (tools / "gh").write_text("#!/bin/sh\necho true\n", encoding="utf-8")
        (tools / "gh").chmod(0o755)
        for patch in (mock.patch.object(model, "URL", pathlib.Path(self.home).as_uri()),
                      mock.patch.dict(os.environ, {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                                                   "QUENCHING_AGENT": "0"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.ident = self.ok("specs", "finding-new", "--title", "A refusal that is wrong", "--severity", "high",
                             "--effect", "e", "--recommendation", "r", "--stage", "session", "--about-flow",
                             "specs/execute", "--about-step", "5i", "--about-code", "sp-git-stale-write",
                             "--defect", "wrong-refusal")["id"]

    def verb(self, *argv) -> dict:
        git_mod._STORES.clear()
        claims.invalidate()
        forget()
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.root, "finding-return", *argv, "--json"])
        self.assertEqual(0, code, said.getvalue())
        return json.loads(said.getvalue())

    def test_it_is_shown_sent_and_marked_returned(self):
        plan = self.verb()
        self.assertEqual([self.ident], [one["id"] for one in plan["waiting"]])
        sent = self.verb("--write", "--plan", plan["digest"], "--by", "human-in-context")
        self.assertIsNone(sent["kept"])
        self.assertEqual([{"id": self.ident, "copied": True, "marked": True}], sent["results"])
        copied = subprocess.run(["git", "ls-tree", "-r", "--name-only", "quenching"], cwd=self.home, check=True,
                                capture_output=True, text=True).stdout
        self.assertIn(self.ident, copied)
        self.assertEqual([], self.ok("specs", "findings")["findings"])      # the verb that lists the open ones
        self.assertEqual([], self.verb()["waiting"])
        self.assertFalse(self.has_store_branch())


if __name__ == "__main__":
    unittest.main()
