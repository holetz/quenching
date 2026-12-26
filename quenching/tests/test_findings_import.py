"""The extraction of old findings: the rules with no model, the three `findings-*` verbs and the
upgrade action. Every line, spec and finding here is invented."""

import unittest

import _paths  # noqa: F401
from quenching.specs import findings_import as model

SECTION = """- a defect in `src/a.py`: it breaks
  on the second run

  and still belongs to the first
- blocked: waiting for the person
  with its reason
- decision: kept as it is
```
- not a bullet of the section
```

prose of nobody
"""


class Splitting(unittest.TestCase):
    def test_an_item_is_a_top_level_bullet_with_its_continuation(self):
        blocks, rest = model.split(SECTION)
        self.assertEqual(3, len(blocks))
        self.assertTrue(blocks[0].endswith("and still belongs to the first"), blocks[0])
        self.assertIn("- not a bullet of the section", blocks[2])
        self.assertEqual(["prose of nobody"], [line for line in rest if line])

    def test_block_lines_are_no_old_line(self):
        items = model.old_items(f"---\ntitle: x\n---\n\n## Discoveries\n\n{SECTION}")
        self.assertEqual(2, len(items), items)
        self.assertTrue(items[0].startswith("a defect"))
        self.assertEqual([], model.old_items("## Discoveries\n\n- unblocked: go\n"))


class Rules(unittest.TestCase):
    def test_what_each_rule_drops(self):
        for name, lines in (
                ("decision", ("decision: x", "2026-01-02 — decision: x", "**Decision:** x",
                              "decisão (2.1): x", "decision — x")),
                ("record", ("RED: t fails", "files-added: a.py", "task 2.1 unchecked: x",
                            "medição: 3 s", "reopened from the archive", "handoff: x",
                            "release window abandoned", "effort: 3")),
                ("destination", ("promoted: 12", "declined: x", "resolved — x", "Descartado: x")),
                ("none", ("none — nothing seen", "nenhum — nada")),
                ("mark", ("~~an old one~~", "it breaks → #12", "it breaks, promoted: #3",
                          "it breaks; fixed in 9817bd515", "it breaks, fixed in #44"))):
            for line in lines:
                with self.subTest(line=line):
                    self.assertEqual(name, model.rule(line))

    def test_a_doubtful_line_stays(self):
        for line in ("BASE-RED: x fails on develop", "follow-up: x", "tension: a and b",
                     "the decision of step 3 is wrong", "proof that nothing runs it is missing",
                     "it was fixed in the wrong place", "a ~~struck~~ word only",
                     "none of the checks run", "redirect: lost"):
            with self.subTest(line=line):
                self.assertIsNone(model.rule(line))


class KeyOrderAndWindow(unittest.TestCase):
    def test_the_key_ignores_whitespace(self):
        key = model.line_key(7, "a  line\n  of two")
        self.assertRegex(key, r"^import:7:[0-9a-f]{12}$")
        self.assertEqual(key, model.line_key(7, "a line of two"))
        self.assertNotEqual(key, model.line_key(8, "a line of two"))

    def test_the_files_a_line_names(self):
        self.assertEqual(["src/a.py", "wiki/x.md", ".agents/y.json"],
                         model.paths("`src/a.py:3`, /wiki/x.md and .agents/y.json, not a.py"))
        self.assertEqual([0, 0, 1, 2], [model.file_class(text, {"src/a.py"}.__contains__) for text in
                                        ("src/a.py", "src/a.py src/b.py", "no path", "src/b.py")])

    def test_open_first_then_the_files_then_the_newest(self):
        def line(name, phase, date, spec, text, at=0):
            return {"name": name, "phase": phase, "date": date, "spec": spec, "text": text, "at": at}
        lines = [line("gone", "archive", "2026-03-01", 9, "src/b.py"),
                 line("old", "archive", "2026-01-01", 3, "src/a.py"),
                 line("new", "archive", "2026-02-01", 4, "src/a.py"),
                 line("none", "archive", "2026-02-01", 5, "x"),
                 line("second", "plans", "2025-01-01", 1, "x", 1),
                 line("first", "plans", "2025-01-01", 1, "y", 0)]
        lines.sort(key=lambda one: model.order_key(one, {"src/a.py"}.__contains__))
        self.assertEqual(["first", "second", "new", "old", "none", "gone"],
                         [one["name"] for one in lines])

    def test_the_window_is_anchored_on_the_newest_archived_spec(self):
        start = model.window_start(["2026-06-30", "2026-01-01", None])
        self.assertEqual("2026-04-01", start)
        self.assertEqual([True, False, True, False], [
            model.inside("archive", "2026-04-01", start), model.inside("archive", "2026-03-31", start),
            model.inside("plans", "2020-01-01", start), model.inside("archive", None, start)])
        self.assertEqual("2020-01-01", model.window_start(["2026-06-30"], "2020-01-01"))
        self.assertIsNone(model.window_start([]))


if __name__ == "__main__":
    unittest.main()
