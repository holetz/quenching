"""Each accepted form of a `cq` call means exactly what the canonical one does.

One table per pillar of (accepted form, canonical form); both run through the pillar's `main` and
must give the same exit and output.
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # must precede the `quenching` import; see its docstring
from quenching.components.commands import cli as components_cli
from quenching.components.commands.cli import main as components_main
from quenching.session.commands import cli as session_cli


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


class SessionReads(Forms):
    """The handlers only print what they were handed, so equal output is an equal call."""

    def setUp(self):
        def seen(args):
            print(sorted((k, v) for k, v in vars(args).items() if k != "func"))
            return 0

        for verb in components_cli.SESSION_VERBS:
            patch = mock.patch.object(session_cli, f"cmd_{verb}", seen)
            patch.start()
            self.addCleanup(patch.stop)

    def test_joined_verbs_and_the_transcript_flag(self):
        pairs = []
        for verb in components_cli.SESSION_VERBS:
            pairs += [([f"session-{verb}"], ["session", verb]),
                      ([f"session_{verb}", "--json"], ["session", verb, "--json"])]
        for verb in ("list", "digest", "cost", "context"):
            pairs += [(["session", verb, "--transcript", "ses_1"], ["session", verb, "ses_1"]),
                      (["session", verb, "--transcript=ses_1", "ses_1"], ["session", verb, "ses_1"])]
        pairs.append((["session", "--json", "digest", "--transcript", "s"],
                      ["session", "--json", "digest", "s"]))
        pairs.append((["session-digest", "--transcript", "s", "--cap", "3"],
                      ["session", "digest", "s", "--cap", "3"]))
        self.assert_same(components_main, pairs)
        self.assertIn("ses_1", run(components_main, ["session", "list", "--transcript", "ses_1"])[1])

    def test_two_transcripts_refuse(self):
        self.assert_usage(components_main, ["session", "digest", "a", "--transcript", "b"],
                          "a", "b")


if __name__ == "__main__":
    unittest.main()
