"""`spec-pointer` (SessionStart:compact) and `report-check` (SubagentStop) bodies."""

import _paths  # noqa: F401
import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pointer, report = load("spec-pointer"), load("report-check")


class SpecPointer(unittest.TestCase):
    def repo(self, branch):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        subprocess.run(["git", "init", "-q", "-b", branch, tmp.name], check=True)
        return tmp.name

    def ask(self, cwd, **extra):
        return pointer.decide(json.dumps({"cwd": cwd, "source": "compact", **extra}))

    def test_a_plan_branch_points_at_its_spec(self):
        out = self.ask(self.repo("plan/42-x"))
        inner = out["hookSpecificOutput"]
        self.assertEqual("SessionStart", inner["hookEventName"])
        self.assertIn("cq specs status 42", inner["additionalContext"])

    def test_a_typed_branch_points_at_its_spec_and_a_dated_one_does_not(self):
        text = self.ask(self.repo("feat/42-x"))["hookSpecificOutput"]["additionalContext"]
        self.assertIn("cq specs status 42", text)
        self.assertIn("branch feat/42-", text)
        self.assertEqual({}, self.ask(self.repo("chore/2026-12-17-nota")))

    def test_the_base_and_other_sources_answer_nothing(self):
        self.assertEqual({}, self.ask(self.repo("develop")))
        self.assertEqual({}, self.ask(self.repo("plan/42-x"), source="startup"))
        self.assertEqual({}, pointer.decide("not json"))

    def test_a_subagent_is_told_to_keep_its_callers_task(self):
        for extra in ({}, {"agent_id": "a1"}):
            with self.subTest(extra=extra):
                out = self.ask(self.repo("plan/42-x"), **extra)
                self.assertEqual({"hookSpecificOutput"}, set(out))
                text = out["hookSpecificOutput"]["additionalContext"]
                self.assertIn("If you are a subagent, keep to the task your caller gave you.", text)
                self.assertNotIn("this session was building", text)

    def test_a_linked_worktree_is_followed(self):
        main = self.repo("develop")
        subprocess.run(["git", "-C", main, "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        work = pathlib.Path(main) / "wt"
        subprocess.run(["git", "-C", main, "worktree", "add", "-q", "-b", "plan/7-y", str(work)],
                       check=True)
        self.assertIn("spec 7", self.ask(str(work))["hookSpecificOutput"]["additionalContext"])


RUNNER = "\n".join(f"{k}: x" for k in report.RUNNER).replace("STATE: x", "STATE: done")
VERIFIER = "SPEC: 1\nVERDICT: PASS\n1 tasks: ok"


class ReportCheck(unittest.TestCase):
    def ask(self, agent, text, **extra):
        return report.decide(json.dumps({"agent_type": agent, "last_assistant_message": text,
                                         **extra}))

    def test_a_whole_report_passes(self):
        self.assertEqual({}, self.ask("quenching-spec-runner", RUNNER))
        self.assertEqual({}, self.ask("quenching-spec-verifier", VERIFIER))

    def test_a_missing_line_blocks_once(self):
        short = RUNNER.replace("GATE_EXIT: x\n", "")
        out = self.ask("quenching-spec-runner", short)
        self.assertEqual("block", out["decision"])
        self.assertIn("GATE_EXIT", out["reason"])
        self.assertEqual({}, self.ask("quenching-spec-runner", short, stop_hook_active=True))

    def test_a_non_done_state_needs_its_note_and_a_verdict_must_be_valid(self):
        self.assertIn("NOTE", self.ask("spec-runner", RUNNER.replace("done", "blocked"))["reason"])
        self.assertEqual("block", self.ask("spec-verifier", "SPEC: 1\nVERDICT: MAYBE")["decision"])

    def test_without_the_message_or_for_another_agent_nothing_is_said(self):
        self.assertEqual({}, report.decide(json.dumps({"agent_type": "quenching-spec-runner"})))
        self.assertEqual({}, self.ask("other", "anything"))
        self.assertEqual({}, report.decide("not json"))


if __name__ == "__main__":
    unittest.main()
