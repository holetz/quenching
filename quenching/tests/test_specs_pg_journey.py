"""From nothing to a spec on Postgres: the real `cq` takes one from capture to the archive on an empty
database, and the repository never gets a `quenching` branch. The times of two commands that only read
the configuration are printed for both stores."""
import time
import unittest
import uuid

import _paths  # noqa: F401
from _pg_repo import PgRepo

BODIES = {"Problem": "The greeting is missing.", "Proposal": "Write it.", "Out of Scope": "Other languages.",
          "Impact": "One file.", "Validation": "`true`", "Design": "A file.",
          "Alternatives Considered": "None.", "Open Decisions": "None.", "Risks": "None.",
          "Tasks": "### 1. Work\n\n- [ ] 1.1 Write the greeting\n      files: hello.txt\n      verify: true"}


class Journey(PgRepo):
    def setUp(self):
        super().setUp()
        self.empty = f"quenching_{uuid.uuid4().hex[:12]}"
        self.server.run(f"create database {self.empty} encoding 'UTF8' template template0")
        self.addCleanup(self.server.run, f"drop database if exists {self.empty} with (force)", False)
        self.declare(database=self.empty)
        self.git("commit", "-q", "-am", "Declare the store")
        self.git("push", "-q", "origin", "main")

    def timed(self, *argv) -> float:
        best = None
        for _ in range(3):
            start = time.monotonic()
            self.ok(*argv)
            took = time.monotonic() - start
            best = took if best is None else min(best, took)
        return best

    def test_capture_build_and_archive(self):
        self.ok("specs", "database", "prepare", "--write")
        self.ok("specs", "new", "Greet", "--complexity", "low")
        for heading, body in BODIES.items():
            self.ok("specs", "section", "1", heading, "--write", stdin=body + "\n")
        self.ok("specs", "record", "1", "approved", "--set", "by=orchestrator-forced", "--set", "date=2027-01-01")
        self.git("checkout", "-q", "-b", "feat/1-greet")
        self.ok("specs", "record", "1", "branch", "--set", "base=main", "--set", "work=feat/1-greet")
        (self.repo / "hello.txt").write_text("hello\n", encoding="utf-8")
        self.git("add", "hello.txt")
        self.git("commit", "-q", "-m", "plan/1-greet: 1.1 Write the greeting")
        self.ok("specs", "task", "1", "--check", "1.1", "--subject", "plan/1-greet: 1.1 Write the greeting",
                "--commit", self.git("rev-parse", "--short", "HEAD"))
        self.ok("git", "push", "feat/1-greet")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "feat/1-greet: merge", "feat/1-greet")
        self.git("push", "-q", "origin", "main")
        self.ok("specs", "section", "1", "Outcome", "--write", stdin="Done: the greeting is there.\n")
        self.ok("specs", "record", "1", "swept", "--set", "captured=none", "--set", "declined=0",
                "--set", "date=2027-01-01")
        self.ok("specs", "promote", "1", "--outcome", "done")
        status = self.ok("specs", "status", "1")
        self.assertEqual(("archive", 1, 1), (status["phase"], status["tasks"]["checked"], status["tasks"]["total"]))
        self.assertEqual([], self.ok("specs", "list")["specs"])
        self.assertEqual([], [f for f in self.ok("specs", "doctor")["findings"] if f["severity"] == "error"])
        self.assertFalse(self.has_store_branch())

        on_postgres = {name: self.timed(*argv) for name, argv in
                       (("config show", ("config", "show")), ("git state", ("git", "state")))}
        self.declare({"backend": "git"})
        self.ok("specs", "new", "No ramo")
        on_git = {name: self.timed(*argv) for name, argv in
                  (("config show", ("config", "show")), ("git state", ("git", "state")))}
        for name in on_git:
            print(f"cq {name}: postgres {on_postgres[name]:.3f} s, git {on_git[name]:.3f} s")


if __name__ == "__main__":
    unittest.main()
