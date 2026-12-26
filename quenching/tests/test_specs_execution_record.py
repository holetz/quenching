"""Where the lines of a build live: blocks in `## Discoveries`, decisions in `## Design`, the proof in
`## Execution`, and a spec written before the split, or across it, read whole."""

import io
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_steps as steps_test
from quenching.specs.backends.git import GitBackend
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

        def version(i):
            return approval_version(1, "t", filled_bodies(i["sections"]), "/")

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
        def new(held, line):
            return add(held, "Discoveries", line)

        for first, second in ((old_writer, new), (new, old_writer)):
            held = first(info("## Design\n\nd\n"), "blocked: no vendor")
            self.assertEqual("no vendor", open_block(held))
            held = second(held, "unblocked: use the other")
            self.assertIsNone(open_block(held), held["text"])
            held = first(second(held, "blocked: again"), "unblocked: done")
            self.assertIsNone(open_block(held), held["text"])
            self.assertEqual("last", open_block(second(held, "blocked: last")))


class Verbs(steps_test.VerbFixture):
    """Over a temporary git store, so the registry exists."""

    def setUp(self):
        super().setUp()
        self.one = self.spec("um")
        self.write("Design", "The design.\n")
        self.write("Tasks", "- [ ] 1.1 do it\n      files: a.py\n")

    def write(self, heading: str, body: str) -> None:
        with mock.patch("sys.stdin", io.StringIO(body)):
            self.assertEqual(0, self.cli("section", self.one, heading, "--write")[0])

    def read(self) -> dict:
        return GitBackend(self.path).read_spec(int(self.one))[0]

    def body(self, heading: str) -> str:
        return (self.read()["sections"].get(heading) or {}).get("body", "")

    def discover(self, line: str) -> dict:
        code, said = self.cli("discover", self.one, line)
        self.assertEqual(0, code, said)
        return said

    def test_each_line_goes_to_its_section(self):
        for line, heading in (("blocked: no vendor", "Discoveries"), ("claim: taken", "Execution"),
                              ("decision: keep it", "Design")):
            self.discover(line)
            self.assertIn(line, self.body(heading))
            self.assertEqual(1, self.read()["text"].count(line), line)
        self.assertIn("### Decisions during the build", self.body("Design"))

    def test_a_finding_is_refused_with_the_command_that_keeps_it(self):
        tip = self.remote_tip()
        for line in ("the cache is slow", "promoted: 12"):
            code, said = self.cli("discover", self.one, line)
            self.assertEqual((2, "sp-discover-finding"), (code, said["code"]), said)
            self.assertIn(f"cq specs finding-new --stage build --spec {self.one}", said["message"])
        self.assertEqual(tip, self.remote_tip())

    def test_spec_built_across_the_version(self):
        self.write("Discoveries", "- files-added: task 1.1 + b.py — before\n- blocked: no vendor\n")
        self.assertEqual("no vendor", open_block(self.read()))
        code, said = self.cli("task", "--spec", self.one, "--add-files", "1.1", "--file", "c.py",
                              "--reason", "after")
        self.assertEqual(0, code, said)
        self.discover("unblocked: use the other")
        held = self.read()
        self.assertEqual(["b.py", "c.py"],
                         [line.split("+ ")[1].split(" ")[0] for line in execution.record_lines(held)])
        self.assertIsNone(open_block(held))
        self.assertNotIn("c.py", self.body("Discoveries"))

    def test_a_reopened_task_records_its_reason_in_execution(self):
        self.assertEqual(0, self.cli("task", "--spec", self.one, "--check", "1.1")[0])
        code, said = self.cli("task", "--spec", self.one, "--uncheck", "1.1", "--reason", "reverted")
        self.assertEqual(0, code, said)
        self.assertIn("task 1.1 unchecked: reverted", self.body("Execution"))
        self.assertEqual("", self.body("Discoveries"))


if __name__ == "__main__":
    unittest.main()
