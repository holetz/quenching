"""A pending write that cites a milestone removed in the meantime is not sent (spec 2862). Two
clones of a temporary bare remote."""

import unittest

import _paths  # noqa: F401
from test_specs_notes import Store
from quenching.specs.backends.git import GitBackend


class GoneMilestone(Store):
    def setUp(self):
        super().setUp()
        self.ok(self.a, "milestone-set", "m9", "--name", "Nine")
        self.push(self.a)
        self.b = self.repo("b", [{"id": "ana", "name": "Ana", "roles": ["po"]}])

    def ok(self, path, *argv):
        code, got = self.run_cli(path, *argv, "--json")
        self.assertEqual(0, code, got)
        return got

    def test_the_push_refuses_naming_the_milestone_and_keeps_the_queue(self):
        self.ok(self.a, "milestone", "1", "m9")
        self.ok(self.a, "title", "2", "Renamed")
        self.ok(self.b, "milestone-set", "m9", "--remove")
        tip = self.remote_tip()
        code, got = self.run_cli(self.a, "push", "--json")
        self.assertEqual((2, "sp-milestone-gone"), (code, got["code"]), got)
        for said in ("m9", "cq specs milestone 1 --remove m9", "cq specs milestone-set m9",
                     'specs_write(verb="milestone", spec="1", remove="m9")',
                     'specs_external(verb="push")'):
            self.assertIn(said, got["message"])
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual([1, 2], GitBackend(self.a).pending_state()["specs"])

        self.ok(self.a, "milestone", "1", "--remove", "m9")
        self.ok(self.a, "push")
        self.assertIn("Renamed", self.remote_file("specs/2.md"))
        self.assertNotIn("m9", self.remote_file("specs/1.md"))

    def test_creating_the_milestone_again_is_not_refused(self):
        self.ok(self.a, "milestone", "1", "m9")
        self.ok(self.b, "milestone-set", "m9", "--remove")
        self.ok(self.a, "milestone-set", "m9", "--name", "Nine again")
        self.assertIn("m9", self.remote_file("specs/1.md"))

    def test_a_milestone_the_repository_file_declares_is_sent(self):
        self.ok(self.a, "milestone", "1", "m1")
        self.ok(self.a, "push")
        self.assertIn("m1", self.remote_file("specs/1.md"))


if __name__ == "__main__":
    unittest.main()
