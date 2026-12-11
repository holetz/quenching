"""A whole-file read is named by the client's file reader, never by `components_read` without sections,
which returns only the heading index (spec 2326)."""
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
ROUTERS = ("quenching-specs", "quenching-git", "quenching-knowledge", "quenching-components")
DEVELOP = REPO / "quenching/skills/quenching-specs/references/develop.md"
READER = "with the client's file reader (`Read`)"
INDEX_NOTE = '`components_read(verb="read")` without `sections` returns only'


def _flat(path):
    return " ".join(path.read_text(encoding="utf-8").split())


class WholeReadByFileReader(unittest.TestCase):
    def test_routers_read_the_flow_with_the_file_reader(self):
        for family in ROUTERS:
            with self.subTest(family=family):
                text = _flat(REPO / f"quenching/skills/{family}/SKILL.md")
                self.assertNotIn('Run `components_read(verb="read")` on the chosen flow', text)
                self.assertIn(READER, text)
                self.assertIn(INDEX_NOTE, text)

    def test_develop_loads_each_step_file_with_the_file_reader(self):
        text = _flat(DEVELOP)
        self.assertNotIn('components_read(verb="read", path=".agents/skills/quenching-specs/references/specs-develop/<file>")', text)
        self.assertIn(READER, text)
        self.assertIn(INDEX_NOTE, text)


if __name__ == "__main__":
    unittest.main()
