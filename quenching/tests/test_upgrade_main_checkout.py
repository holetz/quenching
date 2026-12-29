"""A deploy that leaves actions out of the list in the main checkout, whose uncommitted manifest git
carries to the next branch, says so."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.deploy import MANIFEST
from quenching.deploy import cli as deploy_cli

import test_deploy_upgrade as base
import test_upgrade_slot as slot_test


class MainCheckout(slot_test.DeployInASlot):
    # The cases of the parent run in their own module.
    locals().update({name: None for name in dir(slot_test.DeployInASlot) if name.startswith("test_")})

    def said(self, root, *argv):
        """The lines about the manifest among the warnings of one deploy."""
        code, payload = self.at(root, *(argv or ("--write",)))
        self.assertIn(code, (0, 1), payload)
        return [line for line in payload["warnings"] if "left the pending list" in line]

    def done(self):
        self.ship("1-a", base.action(**base.ALREADY_DONE))

    def test_a_write_that_takes_an_id_out_says_so_and_asks_for_the_commit(self):
        self.upgraded()
        self.git("switch", "-q", "-c", "work")
        self.done()
        (line,) = self.said(self.primary)
        self.assertNotIn("\n", line)
        for part in ("1-a", MANIFEST, "commit", "this branch", "before"):
            self.assertIn(part, line)
        self.git("switch", "-q", "main")
        self.assertEqual([], self.recorded(self.primary), "git carried the edit, as the line says")

    def test_the_text_says_it_in_one_line_too(self):
        self.upgraded()
        self.done()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            deploy_cli.main(["--target", str(self.primary), "--harness", "claude", "--write"])
        self.assertEqual(1, sum("left the pending list" in line and "1-a" in line
                                for line in out.getvalue().splitlines()))

    def test_a_list_nobody_recorded_is_answered_and_said(self):
        self.upgraded()
        self.target = self.primary
        self.unmark()
        self.done()
        self.assertEqual(1, len(self.said(self.primary)))

    def test_an_action_the_new_version_brought_and_found_done_is_said(self):
        document = json.loads((self.primary / MANIFEST).read_text())
        self.assertEqual("1.0.0", document["version"])
        self.done()
        self.assertEqual(1, len(self.said(self.primary)))

    def test_a_write_that_keeps_the_action_says_nothing(self):
        self.upgraded()
        self.assertEqual([], self.said(self.primary))

    def test_a_write_that_changes_neither_list_nor_version_says_nothing(self):
        self.upgraded()
        self.done()
        self.said(self.primary)
        self.assertEqual([], self.said(self.primary))

    def test_a_linked_worktree_and_a_plan_say_nothing(self):
        self.upgraded()
        self.done()
        self.assertEqual([], self.said(self.primary, "--check"))
        self.assertEqual([], self.said(self.primary, "--harness", "claude"))
        self.assertEqual([], self.said(self.slot))


if __name__ == "__main__":
    unittest.main()
