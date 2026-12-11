"""A specs runtime that does not import is named, never an opaque `internal error: ImportError`.

The `quenching` MCP server dispatches each specs tool through `quenching.specs.commands.cli`, whose
verbs import lazily; an import that fails there used to escape to the stdio loop's fallback, which
reported only the exception class (bricksmith #252/#253).
"""
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import server
from quenching.specs import mcp
from quenching.specs.commands import cli

BROKEN = ImportError("cannot import name 'gone' from 'quenching.specs.parse'")


def rpc(request_id, method, params=None):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


class PerCall(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_a_runtime_that_does_not_import_is_the_tools_refusal(self):
        with mock.patch.object(cli, "main", side_effect=BROKEN):
            payload, failed = mcp.call_tool("specs_status", {"spec": "1"}, self.root)
        self.assertTrue(failed)
        self.assertEqual(payload["code"], "mcp-core-failure")
        self.assertIn("ImportError: cannot import name 'gone'", payload["message"])
        self.assertEqual(payload["repair"], mcp.REPAIR)

    def test_a_write_tool_names_it_too(self):
        with mock.patch.object(cli, "main", side_effect=BROKEN):
            payload, failed = mcp.call_tool("specs_discover", {"spec": "1", "text": "x"},
                                            self.root)
        self.assertTrue(failed)
        self.assertIn("cannot import name 'gone'", payload["message"])

    def test_another_crash_is_named_without_a_repair(self):
        with mock.patch.object(cli, "main", side_effect=RuntimeError("boom")):
            payload, failed = mcp.call_tool("specs_status", {"spec": "1"}, self.root)
        self.assertTrue(failed)
        self.assertEqual(payload["message"], "RuntimeError: boom")
        self.assertNotIn("repair", payload)

    def test_the_stdio_fallback_carries_the_message(self):
        class Raising:
            name = "x"

            def has_tool(self, name):
                raise BROKEN

        out = server.io.StringIO()
        line = json.dumps(rpc(1, "tools/call", {"name": "t", "arguments": {}}))
        server.serve(self.root, Raising(), server.io.StringIO(line + "\n"), out)
        reply = json.loads(out.getvalue())
        self.assertEqual(reply["error"]["message"],
                         "internal error: ImportError: cannot import name 'gone' from "
                         "'quenching.specs.parse'")


if __name__ == "__main__":
    unittest.main()
