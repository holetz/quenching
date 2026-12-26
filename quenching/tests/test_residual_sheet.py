"""Structure and contract of the residual sheet: what reaches the human at the end of a spec.

The rule lives in `questions.md`, the literal block in `report-mold.md`, and every end of a specs
flow cites the block instead of listing the residuals in prose. A surface test pins what breaks,
never how a sentence reads; see `docs/standards/quality/prose-verify-pins-wording.md` §What a surface
test may pin. What this file keeps: the headings and the anchor the stage table links, the
citations that resolve, the `sections=` call the reports load the block with, the question tools
named, and the compact `NOTE: needs-human: D1` line a conductor reads. The behavior once pinned as
sentences — which residuals count, option A recommended with the exact next command, delivery as a
sequence of questions with one line of impact and the prose fallback, a next step that waits on the
human also asked, the `→` line being D1's option A, labels `A (recomendada)` and `próximo:` —
moves to an eval (spec 2618 task 1.5).
"""

from pathlib import Path
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _flow import flow_text
from _surface import assert_contract, assert_tool_call, fenced_code, heading_titles, headings


ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "quenching/skills/quenching-specs"
QUESTIONS = ROOT / "quenching/references/specs-develop/questions.md"
MOLD = ROOT / "quenching/references/specs-develop/report-mold.md"
AGENTS = ROOT / "quenching/agents"


def text(path):
    return re.sub(r"\s+", " ", flow_text(path))


def section(raw: str, heading: str) -> str:
    """The body under `## heading`, up to the next level-2 heading outside a fence."""
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", raw, re.S | re.M)
    return match.group(1) if match else ""


class OwnerTests(unittest.TestCase):
    def test_questions_owns_the_rule(self):
        raw = QUESTIONS.read_text(encoding="utf-8")
        self.assertIn("The residual sheet", heading_titles(raw))
        rule = " ".join(section(raw, "The residual sheet").split())
        # Structure: the rule cites the block's owner section, which resolves.
        self.assertIn("`report-mold.md` §The residual sheet", rule)
        self.assertIn((2, "The residual sheet"), headings(MOLD.read_text(encoding="utf-8")))
        # Contract: the compact line a sub-agent returns and the conductor presents.
        assert_contract(self, rule, "NOTE: needs-human: D1",
                        reader="spec-orchestrator / autopilot conductor")
        self.assertIn("`autonomous`", rule)

    def test_the_stage_table_links_the_residual_sheet_anchor(self):
        # Structure: the stage table's row links the anchor of an existing heading.
        raw = QUESTIONS.read_text(encoding="utf-8")
        rows = [line for line in raw.splitlines()
                if line.startswith("|") and "(#the-residual-sheet)" in line]
        self.assertEqual(1, len(rows))
        self.assertIn("| grouped |", rows[0])
        self.assertIn("The residual sheet", heading_titles(raw))


class DeliveryTests(unittest.TestCase):
    def test_the_question_tool_is_named_per_client(self):
        # Structure: the client tools the delivery calls.
        rule = text(QUESTIONS)
        self.assertIn("`AskUserQuestion`", rule)
        self.assertIn("`question`", rule)

    def test_the_mold_cites_the_delivery(self):
        raw = MOLD.read_text(encoding="utf-8")
        block = " ".join(section(raw, "The residual sheet").split())
        # Structure: the citation resolves to the shared mechanic's heading.
        self.assertIn("§The four shared mechanics §1", block)
        titles = heading_titles(QUESTIONS.read_text(encoding="utf-8"))
        self.assertIn("The four shared mechanics", titles)
        self.assertTrue(any(title.startswith("1. ") for title in titles))


class MoldTests(unittest.TestCase):
    def test_mold_carries_the_literal_block(self):
        # Structure: the section carries a fenced example keyed by `D<n>` items.
        block = fenced_code(section(MOLD.read_text(encoding="utf-8"), "The residual sheet"))
        self.assertIn("### D1", block)
        self.assertIn("### D2", block)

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
                assert_tool_call(self, text(SPECS / "references" / name), "components_read",
                                 verb="read",
                                 contains=('sections=["§The report mold", "§The residual sheet"]',))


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

    def test_the_closing_steps_cite_the_findings_line(self):
        for path in (SPECS / "references/specs-conclude/step-9-report.md",
                     SPECS / "references/autopilot.md",
                     ROOT / "quenching/skills/quenching-align/SKILL.md"):
            with self.subTest(body=path.name):
                self.assertIn("§The findings line", text(path))

    def test_the_workers_return_the_compact_form(self):
        for name in ("spec-runner.md", "spec-orchestrator.md"):
            with self.subTest(agent=name):
                assert_contract(self, text(AGENTS / name), "needs-human: D1",
                                reader="the conductor presenting the sheet")


if __name__ == "__main__":
    unittest.main()
