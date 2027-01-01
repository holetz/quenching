"""Which store a repository that declares `postgres` opens: that database or nothing."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import SECRET, PgRepo

from quenching.common.config import load_config as load_envelope
from quenching.specs import backends
from quenching.specs.backends import branch_config, declared_store, open_backend, reset_listing_cache
from quenching.specs.backends.postgres import PostgresBackend
from quenching.specs.commands.push import sync_store
from quenching.specs.config import load_config


class Opening(PgRepo):
    def opened(self) -> PostgresBackend:
        store, refusal = open_backend(self.root)
        self.assertEqual({}, refusal)
        self.assertIsInstance(store, PostgresBackend)
        return store

    def refused(self, code: str) -> dict:
        store, refusal = open_backend(self.root)
        self.assertIsNone(store)
        self.assertEqual(code, refusal.get("code"), refusal)
        self.assertNotIn(self.server.password, json.dumps(refusal))
        return refusal

    def test_the_declared_store_is_opened_once_and_no_branch_is_made(self):
        store = self.opened()
        self.assertIs(store, declared_store(self.root)[0])
        self.assertEqual("postgres", load_config(self.root)["backend"])
        store.create_spec("plans", "---\ntitle: One\ndate: 2026-01-02\n---\n\n# One\n\n## Problem\n\nx\n")
        self.assertEqual(1, self.ok("specs", "list")["count"])
        self.assertFalse(self.has_store_branch())

    def test_the_configuration_is_the_stores(self):
        self.opened().update_config(lambda specs: {**specs, "artifactLanguage": "pt-BR"})
        self.assertEqual("pt-BR", branch_config(self.root)["artifactLanguage"])
        self.assertEqual("pt-BR", load_config(self.root)["artifactLanguage"])
        shown = {row["key"]: row for row in self.ok("config", "show")["values"]}
        self.assertEqual(("pt-BR", "branch"), (shown["specs.artifactLanguage"]["value"],
                                               shown["specs.artifactLanguage"]["source"]))

    def test_a_database_that_does_not_answer_is_not_git_and_is_not_asked_twice(self):
        self.declare(port=1)
        self.refused("sp-pg-unreachable")
        with mock.patch.object(PostgresBackend, "opens", side_effect=AssertionError("asked again")):
            self.refused("sp-pg-unreachable")
        reset_listing_cache()
        self.declare()
        self.opened()
        self.assertFalse(self.has_store_branch())

    def test_a_refused_login_says_the_server_turned_it_away(self):
        with mock.patch.dict(os.environ, {SECRET: "not-the-password"}):
            message = self.refused("sp-pg-denied")["message"]
        self.assertIn("turned the login away", message)
        self.assertNotIn("gave no answer", message)
        self.assertNotIn("not-the-password", message)

    def test_a_repository_the_database_does_not_hold_is_refused(self):
        self.declare(repository="acme/other")
        self.refused("sp-pg-denied")

    def test_a_file_gone_from_the_tree_is_not_a_choice_of_git(self):
        (self.repo / ".agents" / "quenching.json").unlink()
        refusal = self.refused("sp-store-config-lost")
        self.assertIn("git restore", refusal["remedy"])
        self.assertEqual("sp-store-config-lost", declared_store(self.root)[1]["code"])
        for argv in (("specs", "new", "Another"), ("specs", "list"), ("specs", "push")):
            code, answer = self.cq(*argv)
            self.assertEqual((2, "sp-store-config-lost"), (code, answer.get("code")), answer)
        self.assertEqual("sp-store-config-lost", sync_store(self.root)["code"])
        self.assertFalse(self.has_store_branch())

    def test_a_store_held_open_goes_on_when_the_file_goes(self):
        self.opened()
        self.assertEqual("postgres", load_config(self.root)["backend"])
        (self.repo / ".agents" / "quenching.json").unlink()
        self.assertEqual("postgres", load_config(self.root, envelope=load_envelope(self.root))["backend"])
        self.assertIs(backends._BACKEND_CACHE[self.root], self.opened())

    def test_a_head_that_names_git_still_opens_git_without_the_file(self):
        self.declare({"backend": "git"})
        self.git("commit", "-q", "-am", "Back to git")
        (self.repo / ".agents" / "quenching.json").unlink()
        self.assertEqual("git", open_backend(self.root)[0].name)

    def test_nothing_waits_to_be_sent(self):
        self.assertEqual({"ok": True, "skipped": "the Postgres store holds every write as it lands"},
                         sync_store(self.root))
        self.assertEqual([], self.ok("specs", "push")["sent"])

    def test_a_tracker_move_does_not_move_it(self):
        code, answer = self.cq("specs", "migrate", "--to", "git", "--from", "github")
        self.assertEqual((2, "sp-migrate-other-store"), (code, answer["code"]))


if __name__ == "__main__":
    unittest.main()
