"""Contract for the residual sheet: what reaches the human at the end of a spec.

The end-of-flow bodies are prose, so the fixture checks the language that binds them: the rule
lives in `questions.md`, the literal block in `report-mold.md`, and every end of a specs flow cites
the block instead of listing the residuals in prose.
"""

from pathlib import Path
import re
import unittest

from _flow import flow_text


ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "quenching/skills/quenching-specs"
QUESTIONS = ROOT / "quenching/references/specs-develop/questions.md"
MOLD = ROOT / "quenching/references/specs-develop/report-mold.md"
AGENTS = ROOT / "quenching/agents"


def text(path):
    return re.sub(r"\s+", " ", flow_text(path))


def section(body, heading):
    start = body.index(heading)
    end = body.find(" ### ", start + len(heading))
    return body[start : end if end != -1 else None]


class OwnerTests(unittest.TestCase):
    def test_questions_owns_the_rule(self):
        rule = section(text(QUESTIONS), "## The residual sheet")
        for phrase in (
            "every residual item that asks the human for an action or a decision",
            "option A",
            "the exact next command",
            "NOTE: needs-human: D1",
            "Under `autonomous`",
        ):
            self.assertIn(phrase, rule)

    def test_the_stage_table_names_the_end_of_a_spec(self):
        self.assertIn(
            "| [end of a spec](#the-residual-sheet) | grouped |", text(QUESTIONS)
        )


class DeliveryTests(unittest.TestCase):
    def test_the_question_tool_is_the_delivery_and_prose_the_fallback(self):
        rule = text(QUESTIONS)
        for phrase in (
            "delivered as a sequence of questions",
            "`AskUserQuestion` in Claude Code, `question` in OpenCode",
            "one line of impact",
            "The fallback is the same sheet in prose",
            "what is only information stays in the report",
        ):
            self.assertIn(phrase, rule)
        self.assertNotIn("used only when the human asks for one", rule)

    def test_the_mold_asks_the_next_step_and_cites_the_delivery(self):
        mold = text(MOLD)
        self.assertIn("A next step that waits on the human is also asked", mold)
        block = mold[mold.index("## The residual sheet") :]
        self.assertIn("§The four shared mechanics §1", block)


class MoldTests(unittest.TestCase):
    def test_mold_carries_the_literal_block(self):
        mold = text(MOLD)
        block = mold[mold.index("## The residual sheet") :]
        self.assertIn("A (recomendada)", block)
        self.assertIn("próximo:", block)
        self.assertIn("`→` line of the next-step block is D1's option A command", block)

    def test_the_block_stays_out_of_the_report_mold_every_flow_loads(self):
        mold = flow_text(MOLD)
        self.assertIn("\n## The residual sheet\n", mold)
        self.assertNotIn("\n### The residual sheet\n", mold)

    def test_the_reports_that_print_it_read_it(self):
        for name in (
            "specs-conclude/step-9-report.md",
            "specs-execute/step-7-report-and-hand-off.md",
        ):
            with self.subTest(step=name):
                self.assertIn(
                    'sections=["§The report mold", "§The residual sheet"]',
                    text(SPECS / "references" / name),
                )


class FlowEndTests(unittest.TestCase):
    CITERS = (
        SPECS / "references/specs-conclude/step-9-report.md",
        SPECS / "references/specs-execute/step-7-report-and-hand-off.md",
        SPECS / "references/orchestrate.md",
        SPECS / "references/autopilot.md",
        SPECS / "SKILL.md",
    )

    def test_each_end_of_flow_cites_the_block(self):
        for path in self.CITERS:
            with self.subTest(body=path.name):
                self.assertIn("§The residual sheet", text(path))

    def test_the_workers_return_the_compact_form(self):
        for name in ("spec-runner.md", "spec-orchestrator.md"):
            with self.subTest(agent=name):
                self.assertIn("needs-human: D1", text(AGENTS / name))


if __name__ == "__main__":
    unittest.main()
