"""The `swept` record: an autonomous conclude cannot archive `done` without proof its sweep ran.

Spec 663: an autonomous conclude left three automation defects as loose `## Discoveries` and the
spec was archived as `done`; nothing on disk said whether step 6 had run. The record carries what
the sweep captured and declined, and `promote --to archive --outcome done` (which `reconcile`
calls) refuses an autonomous spec without it — the `status` dry run saying the same.
"""
import argparse
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import promote as promote_module
from quenching.specs.commands import read as read_module
from quenching.specs.commands.output import Emitter
from quenching.specs.mcp import FREE_RECORDS
from quenching.specs.parse.records import sweep_owed
from quenching.specs.schema import canonical_headings, load_schema

AUTONOMOUS = "approved: {date: 2026-12-01, by: orchestrator-forced}\n"
SWEPT = "swept: {captured: none, declined: 0, date: 2026-12-01}\n"


def _document(records: str) -> str:
    parts = ["---", "title: Sweep fixture", "date: 2026-12-01", records.rstrip("\n"), "---", ""]
    for heading in canonical_headings():
        parts += [f"## {heading}", ""]
        parts += ["### 1. Work", "", "- [x] 1.1 Done", ""] if heading == "Tasks" \
            else ["- none — fixture", ""]
    return "\n".join(parts) + "\n"


class SweptRecord(unittest.TestCase):

    def setUp(self):
        self.backend = MemoryBackend()
        self.addCleanup(patch.stopall)
        for module in (promote_module, read_module):
            patch.object(module, "open_backend", return_value=(self.backend, {})).start()
        # Merge evidence is another axis: held true so the sweep is the only one under test.
        patch.object(promote_module, "merge_evidence", return_value=(True, "")).start()

    def _run(self, fn, args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = fn(args, ".", Emitter())
        return code, json.loads(buf.getvalue())

    def promote(self, records: str, outcome: str = "done", force: bool = False):
        self.backend.create_spec("plans", _document(records))
        spec_id = max(self.backend.docs)
        args = argparse.Namespace(json=True, spec=spec_id, to="archive", outcome=outcome,
                                  force=force, dry_run=False)
        code, payload = self._run(promote_module.cmd_promote, args)
        status = self._run(read_module.cmd_status,
                           argparse.Namespace(json=True, spec=spec_id))[1] if code else None
        return code, payload, status

    def test_declared_and_writable_through_the_mcp_record_verb(self):
        rec = load_schema()["frontmatter"]["records"]["swept"]
        self.assertEqual(["captured", "declined", "date"], rec["fields"])
        self.assertEqual("conclude", rec["writtenBy"])
        self.assertIn("swept", FREE_RECORDS)

    def test_autonomous_done_without_swept_refuses_and_status_agrees(self):
        code, payload, status = self.promote(AUTONOMOUS)
        self.assertEqual(2, code, payload)
        self.assertEqual("sp-unswept", payload["code"])
        self.assertIn('name="swept"', payload["message"])
        self.assertTrue(status["promote"]["unswept"])
        self.assertFalse(status["promote"]["ok"])

    def test_force_does_not_waive_the_sweep(self):
        self.assertEqual("sp-unswept", self.promote(AUTONOMOUS, force=True)[1]["code"])

    def test_autonomous_done_with_swept_archives(self):
        code, payload, _ = self.promote(AUTONOMOUS + SWEPT)
        self.assertEqual(0, code, payload)

    def test_outside_the_autonomous_done_case_nothing_is_owed(self):
        for records, outcome in (
                ("approved: {date: 2026-12-01, by: human}\n", "done"),
                ("approved: {date: 2026-12-01, by: session}\n", "done"),
                ("approved: {date: 2026-11-29, by: orchestrator-forced}\n", "done"),
                (AUTONOMOUS, "abandoned"),
                ("", "done")):
            with self.subTest(records=records, outcome=outcome):
                code, payload, _ = self.promote(records, outcome=outcome)
                self.assertEqual(0, code, payload)

    def test_the_condition_reads_the_frontmatter_alone(self):
        self.assertTrue(sweep_owed({"approved": {"by": "orchestrator-forced",
                                                 "date": "2026-11-30"}}))
        self.assertFalse(sweep_owed({"approved": {"by": "orchestrator-forced",
                                                  "date": "2026-11-30"},
                                     "swept": {"captured": "none"}}))
        self.assertFalse(sweep_owed({"approved": "yes"}))


if __name__ == "__main__":
    unittest.main()
