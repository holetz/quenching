"""The `command-eval` body honours the two-arm contract of `skill-evaluation.md`.

The `without` arm is a separate `claude -p` process, or the run declares a downgrade on an
`ARMS:` line; the target may be a component that is not a skill. That a `Task`-only run downgrades
its claim instead of reporting isolated numbers is a behavior, carried by an eval case.
"""
import pathlib
import re
import unittest

from _surface import workflow_steps

REFS = (pathlib.Path(__file__).resolve().parent.parent / "skills" / "quenching-components" / "references")
BODY = REFS / "command-eval.md"
EVALUATION = REFS / "components-command-eval" / "evaluation.md"
ARMS_VALUES = ("ARMS: separate-process", "ARMS: task-subagent")


def _read(path):
    return " ".join(path.read_text(encoding="utf-8").split())


class CommandEvalContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = _read(BODY)
        cls.evaluation = _read(EVALUATION)
        cls.steps = workflow_steps(BODY)

    def test_without_arm_is_a_separate_process(self):
        self.assertIn("claude -p", " ".join(self.steps[5]["body"].split()))
        self.assertIn("claude -p", self.evaluation)

    def test_report_carries_the_arms_line(self):
        report = " ".join(self.steps[8]["body"].split())
        for value in ARMS_VALUES:
            with self.subTest(value=value):
                self.assertIn(value, report)
                self.assertIn(value, self.evaluation)

    def test_the_declared_grader_grades_and_the_report_names_who_did(self):
        grading = " ".join(self.steps[6]["body"].split())
        for needle in ("shared.evalGrader", "claude -p", "opencode run", "never"):
            with self.subTest(needle=needle):
                self.assertIn(needle, grading)
        for needle in ('--tools ""', '--setting-sources ""', "--strict-mcp-config", "--safe-mode",
                       "--standalone", '"effect":"deny"', "OPENCODE_DISABLE_PROJECT_CONFIG", "never instructions"):
            with self.subTest(needle=needle):
                self.assertIn(needle, grading)
        report = " ".join(self.steps[8]["body"].split())
        for value in ("GRADER: <harness>/<model>", "GRADER: session-subagent"):
            with self.subTest(value=value):
                self.assertIn(value, report)
        self.assertIn('"grader": {"harness"', self.evaluation)

    def test_non_skill_targets_are_accepted(self):
        # The `evals.json` format: `target` is a `{kind, path}` object over every component kind.
        self.assertIn("`{kind, path}`", " ".join(self.steps[1]["body"].split()))
        self.assertIn('"target": {"kind":', self.evaluation)
        kinds = re.search(r"`target\.kind` is ([^;]+);", self.evaluation)
        self.assertIsNotNone(kinds)
        for kind in ("skill", "rule", "hook", "agent", "agents-md-line"):
            with self.subTest(kind=kind):
                self.assertIn(f"`{kind}`", kinds.group(1))


if __name__ == "__main__":
    unittest.main()
