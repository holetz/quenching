"""An agent's CLI never stamps `approved` as a person's: `by=human` and a record without `by` are
refused under each agent marker alone; the other authorities, a person and the MCP still write."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import _ready

from test_specs_create_collapse import _Workspace
from quenching.mcp import server
from quenching.specs import roles
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands.fields import cmd_record
from quenching.specs.commands.output import Emitter

MARKERS = (roles.AGENT_ENV, *roles.AGENT_ENVS)


class TheApprovalOfAnAgent(_Workspace):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(fields_module, "open_backend",
                                  lambda _root: (self.backend, {}))
        patch.start()
        self.addCleanup(patch.stop)

    def new_spec(self):
        code, obj = self.run_new(title=f"plain {len(self.backend.docs)}",
                                 stdin=_ready.markdown())
        self.assertEqual(code, 0, obj)
        return max(self.backend.docs)

    def stamp(self, spec, *pairs, marker=None):
        env = {k: v for k, v in os.environ.items() if k not in MARKERS}
        if marker:
            env[marker] = "1"
        buf = io.StringIO()
        args = SimpleNamespace(json=True, spec=str(spec), name="approved", set=list(pairs))
        with mock.patch.dict(os.environ, env, clear=True), redirect_stdout(buf):
            code = cmd_record(args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def held(self, spec):
        return self.read_back(spec)["frontmatter"].get("approved")

    def test_a_persons_stamp_is_refused_under_each_marker(self):
        spec = self.new_spec()
        for marker in MARKERS:
            for pair in ("by=human", "date=2026-01-02"):
                with self.subTest(marker=marker, pair=pair):
                    code, got = self.stamp(spec, pair, marker=marker)
                    self.assertEqual((2, "sp-approved-agent-human"), (code, got.get("code")))
                    self.assertIn("their own terminal", got["message"])
                    self.assertIn("by=human-in-context", got["message"])
                    self.assertFalse(self.held(spec))

    def test_the_other_authorities_still_write(self):
        for by in ("human-in-context", "session", "orchestrator-forced"):
            with self.subTest(by=by):
                spec = self.new_spec()
                code, got = self.stamp(spec, f"by={by}", marker="CLAUDECODE")
                self.assertEqual((0, by), (code, got["value"]["by"]))

    def test_a_person_and_a_tool_call_write_human(self):
        self.assertEqual(self.stamp(self.new_spec(), "by=human")[0], 0)
        token = server._TOOL_CALL.set(True)
        self.addCleanup(server._TOOL_CALL.reset, token)
        self.assertEqual(self.stamp(self.new_spec(), "by=human", marker="CLAUDECODE")[0], 0)

    def test_an_existing_stamp_is_read_and_restated(self):
        spec = self.new_spec()
        self.assertEqual(self.stamp(spec, "by=human")[0], 0)
        for pairs in ((), ("by=human",)):
            with self.subTest(pairs=pairs):
                code, got = self.stamp(spec, *pairs, marker="CLAUDECODE")
                self.assertEqual((0, "human"), (code, got["value"]["by"]))


if __name__ == "__main__":
    unittest.main()
