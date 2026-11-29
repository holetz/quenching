"""The digital PO agent (spec 759): its playbooks and its flow keep the guards the epic promised.

The agent is executable prose, so the contract is pinned on the text: every playbook exists as an
addressable section and cites the management verbs it stands on, every write it may propose is one
the chat's tool contract carries, and the guard rails (no invented number, no write before the
human's confirmation, no e-mail, no invented override, `priority` and `approved` left to their
flows) are written where the agent reads them.
"""
from __future__ import annotations

import pathlib
import re
import unittest

import _paths  # noqa: F401
from quenching.specs.context import CHAT_TOOLS

REPO = pathlib.Path(__file__).resolve().parents[2]
REFS = REPO / "quenching/skills/quenching-specs/references"
PLAYBOOKS = REFS / "po" / "playbooks.md"

SECTIONS = {
    "The proposal": (),
    "The guard rails": (),
    "Intake and triage of critical demands": ('specs_read(verb="rank"', 'specs_write(verb="service"',
                                              '"costOfDelay"', "risks.expedite", "Duplicates"),
    "Deadlines": ('specs_read(verb="forecast"', "suggestedDue", "probabilityByDue", "dues=true",
                  "insufficient-history"),
    "Preparation": ('specs_read(verb="capacity"', 'specs_read(verb="iterations"', "assignees",
                    "link_add", "/quenching-specs develop"),
    "Cadence review": ('specs_read(verb="activity"', 'specs_read(verb="flow"', "over-sle"),
    "Chat mode": ('specs_read(verb="context"', "budget.truncated", "Cite spec ids"),
}


def flat(path: pathlib.Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def section(path: pathlib.Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return " ".join(m.group(1).split()) if m else ""


class Playbooks(unittest.TestCase):
    def test_every_playbook_is_a_section_citing_its_verbs(self):
        for heading, needles in SECTIONS.items():
            body = section(PLAYBOOKS, heading)
            with self.subTest(section=heading):
                self.assertTrue(body, f"## {heading} is missing")
                for needle in needles:
                    self.assertIn(needle, body)

    def test_every_proposed_write_is_in_the_chat_tool_contract(self):
        table = section(PLAYBOOKS, "The proposal")
        verbs = set(re.findall(r'specs_write\(verb="([a-z_]+)"', table))
        self.assertTrue(verbs)
        self.assertEqual(verbs - set(CHAT_TOOLS["write"]), {"link_add"})
        self.assertIn("outside the chat's tool contract", table)

    def test_every_read_is_in_the_chat_tool_contract(self):
        reads = set(re.findall(r'specs_read\(verb="([a-z_]+)"', PLAYBOOKS.read_text(encoding="utf-8")))
        self.assertTrue(reads)
        self.assertLessEqual(reads, set(CHAT_TOOLS["read"]))

    def test_priority_and_approved_stay_with_their_flows(self):
        body = section(PLAYBOOKS, "The proposal")
        self.assertIn("**Two writes are never the agent's.**", body)
        self.assertIn("/quenching-specs triage", body)
        self.assertIn("/quenching-specs develop", body)
        self.assertNotRegex(PLAYBOOKS.read_text(encoding="utf-8"), r'name="(priority|approved)"')

    def test_the_guard_rails_are_written(self):
        body = section(PLAYBOOKS, "The guard rails")
        for rule in ("**Never invent a number.**", '`status: "insufficient-history"`',
                     "**Never write without the human's confirmation in this conversation.**",
                     "**Never store an e-mail.**", "**Never invent an override.**",
                     "`sp-role-forbidden`", "`QUENCHING_ACTOR`", "`Language:`"):
            with self.subTest(rule=rule):
                self.assertIn(rule, body)

    def test_no_hour_estimate_and_percentiles_in_plain_words(self):
        body = section(PLAYBOOKS, "Deadlines")
        self.assertIn("Explain the percentiles in plain words", body)
        self.assertIn("85 in 100", body)
        self.assertIn("never hours", section(PLAYBOOKS, "Intake and triage of critical demands"))

    def test_no_bare_cli_citation_and_no_pipe_inside_a_table_cell(self):
        text = PLAYBOOKS.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"`cq specs [a-z]")
        for line in text.splitlines():
            if line.startswith("|"):
                cells = line.strip().strip("|").split(" | ")
                with self.subTest(line=line[:40]):
                    self.assertFalse(any("|" in c for c in cells))


if __name__ == "__main__":
    unittest.main()
