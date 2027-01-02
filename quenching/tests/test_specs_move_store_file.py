"""The repository's file may change while a move copies: it is read again before it is written."""
import json
import unittest
from unittest import mock

import _paths  # noqa: F401
from _move_repo import MoveRepo

from quenching.common import store_mark
from quenching.specs.commands import move_store


class File(MoveRepo):
    def setUp(self):
        super().setUp()
        self.file = self.repo / ".agents" / "quenching.json"

    def moved_while(self, act, code: int, to: str = "postgres") -> dict:
        """Move to `to`, with `act` done to the file between the copy and its writing."""
        run = move_store.Move.run

        def then(move):
            seen = run(move)
            act()
            return seen

        with mock.patch.object(move_store.Move, "run", then):
            return self.move(to, "--write", code=code)

    def test_a_key_set_meanwhile_stays(self):
        config = json.loads(self.file.read_text(encoding="utf-8"))
        said = self.moved_while(lambda: self.declare({**config, "shared": {"git": {"worktreeGuard": True}}}), 0)
        self.assertTrue(said["config"]["applied"])
        held = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(("postgres", True), (held["backend"], held["shared"]["git"]["worktreeGuard"]))

    def test_a_file_that_is_gone_unreadable_or_of_another_store_is_not_written(self):
        config = json.loads(self.file.read_text(encoding="utf-8"))
        for name, text in (("gone", None), ("unreadable", "{ nobody"),
                           ("another", json.dumps({**config, "backend": "elsewhere"}))):
            with self.subTest(name):
                self.file.write_text(json.dumps(config), encoding="utf-8")
                act = self.file.unlink if text is None else \
                    lambda: self.file.write_text(text, encoding="utf-8")
                said = self.moved_while(act, 1)
                self.assertEqual("sp-move-config-not-set", said["code"], said)
                self.assertIn('set `"backend": "postgres"`', said["message"])
                self.assertFalse(said["config"]["applied"])
                self.assertTrue(store_mark.held(self.root))         # the specs are in Postgres all the same
                self.assertEqual(text, self.file.read_text(encoding="utf-8") if self.file.exists() else None)
                self.file.write_text(json.dumps(config), encoding="utf-8")
                self.assertTrue(self.move("postgres", "--write")["config"]["applied"])
                self.move("git", "--write")

    def test_the_mark_of_the_clone_goes_with_the_specs_to_git_even_with_the_file_not_written(self):
        self.move("postgres", "--write")
        self.assertTrue(store_mark.held(self.root))
        said = self.moved_while(self.file.unlink, 1, to="git")
        self.assertEqual("sp-move-config-not-set", said["code"], said)
        self.assertFalse(store_mark.held(self.root))

    def test_a_move_to_git_says_that_its_views_are_empty(self):
        self.assertNotIn("views", self.move("postgres", "--write"))
        self.assertIn("quenching_v1", self.move("git")["views"])
        self.assertIn("quenching_v1", self.move("git", "--write")["views"])
        count = "select count(*) from quenching_v1.spec where repository = {name}"
        self.assertEqual("0", self.ask(count))
        self.assertEqual("moved", self.ask("select state from quenching_v1.repository where repository = {name}"))


if __name__ == "__main__":
    unittest.main()
