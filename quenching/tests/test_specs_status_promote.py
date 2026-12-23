"""`status` says a spec is ready to archive exactly when `promote --outcome done` would take it."""

import io
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_notes import Store
from quenching.specs.backends.git import GitBackend


class StatusAgreesWithPromote(Store):
    def setUp(self):
        super().setUp()
        backend = GitBackend(self.a)
        for title in ("Three", "Four"):
            backend.create_spec("plans", canonical._case_doc(title))
        backend.push()
        for spec in "1234":
            self.write(spec, "Problem", "Broken.\n")
            self.write(spec, "Outcome", "Closed.\n")
            self.write(spec, "Tasks", "- none — organises\n")

    def ok(self, *argv):
        code, got = self.run_cli(self.a, *argv, "--json")
        self.assertEqual(0, code, got)
        return got

    def write(self, spec, heading, body):
        with mock.patch("sys.stdin", io.StringIO(body)):
            self.ok("section", spec, heading, "--write")

    def agree(self, spec):
        said = self.ok("status", "--spec", spec)["promote"]
        code, got = self.run_cli(self.a, "promote", spec, "--to", "archive", "--outcome", "done",
                                 "--dry-run", "--json")
        self.assertEqual(said["ok"], code == 0, (said, got))
        self.assertEqual(said["openTasks"], got.get("openTasks", []), (said, got))
        return said["ok"]

    def test_a_composite_with_an_open_member(self):
        self.ok("link", "add", "1", "2")
        self.assertFalse(self.agree("1"))

    def test_a_story_under_an_abandoned_feature(self):
        self.ok("link", "add", "2", "3")
        self.ok("link", "add", "1", "2")
        self.ok("promote", "2", "--to", "archive", "--outcome", "abandoned")
        self.assertFalse(self.agree("1"))

    def test_a_complete_composite(self):
        self.ok("link", "add", "1", "2")
        self.ok("promote", "2", "--to", "archive", "--outcome", "done")
        self.assertTrue(self.agree("1"))

    def test_a_plain_spec(self):
        self.assertTrue(self.agree("4"))
        self.write("4", "Tasks", "### 1. A\n\n- [ ] 1.1 One\n      files: a.py\n      verify: true\n")
        self.assertFalse(self.agree("4"))


if __name__ == "__main__":
    unittest.main()
