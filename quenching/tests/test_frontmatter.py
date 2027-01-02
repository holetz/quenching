"""The frontmatter parser's contract: the canonical cases, every value form, and the two sidecars.

THIS FILE IS THE HOME OF `CANONICAL_CASES`. The table used to exist byte-identically in the
pre-refactor specs, components and OKF validator scripts, each copy carrying an `EDIT ALL THREE,
OR NONE` warning, because each script shipped standalone and could import nothing. One parser
replaced the three, so there is
one implementation left to hold to the table's word — and holding it there is a test's job, not a
selftest subcommand's. The three in-script copies go with the parsers they were guarding.
"""

import pathlib
import random
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _timing import assert_linear
from quenching.common.frontmatter import (
    ANOMALY_EXEMPT_KEYS,
    BLOCK_SCALAR_RE,
    frontmatter_anomalies,
    frontmatter_block,
    parse_frontmatter,
)
from quenching.common.io import write_text


def doc(body: str) -> str:
    """A markdown file whose frontmatter is `body`."""
    return f"---\n{body}\n---\n\nbody\n"


def kinds(text: str) -> tuple[str, ...]:
    return tuple(sorted(a["kind"] for a in frontmatter_anomalies(text)))


# The canonical case list from `/docs/standards/code/frontmatter-parser.md`.
#   (label, frontmatter body, expected `title`, expected anomaly kinds)
CANONICAL_CASES = [
    ("plain",                 "title: a plain value",              "a plain value",              ()),
    ("comment-after-space",   "title: a value # a note",           "a value",                    ("comment-stripped",)),
    ("hash-after-quote-char", "title: truncates at the first '#'", "truncates at the first '#'", ()),
    ("hash-in-backticks",     "title: the `#` character",          "the `#` character",          ()),
    ("hash-no-space",         "title: C#",                         "C#",                         ()),
    ("double-quoted-hash",    'title: "quoted # inside"',          "quoted # inside",            ()),
    ("single-quoted-hash",    "title: 'single # inside'",          "single # inside",            ()),
    ("quoted-then-comment",   'title: "quoted" # a note',          "quoted",                     ("comment-stripped",)),
    ("comment-only",          "title: # a note",                   "",                           ("comment-stripped",)),
    ("unterminated-quote",    'title: "unterminated',              '"unterminated',              ("unterminated-quote",)),
    ("duplicate-key",         "title: first\ntitle: second",       "second",                     ("duplicate-key",)),
    ("indented-continuation", "title:\n  a wrapped prose line",    "",                           ("indented-continuation",)),
]


class CanonicalCases(unittest.TestCase):
    """The standard's own table, run against the one parser that now answers for all three."""

    def test_canonical_cases_parse_to_the_documented_title(self):
        for label, body, want, _ in CANONICAL_CASES:
            with self.subTest(case=label):
                self.assertEqual(parse_frontmatter(doc(body)).get("title", "<missing>"), want)

    def test_canonical_cases_raise_the_documented_anomalies(self):
        for label, body, _, want in CANONICAL_CASES:
            with self.subTest(case=label):
                self.assertEqual(kinds(doc(body)), tuple(sorted(want)))


class AtomicWriter(unittest.TestCase):
    def test_write_text_replaces_in_the_target_directory_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "nested" / "spec.md"
            target.parent.mkdir()
            target.write_text("old\n", encoding="utf-8")
            with mock.patch("tempfile.mkstemp",
                            wraps=tempfile.mkstemp) as mkstemp:
                write_text(str(target), "new\n")

            self.assertEqual(target.read_text(encoding="utf-8"), "new\n")
            self.assertEqual(mkstemp.call_args.kwargs["dir"], str(target.parent))
            self.assertEqual(list(target.parent.glob(f".{target.name}.tmp-*")), [])

    def test_a_replace_failure_keeps_the_previous_document_and_cleans_the_temp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp) / "spec.md"
            target.write_text("old\n", encoding="utf-8")
            with mock.patch("quenching.common.io.os.replace", side_effect=OSError("full disk")):
                with self.assertRaises(OSError):
                    write_text(str(target), "new\n")

            self.assertEqual(target.read_text(encoding="utf-8"), "old\n")
            self.assertEqual(list(target.parent.glob(f".{target.name}.tmp-*")), [])


