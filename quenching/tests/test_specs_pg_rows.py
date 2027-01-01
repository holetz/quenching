"""A document split into rows comes back with the same bytes, cut where the parser cuts it."""
import os
import subprocess
import unittest

import _paths  # noqa: F401

from quenching.specs.backends.pg_rows import join_document, split_document
from quenching.specs.parse.sections import parse_sections
from quenching.specs.parse.text import body_after_frontmatter, split_lines

FRONT = "---\ntitle: A\n---\n\n# A\n\n"
DOCUMENTS = {
    "nothing": "",
    "no section": FRONT,
    "no frontmatter": "intro\n\n## Problem\n\nx\n",
    "ordinary": FRONT + "## Problem\n\nx\n\n## Design\n\n### Sub\n\ny\n",
    "fence": FRONT + "## Problem\n\n```\n## not one\n```\n\n~~~~\n## nor this\n~~~\n~~~~\n\n## Design\n",
    "open fence": FRONT + "## Problem\n\n```\n## not one\n",
    "crlf": (FRONT + "## Problem\n\nx\n\n## Design\n\ny\n").replace("\n", "\r\n"),
    "no last newline": FRONT + "## Problem\n\nx",
    "heading at the end": FRONT + "## Problem",
    "repeated": FRONT + "## Notes\n\na\n\n## Problem\n\nx\n\n## Notes\n\nb\n",
    "stray and blanks": FRONT + "##   Overview  \n\n\n\n## Ação\t\n\n\n",
    "other line breaks": FRONT + "## Problem\n\na\u2028## no\x0b\x0c\x85b\rc\n",
    "rule in the head": "---\ntitle: a --- b\n---\n\n## Problem\n\n---\n\n## Design\n",
}


class Rows(unittest.TestCase):
    def same(self, text: str) -> list:
        head, sections = split_document(text)
        self.assertEqual(text, join_document(head, sections))
        self.assertEqual(len(sections), len({s.key for s in sections}))
        # The cut is the parser's own: the first of each heading holds the lines it read.
        parsed = parse_sections(body_after_frontmatter(text))
        first = {s.heading: s for s in sections if s.repeat == 0}
        self.assertEqual(list(parsed), list(first))
        for heading, held in parsed.items():
            self.assertEqual(held["lines"], split_lines(first[heading].text)[1:])
        return sections

    def test_every_shape_comes_back(self):
        for name, text in DOCUMENTS.items():
            with self.subTest(name):
                self.same(text)

    def test_a_repeated_heading_is_told_by_its_repeat(self):
        sections = self.same(DOCUMENTS["repeated"])
        self.assertEqual([("Notes", 0), ("Problem", 0), ("Notes", 1)], [s.key for s in sections])

    def test_a_heading_inside_a_fence_opens_nothing(self):
        self.assertEqual(["Problem", "Design"], [s.heading for s in self.same(DOCUMENTS["fence"])])

    def test_every_document_of_this_store(self):
        """Runs where the clone has the store branch; a checkout of CI does not."""
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

        def git(*argv, **more):
            return subprocess.run(["git", "-C", root, *argv], capture_output=True, **more)

        listed = git("ls-tree", "-r", "refs/remotes/origin/quenching", "specs/")
        rows = [line.split("\t") for line in listed.stdout.decode().splitlines()]
        blobs = [meta.split()[2] for meta, path in rows if path.endswith(".md") and "artifacts" not in path]
        if listed.returncode or not blobs:
            self.skipTest("this clone holds no copy of the store branch")
        out = git("cat-file", "--batch", input="\n".join(blobs).encode()).stdout
        at = count = 0
        while at < len(out):
            end = out.index(b"\n", at)
            size = int(out[at:end].split()[2])
            text = out[end + 1:end + 1 + size].decode("utf-8")
            head, sections = split_document(text)
            self.assertEqual(text, join_document(head, sections))
            at, count = end + size + 2, count + 1
        self.assertEqual(len(blobs), count)


if __name__ == "__main__":
    unittest.main()
