"""The level of a spec: `level: epic` declares an epic, composition answers feature or story."""
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.parse import derive_info
from quenching.specs.parse.epics import presentation_level
from quenching.specs.parse.records import derive_labels
from quenching.specs.parse.sections import ready_report

TWO_WAVES = """## Tasks

### 1. One

- [ ] S1 A — spec: #2

### 2. Two

- [ ] S2 B — spec: #3
"""


def info(fm="", tasks=""):
    return derive_info({"id": 1, "phase": "plans"},
                       f"---\ntitle: X\ndate: 2026-01-01\n{fm}---\n\n## Problem\n\nWhy.\n\n{tasks}")


class Level(unittest.TestCase):
    def test_two_waves_without_the_key_read_as_feature(self):
        self.assertEqual("feature", presentation_level(info(tasks=TWO_WAVES)))

    def test_a_declared_epic_is_one_with_zero_one_or_many_items(self):
        for tasks in ("", "## Tasks\n\n- [ ] S1 A — spec: #2\n", TWO_WAVES):
            spec = info("level: epic\n", tasks)
            self.assertEqual("epic", presentation_level(spec))
            self.assertIn("spec:epic", derive_labels(spec))

    def test_the_work_item_type_does_not_make_an_epic(self):
        self.assertEqual("story", presentation_level(info("workItemType: epic\n")))
        self.assertEqual("feature", presentation_level(info("workItemType: epic\n", TWO_WAVES)))

    def test_any_other_value_does_not_make_an_epic(self):
        self.assertEqual("story", presentation_level(info("level: feature\n")))

    def test_the_ready_gate_does_not_apply_to_an_epic(self):
        got = ready_report(info("level: epic\n"))
        self.assertEqual((False, False, []), (got["ok"], got["applies"], got["missing"]))


if __name__ == "__main__":
    unittest.main()
