"""Each accepted form of a `cq` call means exactly what the canonical one does.

One table per pillar of (accepted form, canonical form); both run through the pillar's `main` and
must give the same exit and output.
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import _paths  # must precede the `quenching` import; see its docstring
from quenching.components.commands.cli import main as components_main


def run(main, argv):
    """`(exit, stdout, stderr)` of one call."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


class Forms(unittest.TestCase):
    def assert_same(self, main, pairs):
        for form, canonical in pairs:
            with self.subTest(form=form):
                self.assertEqual(run(main, form), run(main, canonical))

    def assert_usage(self, main, argv, *named):
        code, out, err = run(main, argv)
        self.assertEqual((code, out), (3, ""), err)
        for text in named:
            self.assertIn(text, err)


class ComponentsRead(Forms):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.doc = str(Path(tmp.name) / "d.md")
        Path(self.doc).write_text("# T\n\n## A\n\none\n\n## B\n\ntwo\n", encoding="utf-8")

    def test_positional_sections_and_the_singular_flag(self):
        d, both = self.doc, ["--sections", "§A", "--sections", "§B"]
        self.assert_same(components_main, [
            (["read", d, "§A", "§B"], ["read", d, *both]),
            (["read", d, "--section", "§A", "--section=§B"], ["read", d, *both]),
            (["read", d, "§A", "--json"], ["read", d, "--sections", "§A", "--json"]),
            (["read", d, "A,B"], ["read", d, "--sections", "A,B"]),
            (["read", d, "§A", "--sections", "§A"], ["read", d, "--sections", "§A"]),
            (["read", d, "§A", "§A"], ["read", d, "--sections", "§A"]),
            (["read", d, "§Z"], ["read", d, "--sections", "§Z"]),
        ])
        self.assertIn("two", run(components_main, ["read", d, "§A", "§B"])[1])

    def test_what_follows_a_double_dash_stays(self):
        self.assert_usage(components_main, ["read", self.doc, "--", "§A"], "§A")


if __name__ == "__main__":
    unittest.main()
