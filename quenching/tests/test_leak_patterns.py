"""Proofs for the lightweight generic patterns module (`quenching.common.leak_patterns`).

Samples are assembled at run time: written literally they would trip the gate they test."""
from __future__ import annotations

import ast
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import leak, leak_patterns

AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"


class LeakPatternsTest(unittest.TestCase):
    def test_scanner_reuses_the_module_patterns(self):
        self.assertIs(leak.GENERIC_PATTERNS, leak_patterns.GENERIC_PATTERNS)

    def test_scan_generic_returns_labels_never_the_match(self):
        labels = leak_patterns.scan_generic(f"key = {AWS_KEY}")
        self.assertEqual(labels, ["aws-access-key-id"])
        self.assertNotIn(AWS_KEY, "".join(labels))

    def test_clean_text_matches_nothing(self):
        self.assertEqual(leak_patterns.scan_generic("plain prose, AKIA alone"), [])

    def test_exempt_paths_are_tests_and_fixtures(self):
        for rel in ("/".join(("quenching", "tests", "a.py")), "/".join(("tests", "a.py")),
                    "/".join(("x", "fixtures", "a.json")), "/".join(("testdata", "a"))):
            self.assertTrue(leak_patterns.exempt(rel), rel)
        for rel in ("/".join(("quenching", "assets", "a.py")), "/".join(("docs", "tests.md")),
                    "/".join(("latest", "a.py"))):
            self.assertFalse(leak_patterns.exempt(rel), rel)

    def test_scan_unmarked_honours_example_marks_on_the_value_or_the_line(self):
        marked = ("AK" + "IA" + "IOSFODNN7EXAMPLE", "AK" + "IA" + "FAKEFAKEFAKEFAKE")
        for value in marked:
            self.assertEqual([], leak_patterns.scan_unmarked(f"k = '{value}'"), value)
        self.assertEqual(["aws-access-key-id"], leak_patterns.scan_unmarked(f"example = '{AWS_KEY}'"))
        cpf = "123" + ".456.789-09"
        self.assertEqual(["brazilian-cpf"], leak_patterns.scan_unmarked(f"cpf = {cpf}"))
        self.assertEqual([], leak_patterns.scan_unmarked(f"cpf = {cpf}  # leak-ok"))
        self.assertEqual(["aws-access-key-id"],
                         leak_patterns.scan_unmarked(f"a = '{marked[0]}'\nb = '{AWS_KEY}'"))

    def test_module_imports_only_re(self):
        tree = ast.parse(pathlib.Path(leak_patterns.__file__).read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        froms = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(names, {"re"})
        self.assertEqual(froms, {"__future__"})


if __name__ == "__main__":
    unittest.main()
