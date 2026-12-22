"""The README and the MCP standard never say the plugin registers the server from its own `.mcp.json`.

`quenching/.mcp.json` was removed in #1162; the registration in use is the entry `cq deploy` writes
into the `.mcp.json` at the target's root.
"""

import pathlib
import re
import unittest

import _paths  # noqa: F401

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = PLUGIN_ROOT.parent
FILES = (PLUGIN_ROOT / "README.md", REPO / "docs" / "standards" / "architecture" / "mcp-server.md")
STALE = re.compile(r"plugin\s+registers\s+it\s+from\s+its\s+own\s+`?\.mcp\.json", re.IGNORECASE)


class McpRegistrationProse(unittest.TestCase):
    def test_no_file_names_the_removed_plugin_mcp_json(self):
        for path in FILES:
            with self.subTest(path=path.name):
                self.assertIsNone(STALE.search(path.read_text(encoding="utf-8")))

    def test_readme_names_the_deploy_entry(self):
        text = FILES[0].read_text(encoding="utf-8")
        self.assertIn("`cq deploy`", text)
        self.assertIn("`.mcp.json` at the target's root", text)


if __name__ == "__main__":
    unittest.main()