# (label, frontmatter body, expected type, expected value)
VALUE_FORMS = [
    ("scalar",            "k: a plain value",              str,  "a plain value"),
    ("quotes-stripped",   'k: "a quoted value"',           str,  "a quoted value"),
    ("comment-stripped",  "k: a value # a note",           str,  "a value"),
    ("inline-list",       "k: [a, b]",                     list, ["a", "b"]),
    ("block-list",        "k:\n  - a\n  - b",              list, ["a", "b"]),
    ("block-record",      "k:\n  a: one\n  b: two",        dict, {"a": "one", "b": "two"}),
    ("flow-map",          "k: {a: one, b: two}",           dict, {"a": "one", "b": "two"}),
    ("block-scalar-|",    "k: |\n  one\n  two",            str,  "one\ntwo"),
    ("block-scalar->-",   "k: >-\n  one\n  two",           str,  "one two"),
    # Borders already verified once and kept locked: an empty collection stays a collection of its
    # own kind, and quoting demotes a list back to the string a human deliberately wrote.
    ("empty-inline-list", "k: []",                         list, []),
    ("empty-flow-map",    "k: {}",                         dict, {}),
    ("quoted-list-shape", 'k: "[a, b]"',                   str,  "[a, b]"),
]


class ValueForms(unittest.TestCase):
    def test_every_value_form_parses_to_its_documented_type_and_value(self):
        for label, body, want_type, want in VALUE_FORMS:
            with self.subTest(form=label):
                got = parse_frontmatter(doc(body))["k"]
                self.assertIsInstance(got, want_type)
                self.assertEqual(got, want)

    def test_a_wrapped_plain_description_is_read_whole(self):
        text = doc("description: A page\n  wrapped onto\n  three lines\nk: a")
        self.assertEqual(parse_frontmatter(text), {"description": "A page wrapped onto three lines", "k": "a"})
        self.assertEqual(frontmatter_anomalies(text), [])

    def test_a_wrapped_description_goes_on_past_a_line_that_ends_in_a_comma(self):
        text = doc("description: one,\n  two\n  three\nk: a")
        self.assertEqual(parse_frontmatter(text), {"description": "one, two three", "k": "a"})
        self.assertEqual(frontmatter_anomalies(text), [])
        cut = doc("description: one,\n  two # note\n  three")
        self.assertEqual(parse_frontmatter(cut)["description"], "one, two")

    def test_a_line_yaml_would_not_fold_into_a_description_is_still_reported(self):
        for line in ("key: value", "name:", "# gone\n  more", "more # comment"):
            with self.subTest(line=line):
                text = doc(f"description: A page\n  {line}")
                self.assertEqual(parse_frontmatter(text)["description"], "A page")

    def test_block_scalar_header_is_recognised_with_chomping_and_indent_indicators(self):
        for header in ("|", ">", "|-", ">-", "|+", ">2"):
            with self.subTest(header=header):
                self.assertEqual(BLOCK_SCALAR_RE.match(header).group(1), header[0])

    def test_block_scalar_header_does_not_match_a_value_that_merely_starts_with_a_pipe(self):
        self.assertIsNone(BLOCK_SCALAR_RE.match("| a table cell"))


