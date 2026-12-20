"""The knowledge align probes `vision/` and offers it, never drafting the direction itself."""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALIGN = ROOT / "references" / "knowledge-align" / "align.md"
CYCLE = ROOT / "references" / "knowledge-align" / "cycle.md"


class VisionStep(unittest.TestCase):
    def setUp(self):
        self.align = ALIGN.read_text(encoding="utf-8")

    def test_probe_routes_an_empty_vision_to_its_step(self):
        probe = self.align.split("### 1. Probe", 1)[1].split("### 2.", 1)[0]
        self.assertIn("`vision/` holds no `<area>.md`", probe)
        self.assertIn("step 7b", probe)

    def test_vision_step_asks_the_person_and_never_drafts(self):
        step = self.align.split("### 7b. Offer the vision", 1)[1].split("### 8.", 1)[0]
        self.assertIn("ask the person for each area's direction", step)
        self.assertIn("never draft it", step)
        self.assertIn("/quenching-knowledge add", step)
        self.assertIn("vision-gap", step)

    def test_vision_step_runs_before_the_loop_decision(self):
        self.assertLess(self.align.index("### 7b."), self.align.index("### 8. Verify"))

    def test_cycle_routes_the_vision_gap(self):
        cycle = CYCLE.read_text(encoding="utf-8")
        self.assertIn("`vision/` holds no `<area>.md`", cycle)
        self.assertIn("vision-gap", cycle)


if __name__ == "__main__":
    unittest.main()
