"""The age of a spec on the integration branch and the release cadence (spec 2700): the
`integrationDecision` record, `specs.release.maxAgeDays` and `cadence`, and the alert they feed in
`cq specs flow`, `context` and `doctor`."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.activity import RECORD_KEYS
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands.output import Emitter
from quenching.specs.mcp import FREE_RECORDS
from quenching.specs.schema import DEFAULT_SCHEMA
from quenching.specs.selective import (CODE_INVALID, load_release_calendar,
                                       load_release_test_config, resolve_cadence,
                                       resolve_max_age)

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

    def test_a_deferral_needs_a_real_date_and_the_other_decisions_drop_it(self):
        for pairs in (["decision=defer"], ["decision=defer", "until=2026-02-30"]):
            code, obj = self.record(*pairs)
            self.assertEqual((2, "sp-integration-decision-until"), (code, obj["code"]))
        self.assertEqual(0, self.record("decision=defer", "until=2026-12-30")[0])
        self.assertNotIn("until", self.record("decision=revert")[1]["value"])

    def test_an_unknown_decision_refuses(self):
        code, obj = self.record("decision=forget")
        self.assertEqual((2, "sp-invalid-record-value"), (code, obj["code"]))


def write_repo(case: unittest.TestCase, release) -> str:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    folder = pathlib.Path(tmp.name, ".agents")
    folder.mkdir()
    specs = {} if release is None else {"release": release}
    (folder / "quenching.json").write_text(json.dumps({"backend": "git", "specs": specs}),
                                           encoding="utf-8")
    return tmp.name


class TheCalendarKeys(unittest.TestCase):
    def test_a_declared_calendar_resolves_and_an_absent_one_is_none(self):
        cadence = {"days": 14, "anchor": "2026-12-01"}
        root = write_repo(self, {"maxAgeDays": 45, "cadence": cadence})
        self.assertEqual(({"maxAgeDays": 45, "cadence": cadence}, {}), load_release_calendar(root))
        for release in (None, {"testIndex": "t/{id}.txt"}):
            self.assertEqual(({"maxAgeDays": None, "cadence": None}, {}),
                             load_release_calendar(write_repo(self, release)))

    def test_every_bad_shape_refuses(self):
        good = {"days": 14, "anchor": "2026-12-01"}
        cases = [(resolve_max_age, raw) for raw in (0, -1, 1.5, True, "45", {})]
        cases += [(resolve_cadence, raw) for raw in (
            14, {}, {"days": 14}, {**good, "days": 0}, {**good, "days": True},
            {**good, "anchor": "2026-02-30"}, {**good, "anchor": "01/12/2026"},
            {**good, "until": "2027-01-01"})]
        for resolve, raw in cases:
            with self.subTest(resolve=resolve.__name__, raw=raw):
                value, error = resolve(raw)
                self.assertEqual((None, CODE_INVALID, 2), (value, error["code"], error["exit"]))
        self.assertEqual(CODE_INVALID, load_release_calendar(write_repo(self, []))[1]["code"])

    def test_each_reader_judges_its_own_keys(self):
        root = write_repo(self, {"maxAgeDays": 0, "testIndex": "t/{id}.txt"})
        self.assertEqual({}, load_release_test_config(root)[1])
        self.assertEqual(CODE_INVALID, load_release_calendar(root)[1]["code"])


if __name__ == "__main__":
    unittest.main()