# (label, frontmatter body, expected `k`, expected anomaly kinds). A key after `k` proves where the
# value ended: every body is read with `after: kept` beneath it.
LIST_FORMS = [
    ("unindented", "k:\n- a\n- b", ["a", "b"], ()),
    ("unindented after a comment and a blank", "k: \n# note\n\n- a\n\n# note\n- b", ["a", "b"], ()),
    ("unindented item with a colon", "k:\n- Bash(git log:*)\n- Read", ["Bash(git log:*)", "Read"], ()),
    ("item comment", "k:\n  - Bash # shell\n  - Read", ["Bash", "Read"], ("comment-stripped",)),
    ("item quoted hash", 'k:\n  - "a # b"\n  - \'c # d\' # e', ["a # b", "c # d"], ("comment-stripped",)),
    ("item hash with no space", "k:\n  - C#", ["C#"], ()),
    ("item unterminated quote", 'k:\n  - "a # b\n  - c', ['"a # b', "c"], ("unterminated-quote",)),
    ("empty item in the middle", "k:\n  - a\n  -\n  - b", ["a", "b"], ()),
    ("empty item first, with a space", "k:\n- \n- b", ["b"], ()),
    ("item that is only a comment", "k:\n  - # none\n  - b", ["b"], ("comment-stripped",)),
    ("only empty items", "k:\n  -\n  -", [], ()),
    ("item on the line below its dash", "k:\n  -\n    a\n  - b", ["a", "b"], ()),
    ("item wrapped", "k:\n  - Bash(git add:*,\n      git commit:*)\n  - Read",
     ["Bash(git add:*, git commit:*)", "Read"], ()),
    ("item with a tab", "k:\n  -\ta\n  - b", ["a", "b"], ()),
    ("open bracket alone", "k: [\n  a,\n  b\n]", ["a", "b"], ()),
    ("closing bracket on the last item", "k: [a,\n    b,\n    c]", ["a", "b", "c"], ()),
    ("no indentation at all", "k: [\na,\nBash(git log:*),\n]", ["a", "Bash(git log:*)"], ()),
    ("comments and a blank inside", "k: [ # one\n  a, # two\n\n  # three ]\n  b\n] # four", ["a", "b"],
     ("comment-stripped",) * 4),
    ("quoted brackets, commas and hashes", "k: [\n  \"a ] # b\",\n  'it''s, [c'\n]",
     ["a ] # b", "it's, [c"], ()),
    ("nested first item", "k: [[a],\n  b]", ["[a]", "b"], ()),
    ("never closed, alone", "k: [\n  a,\n  b", "", ("unterminated-list",)),
    ("never closed, on the line", "k: [a, b", "[a, b", ("unterminated-list",)),
    ("comma after the bracket", "k: [\n  a\n],", ["a"], ("unread-text",)),
    ("text after the bracket", "k: [a,\nb\n] x # y", ["a", "b"], ("comment-stripped", "unread-text")),
    ("bracket after the bracket", "k: [\n  a\n]]", ["a"], ("unread-text",)),
    ("stray line under a list", "k:\n- a\nb", ["a"], ("unread-text",)),
    ("stray grant under a list", "k:\n- a\n# c\n\nBash(git log:*)", ["a"], ("unread-text",)),
    ("stray indented line under a flow list", "k: [a]\n  b", ["a"], ("unread-text",)),
    ("stray line level with the dash", "k:\n  - a\n  b", ["a"], ("unread-text",)),
    ("stray line under a block scalar", "k: |\n  a\nb", "a", ("unread-text",)),
    ("block scalar header with a comment", "k: | # c\n  a", "|", ("comment-stripped", "unread-text")),
    ("stray line under an empty key", "k:\nb", "", ("unread-text",)),
    ("stray line under a scalar", "k: a\nb", "a", ("unread-text",)),
    ("wrapped plain scalar", "k: Read, Grep\n  Bash", "Read, Grep", ("unread-text",)),
    ("wrapped plain scalar after a comment", "k: Read\n  # c\n\n  Bash", "Read", ("unread-text",)),
    ("wrapped after a comma, then without one", "k: Read,\n  Grep\n  Bash", "Read, Grep", ("unread-text",)),
    ("comment under a plain scalar", "k: Read\n  # c", "Read", ()),
    ("stray dash with a colon", "k: a\n- : b", "a", ("unread-text",)),
    ("part of a map with no key", "k: {a, b: c}", {"b": "c"}, ("unread-text",)),
    ("quote closed on the next line", 'k:\n  - "a # b\n    c" # d\n  - e', ["a # b c", "e"],
     ("comment-stripped",)),
    ("quote opened below the dash", "k:\n  -\n    'a # b'", ["a # b"], ()),
    ("addresses with no indentation", "k: [\nhttps://a.b/x,\nhttps://a.b/y\n]",
     ["https://a.b/x", "https://a.b/y"], ()),
    ("stray address", "k: [a]\nhttps://a.b/x", ["a"], ("unread-text",)),
    ("a bracket that is no list", "k: [WIP] a title", "[WIP] a title", ()),
]


