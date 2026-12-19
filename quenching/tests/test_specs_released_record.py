"""The `released` record (spec 2594): the day a spec reached production, the release branch.

`/quenching-git promote` stamps it on each spec the promote PR carried; `cq specs flow` reads it.
Nothing derived from it is stored, and it is stampable on an archived spec."""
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


def _document() -> str:
    parts = ["---", "title: Released fixture", "date: 2026-12-01", "outcome: done", "---", ""]
    for heading in canonical_headings():
        parts += [f"## {heading}", "", "- none — fixture", ""]
    return "\n".join(parts) + "\n"


class ReleasedRecord(unittest.TestCase):

    def test_declared_free_and_in_the_feed(self):
        rec = load_schema()["frontmatter"]["records"]["released"]
        self.assertEqual(["date", "version"], rec["fields"])
        self.assertEqual("git:promote", rec["writtenBy"])
        self.assertFalse(rec["writeOnce"])
        self.assertIn("released", FREE_RECORDS)
        self.assertIn("released", RECORD_KEYS)

    def test_the_shipped_schema_declares_the_same_record(self):
        from quenching.specs import schema as schema_mod
        path = schema_mod.__file__.replace("bin/quenching/specs/schema.py", "specs/schema.json")
        shipped = json.load(open(path, encoding="utf-8"))
        self.assertEqual(load_schema()["frontmatter"]["records"]["released"]["fields"],
                         shipped["frontmatter"]["records"]["released"]["fields"])
        self.assertIn("released", shipped["frontmatter"]["optional"])

    def test_stamped_on_an_archived_spec_and_read_back(self):
        backend = MemoryBackend()
        backend.create_spec("archive", _document())
        spec_id = max(backend.docs)
        with patch.object(fields_module, "open_backend", return_value=(backend, {})):
            args = argparse.Namespace(json=True, spec=spec_id, name="released",
                                      set=["date=2026-12-18"], supersede=None, override=None)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = fields_module.cmd_record(args, ".", Emitter())
        self.assertEqual(0, code, buf.getvalue())
        fm = backend.read_specs([spec_id])[str(spec_id)]["frontmatter"]
        self.assertEqual("2026-12-18", str(fm["released"]["date"]))


if __name__ == "__main__":
    unittest.main()
