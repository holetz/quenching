"""Effort (spec 2800): the agent's time and the human attention, the closed bands, who may
replace a fixed value, and what `effort` and `status` show."""
from __future__ import annotations

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import effort

class TheViews(unittest.TestCase):
    def test_a_fixed_value_stands_over_the_history(self):
        view = effort.agent_view({"minutes": "30", "via": "agent", "why": "w"},
                                 {"minutes": 90})
        self.assertEqual((30, "agent"), (view["minutes"], view["origin"]))

    def test_without_a_record_the_history_stands_and_without_it_no_basis(self):
        self.assertEqual("history", effort.agent_view(None, {"minutes": 90})["origin"])
        self.assertEqual("no basis", effort.agent_text(effort.agent_view(None)))
        self.assertEqual("no basis", effort.human_text(effort.human_view(None)))
        self.assertEqual("history",
                         effort.human_view(None, {"decide": 5, "review": 5, "act": 0})["origin"])

    def test_the_attention_total_is_the_sum_of_the_ceilings(self):
        view = effort.human_view({"decide": "15", "review": "30", "act": "0", "via": "human"})
        self.assertEqual((45, "human"), (view["total"], view["origin"]))

    def test_an_off_scale_part_leaves_the_total_unknown(self):
        view = effort.human_view({"decide": "20", "review": "30", "act": "0", "via": "human"})
        self.assertEqual((None, None), (view["decide"], view["total"]))

    def test_the_line_never_sums_the_two_fields(self):
        line = effort.effort_line(effort.effort_of({"frontmatter": {
            "agentEffort": {"minutes": "60", "via": "agent"},
            "humanEffort": {"decide": "5", "review": "5", "act": "5", "via": "human"}}}))
        self.assertIn("agent 60 min", line)
        self.assertIn("= 15 min", line)
        self.assertNotIn("75", line)


if __name__ == "__main__":
    unittest.main()
