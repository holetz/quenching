"""What the align skill says of `cq deploy --settle-actions`, beside what the command answers in each
kind of checkout."""
from __future__ import annotations

import contextlib
import io
import pathlib
import re
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import cli as deploy_cli

import test_deploy_upgrade as base
import test_upgrade_slot as slot_test

SKILL = pathlib.Path(__file__).resolve().parents[1] / "skills/quenching-align/SKILL.md"


def step() -> str:
    """The step of the skill that settles, its lines joined."""
    text = SKILL.read_text(encoding="utf-8").split("### Upgrade actions\n", 1)[1]
    text = text.split("\n### ", 1)[0]
    return re.sub(r"\s+", " ", text[text.index("deploy --settle-actions --json"):])


class Words(unittest.TestCase):
    def test_a_settlement_that_wrote_nothing_names_the_write_that_clears_it(self):
        said = step()
        self.assertRegex(said, r"`written: false`.*`settled`.*leave .*at the next `cq deploy --write`")

    def test_what_stays_is_still_reported(self):
        self.assertIn("report what stays", step())


class Answers(slot_test.DeployInASlot):
    # The cases of the parent run in their own module.
    locals().update({name: None for name in dir(slot_test.DeployInASlot) if name.startswith("test_")})

    def settled(self, root):
        self.ship("1-a", base.action(**base.ALREADY_DONE))
        said = self.at(root, "--settle-actions")[1]
        return said["settled"], said["written"], self.recorded(root)

    def test_the_main_checkout_answers_what_the_skill_describes(self):
        self.upgraded()
        self.assertEqual((["1-a"], False, ["1-a"]), self.settled(self.primary))
        self.assertEqual(0, self.at(self.primary, "--write")[0])
        self.assertEqual([], self.recorded(self.primary))

    def test_the_plain_text_names_the_same_write_as_the_skill(self):
        self.upgraded()
        self.ship("1-a", base.action(**base.ALREADY_DONE))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            deploy_cli.main(["--target", str(self.primary), "--settle-actions"])
        (line,) = [line for line in out.getvalue().splitlines() if "settled: 1-a" in line]
        self.assertIn("the next `cq deploy --write`", line)
        self.assertIn("the next `cq deploy --write`", step())

    def test_a_linked_worktree_writes_and_leaves_nothing_to_say(self):
        self.upgraded()
        self.assertEqual((["1-a"], True, []), self.settled(self.slot))


if __name__ == "__main__":
    unittest.main()