# Keys YAML takes that are no plain name, as the file writes them.
ODD_KEYS = ("cost (USD)", "a, b", "-x", "'it''s'", '"a\\"b"', '"on" ', "on ", "a b", "x/y", "a) b",
            "n (a (b))", "C#", "'a: b'", "é", "a[0]")
# Lines that hold a colon and open no key.
# The quoted keys of `ODD_KEYS`, by the name YAML gives each.
QUOTED_NAMES = {"'it''s'": "it's", '"a\\"b"': 'a"b', '"on" ': "on", "'a: b'": "a: b"}
NOT_KEYS = ("Bash(git log:*)", "Bash(git log: *)", "Bash(a (b: c))", "https://a.b/x", '"Read: x',
            '"a: b", Read', "Bash # x: y", "- a: b", "], a: b")


class WhatOpensAKey(unittest.TestCase):
    """One rule for the parse, the anomalies and the end of an open list."""

    VALUES = {"[a, b]": ["a", "b"], "a": "a", "\n- a\n- b": ["a", "b"], "|\n  a": "a"}

    def read(self, body: str) -> tuple[dict, tuple[str, ...]]:
        text = doc(body)
        got = parse_frontmatter(text), kinds(text)
        crlf = text.replace("\n", "\r\n")
        self.assertEqual((parse_frontmatter(crlf), kinds(crlf)), got, body)
        return got

    def test_a_key_below_a_value_is_a_key_and_not_its_text(self):
        for key in ODD_KEYS:
            for written, value in self.VALUES.items():
                with self.subTest(key=key, value=written):
                    self.assertEqual(self.read(f"k: {written}\n{key}: 3"),
                                     ({"k": value, QUOTED_NAMES.get(key, key.strip()): "3"}, ()))

    def test_an_open_list_never_takes_one(self):
        for key in ODD_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.read(f"k: [\n{key}: [3]"),
                                 ({"k": "", QUOTED_NAMES.get(key, key.strip()): ["3"]}, ("unterminated-list",)))

    def test_a_line_that_opens_no_key_is_text_of_the_value_above(self):
        for line in NOT_KEYS:
            with self.subTest(line=line):
                self.assertEqual(self.read(f"k: [a]\n{line}"), ({"k": ["a"]}, ("unread-text",)))

    def test_no_valid_block_has_unread_text(self):
        draw = random.Random(3002)
        values = (*self.VALUES, "", "[\na,\nb\n]", "\n  - a", "\n  a: b", "{a: b}", "'z'", "https://a.b/x")
        for _ in range(3000):
            # `"on" ` and `on ` are one key: keep one spelling per name.
            keys = list({QUOTED_NAMES.get(k, k.strip()): k for k in draw.sample(ODD_KEYS, 3)}.values())
            fm, found = self.read("\n".join(f"{key}: {draw.choice(values)}" for key in keys))
            self.assertEqual((set(fm), found), ({QUOTED_NAMES.get(key, key.strip()) for key in keys}, ()))


