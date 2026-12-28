"""The digital PO agent (spec 759): its playbooks and its flow keep the guards the epic promised.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this file
keeps: every playbook exists as an addressable section and cites the management verbs and payload
fields it stands on, every write it may propose is one the chat's tool contract carries, the cited
finding code and environment variable exist, the steps keep their order and Done-when markers, and
the format rules (no bare CLI citation, no pipe in a cell). The behavior once pinned as sentences —
every number read from a payload, writing only after the human's OK on the shown table (silence is
no answer), storing no e-mail, no override the human did not state, `priority`/`approved` left to
`autopilot`/`develop`, citing spec ids, flagging duplicates, percentiles in plain words with no hour
estimate — moves to an eval (spec 2618 task 1.5).
"""
from __future__ import annotations

import pathlib
import re
import unittest

import _paths  # noqa: F401
from _surface import assert_done_when, assert_heading_order, assert_step_order, assert_step_title, \
    workflow_steps
from quenching.common.language import LANGUAGES
from quenching.portal.words import speaking, tr
from quenching.specs.context import CHAT_TOOLS

REPO = pathlib.Path(__file__).resolve().parents[2]
REFS = REPO / "quenching/skills/quenching-specs/references"
PLAYBOOKS = REFS / "po" / "playbooks.md"
FLOW = REFS / "po.md"
ROUTER = REPO / "quenching/skills/quenching-specs/SKILL.md"
SPECS_SRC = REPO / "quenching/assets/bin/quenching/specs"

SECTIONS = {
    "The proposal": (),
    "The guard rails": (),
    "Intake and triage of critical demands": ('specs_read(verb="rank"', 'specs_write(verb="service"',
                                              '"costOfDelay"', "risks.expedite"),
    "Deadlines": ('specs_read(verb="forecast"', "suggestedDue", "probabilityByDue", "dues=True",
                  "insufficient-history"),
    "Preparation": ('specs_read(verb="rank"', 'specs_read(verb="flow"', "assignees",
                    "link_add", "/quenching-specs develop"),
    "Cadence review": ('specs_read(verb="activity"', 'specs_read(verb="flow"', "over-sle"),
    "What is new for you": ('specs_read(verb="notes"', "unread=True", "open=True", "unplaced=True",
                            'specs_write(verb="place"', 'specs_write(verb="note_read"',
                            'by="human-in-context"', "autonomous", "25"),
    "Reorganising": ('specs_read(verb="list"', 'specs_read(verb="epic_progress"',
                     'specs_write(verb="link_move"', "sp-link-moved", "sp-epic-move-dependents",
                     "What is lost"),
    "Chat mode": ('specs_read(verb="context"', "budget.truncated"),
    "A copied request": ("`#<id> <field>: <value>`", "not an approval", 'specs_read(verb="status"',
                         'specs_write(verb="project_set"', 'specs_read(verb="milestones", milestone=<id>)',
                         'specs_write(verb="milestone_order"'),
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

    def test_a_date_or_a_swap_is_simulated_before_it_is_proposed(self):
        body = section(PLAYBOOKS, "Deadlines")
        self.assertIn('specs_read(verb="forecast", what_if=', body)
        for item in ("new=N@D", "add:M=N", "due:M=D", "order=A,B", "`worse`"):
            self.assertIn(item, body)

    def test_effort_is_read_as_a_range_and_never_asked_or_guessed(self):
        body = section(PLAYBOOKS, "The guard rails")
        for needle in ('specs_write(verb="effort"', "`p85`", "`samples`", '"no basis"',
                       "never asked how long", "`method`", "`warnings`"):
            self.assertIn(needle, body)

    def test_the_default_attention_is_quoted_as_a_ceiling_that_is_not_summed(self):
        body = " ".join(section(PLAYBOOKS, "The guard rails").split())
        self.assertIn("`origin: default` is a ceiling, never measured, never summed", body)

    def test_every_proposed_write_is_in_the_chat_tool_contract(self):
        table = section(PLAYBOOKS, "The proposal")
        verbs = set(re.findall(r'specs_write\(verb="([a-z_]+)"', table))
        self.assertTrue(verbs)
        self.assertEqual(verbs - set(CHAT_TOOLS["write"]), {"finding_new", "link_add", "link_move"})

    def test_every_read_is_in_the_chat_tool_contract(self):
        reads = set(re.findall(r'specs_read\(verb="([a-z_]+)"', PLAYBOOKS.read_text(encoding="utf-8")))
        self.assertTrue(reads)
        self.assertLessEqual(reads, set(CHAT_TOOLS["read"]))

    def test_priority_and_approved_stay_with_their_flows(self):
        # Structure: the owning flows are named, and no playbook writes either record.
        body = section(PLAYBOOKS, "The proposal")
        self.assertIn("/quenching-specs autopilot", body)
        self.assertIn("/quenching-specs develop", body)
        self.assertNotRegex(PLAYBOOKS.read_text(encoding="utf-8"), r'name="(priority|approved)"')

    def test_the_guard_rails_cite_what_exists(self):
        # Structure: the payload status, the refusal code, the actor variable and the harness tag
        # the guard rails name are the ones the CLI and the root harness carry.
        body = section(PLAYBOOKS, "The guard rails")
        source = "\n".join(p.read_text(encoding="utf-8") for p in sorted(SPECS_SRC.rglob("*.py")))
        for term, shipped in (('`status: "insufficient-history"`', '"insufficient-history"'),
                              ("`sp-role-forbidden`", '"sp-role-forbidden"'),
                              ("`QUENCHING_ACTOR`", "QUENCHING_ACTOR"),
                              ("`Language:`", None)):
            with self.subTest(term=term):
                self.assertIn(term, body)
                if shipped:
                    self.assertIn(shipped, source)

    def test_the_cadence_review_bounds_the_feed_and_says_when_it_is_incomplete(self):
        body = section(PLAYBOOKS, "Cadence review")
        self.assertRegex(body, r'specs_read\(verb="activity"[^)]*limit=\d+\)')
        self.assertIn("`omitted` above zero", body)

    def test_a_delivery_the_portal_names_by_id_is_read_in_both_languages(self):
        body, modes = section(PLAYBOOKS, "A copied request"), flat(FLOW)
        for language in LANGUAGES:
            with speaking(language):
                said = [tr(s, id="<id>", n=2) for s in ("ponha o épico #{id} em um marco", "passe o marco {id} à frente na fila",
                                                        "acrescente {n} specs ao marco {id}")]
            for sentence in said:
                form = re.search(r"\w+ #?<id>", sentence)[0]
                with self.subTest(language=language, form=form):
                    self.assertIn(f"`{form}`", body)
        for form in ("`marco <id>`", "`épico #<id>`"):
            self.assertIn(form, modes)

    def test_no_bare_cli_citation_and_no_pipe_inside_a_table_cell(self):
        text = PLAYBOOKS.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"`cq specs [a-z]")
        for line in text.splitlines():
            if line.startswith("|"):
                cells = line.strip().strip("|").split(" | ")
                with self.subTest(line=line[:40]):
                    self.assertFalse(any("|" in c for c in cells))


