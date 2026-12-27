"""The sessions step of align (spec 3126): the order of its calls, the codes it acts on, and where the
conductor runs it. Structure only, per `docs/standards/quality/prose-verify-pins-wording.md`."""
import pathlib
import re
import unittest

import _paths  # noqa: F401
from _surface import assert_heading_order, assert_tool_call, tool_calls, workflow_steps
from quenching.session.commands import extract

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLOW = ROOT / "references" / "align" / "sessions.md"
ALIGN = ROOT / "skills" / "quenching-align" / "SKILL.md"
DROP = 'drop=true'


class SessionsFlow(unittest.TestCase):
    def setUp(self):
        self.text = FLOW.read_text(encoding="utf-8")
        self.steps = {number: step["body"] for number, step in workflow_steps(FLOW).items()}
        self.assertEqual([1, 2, 3, 4, 5, 6], list(self.steps))

    def section(self, title):
        return self.text.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]

    def test_the_probe_passes_the_session_and_counts_only(self):
        probe = self.section("Applicability")
        assert_tool_call(self, probe, "specs_read", verb="findings", contains=("count=true",))
        assert_tool_call(self, probe, "components_read", verb="session_unread",
                         contains=("session=<session id>",))
        self.assertNotIn("session_extract", probe)
        assert_tool_call(self, self.steps[1], "components_write", verb="session_extract",
                         contains=("session=<session id>",))

    def test_the_plan_names_the_model_or_the_sessions_own(self):
        probe = self.section("Applicability")
        for said in ("`sonnet`", "`shared.opencodeModels`", "session's own model", "ceiling",
                     "another provider"):
            self.assertIn(said, " ".join(probe.split()))

    def test_who_cannot_approve_and_a_store_without_findings_skip_it(self):
        skipped = self.section("When it does not run")
        for said in ("`autonomous`", "subagent", "scheduled run", "cannot ask", "`sp-element-unsupported`",
                     "scoped to a front", "declined the plan"):
            self.assertIn(said, skipped)

    def test_the_explorer_never_gets_the_end_value(self):
        step = self.steps[2]
        self.assertIn("`quenching-session-scout`", step)
        self.assertRegex(" ".join(step.split()), r"\*\*Never give it the value of the last line\*\*")
        self.assertRegex(" ".join(step.split()), r"does not offer this agent, end with the drop")
        self.assertIn("This session never opens the extract", " ".join(self.text.split()).replace("**", ""))

    def test_the_answer_goes_to_check_before_anything_uses_it(self):
        assert_tool_call(self, self.steps[3], "components_read", verb="session_check",
                         contains=("run=<run>", "answer=<the answer>"))
        for number in (1, 2, 3, 4):
            self.assertEqual([], tool_calls(self.steps[number], "specs_write"))

    def test_the_closed_findings_are_read_before_the_question(self):
        assert_tool_call(self, self.steps[4], "specs_read", verb="findings", contains=("closed=true",))
        self.assertIn("§The four shared mechanics", self.steps[5])

    def test_check_runs_again_right_before_the_first_write(self):
        step = self.steps[5]
        check = assert_tool_call(self, step, "components_read", verb="session_check")
        new = assert_tool_call(self, step, "specs_write", verb="finding_new",
                               contains=('stage="session"', "key=<key>", "effect=", "recommendation="))
        question = step.index("ask one question")
        self.assertLess(question, step.index(check))
        self.assertLess(step.index(check), step.index(new))

    def test_what_ends_with_the_drop(self):
        assert_tool_call(self, self.section("Workflow"), "components_write", verb="session_done",
                         contains=("run=<run>", DROP))
        said = {number: " ".join(body.split()) for number, body in self.steps.items()}
        self.assertRegex(said[3], r"`se-sessions-unread`[^*]*A second one ends the run with the drop")
        self.assertRegex(said[3], r"`se-sessions-lost`[^*]*End with the drop")
        self.assertRegex(said[5], r"`se-sessions-lost` ends the run with the drop")
        self.assertRegex(said[5], r"No answer ends the run with the drop")
        self.assertRegex(said[5], r"`sp-element-unsupported` \| end with the drop")
        self.assertRegex(said[6], r"`se-sessions-lost` here ends with the drop")

    def test_the_outcomes_are_the_ones_done_takes(self):
        done = self.steps[6]
        assert_tool_call(self, done, "components_write", verb="session_done", contains=("answer=",))
        self.assertEqual({"end", "declined", "title", "kind", "theme", "refused", "rule", "turns"},
                         set(re.findall(r'"(\w+)":', done)))
        for code in re.findall(r"`(sp-[a-z-]+)`", self.steps[5]):
            self.assertRegex(code, rf"\A(?:{extract.RULE.pattern})\Z")

    def test_every_code_of_the_flow_is_one_the_verbs_answer(self):
        source = pathlib.Path(extract.__file__).read_text(encoding="utf-8")
        codes = set(re.findall(r"`(se-sessions-[a-z]+)`", self.text))
        self.assertGreaterEqual(codes, {"se-sessions-busy", "se-sessions-lost", "se-sessions-unread"})
        for code in codes:
            self.assertIn(f'"{code}"', source)

    def test_it_prints_no_findings_line(self):
        self.assertNotIn("Findings waiting for you", self.text)
        self.assertNotIn("finding_set", self.text)


class Conductor(unittest.TestCase):
    def setUp(self):
        self.text = ALIGN.read_text(encoding="utf-8")

    def section(self, title):
        return self.text.split(f"### {title}\n", 1)[1].split("\n### ", 1)[0].split("\n## ", 1)[0]

    def test_the_step_comes_after_the_fronts_converge_and_is_no_front(self):
        assert_heading_order(self, self.text, "Authorization", "Re-probe and convergence", "Sessions",
                             "Report")
        self.assertIn(".agents/quenching/references/align/sessions.md", self.section("Sessions"))
        self.assertNotIn("| `sessions`", self.text.split("## Execution order", 1)[1].split("## Workflow")[0])

    def test_the_probe_counts_and_new_turns_show_the_plan(self):
        probe = self.section("Applicability")
        self.assertIn("**past sessions**", probe)
        self.assertIn("no new turns", " ".join(probe.split("If all applicable fronts", 1)[1].split()))

    def test_the_status_prints_the_counts_only(self):
        status = self.text.split("## Flow: status", 1)[1].split("## Invariants", 1)[0]
        assert_tool_call(self, status, "components_read", verb="session_unread")
        for write in ("session_extract", "session_done"):
            self.assertNotIn(write, status)


if __name__ == "__main__":
    unittest.main()