class ListForms(unittest.TestCase):
    def test_every_list_is_read_whole_and_ends_where_the_next_key_begins(self):
        for label, body, want, anomalies in LIST_FORMS:
            for nl in ("\n", "\r\n"):
                with self.subTest(form=label, nl=nl):
                    text = doc(f"{body}\nafter: [kept]").replace("\n", nl)
                    got = parse_frontmatter(text)
                    self.assertEqual((got["k"], got["after"]), (want, ["kept"]))
                    self.assertEqual(kinds(text), anomalies)

    def test_a_long_block_of_open_values_is_read_in_one_pass(self):
        for first, line in (("k: x", "key {}: [a"), ("k: x", "(k {}: [a"), ("k:\n- a", "  b {}"),
                            ("k:\n- \"a", "  b {} # c")):
            with self.subTest(line=line):
                assert_linear(self, lambda text: (parse_frontmatter(text), frontmatter_anomalies(text)),
                              lambda n: doc("\n".join([first, *(line.format(i) for i in range(n))])), 500)

    def test_a_block_of_comments_under_a_key_lost_nothing(self):
        self.assertEqual(kinds(doc("k:\n  # nothing yet")), ())


class NormalizedUpward(unittest.TestCase):
    """The cells that changed when three parsers became one.

    Each pillar used to flatten the forms it could not read, and every one of those flattenings is
    a silent wrong answer a future edit could reintroduce. These tests assert the flattening is
    gone — the value form matrix above says what the answer is now, these say what it is not.
    """

    def _value(self, body: str):
        return parse_frontmatter(doc(body))["k"]

    def test_inline_list_normalized_upward_knowledge_gained_it(self):
        # the pre-refactor OKF validator script kept the literal `[a, b]`.
        got = self._value("k: [a, b]")
        self.assertNotEqual(got, "[a, b]")
        self.assertIsInstance(got, list)

    def test_block_list_normalized_upward_knowledge_gained_it(self):
        # the pre-refactor OKF validator script read an indented `- item` run as the empty string.
        got = self._value("k:\n  - a\n  - b")
        self.assertNotEqual(got, "")
        self.assertIsInstance(got, list)

    def test_block_record_normalized_upward_knowledge_and_components_gained_it(self):
        # the pre-refactor OKF validator and components scripts both read an indented `k: v` run
        # as the empty string.
        got = self._value("k:\n  a: one")
        self.assertNotEqual(got, "")
        self.assertIsInstance(got, dict)

    def test_flow_map_normalized_upward_knowledge_and_components_gained_it(self):
        # the pre-refactor OKF validator and components scripts both kept the literal `{a: one}`.
        got = self._value("k: {a: one}")
        self.assertNotEqual(got, "{a: one}")
        self.assertIsInstance(got, dict)

    def test_block_scalar_normalized_upward_knowledge_and_specs_gained_it(self):
        # the pre-refactor OKF validator and specs scripts both kept the bare indicator as the
        # value.
        got = self._value("k: |\n  one\n  two")
        self.assertNotEqual(got, "|")
        self.assertEqual(got, "one\ntwo")


class BlockSidecar(unittest.TestCase):
    """`frontmatter_block` — the two bits only the `knowledge` pillar acts on."""

    NO_FENCE = "# a heading\n\nbody\n"
    UNCLOSED = "---\ntitle: x\n\nbody with no closing fence\n"
    CLOSED = doc("title: x")

    def test_a_file_with_no_opening_fence_has_no_block_and_is_not_malformed(self):
        self.assertEqual(frontmatter_block(self.NO_FENCE), (False, True))

    def test_a_fence_that_never_closes_is_a_block_that_is_not_well_formed(self):
        self.assertEqual(frontmatter_block(self.UNCLOSED), (True, False))

    def test_a_closed_fence_is_a_well_formed_block(self):
        self.assertEqual(frontmatter_block(self.CLOSED), (True, True))

    def test_parse_cannot_tell_a_missing_fence_from_an_unclosed_one(self):
        # The whole reason the sidecar exists: both collapse to `{}` here, so the difference
        # between "no frontmatter" and "broken frontmatter" lives only in `frontmatter_block`.
        self.assertEqual(parse_frontmatter(self.NO_FENCE), {})
        self.assertEqual(parse_frontmatter(self.UNCLOSED), {})


