"""A text of the store printed to a terminal shows its control characters; `--json` and a pipe keep the bytes
(spec 3405)."""
import io
import json
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from test_specs_git_backend import GitStoreFixture
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

# An OSC 52 clipboard write, a clear-screen, a C1 CSI and a lone carriage return.
PAYLOAD = "\x1b]52;c;aGk=\x07\x1b[2J\x9b1m\rgone"
SPEC = f"---\ntitle: One\ndate: 2026-12-01\n---\n\n## Problem\n\nneed\t{PAYLOAD} end\n"


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class TheShownText(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.repo = str(self.clone("a"))
        GitBackend(self.clone("b")).create_spec("plans", SPEC)

    def show(self, stream, *flags) -> str:
        with mock.patch.object(sys, "stdout", stream):
            self.assertEqual(0, cli.main(["show", "1", "--full", "--root", self.repo, *flags]))
        return stream.getvalue()

    def test_a_terminal_gets_no_control_character(self):
        shown = self.show(Terminal())
        self.assertEqual([], [c for c in shown if c not in "\t\n" and (c < " " or "\x7f" <= c <= "\x9f")])
        self.assertIn("need\t\\x1b]52;c;aGk=\\x07\\x1b[2J\\x9b1m\\x0dgone end", shown)

    def test_a_pipe_and_json_keep_the_bytes(self):
        self.assertIn(PAYLOAD.split("\r")[0], self.show(io.StringIO()))
        self.assertIn("\\u001b", self.show(Terminal(), "--json"))


if __name__ == "__main__":
    unittest.main()
