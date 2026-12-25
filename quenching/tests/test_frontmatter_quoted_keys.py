"""A quoted frontmatter key has the name YAML gives it, in the parse and in the anomalies."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.frontmatter import (frontmatter_anomalies, key_name, parse_frontmatter,
                                          split_key)

#   (the line, the name of its key)
NAMES = [
    ('"allowed-tools": Read', "allowed-tools"),
    ("'allowed-tools': Read", "allowed-tools"),
    ('"on" : push', "on"),
    ("'it''s': x", "it's"),
    ('"a\\"b": x', 'a"b'),
    ('"a\\\\b": x', "a\\b"),
    ('"a: b": x', "a: b"),
    ('"a\\tb": x', '"a\\tb"'),
    ("plain: x", "plain"),
]


def doc(body: str, eol: str = "\n") -> str:
    return f"---\n{body}\n---\n\nbody\n".replace("\n", eol)


class QuotedKeys(unittest.TestCase):
    def test_the_name_is_the_one_yaml_gives(self):
        for line, name in NAMES:
            for eol in ("\n", "\r\n"):
                with self.subTest(line=line, eol=eol):
                    self.assertEqual(name, key_name(line))
                    self.assertIn(name, parse_frontmatter(doc(line, eol)))

    def test_a_line_that_opens_no_key_has_no_name(self):
        for line in ('"allowed-tools"', "- name: x", '  "name": x', "# name: x", ""):
            with self.subTest(line=line):
                self.assertIsNone(split_key(line))

    def test_quoted_and_plain_are_one_key(self):
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=eol):
                found = frontmatter_anomalies(doc('name: a\n"name": b', eol))
                self.assertEqual([("name", "duplicate-key")],
                                 [(a["key"], a["kind"]) for a in found])

    def test_an_anomaly_names_the_key_without_its_quotes(self):
        found = frontmatter_anomalies(doc('"allowed-tools": [Read'))
        self.assertEqual([("allowed-tools", "unterminated-list")],
                         [(a["key"], a["kind"]) for a in found])

    def test_a_quoted_known_key_swallowed_by_a_folded_scalar_is_reported(self):
        found = frontmatter_anomalies(doc('description: >\n  text\n  "allowed-tools": Read'))
        self.assertEqual(["swallowed-key"], [a["kind"] for a in found])

    def test_a_sub_key_of_a_record_or_a_map_takes_the_same_name(self):
        for body in ('rec:\n  "mode": a', 'rec: {"mode": a}'):
            with self.subTest(body=body):
                self.assertEqual({"mode": "a"}, parse_frontmatter(doc(body))["rec"])


if __name__ == "__main__":
    unittest.main()
