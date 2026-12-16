"""Every reader that counts `## Tasks` over a line the grammar does not read (spec 2563).

Spec 2560 made `next --spec`, `promote`, `validate` and `status --spec` refuse the line. The other
readers still counted only what they read, so an epic was finished with a member never launched."""
import argparse
import contextlib
import importlib
import io
import json
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.output import Emitter
from test_specs_promote_gate import _document

MODULES = {name: importlib.import_module(f"quenching.specs.commands.{name}")
           for name in ("epic", "next", "read")}
BAD = "* [ ] 1.2 b"
HALF = f"- [x] 1.1 a\n{BAD}\n"
DONE = "- [x] 1.1 a\n"


class _Readers(unittest.TestCase):
    """The verbs over a memory store and an empty directory: no store, network or session."""

    modules = MODULES

    def setUp(self):
        self.backend = MemoryBackend()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = root.name
        for module in self.modules.values():
            p = patch.object(module, "open_backend", return_value=(self.backend, {}))
            p.start()
            self.addCleanup(p.stop)

    def spec(self, tasks, phase="plans", fm="approved: {date: 2026-08-15, by: human}\n"):
        text = _document(tasks).replace("---\n", "---\n" + fm, 1)
        self.backend.create_spec(phase, text)
        return max(self.backend.docs)

    def call(self, verb, as_json=True, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verb(argparse.Namespace(json=as_json, **kw), self.root, Emitter())
        return code, json.loads(buf.getvalue()) if as_json else buf.getvalue()


class TheEpic(_Readers):
    def setUp(self):
        super().setUp()
        self.done = self.spec(DONE, "archive", "outcome: done\n")
        self.open = self.spec("- [ ] 1.1 a\n")

    def epic(self, last, phase="plans", fm=""):
        return self.spec(f"- [ ] S1 One — spec: #{self.done}\n{last}\n", phase, fm)

    def next(self, epic, **kw):
        return self.call(MODULES["next"].cmd_next, spec=None, front=False, epic=epic, **kw)

    def status(self, epic, **kw):
        return self.call(MODULES["read"].cmd_status, spec=None, epic=epic, **kw)

    def test_a_malformed_member_line_never_finishes_the_epic(self):
        line = f"* [ ] S2 Two — spec: #{self.open}"
        epic = self.epic(line)
        code, obj = self.next(epic)
        self.assertEqual((code, obj["finished"], obj["remaining"]), (0, False, 1))
        self.assertEqual(obj["malformedTasks"][0]["text"], line)
        code, obj = self.status(epic)
        self.assertEqual((obj["progress"]["done"], obj["progress"]["total"]), (1, 2))
        self.assertEqual(obj["malformedTasks"][0]["text"], line)
        _, obj = self.call(MODULES["read"].cmd_status, spec=epic)
        self.assertEqual(obj["composition"]["progress"]["total"], 2)
        for text in (self.next(epic, as_json=False)[1], self.status(epic, as_json=False)[1],
                     self.call(MODULES["read"].cmd_status, as_json=False, spec=epic)[1]):
            self.assertIn(line, text)
            self.assertNotIn("every item is done", text)

    def test_an_epic_with_only_malformed_lines_is_not_done(self):
        epic = self.spec(f"* [ ] S1 One — spec: #{self.open}\n")
        self.assertFalse(self.next(epic)[1]["finished"])
        self.assertNotIn("every item is done", self.next(epic, as_json=False)[1])

    def test_the_other_ready_members_are_still_offered(self):
        epic = self.epic(f"- [ ] S2 Two — spec: #{self.open}\n* [ ] S3 Three — spec: #9")
        self.assertEqual([r["label"] for r in self.next(epic)[1]["ready"]], ["S2"])

    def test_a_member_next_refuses_is_held_and_not_offered(self):
        epic = self.epic(f"- [ ] S2 Two — spec: #{self.spec(HALF)}")
        obj = self.next(epic)[1]
        self.assertEqual((obj["ready"], obj["finished"]), ([], False))
        held = self.status(epic)[1]["blocked"][0]
        self.assertEqual((held["label"], held["status"]), ("S2", "blocked"))
        self.assertIn(BAD, held["reasons"][0])

    def test_an_archived_document_does_not_hold_the_epic(self):
        old = self.spec(HALF, "archive", "outcome: done\n")
        self.assertTrue(self.next(self.epic(f"- [ ] S2 Two — spec: #{old}"))[1]["finished"])
        archived = self.epic("* [ ] S2 Two — spec: #9", "archive", "outcome: done\n")
        self.assertTrue(self.next(archived)[1]["finished"])

    def test_a_clean_epic_gains_no_field(self):
        epic = self.epic(f"- [ ] S2 Two — spec: #{self.done}")
        for obj in (self.next(epic)[1], self.status(epic)[1]):
            self.assertNotIn("malformedTasks", obj)
        self.assertTrue(self.next(epic)[1]["finished"])

    def test_link_add_refuses_instead_of_giving_the_label_twice(self):
        epic = self.epic("* [ ] S2 Two — spec: #9")
        code, obj = self.call(MODULES["epic"].cmd_epic, link_cmd="add", epic=epic, spec=self.open,
                              after=None, group=None, label=None)
        self.assertEqual((code, obj["code"]), (2, "sp-task-malformed"))


if __name__ == "__main__":
    unittest.main()
