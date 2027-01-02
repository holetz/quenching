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

    def test_a_repository_or_an_address_edited_meanwhile_is_not_written(self):
        config = json.loads(self.file.read_text(encoding="utf-8"))
        for to in ("postgres", "git"):
            for key, value in (("repository", "acme/another"), ("port", 1)):
                with self.subTest(to=to, key=key):
                    edited = json.loads(self.file.read_text(encoding="utf-8"))
                    held = edited["specs"]["store"]["postgres"][key]
                    edited["specs"]["store"]["postgres"][key] = value
                    text = json.dumps(edited)
                    said = self.moved_while(lambda: self.file.write_text(text, encoding="utf-8"), 1, to=to)
                    self.assertEqual("sp-move-config-not-set", said["code"], said)
                    self.assertIn(f"`{config['specs']['store']['postgres']['repository']}`", said["message"])
                    self.assertFalse(said["config"]["applied"])
                    self.assertEqual(text, self.file.read_text(encoding="utf-8"))
                    edited["specs"]["store"]["postgres"][key] = held
                    self.file.write_text(json.dumps(edited), encoding="utf-8")
                    self.assertTrue(self.move(to, "--write")["ok"])
                    self.move("git" if to == "postgres" else "postgres", "--write")
            if to == "postgres":
                self.move("postgres", "--write")

    def test_a_file_that_names_the_store_already_is_checked_too(self):
        self.move("postgres", "--write")
        held = self.file.read_text(encoding="utf-8")
        edited = held.replace(self.repository, "acme/another")
        said = self.moved_while(lambda: self.file.write_text(edited, encoding="utf-8"), 1)
        self.assertEqual("sp-move-config-not-set", said["code"], said)
        self.assertEqual(edited, self.file.read_text(encoding="utf-8"))

    def test_a_legacy_file_that_appears_meanwhile_does_not_take_the_place_of_the_one_read(self):
        legacy = self.repo / ".claude" / "quenching.json"
        text = self.file.read_text(encoding="utf-8")
        for name, other in (("bare", '{"shared": {}}'), ("the same", text)):
            with self.subTest(name):
                legacy.parent.mkdir(exist_ok=True)
                said = self.moved_while(lambda: legacy.write_text(other, encoding="utf-8"), 1)
                self.assertEqual("sp-move-config-not-set", said["code"], said)
                self.assertIn(".claude/quenching.json", said["message"])
                self.assertEqual((other, text), (legacy.read_text(encoding="utf-8"),
                                                 self.file.read_text(encoding="utf-8")))
                legacy.unlink()
                self.assertTrue(self.move("postgres", "--write")["config"]["applied"])
                self.move("git", "--write")
                text = self.file.read_text(encoding="utf-8")

    def test_a_file_broken_after_the_copy_is_answered_with_what_is_there_and_a_new_run_ends_it(self):
        copy = move_store.Move.copy
        for to, left in (("postgres", "git"), ("git", "postgres")):
            with self.subTest(to):
                good = self.file.read_text(encoding="utf-8")

                def broken(move, held, there):
                    back = copy(move, held, there)
                    self.file.write_text("{ nobody", encoding="utf-8")
                    return back

                with mock.patch.object(move_store.Move, "copy", broken):
                    said = self.move(to, "--write", code=2)
                self.file.write_text(good, encoding="utf-8")
                self.assertEqual("sp-identity-allowlist-invalid", said["code"], said)
                self.assertNotIn("nothing was written", said["message"])
                self.assertIn("holds a copy of the specs and stays closed", said["message"])
                self.assertIn(f"move-store --to {to} --write", said["message"])
                self.assertEqual("receiving", self.states()[to])
                self.assertEqual(to == "git", "is marked as moved" in said["message"])
                self.assertEqual("moved" if to == "git" else "open", self.states()[left])
                self.assertTrue(self.move(to, "--write")["ok"])

    def test_a_file_that_lost_its_database_meanwhile_is_not_said_to_have_written_nothing(self):
        said = self.moved_while(lambda: self.declare({"backend": "git"}), 1)
        self.assertEqual("sp-move-config-not-set", said["code"], said)
        self.assertNotIn("was read or written", said["message"])
        self.assertIn("put `specs.store.postgres` back", said["message"])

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
