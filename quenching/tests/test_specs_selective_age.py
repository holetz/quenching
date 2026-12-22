"""The age of a spec on the integration branch and the release cadence (spec 2700): the
`integrationDecision` record, `specs.release.maxAgeDays` and `cadence`, and the alert they feed in
`cq specs flow`, `context` and `doctor`."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.activity import RECORD_KEYS
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands.output import Emitter
from quenching.specs.mcp import FREE_RECORDS
from quenching.specs.schema import DEFAULT_SCHEMA

SHIPPED = pathlib.Path(__file__).resolve().parents[1] / "assets" / "specs" / "schema.json"


class TheRecord(unittest.TestCase):
    def setUp(self):
        self.backend = MemoryBackend()
        self.backend.create_spec("archive", "---\ntitle: one\ndate: 2026-10-01\noutcome: done\n"
                                            "---\n\n# one\n\n## Problem\n\nx\n")
        self.spec_id = max(self.backend.docs)

    def record(self, *pairs: str) -> tuple[int, dict]:
        args = argparse.Namespace(json=True, spec=self.spec_id, name="integrationDecision",
                                  set=list(pairs), supersede=None, override=None)
        buf = io.StringIO()
        with mock.patch.object(fields_module, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            code = fields_module.cmd_record(args, ".", Emitter())
        return code, json.loads(buf.getvalue())

    def test_declared_alike_in_both_schemas_free_and_in_the_feed(self):
        rec = DEFAULT_SCHEMA["frontmatter"]["records"]["integrationDecision"]
        shipped = json.loads(SHIPPED.read_text(encoding="utf-8"))["frontmatter"]
        self.assertEqual(rec, {k: v for k, v in shipped["records"]["integrationDecision"].items()
                               if k != "why"})
        self.assertEqual(["decision", "until", "by", "date"], rec["fields"])
        self.assertFalse(rec["writeOnce"])
        for names in (shipped["optional"], DEFAULT_SCHEMA["frontmatter"]["optional"],
                      FREE_RECORDS, RECORD_KEYS):
            self.assertIn("integrationDecision", names)

    def test_stamped_on_an_archived_spec_and_rewritten(self):
        code, _ = self.record("decision=defer", "until=2026-12-30", "by=human", "date=2026-12-01")
        self.assertEqual(0, code)
        code, obj = self.record("decision=include", "date=2026-12-02")
        self.assertEqual((0, "include"), (code, obj["value"]["decision"]))

    def test_an_unknown_decision_refuses(self):
        code, obj = self.record("decision=forget")
        self.assertEqual((2, "sp-invalid-record-value"), (code, obj["code"]))


if __name__ == "__main__":
    unittest.main()
