"""Structure of the orchestrator's `## Waiting` section, where the end of its turn is decided.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the section, its place before the fixed return format, the `status` call it reads
the real state with and the verifier it waits on. The behavior once pinned as sentences moves to
evals (spec 2618 task 1.5): the turn ending only when every launched worker returned and passed
the spec-verifier, or with a reported stop naming its reason; a "still running" sentence not
ending the turn; and a worker with no live process counting as finished, its real state read and
the run continuing with execute, conclude or the next spec.
"""
from __future__ import annotations

import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_heading_order, assert_tool_call

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "quenching/agents/spec-orchestrator.md"
TEXT = ORCHESTRATOR.read_text(encoding="utf-8")


def waiting_section() -> str:
    assert "## Waiting\n" in TEXT, "## Waiting section is missing"
    return TEXT.split("## Waiting\n", 1)[1].split("\n## ", 1)[0]


class TurnEndTests(unittest.TestCase):
    def test_the_waiting_section_precedes_the_return_format(self):
        assert_heading_order(self, TEXT, "The protocol", "Waiting", "Return format (fixed)")

    def test_the_real_state_is_read_through_the_status_call(self):
        assert_tool_call(self, waiting_section(), "specs_read", verb="status", contains=("spec=<id>",))

    def test_the_turn_waits_on_the_verifier_and_the_notification(self):
        body = waiting_section()
        self.assertIn("spec-verifier", body)
        self.assertIn("completion notification", body)


if __name__ == "__main__":
    unittest.main()
