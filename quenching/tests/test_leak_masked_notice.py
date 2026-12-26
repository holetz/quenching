"""A `cq specs` write says how many local paths the store guard replaced in the stored document."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching.common import leak
from quenching.specs import mcp
from quenching.specs.commands import cli

HOME = "/home/alice"
TWO = f"see {HOME}/one and {HOME}/two"


class MaskedNotice(GitStoreFixture):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {
            "HOME": HOME, leak.DENYLIST_ENV: os.path.join(self.tmp, "none.txt")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".agents"), exist_ok=True)
        pathlib.Path(self.path, ".agents", "quenching.json").write_text(
            json.dumps({"backend": "git"}), encoding="utf-8")
        self.create("first", "body")

    def file(self, text: str) -> str:
        path = os.path.join(self.tmp, "body.md")
        pathlib.Path(path).write_text(text, encoding="utf-8")
        return path

    def run_cq(self, *argv, as_json=True):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            code = cli.main(["--root", self.path, *argv, *(["--json"] if as_json else [])])
        said = json.loads(out.getvalue()) if as_json else out.getvalue()
        return code, said, err.getvalue()

    def create(self, title: str, body: str):
        with mock.patch("sys.stdin", io.StringIO(f"## Problem\n\n{body}\n")):
            code, said, err = self.run_cq("new", title)
            self.assertEqual(0, code, (said, err))

    def assertMasked(self, count: int, *argv):
        code, said, err = self.run_cq(*argv)
        self.assertEqual((0, count), (code, said.get("masked")), said)
        self.assertIn(f"warning: {count} local path(s)", err)
        self.assertNotIn(HOME, err + json.dumps(said.get("masked")))

    def test_each_write_says_how_many_excerpts_it_replaced(self):
        self.assertMasked(2, "artifact", "write", "--spec", "1", "--name", "a.md",
                          "--from", self.file(TWO))
        with mock.patch("sys.stdin", io.StringIO(f"{TWO}\n")):
            self.assertMasked(2, "section", "1", "Proposal", "--write")
        self.assertMasked(2, "discover", "1", f"decision: {TWO}")
        with mock.patch("sys.stdin", io.StringIO(f"## Problem\n\n{TWO}\n")):
            self.assertMasked(2, "new", "second")

    def test_a_path_already_stored_is_not_blamed_on_the_written_text(self):
        with mock.patch.dict(os.environ, {"HOME": "/home/other"}):     # stored raw
            with mock.patch("sys.stdin", io.StringIO(f"{HOME}/old\n")):
                self.assertEqual(0, self.run_cq("section", "1", "Proposal", "--write")[0])
        code, said, err = self.run_cq("discover", "1", "decision: clean text")
        self.assertEqual((0, 1), (code, said.get("masked")), said)
        self.assertIn("may include text already there", err)
        self.assertNotIn("written text", err)

    def test_the_handoff_write_says_it_too(self):
        body = "".join(f"## {name}\n\n{TWO if not n else 'text'}\n\n" for n, name in enumerate(
            ("Focus", "State", "Decisions", "Open threads", "Next step")))
        with mock.patch("quenching.specs.commands.handoff.missing_sections", return_value=[]):
            self.assertMasked(2, "handoff", "write", "--spec", "1", "--focus", "x",
                              "--from", self.file(body))

    def test_the_text_output_says_it_on_stderr(self):
        code, out, err = self.run_cq("artifact", "write", "--spec", "1", "--name", "a.md",
                                     "--from", self.file(TWO), as_json=False)
        self.assertEqual(0, code)
        self.assertIn("wrote ", out)
        self.assertIn("warning: 2 local path(s)", err)

    def test_the_mcp_answer_carries_the_count(self):
        payload, failed = mcp.call_tool("specs_discover", {"spec": "1", "text": f"decision: {TWO}"}, self.path)
        self.assertEqual((False, 2), (failed, payload.get("masked")), payload)

    def test_a_write_with_nothing_masked_says_nothing(self):
        for as_json in (True, False):
            code, said, err = self.run_cq("artifact", "write", "--spec", "1", "--name", "a.md",
                                          "--from", self.file("plain\n"), as_json=as_json)
            self.assertEqual((0, ""), (code, err))
            self.assertNotIn("masked", said)

    def test_a_refused_write_carries_no_count(self):
        code, said, err = self.run_cq("artifact", "write", "--spec", "99", "--name", "a.md",
                                      "--from", self.file(TWO))
        self.assertEqual(2, code)
        self.assertNotIn("masked", said)
        self.assertNotIn("local path(s)", err)


if __name__ == "__main__":
    unittest.main()
