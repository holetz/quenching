"""The findings flow: the one place that asks about findings (spec 3124).

A surface test pins what breaks, never how a sentence reads: the grant, the verbs and arguments the
flow writes with, the two behaviors the conductor decided (a named theme also asks its younger open
findings, and with none the 30-day rule stays; a `spec` answer is placed in the hierarchy that
exists), the files it cites and the router's pt-BR trigger.
"""
import json
import pathlib
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call, heading_titles

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLOW = ROOT / "skills/quenching-specs/references/findings.md"


def text():
    return re.sub(r"\s+", " ", FLOW.read_text(encoding="utf-8"))


class FindingsFlow(unittest.TestCase):
    def test_the_grant_is_the_authorized_one(self):
        self.assertIn("allowed-tools: Bash(cq:*), Bash(cq.cmd:*), Read, Grep, Glob, "
                      "AskUserQuestion, Task\n", FLOW.read_text(encoding="utf-8"))

    def test_it_reads_the_waiting_and_the_overdue(self):
        for argument in ('state="waiting"', "overdue=true", "finding=<id>"):
            with self.subTest(argument=argument):
                assert_tool_call(self, text(), "specs_read", verb="findings", contains=(argument,))

    def test_a_named_theme_also_asks_its_younger_open_findings(self):
        assert_tool_call(self, text(), "specs_read", verb="findings",
                         contains=('state="open"', "theme=<theme>"))
        self.assertIn("With no theme, the 30-day rule stays", text())
        self.assertIn("one question per delivery", text())
        self.assertIn("only what is valid for every member", text())

    def test_every_write_gives_back_the_from_and_keeps_the_answer(self):
        for name in ("from_state=<the row's from>", 'by="human-in-context"', "answer=<what",
                     "`sp-finding-moved`", "`already: true`"):
            with self.subTest(name=name):
                assert_contract(self, text(), name, reader="cq specs finding-set")

    def test_one_repair_per_review_and_only_with_a_reproduction(self):
        assert_contract(self, text(), "`repair/<source.spec>-<sha7>`", reader="cq specs repair-set")
        assert_contract(self, text(), "`repair/picked-<finding id>`", reader="cq specs repair-set")
        self.assertIn("Repair is offered only with a reproduction", text())
        self.assertIn("/quenching-specs develop repair", text())

    def test_a_spec_answer_is_placed_in_the_hierarchy_that_exists(self):
        body = text()
        self.assertIn("is one story", body)
        self.assertIn("one feature with a story for each delivery", body)
        self.assertIn("source.spec", body)
        self.assertIn("on the person's yes", body)
        self.assertIn("say it is loose", body)
        assert_tool_call(self, body, "specs_write", verb="link_add", contains=("epic=<parent>",))
        assert_tool_call(self, body, "specs_write", verb="finding_set", contains=("spec=<story id>",))

    def test_the_cited_step_files_exist(self):
        cited = re.findall(r"\(\.agents/skills/quenching-specs/references/(specs-create/[\w-]+\.md)\)",
                           text())
        self.assertEqual(cited, ["specs-create/step-4-metadata.md", "specs-create/step-5-capture.md"])
        for name in cited:
            with self.subTest(name=name):
                self.assertTrue((FLOW.parent / name).is_file())

    def test_the_router_evals_carry_the_pt_br_trigger(self):
        evals = json.loads((ROOT / "assets/evals/specs/router/evals.json").read_text(encoding="utf-8"))
        self.assertIn("responder os achados", evals["triggers"]["shouldTrigger"])


class FindingsLine(unittest.TestCase):
    QUESTIONS = ROOT / "references/specs-develop/questions.md"
    CITERS = ("skills/quenching-specs/references/specs-conclude/step-9-report.md",
              "skills/quenching-specs/references/autopilot.md",
              "skills/quenching-align/SKILL.md")

    def test_one_section_holds_the_three_forms(self):
        raw = self.QUESTIONS.read_text(encoding="utf-8")
        self.assertIn("The findings line", heading_titles(raw))
        section = raw.split("### The findings line", 1)[1].split("\n## ", 1)[0]
        for form in ("`Findings waiting for you: <n> — answer them with /quenching-specs findings`",
                     "`Findings waiting for you: 0`",
                     "`Findings waiting for you: not counted (<sp-code>)`"):
            with self.subTest(form=form):
                assert_contract(self, section, form, reader="the person reading the report")

    def test_the_closing_steps_cite_it_and_copy_nothing(self):
        for name in self.CITERS:
            with self.subTest(body=name):
                body = (ROOT / name).read_text(encoding="utf-8")
                self.assertIn("§The findings line", body)
                self.assertNotIn("Findings waiting for you", body)
                assert_tool_call(self, re.sub(r"\s+", " ", body), "specs_read", verb="findings",
                                 contains=("count=true",))


if __name__ == "__main__":
    unittest.main()
