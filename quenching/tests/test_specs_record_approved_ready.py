"""The CLI stamps `approved` only on a spec that met the ready gate, with the MCP's check and code
(spec 3238): a refused stamp writes nothing."""
import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import _ready

from test_specs_create_collapse import _Workspace
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands.fields import cmd_record
from quenching.specs.commands.output import Emitter

READY = _ready.markdown()


class TheApprovalOfAnUnreadySpec(_Workspace):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(fields_module, "open_backend",
                                  lambda _root: (self.backend, {}))
        patch.start()
        self.addCleanup(patch.stop)

    def new_spec(self, body):
        code, obj = self.run_new(title=f"plain {len(self.backend.docs)}", stdin=body)
        self.assertEqual(code, 0, obj)
        return max(self.backend.docs)

    def stamp(self, spec, by):
        buf = io.StringIO()
        args = SimpleNamespace(json=True, spec=str(spec), name="approved", set=[f"by={by}"])
        with redirect_stdout(buf):
            code = cmd_record(args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def test_a_spec_below_the_gate_is_refused_and_left_as_it_was(self):
        spec = self.new_spec("## Problem\n\nP.\n")
        before = self.read_back(spec)["text"]
        for by in ("human-in-context", "session", "orchestrator-forced"):
            with self.subTest(by=by):
                code, got = self.stamp(spec, by)
                self.assertEqual((2, "mcp-not-ready"), (code, got.get("code")))
                self.assertIn("Proposal", got["missing"])
                self.assertEqual(before, self.read_back(spec)["text"])

    def test_a_ready_spec_is_stamped(self):
        code, got = self.stamp(self.new_spec(READY), "session")
        self.assertEqual((0, "session"), (code, got["value"]["by"]), got)


if __name__ == "__main__":
    unittest.main()
