"""A whole-file read is named by the client's file reader, never by `components_read` without sections,
which returns only the heading index (spec 2326)."""
import pathlib
import re
import unittest

from _surface import tool_calls

REPO = pathlib.Path(__file__).resolve().parents[2]
ROUTERS = ("quenching-specs", "quenching-git", "quenching-knowledge", "quenching-components")
DEVELOP = REPO / "quenching/skills/quenching-specs/references/develop.md"


def _grant(text):
    return [t.strip() for t in re.split(r",\s*(?![^()]*\))",
                                        re.search(r"^allowed-tools: (.*)$", text, re.M).group(1))]


class WholeReadByFileReader(unittest.TestCase):
    def _assert_whole_read_by_file_reader(self, text):
        # The file reader is granted and named as the tool of the whole read.
        self.assertIn("Read", _grant(text))
        self.assertIn("(`Read`)", text)
        # A `components_read` read that names a file always narrows it to sections: without them
        # the verb returns only the heading index.
        for call in tool_calls(text, "components_read"):
            if 'verb="read"' in call and "path=" in call:
                self.assertIn("sections=", call, call)

    def test_routers_read_the_flow_with_the_file_reader(self):
        for family in ROUTERS:
            with self.subTest(family=family):
                text = (REPO / f"quenching/skills/{family}/SKILL.md").read_text(encoding="utf-8")
                self._assert_whole_read_by_file_reader(text)

    def test_develop_loads_each_step_file_with_the_file_reader(self):
        self._assert_whole_read_by_file_reader(DEVELOP.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
