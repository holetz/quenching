"""No shipped text, code message or standard sends anyone to a `cq specs migrate` that only refuses."""
import pathlib
import re
import unittest

import _paths  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parents[1]
BARE = re.compile(r"cq specs migrate(?! --to\b)")


def shipped():
    for path in ROOT.rglob("*"):
        parts = path.relative_to(ROOT).parts
        if path.is_file() and path.suffix in (".md", ".py", ".json") and parts[0] != "tests" \
                and not any(part.startswith(".") or part == "__pycache__" for part in parts):
            yield path


class SpecsMigrateCitations(unittest.TestCase):
    def test_every_citation_names_a_destination(self):
        standards = (ROOT.parent / "docs/standards").rglob("*.md")
        bare = [str(path.relative_to(ROOT.parent)) for path in [*shipped(), *standards]
                if BARE.search(" ".join(path.read_text(encoding="utf-8").split()))]
        self.assertEqual([], bare)

    def test_no_text_names_the_retired_backlog_folder(self):
        named = [str(path.relative_to(ROOT)) for path in shipped()
                 if "specs/backlog" in path.read_text(encoding="utf-8")]
        self.assertEqual([], named)

    def test_a_stray_folder_is_sent_to_a_capture(self):
        text = (ROOT / "assets/bin/quenching/specs/commands/validate.py").read_text(encoding="utf-8")
        self.assertIn('remedy="v1 folder? use `/quenching-specs create`"', text)


if __name__ == "__main__":
    unittest.main()
