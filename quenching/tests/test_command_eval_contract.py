"""The `command-eval` body honours the two-arm contract of `skill-evaluation.md`.

The `without` arm is a separate `claude -p` process, or the run declares a downgrade on an
`ARMS:` line; the target may be a component that is not a skill.
"""
import pathlib
import unittest

import _paths  # noqa: F401
# must precede the `quenching` import

REFS = (pathlib.Path(__file__).resolve().parent.parent / "skills" / "quenching-components" / "references")
BODY = REFS / "command-eval.md"
EVALUATION = REFS / "components-command-eval" / "evaluation.md"


def _read(path):
    return " ".join(path.read_text(encoding="utf-8").split())


class CommandEvalContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = _read(BODY)
        cls.evaluation = _read(EVALUATION)

    def test_without_arm_is_a_separate_process(self):
        for text in (self.body, self.evaluation):
            self.assertIn("claude -p", text)
            self.assertIn("separate process", text)

    def test_downgrade_is_declared_on_an_arms_line(self):
        for text in (self.body, self.evaluation):
            self.assertIn("ARMS: separate-process", text)
            self.assertIn("ARMS: task-subagent — downgraded:", text)

    def test_task_subagents_are_no_longer_the_definition_of_the_arms(self):
        self.assertNotIn("in isolated `Task` subagents", self.evaluation)
        self.assertNotIn("dispatch **two** `Task` subagents", self.body)

    def test_non_skill_targets_are_accepted(self):
        for kind in ("rule", "hook", "agent", "AGENTS.md"):
            self.assertIn(kind, self.body)
        self.assertIn("`target.kind`", self.evaluation)
        self.assertIn('"target"', self.evaluation)


if __name__ == "__main__":
    unittest.main()
