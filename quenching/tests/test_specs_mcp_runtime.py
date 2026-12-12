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
from quenching.specs.commands import epic as epic_cmd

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


class Startup(unittest.TestCase):
    def setUp(self):
        # Any `initialize` on the real surface elsewhere in the process memoizes the probe;
        # each test here starts from "nothing probed" and leaves it that way.
        health = mock.patch.object(mcp, "_HEALTH", None)
        health.start()
        self.addCleanup(health.stop)
        self.addCleanup(setattr, mcp, "_HEALTH", None)
        # Both entry points call `remember_merged()`, which turns the module-global memo on for
        # the rest of the process; the patch restores it so the PR-state tests that read the memo
        # never see this class's lookups.
        patched = mock.patch.object(epic_cmd, "_MERGED", None)
        patched.start()
        self.addCleanup(patched.stop)
        self.root = tempfile.mkdtemp()

    def broken_verb(self, verb="status"):
        """`cli.DISPATCH[verb]` pointing at a module that does not import, restored after."""
        saved = dict.__getitem__(cli.DISPATCH, verb)
        dict.__setitem__(cli.DISPATCH, verb, f"quenching.specs.commands.gone:cmd_{verb}")
        self.addCleanup(dict.__setitem__, cli.DISPATCH, verb, saved)

    def initialize(self, surface) -> str:
        reply = server.handle(rpc(1, "initialize"), self.root, None, surface)
        return reply["result"]["instructions"]

    def test_a_healthy_runtime_leaves_the_instructions_untouched(self):
        self.assertEqual(mcp.probe(), [])
        self.assertEqual(self.initialize(mcp.SURFACE), server.INSTRUCTIONS)

    def test_a_verb_that_does_not_import_is_named_on_stderr(self):
        self.broken_verb()
        err = server.io.StringIO()
        (failure,) = mcp.probe(err)
        self.assertEqual(failure["module"], "quenching.specs.commands.gone")
        self.assertIn("ModuleNotFoundError", failure["error"])
        self.assertIn("quenching.specs.commands.gone", err.getvalue())
        self.assertIn(mcp.REPAIR, err.getvalue())

    def test_a_verb_outside_covers_is_probed_at_startup_too(self):
        """`reconcile` is reached only through the catalog; its module is pinned at startup."""
        self.assertNotIn("reconcile", {path[0] for path in mcp.COVERS.values()})
        self.broken_verb("reconcile")
        (failure,) = mcp.probe()
        self.assertEqual(failure["module"], "quenching.specs.commands.gone")
        self.assertIn("ModuleNotFoundError", failure["error"])

    def test_the_initialize_names_the_module_and_the_repair(self):
        self.broken_verb()
        mcp.probe()
        from quenching.mcp import grouped
        surface = grouped.GroupedSurface(server.Composite("quenching", [mcp.SURFACE]))
        text = self.initialize(surface)
        self.assertTrue(text.startswith(server.INSTRUCTIONS))
        self.assertIn("quenching.specs.commands.gone", text)
        self.assertIn(mcp.REPAIR, text)

    def test_health_probes_on_demand_when_nothing_probed(self):
        self.broken_verb()
        self.assertEqual([f["module"] for f in mcp.SURFACE.health()],
                         ["quenching.specs.commands.gone"])

    def test_both_entry_points_probe_at_startup(self):
        from quenching.mcp import cli as mcp_cli
        with mock.patch.object(mcp, "probe") as probed, \
                mock.patch.object(server, "run_stdio", return_value=0):
            mcp_cli.main(["--root", self.root, "--only", "specs"])
            mcp.cmd_mcp(None, self.root, None)
        self.assertEqual(probed.call_count, 2)

    def test_cq_mcp_without_specs_does_not_probe(self):
        from quenching.mcp import cli as mcp_cli
        with mock.patch.object(mcp, "probe") as probed, \
                mock.patch.object(server, "run_stdio", return_value=0):
            mcp_cli.main(["--root", self.root, "--only", "git"])
        probed.assert_not_called()


if __name__ == "__main__":
    unittest.main()
