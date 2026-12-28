"""A block list in a key the deploy translation reads is refused by name, never lost."""
from __future__ import annotations

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy import translate  # noqa: E402


class BlockList(unittest.TestCase):
    def test_every_projection_refuses_it_at_either_indent(self):
        projections = (translate.skill_document, translate.agent_document,
                       translate.opencode_agent_document, translate.copilot_agent_document)
        for indent in ("", "  "):
            for key in ("allowed-tools", "tools"):
                raw = f"---\ndescription: d\n{key}:\n# why\n{indent}- Read\n---\nbody\n"
                for projection in projections:
                    with self.subTest(indent=indent, key=key, projection=projection.__name__):
                        with self.assertRaisesRegex(ValueError, f"x: .*`{key}:` is a block list"):
                            projection(raw, "x")

    def test_an_empty_key_and_a_nested_block_stay_as_they_are(self):
        raw = "---\ndescription: d\ntools:\nhooks:\n  PostToolUse:\n  - matcher: Edit\n---\nbody\n"
        self.assertEqual("", translate.split_frontmatter(raw)[0]["tools"])


if __name__ == "__main__":
    unittest.main()
