"""The `reviewed` record (spec 3122): `date` alone or a bare date as before, or who read, the head
read and the six counts, all or none, each stamp whole."""
import contextlib
import io
import json
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.frontmatter import parse_frontmatter
from quenching.specs import forecast
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli, fields as fields_module
from quenching.specs.commands.validate import validate_spec
from quenching.specs.mcp import FREE_RECORDS
from quenching.specs.parse.derive import board_state_of
from quenching.specs.schema import load_schema

COUNTS = ("fixed", "open", "repair", "spec", "question", "dismissed")
WHOLE = {"date": "2026-12-26", "by": "reviewer", "commit": "0012345",
         **{name: str(n) for n, name in enumerate(COUNTS)}}


def document(line: str = "") -> str:
    return f"---\ntitle: Alpha\ndate: 2026-12-15\n{line}---\n\n## Problem\n\nx\n"


class Reviewed(unittest.TestCase):
    def setUp(self):
        self.backend = MemoryBackend()
        patched = patch.object(fields_module, "open_backend", return_value=(self.backend, {}))
        patched.start()
        self.addCleanup(patched.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.id = self.create()

    def create(self, line=""):
        self.backend.create_spec("plans", document(line))
        return max(self.backend.docs)

    def stamp(self, fields, spec=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--root", self.root, "record", str(spec or self.id), "reviewed",
                             *(f"--set={k}={v}" for k, v in fields.items()), "--json"])
        return code, json.loads(out.getvalue())

    def held(self, spec=None):
        return self.backend.read_spec(spec or self.id)[0]["frontmatter"].get("reviewed")

    def test_the_whole_record_is_kept_and_read_back(self):
        code, said = self.stamp(WHOLE)
        self.assertEqual((0, WHOLE), (code, self.held()), said)
        self.assertIn("reviewed", FREE_RECORDS)

    def test_the_schema_file_and_the_code_say_the_same(self):
        self.assertEqual(["date", "by", "commit", *COUNTS],
                         load_schema()["frontmatter"]["records"]["reviewed"]["fields"])

    def test_a_field_missing_is_refused_and_named(self):
        for name in WHOLE:
            given = {k: v for k, v in WHOLE.items() if k != name}
            with self.subTest(missing=name):
                code, said = self.stamp(given)
                self.assertEqual((2, "sp-reviewed-partial", [name]),
                                 (code, said["code"], said["missing"]))
        for name in COUNTS:
            with self.subTest(alone=name):
                code, said = self.stamp({"date": "2026-12-26", name: "1"})
                self.assertEqual((2, "sp-reviewed-partial"), (code, said["code"]))
        self.assertIsNone(self.held())

    def test_a_value_of_another_shape_is_refused(self):
        for name, value in (("fixed", "-1"), ("open", "two"), ("repair", "1.5"), ("commit", "main"),
                            ("commit", "123456"), ("by", "me"), ("question", "\u0663")):
            with self.subTest(name=name, value=value):
                code, said = self.stamp({**WHOLE, name: value})
                self.assertEqual((2, "sp-invalid-record-value", name),
                                 (code, said["code"], said["field"]))
        self.assertIsNone(self.held())

    def test_a_new_stamp_leaves_no_count_of_the_last(self):
        self.stamp(WHOLE)
        code, said = self.stamp({"date": "2026-12-27", "fixed": "3"})
        self.assertEqual((2, "sp-reviewed-partial", WHOLE), (code, said["code"], self.held()))
        self.assertEqual(0, self.stamp({"date": "2026-12-27"})[0])
        self.assertEqual({"date": "2026-12-27"}, self.held())

    def test_the_old_forms_read_and_validate_as_before(self):
        full = "{" + ", ".join(f"{k}: {v}" for k, v in WHOLE.items()) + "}"

        def codes(spec):
            row = next(s for s in self.backend.list_specs() if s["id"] == spec)
            return [f["code"] for f in validate_spec(self.backend, row)]
        plain = codes(self.id)
        # The forecast has never read the day of a bare date.
        for value, day in (("{date: 2026-12-20}", "2026-12-20"), ("2026-12-20", None),
                           (full, "2026-12-26")):
            with self.subTest(value=value):
                line = f"reviewed: {value}\n"
                spec = self.create(line)
                info = self.backend.read_spec(spec)[0]
                self.assertEqual("reviewed", board_state_of(info))
                self.assertEqual(day, forecast._record_day(parse_frontmatter(document(line)),
                                                           "reviewed"))
                self.assertEqual(plain, codes(spec))


if __name__ == "__main__":
    unittest.main()
