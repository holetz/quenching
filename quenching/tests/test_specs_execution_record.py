"""Where the lines of a build live: blocks in `## Discoveries`, decisions in `## Design`, the proof in
`## Execution`, and a spec written before the split, or across it, read whole."""

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.parse import derive_info, execution
from quenching.specs.parse.edit import upsert_section
from quenching.specs.parse.epics import open_block
from quenching.specs.parse.sections import approval_version, filled_bodies

FRONT = "---\ntitle: t\ndate: 2027-01-01\n---\n\n"


def info(body: str) -> dict:
    return derive_info({"id": 1, "phase": "plans"}, FRONT + body)


def add(held: dict, heading: str, line: str, date: str = "2027-01-02") -> dict:
    return derive_info(held, execution.append(held, heading, line, date))


def old_writer(held: dict, line: str) -> dict:
    """What `discover` of an older `cq` does: one more line at the end of `## Discoveries`."""
    section = held["sections"].get("Discoveries")
    prior = f"{section['body'].rstrip()}\n" if section else "\n"
    text = upsert_section(held, "Discoveries", f"## Discoveries\n{prior}- {line}\n")[0]
    return derive_info(held, text)


class Route(unittest.TestCase):
    def test_the_prefix_says_the_section_and_a_finding_has_none(self):
        for line, want in (("blocked: a", "Discoveries"), ("unblocked: b", "Discoveries"),
                           ("decision: c", "Design"), ("claim: d", "Execution"),
                           ("promoted: 12", None), ("the cache is slow", None),
                           ("BASE-RED: x fails", None)):
            self.assertEqual(want, execution.route(line), line)


class Append(unittest.TestCase):
    def test_a_decision_goes_under_its_own_sub_heading_and_stays_there(self):
        held = info("## Design\n\nThe design.\n\n### Map\n\n- a file\n\n## Tasks\n\n- [ ] 1.1 x\n")
        held = add(held, "Design", "decision: one")
        held = add(held, "Design", "decision: two")
        self.assertEqual(
            "The design.\n\n### Map\n\n- a file\n\n### Decisions during the build\n\n"
            "- 2027-01-02 — decision: one\n- 2027-01-02 — decision: two",
            held["sections"]["Design"]["body"].strip())
        self.assertIn("decision: two\n\n## Tasks\n", held["text"])

    def test_a_later_sub_heading_keeps_its_own_lines(self):
        held = info("## Design\n\n### Decisions during the build\n\n- 2027-01-01 — decision: a\n\n"
                    "### Map\n\n- a file\n")
        body = add(held, "Design", "decision: b")["sections"]["Design"]["body"]
        self.assertLess(body.index("decision: b"), body.index("### Map"))

    def test_neither_record_changes_what_was_approved(self):
        held = info("## Design\n\nThe design.\n")
        version = lambda i: approval_version(1, "t", filled_bodies(i["sections"]), "/")
        for heading, line in (("Execution", "files-added: a"), ("Discoveries", "blocked: a")):
            self.assertEqual(version(held), version(add(held, heading, line)), heading)
        self.assertNotEqual(version(held), version(add(held, "Design", "decision: a")))


class Mixed(unittest.TestCase):
    def test_the_old_lines_and_the_new_ones_are_read_together(self):
        held = info("## Discoveries\n\n- files-added: task 1.1 + a.py — why\n- decision: old\n"
                    "- the cache is slow\n- blocked: no vendor\n- unblocked: use the other\n")
        held = add(held, "Execution", "files-added: task 1.1 + b.py — why")
        held = add(held, "Design", "decision: new")
        self.assertEqual(["- files-added: task 1.1 + a.py — why",
                          "- files-added: task 1.1 + b.py — why"], execution.record_lines(held))
        self.assertEqual(["- decision: old", "- 2027-01-02 — decision: new"],
                         execution.decision_lines(held))
        self.assertEqual(["- files-added: task 1.1 + a.py — why", "- the cache is slow"],
                         execution.old_notes(held))

    def test_two_versions_block_interleave(self):
        new = lambda held, line: add(held, "Discoveries", line)
        for first, second in ((old_writer, new), (new, old_writer)):
            held = first(info("## Design\n\nd\n"), "blocked: no vendor")
            self.assertEqual("no vendor", open_block(held))
            held = second(held, "unblocked: use the other")
            self.assertIsNone(open_block(held), held["text"])
            held = first(second(held, "blocked: again"), "unblocked: done")
            self.assertIsNone(open_block(held), held["text"])
            self.assertEqual("last", open_block(second(held, "blocked: last")))


if __name__ == "__main__":
    unittest.main()
