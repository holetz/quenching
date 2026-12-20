"""Structure of the orchestrator's between-wave stop and the autopilot's opt-in tree-token ceiling.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the grants, the published `session_context`/`session_cost` calls, the step of the
orchestrator protocol that measures, the `--max-tree-tokens` flag and the `NOTE: budget:` prefix
the autopilot conductor reads. The behavior once pinned as sentences — a stop is never mid-wave,
exit 2 never stops the run, the ceiling has no default and reads nothing without the flag, it is
compared per model one tier at a time, and a `budget:` continue is a cold relaunch that needs
progress — moves to evals (spec 2618 task 1.5).
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call

ROOT = Path(__file__).resolve().parents[2]
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"
ORCHESTRATOR = ROOT / "quenching/agents/spec-orchestrator.md"
AUTOPILOT_GRANT = ("Bash(cq:*)", "Bash(cq.cmd:*)", "Bash(git:*)", "Bash", "Read", "Grep", "Glob",
                   "Agent", "Task", "TaskStop", "SendMessage")


def frontmatter_list(path: Path, key: str) -> list[str]:
    """The comma-separated entries of a frontmatter `key`, split outside parentheses."""
    head = path.read_text(encoding="utf-8").split("---")[1]
    line = next(x for x in head.splitlines() if x.startswith(f"{key}:"))
    return [x.strip() for x in re.split(r",(?![^(]*\))", line.split(":", 1)[1]) if x.strip()]


def protocol_step(number: int) -> str:
    """Item `number` of the orchestrator's `## The protocol` list."""
    body = ORCHESTRATOR.read_text(encoding="utf-8").split("## The protocol", 1)[1]
    body = body.split("\n## ", 1)[0]
    match = re.search(rf"^{number}\. (.*?)(?=^\d+\. |\Z)", body, re.S | re.M)
    assert match, f"protocol step {number} is missing"
    return match.group(1)


class OrchestratorBudgetTests(unittest.TestCase):
    def test_grant_carries_the_context_verb(self):
        # Fails if the grant loses the verb step 6 calls.
        self.assertIn("Bash(cq components session context:*)", frontmatter_list(ORCHESTRATOR, "tools"))

    def test_the_audit_step_measures_and_returns_the_budget_note(self):
        body = protocol_step(6)
        self.assertTrue(body.startswith("**Audit per wave.**"))
        assert_tool_call(self, body, "components_read", verb="session_context",
                         contains=("self_marker=",))
        # Contract: the autopilot conductor reads this prefix to relaunch the orchestrator.
        assert_contract(self, body, "NOTE: budget:", reader="autopilot conductor (budget relaunch)")
        assert_contract(self, AUTOPILOT.read_text(encoding="utf-8"), "NOTE: budget:",
                        reader="autopilot conductor (budget relaunch)")
        for state in ("STATE: continue", "VERIFIER: not-run", "TOKENS: 0"):
            assert_contract(self, body, state, reader="autopilot conductor (fixed return block)")


class AutopilotTreeCeilingTests(unittest.TestCase):
    def test_the_flag_exists_and_the_ceiling_reads_the_cost_verb(self):
        text = AUTOPILOT.read_text(encoding="utf-8")
        self.assertIn("`--max-tree-tokens <n>`", text)
        assert_tool_call(self, text, "components_read", verb="session_cost")
        # The fields the ceiling sums are those of the verb's `byModel` row.
        for field in ("byModel", "cacheRead", "cacheWrite"):
            self.assertIn(field, text)

    def test_allowed_tools_are_exactly_the_grant(self):
        # Fails on a widened or a narrowed grant (SendMessage is the resume channel).
        self.assertEqual(list(AUTOPILOT_GRANT), frontmatter_list(AUTOPILOT, "allowed-tools"))


if __name__ == "__main__":
    unittest.main()
