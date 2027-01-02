"""`cq specs list --sections` brings the text of chosen sections in each row, on any store."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs import mcp
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import read as read_module
from quenching.specs.commands.cli import DISPATCH, build_parser
from quenching.specs.commands.output import Emitter


class ListSections(unittest.TestCase):
    def setUp(self):
        self.store = MemoryBackend()
        for n, more in ((1, "\n## Design\n\nd1\n"), (2, "")):
            self.store.create_spec("plans", f"---\ntitle: Spec {n}\ndate: 2026-01-01\n---\n\n# Spec {n}\n\n"
                                   f"## Problem\n\nproblem {n}\n{more}")

    def run_list(self, *argv: str) -> tuple[int, str]:
        args = build_parser()[0].parse_args(["list", *argv])
        out = io.StringIO()
        with mock.patch.object(read_module, "open_backend", lambda _root: (self.store, {})), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = DISPATCH["list"](args, "/nowhere", Emitter())
        return code, out.getvalue()

    def rows(self, *argv: str) -> dict:
        return json.loads(self.run_list("--json", *argv)[1])

    def test_each_row_carries_the_sections_it_has(self):
        for shape in ((), ("--full",)):
            with self.subTest(shape):
                said = self.rows("--sections", "problem,Design", *shape)
                self.assertEqual([{"Problem": "problem 1", "Design": "d1"}, {"Problem": "problem 2"}],
                                 [{h: text.strip() for h, text in row["sections"].items()} for row in said["specs"]])
                self.assertNotIn("sections", said.get("unavailable", []))

    def test_without_it_nothing_changes(self):
        with mock.patch.object(self.store, "read_sections", side_effect=AssertionError("read")):
            said = self.rows()
        self.assertNotIn("sections", said["specs"][0])
        self.assertIn("sections", said["unavailable"])

    def test_it_goes_with_a_page(self):
        row, = self.rows("--sections", "Problem", "--limit", "1", "--offset", "1")["specs"]
        self.assertEqual("problem 2", row["sections"]["Problem"].strip())

    def test_the_text_form_prints_them(self):
        for shape in ((), ("--lean",)):
            self.assertIn("## Design\n\nd1\n", self.run_list("--sections", "Design", *shape)[1])

    def test_a_heading_that_is_not_canonical_is_refused(self):
        for asked, code in (("Problem,Nope", "sp-stray-heading"), (",", "sp-no-heading")):
            with self.subTest(asked):
                exit_code, said = self.run_list("--json", "--sections", asked)
                self.assertEqual((2, code), (exit_code, json.loads(said)["code"]))


class Mcp(unittest.TestCase):
    def test_the_same_argument(self):
        build = mcp.TOOLS["specs_list"][2]
        for given in (["Problem", "Design"], "Problem,Design", '["Problem", "Design"]'):
            self.assertEqual(["list", "--lean", "--sections", "Problem,Design"], build({"sections": given}))
        for none in ({}, {"sections": []}):
            self.assertEqual(["list", "--lean"], build(none))
        for bad in (["A,B"], "--full"):
            with self.assertRaises(mcp.ToolArgs):
                build({"sections": bad})


if __name__ == "__main__":
    unittest.main()
