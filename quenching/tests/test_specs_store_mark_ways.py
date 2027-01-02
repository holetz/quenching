"""Every way to the `quenching` branch asks whether this clone used Postgres (spec 3408)."""
import os
import unittest

import _paths  # noqa: F401
from _mark_repo import GIT, REFUSED, MarkRepo

from quenching.git.push import store_gate
from quenching.specs import claims, store_loan
from quenching.specs.commands.push import sync_store
from quenching.specs.proven_no import BackendRefusal, prove_no


class Ways(MarkRepo):
    """Each test runs over a file that names no store, after Postgres, and then with no mark."""

    def setUp(self):
        super().setUp()
        self.write(GIT)
        self.assertEqual((0, None), self.said("specs", "new", "One"))   # it waits in this clone
        self.used_postgres()
        self.write("{}")

    def unmarked(self) -> None:
        self.write(GIT)
        store_gate(self.root)
        self.assertEqual([], self.marks())
        self.write("{}")
        self.new_process()

    def sent(self) -> bool:
        """Whether the spec is on `origin`; its branch is there since `new` took the id."""
        return "specs/1.md" in self.git("ls-tree", "-r", "--name-only", "quenching", cwd=self.origin).split()

    def test_the_sender_of_the_portal(self):
        self.assertIsNone(store_loan._send(self.root))
        self.assertIsNone(store_loan.send_state(self.root))
        self.assertFalse(self.sent())
        self.unmarked()
        self.assertIsNone(store_loan._send(self.root))
        self.assertTrue(self.sent())

    def test_the_sync_of_a_publication(self):
        self.assertEqual(REFUSED[1], sync_store(self.root)["code"])
        self.assertEqual(REFUSED[1], store_gate(self.root)["code"])
        self.unmarked()
        self.assertEqual({}, store_gate(self.root))
        self.assertTrue(sync_store(self.root)["ok"])

    def test_the_migration_refuses_before_it_asks_the_tracker(self):
        folder, asked = self.top / "bin", self.top / "asked"
        folder.mkdir()
        gh = folder / "gh"
        gh.write_text(f"#!/bin/sh\necho x >> '{asked}'\nexit 1\n", encoding="utf-8")
        gh.chmod(0o755)
        os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]      # `setUp` puts it back
        argv = ("specs", "migrate", "--to", "git", "--from", "github", "--write")
        for text in ("{}", '{"backend": "github"}'):
            self.write(text)
            self.assertEqual(REFUSED, self.said(*argv))
        self.assertFalse(asked.exists())

    def test_the_claims(self):
        with self.assertRaises(claims.ClaimError) as refused:
            claims.open_store(self.root)
        self.assertEqual(REFUSED[1], refused.exception.code)
        self.file.unlink()
        with self.assertRaises(claims.ClaimError) as refused:
            claims.open_store(self.root)
        self.assertEqual(REFUSED[1], refused.exception.code)
        self.write("{}")
        self.unmarked()
        self.assertIsInstance(claims.open_store(self.root), claims.Store)

    def test_the_preflight_fails_the_store_and_writes_no_probe(self):
        def checks() -> dict:
            _, answer = self.cq("git", "preflight", "--probe-claims")
            return {check["id"]: check for check in answer["checks"]}
        said = checks()
        self.assertEqual(("fail", REFUSED[1]), (said["store"]["status"], said["store"]["reason"]))
        self.assertEqual("skipped", said["claims"]["status"])
        self.unmarked()
        said = checks()
        self.assertEqual(("ok", "ok"), (said["store"]["status"], said["claims"]["status"]))

    def test_a_proof_that_reads_the_branch(self):
        with self.assertRaises(BackendRefusal):
            prove_no(self.root, lambda store: True)

    def test_doctor_gives_an_error(self):
        code, answer = self.cq("specs", "doctor")
        self.assertEqual((1, ["error"]), (code, [f["severity"] for f in answer["findings"]
                                                 if f["code"] == REFUSED[1]]))


if __name__ == "__main__":
    unittest.main()
