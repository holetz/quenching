"""Structure of the distillation's recurring-finding route to an executable check.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this file
keeps is the table's row naming the owner commands, that those commands exist, and that the
procedure follows the table. The behavior once pinned here as sentences — the harvest searching the
archived specs' `## Discoveries` and `## Outcome` for the same finding code, and listing a second
occurrence as *promover a check* with its owner command — moves to an eval (spec 2618 task 1.5).
"""
import pathlib
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_heading_order

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
DISTILL = PLUGIN_ROOT / "references" / "specs-conclude" / "distill.md"
COMPONENTS = PLUGIN_ROOT / "skills" / "quenching-components"
SPECS = PLUGIN_ROOT / "skills" / "quenching-specs"


def table_rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("|")]


class DistillPromotesRecurringFindings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DISTILL.read_text(encoding="utf-8")

    def test_table_routes_the_recurring_finding_to_existing_owner_commands(self):
        # Structure: one row of the table names the recurring finding and its owner commands,
        # and each command is a flow its router routes to.
        rows = [row for row in table_rows(self.text) if "recurring finding" in row]
        self.assertEqual(1, len(rows), "the table must carry one recurring-finding row")
        row = rows[0]
        for command in ("/quenching-components hook-new", "/quenching-specs create"):
            self.assertIn(f"`{command}`", row)
        self.assertTrue((COMPONENTS / "references" / "hook-new.md").is_file())
        self.assertTrue((SPECS / "references" / "create.md").is_file())

    def test_the_procedure_follows_the_table(self):
        # Structure: the harvest procedure is a section after the table it applies.
        assert_heading_order(self, self.text, "What crosses, what stays",
                             "The procedure (one confirmation)")
        procedure = self.text.split("## The procedure (one confirmation)", 1)[1]
        self.assertIn("recurring finding", procedure.split("\n2. ", 1)[0])


if __name__ == "__main__":
    unittest.main()
