"""`## Discoveries` takes block lines only, and only until the next major: what still names it, and
what still writes with `discover`, stays inside what is allowed here."""

import pathlib
import re
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.git import _git_run
from quenching.specs.parse import execution

ROOT = pathlib.Path(__file__).resolve().parents[2]
# The files that define the section or read it, the old lines of an older spec included.
HOLDERS = ("specs/parse/execution.py", "specs/parse/epics.py", "specs/parse/sections.py",
           "specs/schema.py", "specs/schema.json", "specs/templates/spec.md", "specs/commands/task.py",
           "mcp/shorten.py", "portal/panels/tarefas.py", "screens/tarefas/detail.js",
           "plan-artifacts.md")
# A line of a body that writes with a literal text.
WRITES = re.compile(r"""(?:verb="discover"[^`\n]*?text=|specs discover (?:<id>|"<id>"|\d+) )(["'])(.*?)\1""")
PREFIXES = ("blocked:", "unblocked:", "decision:", "claim:", "<")


def lines(*paths: str) -> list[tuple[str, str]]:
    code, out, err = _git_run(str(ROOT), "grep", "-I", "-n", "-E", "Discover|discover", "--", *paths,
                              ":!quenching/tests")
    assert code == 0, err
    return [(path, text) for path, _, text in (row.split(":", 2) for row in out.splitlines())]


class Retired(unittest.TestCase):
    def test_the_section_is_named_only_where_it_is_held_or_about_a_block(self):
        stray = [f"{path}: {text.strip()}" for path, text in lines("quenching", "docs/standards")
                 if "Discoveries" in text and not path.endswith(HOLDERS)
                 and "blocked" not in text and "old `## Discoveries`" not in text]
        self.assertEqual([], stray)

    def test_no_body_writes_a_finding_with_discover(self):
        stray = [f"{path}: {m[2]}" for path, text in lines("quenching", "docs")
                 for m in WRITES.finditer(text)
                 if path.endswith((".md", ".sh")) and not m[2].startswith(PREFIXES)]
        self.assertEqual([], stray)

    def test_the_block_lines_have_not_outlived_their_major(self):
        major = int((ROOT / "quenching" / "VERSION").read_text(encoding="utf-8").split(".")[0])
        self.assertLess(major, execution.BLOCKS_IN_DISCOVERIES_BEFORE,
                        "move `blocked:` and `unblocked:` out of `## Discoveries`: `route` and "
                        "`open_block` of specs/parse, the schema, the template and plan-artifacts.md")


if __name__ == "__main__":
    unittest.main()
