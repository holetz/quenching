"""Which findings are candidates of a new one, and a place with no line. Everything is invented."""

import unittest

import _paths  # noqa: F401
import test_specs_findings as verbs_test
from quenching.specs import findings as model

AT = "2026-12-26T18:00:00Z"
TITLE = "Retry loop never stops"
EFFECT = "Callers hang while the server answers errors"


def made(title=TITLE, effect=EFFECT, where=()):
    return {"id": title, **model.new(
        {"title": title, "effect": effect, "recommendation": "Bound the retries",
         "severity": "low", "stage": "session", "where": list(where)}, at=AT, by=None, agent=True)}


def other(where=()):
    return made("Label cut in the list", "Readers lose the end of each name", where)


def matched(new, known):
    return [c["matched"] for c in model.similar(new, [known])]


class Rule(unittest.TestCase):
    def test_nearby_lines_of_one_file(self):
        new = made(where=["src/a.py:100"])
        for line, expected in ((100, [["path"]]), (110, [["path"]]), (90, [["path"]]),
                               (111, []), (89, [])):
            with self.subTest(line=line):
                self.assertEqual(expected, matched(new, other([f"src/a.py:{line}"])))
        self.assertEqual([], matched(new, other(["src/b.py:100"])))

    def test_a_place_with_no_line_is_near_nothing(self):
        for mine, theirs in (("src/a.py", "src/a.py"), ("src/a.py", "src/a.py:1"),
                             ("src/a.py:1", "src/a.py")):
            with self.subTest(mine=mine, theirs=theirs):
                self.assertEqual([], matched(made(where=[mine]), other([theirs])))

    def test_a_shared_identifier_is_no_candidate(self):
        new = made("parse_config drops keys", "Settings vanish at startup", ["src/a.py:1"])
        known = made("parse_config is slow", "Boot takes seconds longer", ["src/a.py:500"])
        self.assertEqual([], model.similar(new, [known]))

    def test_the_same_words_whatever_the_files(self):
        known = made("The retry loop never ever stops", EFFECT, ["lib/z.py:7"])
        self.assertEqual([["words"]], matched(made(where=["src/a.py:1"]), known))

    def test_half_of_the_long_words_is_enough_and_less_is_not(self):
        new = made("alpha bravo", "charlie delta")
        self.assertEqual([["words"]], matched(new, made("echoes", "alpha bravo charlie")))
        self.assertEqual([], matched(new, made("echoes", "alpha bravo foxtrot golf")))


class NoLine(verbs_test.Verbs):
    def test_a_path_alone_is_kept_shown_and_read(self):
        ident = self.new("a defect", "low", "session", "1", "--where", "./src/a.py")
        shown = self.ok("findings", ident)["findings"][0]
        self.assertEqual([{"path": "src/a.py", "line": 0}], shown["reported"]["where"])
        self.assertIn('  where: "src/a.py"', model.lines(shown, whole=True))

    def test_a_line_that_is_none_is_refused(self):
        for where in ("src/a.py:0", "src/a.py:abc", "n/a"):
            with self.subTest(where=where):
                self.refused("sp-finding-invalid",
                             *self.argv("a defect", "low", "session", "1", "--where", where))

    def test_a_far_place_in_one_file_is_written(self):
        self.new("a defect", "low", "session", "1", "--where", "src/a.py:3")
        self.new("another one", "low", "session", "1", "--where", "src/a.py:300")
        self.assertEqual(2, self.ok("findings")["count"])


if __name__ == "__main__":
    unittest.main()
