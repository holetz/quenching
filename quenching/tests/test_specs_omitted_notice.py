"""No door that writes a spec's text stores the notice of a shortened read (spec 2883)."""
from __future__ import annotations

import io
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_okrs as okrs

NOTICE = "(omitted: 300 chars, see `rest`)"
CODE = "sp-write-omitted-notice"


class EveryDoor(okrs.VerbFixture):
    def run_cli(self, *argv, stdin=""):
        with mock.patch("sys.stdin", io.StringIO(stdin)):
            return self.cli(*argv)

    def test_each_refuses_the_notice_and_writes_nothing(self):
        code, made = self.run_cli("new", "um")
        self.assertEqual(0, code, made)
        one = str(made["id"])
        before = self.cli("show", one, "--full")[1]["document"]
        for argv, stdin in ((("new", "dois"), f"## Problem\n\nkept\n\n{NOTICE}\n"),
                            (("section", one, "Design", "--write"), f"kept\r\n{NOTICE}\r\n"),
                            (("note", one, f"kept\n{NOTICE}", "--subject", "question"), ""),
                            (("discover", one, NOTICE), "")):
            code, said = self.run_cli(*argv, stdin=stdin)
            self.assertEqual((2, CODE), (code, said.get("code")), (argv, said))
        failed, said = self.mcp("specs_write", "create", name="tres",
                                sections=[{"heading": "Problem", "body": NOTICE}])
        self.assertEqual((True, CODE), (failed, said.get("code")), said)
        self.assertEqual(before, self.cli("show", one, "--full")[1]["document"])
        self.assertEqual([one], [str(s["id"]) for s in self.cli("list")[1]["specs"]])
        self.assertEqual([], self.cli("notes")[1]["notes"])

    def test_a_quoted_notice_is_text(self):
        code, made = self.run_cli("new", "um", stdin=f"## Problem\n\nsays `{NOTICE}`\n\n    {NOTICE}\n")
        self.assertEqual(0, code, made)
        code, said = self.run_cli("discover", str(made["id"]), f"decision: the read leaves `{NOTICE}`")
        self.assertEqual(0, code, said)


if __name__ == "__main__":
    unittest.main()
