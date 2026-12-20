"""Structure of the measured context boundary between develop, execute and conclude.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the session-size section and its exit table, the published session-context call,
the finding code and payload field of its fallback, the citation that binds the three stage
ends, the offer's option A and the headings' order. The behaviors once pinned here as literal
sentences — an `autonomous` run printing no line, every stage end printing the line and exit 1
recommending a new session, a section boundary measuring and asking nothing and adding no
record, and the standard's rule that the event triggers while the threshold decides only the
tone — move to evals (spec 2618 task 1.5).
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _flow import flow_text
from _surface import (
    assert_heading_order,
    assert_tool_call,
    heading_titles,
)

ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "quenching/skills/quenching-specs/references"
MOLD = ROOT / "quenching/references/specs-develop/report-mold.md"
CADENCE = ROOT / "quenching/references/specs-execute/execution-cadence.md"
STANDARD = ROOT / "docs/standards/automation/context-discipline.md"
CONTEXT_COMMAND = ROOT / "quenching/assets/bin/quenching/session/commands/context.py"
EXIT_CODES = ("`se-no-live-session`",)


def text(path):
    return re.sub(r"\s+", " ", flow_text(path))


def mold_rules():
    """The raw `### The session-size line` section of the mold, before its rationale."""
    body = flow_text(MOLD)
    start = body.index("### The session-size line")
    end = body.index("### The next-step block")
    return body[start:end].split("<!-- rationale -->")[0]


class StageEndContractTests(unittest.TestCase):
    def test_mold_owns_the_session_size_line(self):
        rules = mold_rules()
        # Structure: the published call exists and validates; the exit table has one row per exit.
        assert_tool_call(self, rules, "components_read", verb="session_context")
        rows = [line for line in rules.splitlines() if line.startswith("| `")]
        self.assertEqual(3, len(rows), rows)
        for exit_code in ("| `0` |", "| `1` |", "| `2` |"):
            self.assertIn(exit_code, rules)
        # Structure: the over-budget row is the one that recommends the new session.
        over = next(row for row in rows if row.startswith("| `1` |"))
        self.assertIn("(Recommended)", over)
        self.assertIn("in a new session", over)
        # Mechanism: the line is read through the tool, never recorded by the command.
        self.assertNotIn("cq specs record", rules)

    def test_mcp_refusal_falls_back_to_the_shell_once(self):
        rules = mold_rules()
        code = EXIT_CODES[0].strip("`")
        # Structure: the finding code the surface names is one the command publishes.
        self.assertIn(code, CONTEXT_COMMAND.read_text(encoding="utf-8"))
        self.assertIn(EXIT_CODES[0], rules)
        # Contract: the refusal carries the shell line under the payload field `cli`.
        self.assertIn("`cli`", rules)

    def test_the_line_precedes_the_next_step_block(self):
        # Structure: both headings exist and the session-size line comes first.
        assert_heading_order(self, MOLD.read_text(encoding="utf-8"),
                             "The session-size line", "The next-step block")

    def test_each_stage_end_cites_the_session_size_line(self):
        headings = heading_titles(MOLD.read_text(encoding="utf-8"))
        self.assertIn("The session-size line", headings)
        for name in ("develop.md", "execute.md", "conclude.md"):
            with self.subTest(command=name):
                self.assertIn("§The session-size line", flow_text(SPECS / name))

    def test_execute_offer_recommends_a_new_session_over_budget(self):
        body = text(SPECS / "execute.md")
        # Structure: the offer's first option is marked recommended and runs conclude in a new
        # session; the wording around it is behavior left to an eval (spec 2618 task 1.5).
        index = body.index("(A, recommended)")
        window = body[index:index + 200]
        self.assertIn("/quenching-specs conclude <id>", window)
        self.assertIn("in a new session", window)


class SectionBoundaryContractTests(unittest.TestCase):
    def test_execute_boundary_cites_the_cadence_and_reads_no_session(self):
        body = flow_text(SPECS / "execute.md")
        # Structure: the boundary sub-step `h.` exists before `**Pause if:**`, cites the cadence
        # section, and carries no session-context read.
        boundary = body[body.index("h. **At a section boundary"):body.index("**Pause if:**")]
        self.assertIn("§The section boundary", boundary)
        self.assertTrue(any(title.startswith("The section boundary")
                            for title in heading_titles(CADENCE.read_text(encoding="utf-8"))))
        self.assertNotIn("session_context", boundary)
        self.assertNotIn("section-boundary offer", body)
        self.assertNotIn("over-budget question", body)

    def test_cadence_boundary_measures_nothing(self):
        raw = CADENCE.read_text(encoding="utf-8")
        # Structure: the cadence keeps the section in order between the cadence and the banner,
        # and the section carries no read and no record write.
        assert_heading_order(self, raw,
                             "The Handoff cadence",
                             "The section boundary — where a run may stop",
                             "The loop's progress banner")
        boundary = raw[raw.index("## The section boundary"):
                       raw.index("## The loop's progress banner")]
        self.assertNotIn("session_context", boundary)
        self.assertNotIn("components_read", boundary)
        self.assertNotIn("specs_write", boundary)


class StandardContractTests(unittest.TestCase):
    def test_standard_records_that_the_threshold_decides_only_the_tone(self):
        standard = text(STANDARD)
        rules = standard[standard.index("## Run for less time"):
                         standard.index("## Measured context budgets")]
        rules = rules.split("<!-- rationale -->")[0]
        # Structure: the rules section names the runnable measurement command and cites the
        # budgets section; the tone rule itself is behavior left to an eval (spec 2618 task 1.5).
        self.assertIn("cq components session context --json", rules)
        self.assertIn("§Measured context budgets", rules)


if __name__ == "__main__":
    unittest.main()
