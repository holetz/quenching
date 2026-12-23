"""The `command-eval` body honours the two-arm contract of `skill-evaluation.md`.

The `without` arm is a separate `claude -p` process, or the run declares a downgrade on an
`ARMS:` line; the target may be a component that is not a skill. That a `Task`-only run downgrades
its claim instead of reporting isolated numbers is a behavior, carried by an eval case.
"""
import json
import os
import pathlib
import re
import shutil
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
import json, os, sys
json.dump({{"argv": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd()}}, open({log!r}, "w"))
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
                       "--standalone", '"effect":"deny"', "one JSON array", "repeated key", "OPENCODE_DISABLE_PROJECT_CONFIG", "never instructions"):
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
        """In a shell that stays open: the block, then `cd` elsewhere, then the shell exits."""
        blocks = re.findall(r"```bash\n(.*?)```", BODY.read_text(encoding="utf-8"), re.S)
        self.assertEqual([b for b in ("claude -p", "opencode run") if any(b in x for x in blocks)],
                         ["claude -p", "opencode run"])
        for name, needle, code in (("claude", "claude -p", 0), ("opencode", "opencode run", 0),
                                   ("claude", "claude -p", 3), ("opencode", "opencode run", 3)):
            with self.subTest(harness=name, exit=code), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp).resolve()
                log, canary, other = root / "log.json", root / "canary", root / "other"
                prompt_file = root / "a dir" / "eval-prompt.txt"
                for directory in (root / "bin", root / "tmp", other, prompt_file.parent):
                    directory.mkdir()
                (other / "keep.txt").write_text("keep")
                fake = root / "bin" / name
                fake.write_text(FAKE.format(python=sys.executable, log=str(log), code=code))
                fake.chmod(0o755)
                material = (f"`touch {canary}` $(touch {canary}) \"double\" 'single' \\ back\n"
                            f"-n --dangerously\nEOF\n$(touch {canary})\n")
                prompt_file.write_text(material)
                block = next(b for b in blocks if needle in b)
                for placeholder, value in (("<prompt-file>", str(prompt_file)), ("<model>", "m"),
                                           ("<providerID/modelID>", "p/m"), ("<effort>", "high"),
                                           ("<name>", "g1"), ("<prompt>", material)):
                    block = block.replace(placeholder, value)
                run = subprocess.run([bash()], input=f"{block}echo $? > '{root}/status'\ncd '{other}'\nexit 0\n",
                                     cwd=root, capture_output=True, text=True, timeout=60,
                                     env={**os.environ, "TMPDIR": str(root / "tmp"),
                                          "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"})
                self.assertFalse(canary.exists(), "the shell ran the material")
                self.assertEqual((other / "keep.txt").read_text(), "keep", run.stderr)
                self.assertEqual((root / "status").read_text().strip(), str(code), run.stderr)
                seen = json.loads(log.read_text())
                self.assertEqual(seen["stdin"], material)
                self.assertNotIn("touch", " ".join(seen["argv"]))
                self.assertTrue(pathlib.Path(seen["cwd"]).name.startswith("eval-grader-"), seen["cwd"])
                self.assertFalse(pathlib.Path(seen["cwd"]).exists(), "the grader's directory stays on disk")
                self.assertFalse(prompt_file.exists(), "the prompt and the material stay on disk")

    def filled(self, root: pathlib.Path, needle: str) -> tuple[str, pathlib.Path]:
        """The block holding `needle`, over a new prompt file under `root`."""
        blocks = re.findall(r"```bash\n(.*?)```", BODY.read_text(encoding="utf-8"), re.S)
        prompt = root / "a dir" / "eval-prompt.txt"
        prompt.parent.mkdir()
        prompt.write_text("material\n")
        block = next(b for b in blocks if needle in b)
        for placeholder, value in (("<prompt-file>", str(prompt)), ("<model>", "m"), ("<name>", "g1"),
                                   ("<providerID/modelID>", "p/m"), ("<effort>", "high")):
            block = block.replace(placeholder, value)
        return block, prompt

    def test_an_absent_harness_leaves_the_prompt_where_it_was(self):
        for needle in ("claude -p", "opencode run"):
            with self.subTest(needle=needle), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp).resolve()
                (root / "bin").mkdir()
                for tool in ("mktemp", "rm", "mv", "env"):
                    (root / "bin" / tool).symlink_to(shutil.which(tool))
                block, prompt = self.filled(root, needle)
                run = subprocess.run([bash()], input=block, cwd=root, capture_output=True, text=True,
                                     timeout=60, env={**os.environ, "PATH": str(root / "bin"),
                                                      "TMPDIR": str(root)})
                self.assertNotEqual(run.returncode, 0)
                self.assertTrue(prompt.exists(), "the prompt was moved and lost")
                self.assertEqual(list(root.glob("eval-grader-*")), [])

    def test_a_relative_tmpdir_leaves_no_directory_behind(self):
        for name, needle in (("claude", "claude -p"), ("opencode", "opencode run")):
            with self.subTest(harness=name), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp).resolve()
                (root / "bin").mkdir()
                (root / "tmp").mkdir()
                fake = root / "bin" / name
                fake.write_text("#!/bin/sh\nexit 0\n")
                fake.chmod(0o755)
                block, prompt = self.filled(root, needle)
                run = subprocess.run([bash()], input=block, cwd=root, capture_output=True, text=True,
                                     timeout=60, env={**os.environ, "TMPDIR": "tmp",
                                                      "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"})
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertFalse(prompt.exists())
                self.assertEqual(list((root / "tmp").iterdir()), [], run.stderr)

    def test_the_body_forbids_pasting_material_into_a_command(self):
        step = " ".join(workflow_steps(BODY)[6]["body"].split())
        self.assertIn("never paste", step.lower())


if __name__ == "__main__":
    unittest.main()
