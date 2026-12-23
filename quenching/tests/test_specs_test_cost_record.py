"""The `testCost` record (spec 2697): the summary of a release's test-cost gate.

`/quenching-git release` stamps it on the conducting spec after the human's answer, and again when
the actual cost arrives; the per-test table is the `test-cost.json` artifact, never this record."""
import argparse
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.activity import RECORD_KEYS
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands.output import Emitter
from quenching.specs.mcp import FREE_RECORDS
from quenching.specs.schema import canonical_headings, load_schema

FIELDS = ["currency", "threshold", "estimated", "actual", "cuts", "verdict", "by", "date"]


def _document() -> str:
    parts = ["---", "title: Test-cost fixture", "date: 2026-12-21", "---", ""]
    for heading in canonical_headings():
        parts += [f"## {heading}", "", "- none — fixture", ""]
    return "\n".join(parts) + "\n"


class TestCostRecord(unittest.TestCase):

    def setUp(self):
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", _document())
        self.spec_id = max(self.backend.docs)

    def _record(self, *pairs: str) -> tuple[int, str]:
        with patch.object(fields_module, "open_backend", return_value=(self.backend, {})):
            args = argparse.Namespace(json=True, spec=self.spec_id, name="testCost",
                                      set=list(pairs), supersede=None, override=None)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = fields_module.cmd_record(args, ".", Emitter())
        return code, buf.getvalue()

    def _stored(self) -> dict:
        return self.backend.read_specs([self.spec_id])[str(self.spec_id)]["frontmatter"]["testCost"]

    def test_declared_free_rewritable_and_in_the_feed(self):
        rec = load_schema()["frontmatter"]["records"]["testCost"]
        self.assertEqual(FIELDS, rec["fields"])
        self.assertEqual(["pass", "stop", "unknown"], rec["verdict"]["levels"])
        self.assertEqual(["human", "human-in-context", "session"], rec["by"]["levels"])
        self.assertFalse(rec["writeOnce"])
        self.assertIn("testCost", FREE_RECORDS)
        self.assertIn("testCost", RECORD_KEYS)
        self.assertIn("testCost", load_schema()["frontmatter"]["optional"])

    def test_the_shipped_schema_declares_the_same_record(self):
        from quenching.specs import schema as schema_mod
        path = schema_mod.__file__.replace("bin/quenching/specs/schema.py", "specs/schema.json")
        with open(path, encoding="utf-8") as fh:
            shipped = json.load(fh)
        record = shipped["frontmatter"]["records"]["testCost"]
        self.assertEqual(FIELDS, record["fields"])
        self.assertEqual(["pass", "stop", "unknown"], record["verdict"]["levels"])
        self.assertFalse(record["writeOnce"])
        self.assertIn("testCost", shipped["frontmatter"]["optional"])

    def test_the_estimate_then_the_actual(self):
        code, out = self._record("currency=BRL", "threshold=500", "estimated=420", "cuts=2",
                                 "verdict=pass", "by=human", "date=2026-12-21")
        self.assertEqual(0, code, out)
        code, out = self._record("actual=455", "date=2026-12-22")
        self.assertEqual(0, code, out)
        stored = self._stored()
        self.assertEqual("455", str(stored["actual"]))
        self.assertEqual("420", str(stored["estimated"]))
        self.assertEqual("pass", stored["verdict"])

    def test_a_verdict_outside_the_levels_is_refused(self):
        code, _out = self._record("verdict=maybe", "date=2026-12-21")
        self.assertNotEqual(0, code)
        code, _out = self._record("by=orchestrator-forced", "date=2026-12-21")
        self.assertNotEqual(0, code)


if __name__ == "__main__":
    unittest.main()