class Anomalies(unittest.TestCase):
    """`frontmatter_anomalies` — a key the parser could not turn into a value, and nothing else."""

    # `hook.md` shape 1, written with a blank line under `hooks:`. The blank stops the block-record
    # reader dead (it demands an indented NON-blank line), so `parse_frontmatter` returns `""` for
    # a block that `parse_frontmatter_hooks` reads perfectly well — and without the exemption every
    # command authored this way collected a bogus `indented-continuation`.
    HOOKS_BLOCK = (
        '{key}:\n'
        '\n'
        '  PostToolUse:\n'
        '    - matcher: "Write|Edit"\n'
        '      hooks:\n'
        '        - type: command\n'
        '          command: "python3 check.py"\n'
    )

    def test_a_file_without_frontmatter_has_no_anomalies(self):
        self.assertEqual(frontmatter_anomalies("# a heading\n\nbody\n"), [])

    def test_no_form_the_parser_reads_is_reported_as_an_anomaly(self):
        for label, body, _, _ in VALUE_FORMS:
            if label == "comment-stripped":
                continue   # that row exists to raise one; the canonical table asserts it
            with self.subTest(form=label):
                self.assertEqual(kinds(doc(body)), ())

    def test_anomaly_names_the_key_and_carries_a_kind_and_a_detail(self):
        anomaly, = frontmatter_anomalies(doc("title: a value # a note"))
        self.assertEqual(anomaly["key"], "title")
        self.assertEqual(anomaly["kind"], "comment-stripped")
        self.assertIn("# a note", anomaly["detail"])

    def test_hooks_with_a_blank_line_before_the_first_event_reads_as_empty(self):
        self.assertEqual(parse_frontmatter(doc(self.HOOKS_BLOCK.format(key="hooks"))), {"hooks": ""})

    def test_hooks_is_exempt_because_the_components_pillar_has_its_own_reader_for_it(self):
        self.assertEqual(ANOMALY_EXEMPT_KEYS, {"hooks"})
        self.assertEqual(kinds(doc(self.HOOKS_BLOCK.format(key="hooks"))), ())

    def test_the_same_unreadable_block_under_any_other_key_is_still_reported(self):
        self.assertEqual(kinds(doc(self.HOOKS_BLOCK.format(key="settings"))),
                         ("indented-continuation",))

    def test_a_known_key_swallowed_by_a_folded_scalar_is_reported_with_its_line(self):
        text = doc("description: >-\n  Trigger prose\n argument-hint: [input]\nallowed-tools: Read")
        anomaly, = [a for a in frontmatter_anomalies(text) if a["kind"] == "swallowed-key"]
        self.assertEqual(anomaly["key"], "argument-hint")
        self.assertEqual(anomaly["parent"], "description")
        self.assertEqual(anomaly["line"], 4)
        self.assertIn("top-level", anomaly["detail"])


class GitCommandFrontmatter(unittest.TestCase):
    ROOT = pathlib.Path(__file__).resolve().parent.parent / "skills" / "quenching-git"

    def test_the_git_router_keeps_argument_hint_at_the_top_level(self):
        parsed = parse_frontmatter((self.ROOT / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("argument-hint", parsed)

    def test_commit_uses_the_canonical_spec_id_placeholder(self):
        text = (self.ROOT / "references" / "commit.md").read_text(encoding="utf-8")
        self.assertIn("spec=<spec-id>", text)
        self.assertNotIn("唯一", text)


if __name__ == "__main__":
    unittest.main()
