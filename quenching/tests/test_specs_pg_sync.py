"""The sync points on a Postgres store: a write is everybody's when it answers, so each of them says so
and fails nothing, and a verb that acts on the code asks the store before it acts."""
from __future__ import annotations

import unittest

import _paths  # noqa: F401
from _pg_repo import PgRepo

SAVED = "every write is already saved"
HANDOFF = "".join(f"## {name}\n\ntext\n\n" for name in (
    "Last Request", "Next Actions"))


class SyncPoints(PgRepo):
    def setUp(self):
        super().setUp()
        self.ok("specs", "new", "Greet", "--complexity", "low")
        self.git("checkout", "-q", "-b", "feat/1-greet")
        (self.repo / "hello.txt").write_text("hello\n", encoding="utf-8")
        self.git("add", "hello.txt")
        self.git("commit", "-q", "-m", "Write the greeting")

    def no_refs(self) -> None:
        for at in (self.repo, self.origin):
            self.assertEqual("", self.git("for-each-ref", "--format=%(refname)", "refs/quenching/", cwd=at))

    def test_specs_push_has_nothing_to_send(self):
        self.assertEqual(([], []), (lambda s: (s["sent"], s["dropped"]))(self.ok("specs", "push")))
        self.assertIn(SAVED, self.raw("specs", "push").stdout)
        self.no_refs()

    def test_git_push_says_the_store_is_saved(self):
        said = self.ok("git", "push", "feat/1-greet")
        self.assertEqual((True, SAVED), (said["specs"]["ok"], said["specs"]["skipped"]), said)
        self.git("commit", "-q", "--allow-empty", "-m", "More")
        self.assertIn(SAVED, self.raw("git", "push", "feat/1-greet").stdout)
        self.no_refs()

    def test_a_capture_and_a_status_speak_of_nothing_unsent(self):
        said = self.ok("specs", "new", "Another")
        self.assertNotIn("idProvisional", said)
        status = self.ok("specs", "status", "1")
        self.assertFalse(status.get("pending"), status)
        self.no_refs()

    def test_the_handoff_says_its_text_is_saved(self):
        draft = self.top / "handoff.md"
        draft.write_text(HANDOFF, encoding="utf-8")
        for push in ((), ("--push",)):
            said = self.ok("specs", "handoff", "write", "--from", str(draft), "--spec", "1", "--lang", "en", *push)
            self.assertEqual((True, False, False), (said["saved"], said["sent"], said["local"]), said)
            self.assertIn("saved in the store", said["block"])
            self.assertNotIn("not sent", said["block"])
        self.no_refs()

    def test_a_branch_is_own_with_no_store_ref_to_check(self):
        self.ok("specs", "record", "1", "branch", "--set", "base=main", "--set", "work=feat/1-greet")
        said = self.ok("git", "state", "--spec", "1")
        self.assertEqual((True, "record", []), (said["isolation"]["own"], said["isolation"]["why"], said["errors"]))

    def test_a_store_that_does_not_answer_stops_a_publication_before_it(self):
        self.declare(port=1)
        code, said = self.cq("git", "push", "feat/1-greet")
        self.assertEqual((2, "sp-pg-unreachable"), (code, said["code"]), said)
        self.assertEqual("", self.git("for-each-ref", "--format=%(refname)", "refs/heads/feat", cwd=self.origin))
        code, said = self.cq("git", "commit", "--path", "hello.txt", "--subject", "x", "--spec", "1", "--task", "1.1")
        self.assertEqual(2, code, said)
        self.assertIn("gave no answer", said["message"])
        self.assertEqual("Write the greeting", self.git("log", "-1", "--format=%s"), "it committed")


if __name__ == "__main__":
    unittest.main()