class Flow(unittest.TestCase):
    def test_the_flow_opens_on_the_snapshot_and_loads_the_playbooks_by_section(self):
        body = flat(FLOW)
        self.assertIn('specs_read(verb="context"', body)
        self.assertIn('contract="management/v1"', body)
        self.assertIn(".agents/skills/quenching-specs/references/po/playbooks.md", body)
        for heading in SECTIONS:
            if heading not in ("The proposal", "The guard rails"):
                with self.subTest(playbook=heading):
                    self.assertIn(f"§{heading}", body)

    def test_every_step_has_a_done_when_and_the_ok_comes_before_the_writes(self):
        self.assertEqual(list(range(1, 8)), list(workflow_steps(FLOW)))
        assert_done_when(self, FLOW)
        assert_step_title(self, FLOW, 5, "OK")
        assert_step_title(self, FLOW, 6, "Write")
        assert_step_order(self, FLOW, 4, 5, 6, 7)
        self.assertIn("specs_write", workflow_steps(FLOW)[6]["body"])
        self.assertNotIn("specs_write(", workflow_steps(FLOW)[5]["body"])

    def test_the_flow_keeps_its_invariants_and_never_forks(self):
        assert_heading_order(self, FLOW.read_text(encoding="utf-8"), "Workflow", "Invariants")
        self.assertIn("insufficient-history", flat(FLOW))
        self.assertNotRegex(FLOW.read_text(encoding="utf-8").split("---")[1], r"context:")
        self.assertNotRegex(FLOW.read_text(encoding="utf-8"), r"`cq specs [a-z]")

    def test_the_router_routes_po(self):
        text = ROUTER.read_text(encoding="utf-8")
        self.assertIn("| `po` | [references/po.md](.agents/skills/quenching-specs/references/po.md)", text)
        triggers = text.split("## Triggers by flow", 1)[1].split("\n## ", 1)[0]
        self.assertIn('po: "', triggers)


if __name__ == "__main__":
    unittest.main()
