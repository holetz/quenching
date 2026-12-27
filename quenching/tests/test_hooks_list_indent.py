"""The frontmatter `hooks:` reader takes a list at the indent of its key, as YAML does."""
from __future__ import annotations

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.components.hooks import parse_frontmatter_hooks  # noqa: E402


class ListIndent(unittest.TestCase):
    def test_both_lists_at_their_key_indent_read_like_the_indented_shape(self):
        flush = ("---\nhooks:\n  PostToolUse:\n  - matcher: Edit\n    hooks:\n    - type: command\n"
                 "      command: x\n  - matcher: Write\n    hooks:\n    - type: prompt\n"
                 "  Stop:\n  - hooks:\n    - type: command\n---\n")
        self.assertEqual(({"PostToolUse": [
            {"matcher": "Edit", "hooks": [{"type": "command", "command": "x"}]},
            {"matcher": "Write", "hooks": [{"type": "prompt"}]}],
            "Stop": [{"matcher": "", "hooks": [{"type": "command"}]}]}, True),
            parse_frontmatter_hooks(flush))


if __name__ == "__main__":
    unittest.main()
