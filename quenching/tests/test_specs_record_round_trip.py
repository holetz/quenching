"""A record is read back as it was written, whatever its values carry (spec 2519).

A ` #` inside `{…}` used to open a comment, so the whole record came back as a cut string while the
write had exited 0."""
import contextlib
import io
import itertools
import json
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.frontmatter import frontmatter_anomalies, parse_frontmatter
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli, fields as fields_module
from quenching.specs.commands.validate import validate_spec
from quenching.specs.parse import fields

BASE = "---\ntitle: Alpha\ndate: 2026-12-15\n---\n\n## Problem\n\nx\n"

# The three archived specs the store holds cut, their `merge:` lines verbatim.
STORED = {
    "786": ("merge: {strategy: merge, subject: Merge pull request #1007, pr: 1007}",
            {"strategy": "merge", "subject": "Merge pull request #1007", "pr": "1007"}),
    "787": ("merge: {strategy: merge, subject: Merge pull request #1004, pr: 1004}",
            {"strategy": "merge", "subject": "Merge pull request #1004", "pr": "1004"}),
    "1003": ("merge: {strategy: merge-commit, subject: Merge pull request #1008 from "
             "holetz/holetz/zensical}",
             {"strategy": "merge-commit",
              "subject": "Merge pull request #1008 from holetz/holetz/zensical"}),
}

# How a map followed by a comment is read: every row but the last two already read this way.
MAPS = (
    ("{a: b} # note", {"a": "b"}),
    ("{a: b}  # note {x}", {"a": "b"}),
    ("{a: b#c}", {"a": "b#c"}),
    ("{a: x { y} # note", {"a": "x { y"}),
    ("{a: fix {x} #12, b: y}", {"a": "fix {x} #12", "b": "y"}),
    ("{a: PR #12} # note", {"a": "PR #12"}),
)

PIECES = ("#", " #12", "#12 ", ": ", ":", "'", '"', "''", "\\", "{", "}", "[", "]", ",", " ",
          "\t#", "- ", "|", "&", "a", "é")


class Reading(unittest.TestCase):
    def test_the_stored_records_come_back_whole(self):
        for spec, (line, want) in STORED.items():
            with self.subTest(spec=spec):
                text = f"---\ntitle: T\n{line}\n---\n"
                self.assertEqual(parse_frontmatter(text)["merge"], want)
                self.assertEqual(frontmatter_anomalies(text), [])

    def test_a_comment_after_the_map_is_still_a_comment(self):
        for raw, want in MAPS:
            with self.subTest(raw=raw):
                self.assertEqual(parse_frontmatter(f"---\nk: {raw}\n---\n")["k"], want)

    def test_a_map_that_never_closes_is_named_and_not_a_record(self):
        text = "---\nk: {a: b, c: d #1\n---\n"
        self.assertIsInstance(parse_frontmatter(text)["k"], str)
        self.assertEqual([a["kind"] for a in frontmatter_anomalies(text)], ["comment-stripped"])


class TheRemedy(unittest.TestCase):
    def test_unread_text_is_not_told_to_quote_the_value(self):
        for line, want in (("tags: [a]\nb\n", "move the text into the value"),
                           ("tags: a # b\n", "quote the value")):
            b = MemoryBackend()
            b.create_spec("plans", f"---\ntitle: x\n{line}---\n\n## Problem\n\nx\n")
            (found,) = [f for f in validate_spec(b, b.list_specs()[0])
                        if f["code"] == "sp-frontmatter-unparsed"]
            self.assertTrue(found["remedy"].startswith(want), found)


class Writing(unittest.TestCase):
    def test_every_combination_of_special_characters_round_trips(self):
        values = ["", *("".join(p) for n in (1, 2, 3) for p in itertools.product(PIECES, repeat=n))]
        for v in values:
            rec = {"base": "main", "work": v, "reason": f"rebuilt {v} end"}
            got = parse_frontmatter(fields.set_frontmatter_record(BASE, "branch", rec))
            self.assertEqual(got.get("branch"), rec, repr(v))
            self.assertEqual((got["title"], got["date"]), ("Alpha", "2026-12-15"))

    def test_a_record_without_special_characters_keeps_its_flow_line(self):
        out = fields.set_frontmatter_record(BASE, "branch", {"base": "main", "work": "plan/1-x"})
        self.assertIn("\nbranch: {base: main, work: plan/1-x}\n", out)

    def test_a_write_the_reader_does_not_return_is_refused(self):
        doc = BASE.replace("date:", "pr: {number: 1}\npr: {number: 2}\ndate:", 1)
        with self.assertRaises(fields.RecordNotReadBack):
            fields.set_frontmatter_record(doc, "pr", {"number": "3"})


class TheVerb(unittest.TestCase):
    def run_record(self, text, *argv):
        backend = MemoryBackend()
        backend.create_spec("plans", text)
        sid = max(backend.docs)
        buf = io.StringIO()
        # A root of its own: the checkout the suite runs in may not resolve its declared git flow.
        with patch.object(fields_module, "open_backend", return_value=(backend, {})), \
                tempfile.TemporaryDirectory() as root, contextlib.redirect_stdout(buf):
            code = cli.main(["--root", root, "record", str(sid), *argv, "--json"])
        return code, json.loads(buf.getvalue()), backend.docs[sid][1]

    def test_supersede_with_a_pr_number_keeps_the_whole_branch_record(self):
        doc = BASE.replace("date:", "branch: {base: main, work: plan/1-x}\ndate:", 1)
        code, payload, text = self.run_record(
            doc, "branch", "--supersede", "rebuilt after PR #12", "--set", "work=plan/1-y")
        self.assertEqual(code, 0, payload)
        self.assertEqual(parse_frontmatter(text)["branch"],
                         {"base": "main", "work": "plan/1-y", "supersedes": "plan/1-x",
                          "reason": "rebuilt after PR #12"})

    def test_a_write_that_does_not_read_back_exits_2_and_writes_nothing(self):
        doc = BASE.replace("date:", "pr:\npr:\ndate:", 1)
        code, payload, text = self.run_record(doc, "pr", "--set", "number=3")
        self.assertEqual((code, payload["code"]), (2, "sp-record-not-read-back"), payload)
        self.assertEqual(text, doc)


if __name__ == "__main__":
    unittest.main()
