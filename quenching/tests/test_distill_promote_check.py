"""The distillation routes a recurring finding to an executable check, not only to prose."""
import pathlib
import unittest

import _paths  # noqa: F401

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
DISTILL = PLUGIN_ROOT / "references" / "specs-conclude" / "distill.md"


class DistillPromotesRecurringFindings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = " ".join(DISTILL.read_text(encoding="utf-8").split())

    def test_table_has_the_recurring_finding_row(self):
        self.assertIn("a **recurring finding**", self.text)
        self.assertIn("**promover a check**", self.text)
        self.assertIn("`/quenching-components hook-new`", self.text)

    def test_harvest_step_searches_archived_specs(self):
        self.assertIn("search the `## Discoveries` and `## Outcome` of the archived specs", self.text)
        self.assertIn("listed as *promover a check* with its owner command", self.text)


if __name__ == "__main__":
    unittest.main()
