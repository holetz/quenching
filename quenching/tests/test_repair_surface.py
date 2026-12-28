"""The one text of a repair (`references/specs-execute/repair.md`) against the code it describes: each
state has its row, and every verb, argument, code and JSON key it gives exists in `cq`."""

import json
import pathlib
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_repair_rules as rules
from _surface import heading_titles
from quenching.components import mcp_citations
from quenching.mcp import catalog, grouped
from quenching.specs import mcp as specs_mcp
from quenching.specs import repair as model

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
REPAIR = PLUGIN / "references/specs-execute/repair.md"
TEXT = REPAIR.read_text(encoding="utf-8")
CODE = "\n".join(p.read_text(encoding="utf-8")
                 for p in sorted((PLUGIN / "assets/bin/quenching").rglob("*.py")))


def rows(heading):
    """The first cell of each row of the tables under one `## ` heading."""
    body = TEXT.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    return [line.split("|")[1].strip() for line in body.splitlines()
            if line.startswith("| ") and not line.startswith("| ---")]


class TheText(unittest.TestCase):
    def test_each_state_has_a_meaning_and_a_row_that_says_what_comes_next(self):
        opening = TEXT.split("\n## ", 1)[0]
        said = re.findall(r"^\| `(\w+)` \|", opening, re.M)
        self.assertEqual(sorted(model.STATES), sorted(said))
        found = rows("Where a repair stands")
        self.assertEqual(set(model.STATES), {m.group(1) for row in found
                                             if (m := re.match(r"`(\w+)`", row))})

    def test_every_code_it_names_is_one_cq_gives(self):
        codes = set(re.findall(r"`((?:sp|git)-[a-z-]+)`", TEXT))
        self.assertIn("git-pr-repair-unreviewed", codes)
        self.assertEqual([], sorted(code for code in codes if f'"{code}"' not in CODE))

    def test_every_call_it_cites_exists_with_its_arguments(self):
        known = {**specs_mcp.TOOLS, **specs_mcp.WRITES}
        cited = set()
        for match in mcp_citations._tool_call_re().finditer(TEXT):
            rest = TEXT[match.end():].split(")`", 1)[0].splitlines()[0]
            verb = mcp_citations.VERB_ARG.match(rest)
            name = grouped.logical(match.group(1), verb.group(1))
            cited.add(name)
            props = known[name][1]["properties"] if name in known else \
                catalog.schema(catalog.resolve(catalog.CATALOG[name]))["properties"]
            given = re.findall(r"(?:^|, )([a-z_]+)=", re.sub(r'"[^"]*"', '""', rest))
            self.assertEqual([], [k for k in given if k not in props and k != "verb"], name)
        self.assertLessEqual({"specs_repair_set", "specs_finding_set", "specs_findings"}, cited)

    def test_the_files_it_shows_are_the_ones_the_verb_takes(self):
        cases, review = (json.loads(block) for block in re.findall(r"```json\n(.*?)```", TEXT, re.S))
        kept = [{**c, "finding": rules.F1} for c in cases["cases"]]
        given = model.cases_given(json.dumps({**cases, "base": "a" * 40, "cases": kept}), [rules.F1])
        self.assertEqual({("report", "refuse"), ("sibling", "pass")},
                         {(c["kind"], c["side"]) for c in given["cases"]})
        self.assertNotIn("`real`", str(model.incomplete({**given, "rounds": []}, [rules.F1])))
        first = model.review_given(json.dumps({**review, "head": "a" * 40, "reviewer": "fresh"}))
        ran, asked = first["inputs"]
        self.assertTrue(model._input({**ran, "of": rules.F1}, [rules.F1])[1])
        self.assertTrue(model._input({**asked, "answer": "defect"}, [rules.F1])[1])
        self.assertTrue(model._ran(first["checks"][0]))
        self.assertEqual("|".join(model.REVIEWERS), review["reviewer"])
        self.assertEqual("|".join(model.ANSWERS), asked["answer"])

    def test_every_section_it_sends_to_is_one_of_its_own_or_of_the_file_named(self):
        own = heading_titles(TEXT)
        for name in ("The entry", "The closing", "A stopped repair", "What leaves for a full spec",
                     "Where a repair stands", "What the verifier checks", "The review", "The build"):
            self.assertIn(name, own)
        for path, name in (("agents/spec-verifier.md", "Behavior probes"),
                           ("references/specs-execute/execution.md", "The RED proof")):
            self.assertIn(f"§{name}", TEXT)
            self.assertTrue(any(t.startswith(name) for t in heading_titles(
                (PLUGIN / path).read_text(encoding="utf-8"))), name)

    def test_every_body_that_meets_a_repair_points_here(self):
        flows = "skills/quenching-specs/references"
        for path in (f"{flows}/specs-develop/step-1-resolve.md", f"{flows}/specs-develop/step-4-compose.md",
                     f"{flows}/specs-execute/step-5-implement-tasks.md",
                     f"{flows}/specs-execute/step-7-report-and-hand-off.md",
                     f"{flows}/specs-execute/via-runner.md", f"{flows}/specs-conclude/step-1-resolve.md",
                     f"{flows}/specs-conclude/step-2-review.md",
                     f"{flows}/specs-conclude/step-8-archive.md", f"{flows}/autopilot.md",
                     "agents/spec-runner.md", "agents/spec-orchestrator.md", "agents/spec-verifier.md",
                     "agents/spec-reviewer.md"):
            with self.subTest(path=path):
                said = (PLUGIN / path).read_text(encoding="utf-8")
                cited = re.findall(r"specs-execute/repair\.md\)?`?[\s)]+§([A-Z][a-zA-Z ]*)",
                                   " ".join(said.split()))
                self.assertIn("specs-execute/repair.md", said)
                for name in cited:
                    self.assertTrue(any(name.startswith(t) or t.startswith(name.split(" says")[0])
                                        for t in heading_titles(TEXT)), name)


if __name__ == "__main__":
    unittest.main()
