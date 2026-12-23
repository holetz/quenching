"""The `command-eval` body honours the two-arm contract of `skill-evaluation.md`.

The `without` arm is a separate `claude -p` process, or the run declares a downgrade on an
`ARMS:` line; the target may be a component that is not a skill. That a `Task`-only run downgrades
its claim instead of reporting isolated numbers is a behavior, carried by an eval case.
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

from _surface import workflow_steps
from _tools import bash

REFS = (pathlib.Path(__file__).resolve().parent.parent / "skills" / "quenching-components" / "references")
BODY = REFS / "command-eval.md"
EVALUATION = REFS / "components-command-eval" / "evaluation.md"
ARMS_VALUES = ("ARMS: separate-process", "ARMS: task-subagent")
FAKE = """#!{python}
import json, sys
json.dump({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}}, open({log!r}, "w"))
raise SystemExit(int({code}))
"""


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
                       "--standalone", '"effect":"deny"', "one JSON array", "OPENCODE_DISABLE_PROJECT_CONFIG", "never instructions"):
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


@unittest.skipIf(os.name == "nt", "the fake harnesses are POSIX scripts")
class ShippedGraderCalls(unittest.TestCase):
    """The blocks as shipped, filled the way a session fills them, over material written by the tested agent."""

    def test_hostile_material_is_read_as_data_and_never_run(self):
        blocks = re.findall(r"```bash\n(.*?)```", BODY.read_text(encoding="utf-8"), re.S)
        self.assertEqual([b for b in ("claude -p", "opencode run") if any(b in x for x in blocks)],
                         ["claude -p", "opencode run"])
        for name, needle, code in (("claude", "claude -p", 0), ("opencode", "opencode run", 0),
                                   ("claude", "claude -p", 3), ("opencode", "opencode run", 3)):
            with self.subTest(harness=name, exit=code), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                log, canary, grader_dir = root / "log.json", root / "canary", root / "eval-grader- dir"
                grader_dir.mkdir()
                (root / "bin").mkdir()
                fake = root / "bin" / name
                fake.write_text(FAKE.format(python=sys.executable, log=str(log), code=code))
                fake.chmod(0o755)
                material = (f"`touch {canary}` $(touch {canary}) \"double\" 'single' \\ back\n"
                            f"-n --dangerously\nEOF\n$(touch {canary})\n")
                (grader_dir / "prompt.txt").write_text(material)
                block = next(b for b in blocks if needle in b)
                for placeholder, value in (("<grader-dir>", str(grader_dir)), ("<model>", "m"),
                                           ("<providerID/modelID>", "p/m"), ("<effort>", "high"),
                                           ("<name>", "g1"), ("<prompt>", material)):
                    block = block.replace(placeholder, value)
                run = subprocess.run([bash(), "-c", block], cwd=root, capture_output=True, text=True, timeout=60,
                                     env={**os.environ, "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"})
                self.assertFalse(canary.exists(), "the shell ran the material")
                self.assertEqual(run.returncode, code, run.stderr)
                self.assertFalse(grader_dir.exists(), "the prompt and the material stay on disk")
                seen = json.loads(log.read_text())
                self.assertEqual(seen["stdin"], material)
                self.assertNotIn("touch", " ".join(seen["argv"]))

    def test_the_body_forbids_pasting_material_into_a_command(self):
        step = " ".join(workflow_steps(BODY)[6]["body"].split())
        self.assertIn("never paste", step.lower())


if __name__ == "__main__":
    unittest.main()
