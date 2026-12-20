"""The release notes (spec 2630): the changelog entry as the one source, and the `cq git release`
verbs that draft it, tag with it and publish it on the repository's provider."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.changelog import (
    entry_body, has_entry, insert_entry, tag_message, unreleased_body,
)

LOG = "# Changelog\n\nPreamble.\n\n## Unreleased\n\n- a fix (2601)\n\n## 1.0.0\n\nFirst.\n"


class ChangelogEntry(unittest.TestCase):
    def test_entry_body_stops_at_the_next_heading(self):
        self.assertEqual(entry_body(LOG, "1.0.0"), "First.")
        self.assertEqual(unreleased_body(LOG), "- a fix (2601)")

    def test_an_absent_entry_is_none_and_an_absent_unreleased_is_empty(self):
        self.assertIsNone(entry_body(LOG, "2.0.0"))
        self.assertEqual(unreleased_body("# Changelog\n\n## 1.0.0\n\nx\n"), "")

    def test_a_subheading_stays_inside_the_body(self):
        text = "## 2.0.0\n\n### Added\n\n- x\n\n## 1.0.0\n"
        self.assertEqual(entry_body(text, "2.0.0"), "### Added\n\n- x")

    def test_insert_promotes_unreleased_in_place(self):
        out = insert_entry(LOG, "1.1.0", "- a fix (2601)\n- #12 merged")
        self.assertNotIn("## Unreleased", out)
        self.assertEqual(entry_body(out, "1.1.0"), "- a fix (2601)\n- #12 merged")
        self.assertLess(out.index("## 1.1.0"), out.index("## 1.0.0"))
        self.assertTrue(out.startswith("# Changelog\n\nPreamble.\n\n## 1.1.0"))

    def test_insert_goes_before_the_first_entry_without_unreleased(self):
        out = insert_entry("# Changelog\n\n## 1.0.0\n\nFirst.\n", "1.1.0", "- y")
        self.assertEqual(out, "# Changelog\n\n## 1.1.0\n\n- y\n\n## 1.0.0\n\nFirst.\n")

    def test_insert_into_a_file_with_no_entry_appends(self):
        self.assertEqual(insert_entry("# Changelog\n", "0.1.0", "- z"),
                         "# Changelog\n\n## 0.1.0\n\n- z\n\n")
        self.assertEqual(insert_entry("", "0.1.0", "- z"), "## 0.1.0\n\n- z\n\n")

    def test_insert_is_idempotent(self):
        once = insert_entry(LOG, "1.1.0", "- x")
        self.assertEqual(insert_entry(once, "1.1.0", "- other"), once)
        self.assertTrue(has_entry(once, "1.1.0"))

    def test_tag_message_carries_the_body_after_the_subject(self):
        self.assertEqual(tag_message("release: 1.0.0 -> 1.1.0", "- x\n"),
                         "release: 1.0.0 -> 1.1.0\n\n- x\n")
        self.assertEqual(tag_message("release 1.1.0", ""), "release 1.1.0\n")


if __name__ == "__main__":
    unittest.main()
