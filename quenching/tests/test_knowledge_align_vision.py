"""The knowledge align probes `vision/` and routes it to its own step, which runs before the loop
decision and reports an unanswered area as `vision-gap`. That the step asks the person and never
drafts the direction is a behavior, carried by an eval case, not by this test."""

import pathlib
import unittest

from _surface import heading_titles

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALIGN = ROOT / "references" / "knowledge-align" / "align.md"
CYCLE = ROOT / "references" / "knowledge-align" / "cycle.md"
KNOWLEDGE_REFS = ROOT / "skills" / "quenching-knowledge" / "references"


def _section(text, prefix):
    """The body under the `### <prefix>` heading, up to the next `###` heading."""
    start = text.index(f"\n### {prefix}")
    end = text.find("\n### ", start + 1)
    return text[start:end if end != -1 else len(text)]


class VisionStep(unittest.TestCase):
    def setUp(self):
        self.align = ALIGN.read_text(encoding="utf-8")

    def test_probe_routes_an_empty_vision_to_its_step(self):
        probe = _section(self.align, "1.")
        self.assertIn("`vision/`", probe)
        self.assertIn("step 7b", probe)

    def test_vision_step_closes_on_the_add_flow_and_the_gap_code(self):
        step = _section(self.align, "7b.")
        self.assertIn("/quenching-knowledge add", step)
        self.assertTrue((KNOWLEDGE_REFS / "add.md").is_file())
        self.assertIn("vision-gap", step)
        self.assertIn("**Done when:**", step)
        self.assertIn("vision-gap", _section(self.align, "9."))

    def test_vision_step_runs_before_the_loop_decision(self):
        titles = [title.split(" ", 1)[0] for title in heading_titles(self.align)]
        self.assertLess(titles.index("7."), titles.index("7b."))
        self.assertLess(titles.index("7b."), titles.index("8."))

    def test_cycle_routes_the_vision_gap(self):
        cycle = CYCLE.read_text(encoding="utf-8")
        row = next(line for line in cycle.splitlines() if "vision-gap" in line)
        self.assertIn("`vision/`", row)
        self.assertIn("step 7b", row)


if __name__ == "__main__":
    unittest.main()
