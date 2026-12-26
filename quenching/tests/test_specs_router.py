"""The specs router names every flow it routes, and the grant covers them (structure).

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. The behavior
once pinned as sentences — `autopilot` chosen only on an explicit mention, autonomy recognised and
never inferred ("Execute isto" is no declaration), and the declared chain ending with one report —
moves to an eval (spec 2618 task 1.5).
"""
import pathlib
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, heading_titles

REPO = pathlib.Path(__file__).resolve().parents[2]
ROUTER = REPO / "quenching/skills/quenching-specs/SKILL.md"
FLOWS = ("create", "develop", "execute", "conclude", "triage", "status", "findings", "orchestrate", "improve", "board", "po", "autopilot")
EXPLICIT_MENTION = ("autopilot",)


class SpecsRouter(unittest.TestCase):
    def setUp(self):
        self.text = ROUTER.read_text(encoding="utf-8")

    def test_every_flow_has_a_row(self):
        for flow in FLOWS:
            with self.subTest(flow=flow):
                self.assertRegex(self.text, rf"\| `{flow}` \| \[references/{flow}\.md\]\(\.agents/skills/quenching-specs/references/{flow}\.md\)")

    def test_every_flow_reference_exists_and_declares_its_grant(self):
        for flow in FLOWS:
            with self.subTest(flow=flow):
                ref = ROUTER.parent / "references" / f"{flow}.md"
                self.assertTrue(ref.is_file())
                self.assertRegex(ref.read_text(encoding="utf-8"), r"\A---\nallowed-tools: ")

    def test_router_grant_covers_every_flow_grant(self):
        front = self.text.split("---")[1]
        granted = re.search(r"^allowed-tools: (.*)$", front, re.M).group(1)
        names = {t.split("(")[0].strip() for t in granted.split(",")}
        self.assertIn("Bash", names)
        for flow in FLOWS:
            ref = (ROUTER.parent / "references" / f"{flow}.md").read_text(encoding="utf-8")
            tools = re.search(r"^allowed-tools: (.*)$", ref, re.M).group(1)
            for tool in tools.split(","):
                with self.subTest(flow=flow, tool=tool.strip()):
                    self.assertIn(tool.split("(")[0].strip(), names)

    def test_unscoped_bash_states_its_reason(self):
        assert_contract(self, self.text, "**Why `Bash` is unrestricted here.**",
                        reader="cq components lint (unscoped-Bash marker)")

    def test_explicit_mention_flows_are_marked_only_when_named(self):
        # Structure: the trigger map marks the flow as reached only when named.
        triggers = self.text.split("## Triggers by flow", 1)[1].split("\n## ", 1)[0]
        for name in EXPLICIT_MENTION:
            with self.subTest(name=name):
                self.assertIn(f"{name} (only when named):", triggers)

    def test_declared_autonomy_is_a_cited_section_with_its_approval_stamp(self):
        # Structure: the section exists and the invariant's citation resolves to it.
        self.assertIn("Declared autonomy", heading_titles(self.text))
        invariants = self.text.split("## Invariants", 1)[1]
        self.assertIn("§Declared autonomy", invariants)
        autonomy = self.text.split("## Declared autonomy", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`autonomous`", autonomy)
        # Contract: the `approved` record's `by` value the spec validator and `execute` read.
        assert_contract(self, autonomy, "`orchestrator-forced`",
                        reader="cq specs record approved.by")


if __name__ == "__main__":
    unittest.main()
