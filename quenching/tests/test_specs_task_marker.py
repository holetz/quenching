"""A task box under another marker, or a broken one, in `## Tasks` (spec 2560).

The task grammar reads `- [ ] title` alone, so every other spelling vanished from every count: `validate`
conformed, `next` answered "all tasks complete" and `promote --outcome done` archived unfinished
work. Each of them now refuses the line as `sp-task-malformed`."""
import argparse
import contextlib
import importlib
import io
import json
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.output import Emitter
from quenching.specs.commands.validate import validate_spec
from quenching.specs.parse.tasks import malformed_tasks, parse_tasks
from test_specs_promote_gate import _document
from test_specs_section_write import SPEC, _Workspace

next_module = importlib.import_module("quenching.specs.commands.next")
promote_module = importlib.import_module("quenching.specs.commands.promote")
read_module = importlib.import_module("quenching.specs.commands.read")

DONE = "### 1. A\n\n- [x] 1.1 a\n"
BAD_LINES = ("* [ ] 1.2 b", "+ [ ] 1.3 c", "1. [ ] 1.4 d", "2) [ ] 1.5 e", "* [x] 1.6 f",
             "+ [!] 1.7 g — blocked: h", "  * [ ] 1.8 i", "* [ ]",
             "- [] 1.9 j", "-[ ] 1.10 k", "- [  ] 1.11 l", "- [ ]1.12 m", "- [x]1.13 n", "-[x] 1.14 o",
             "- [ x ] 1.15 p", "-  [ ] 1.16 q", "- [ ]", "  - [] 1.17 r", "*[ ] 1.18 s", "1.[] 1.19 t",
             "- [!]1.20 u", "- [x]**1.21** v")
BAD = DONE + "\n".join(BAD_LINES) + "\n"
LEGAL = (DONE + "  * [link](x)\n  * [x](https://example.com)\n  1. passo\n  + [ab] nota\n"
         "* [link](x)\n- [link](u)\n- [x](u)\n- [x][ref]\n- [1]\n- [xx] nota\n- [!NOTE] nota\n"
         "*[x]* nota\n-- [ ] nota\n\n```\n* [ ] exemplo\n- [] exemplo\n```\n\n<!--\n* [ ] comentado\n-->\n"
         "~~~~\n~~~\n1. [ ] exemplo\n~~~~\n")
# A closed fence inside a task is an example at any indent, also when a sub-item opens it.
FENCED = {
    "4 spaces": "    ```\n    * [ ] ex\n    ```\n",
    "6 spaces": "      ```sh\n      - [] ex\n      ```\n",
    "a tab": "\t```\n\t* [ ] ex\n\t```\n",
    "tilde": "    ~~~\n    * [ ] ex\n    ```\n    * [ ] ex\n    ~~~\n",
    "longer mark": "    ````\n    ```\n    * [ ] ex\n    ```\n    ````\n",
    "sub-item": "  - ```\n    * [ ] ex\n    ```\n",
    "under a sub-item": "  - nota\n    ~~~\n    * [ ] ex\n\n    - [] ex\n    ~~~\n",
}
# Never closed, or no fence at all: the line after it is judged.
UNCLOSED = {
    "4 spaces": "    ```\n    ex\n",
    "sub-item": "  - ```\n    ex\n",
    "a later fence is not its close": "    ```\n    ex\n* [ ] 1.2 b\n- [x] 1.3 c\n    ```\n    ex\n    ```\n",
    "column 0": "```\nex\n",
    "inline code": "    ```ex```\n",
}
# `REAL` is open work that a later fence must not swallow.
LATER_FENCE = {
    "6 spaces": "      ```\n      make a\n  * [ ] REAL\n      ```\n      make b\n      ```\n",
    "4 spaces": "    ```\n    make a\n  - [] REAL\n    ```\n    make b\n    ```\n",
    "sub-item": "  - ```\n    make a\n  * [ ] REAL\n    ```\n    make b\n    ```\n",
    "a mark left of the item": "    ```\n    ex\n ```\n  ````\n   - [] REAL\n````\nex\n````\n",
    "a mark too deep to close": "    ```\n        ```\n    ```\n    make\n\n    1. [ ] REAL\n    ````\n",
    "an item deeper than the fence": "\n\t1. nota\n      ~~~\n        - [ ]REAL\n      ~~~\n",
    "a mark that is only text": "\t1. nota\n      - ```\n        - [] REAL\n        ```\n",
}


def with_tasks(body):
    return SPEC.rstrip("\n") + "\n\n## Tasks\n\n" + body


class TheDetection(unittest.TestCase):
    def test_each_marker_is_named_with_its_document_line(self):
        text = with_tasks(BAD)
        found = malformed_tasks(text)
        self.assertEqual([t["text"] for t in found], [line.strip() for line in BAD_LINES])
        lines = text.split("\n")
        for t in found:
            self.assertEqual(lines[t["line"] - 1].strip(), t["text"])

    def test_they_are_refused_and_never_accepted_as_tasks(self):
        self.assertEqual([t["id"] for t in parse_tasks(with_tasks(BAD))], ["1.1"])

    def test_lists_links_fences_and_comments_are_legal(self):
        self.assertEqual(malformed_tasks(with_tasks(LEGAL)), [])

    def test_a_closed_fence_inside_a_task_hides_only_its_own_lines(self):
        for label, fenced in FENCED.items():
            with self.subTest(label):
                self.assertEqual(malformed_tasks(with_tasks(DONE + fenced)), [])
                for real in ("* [ ] 1.2 b", "  - [] 1.2 b"):
                    found = malformed_tasks(with_tasks(DONE + fenced + real + "\n"))
                    self.assertEqual([t["text"] for t in found], [real.strip()])

    def test_a_fence_never_closed_hides_nothing(self):
        for label, opened in UNCLOSED.items():
            with self.subTest(label):
                found = malformed_tasks(with_tasks(DONE + opened + "* [ ] 1.2 b\n"))
                self.assertIn("* [ ] 1.2 b", [t["text"] for t in found])
                if "later" in label:
                    self.assertEqual(len(found), 2)

    def test_a_later_fence_does_not_hide_open_work(self):
        for label, body in LATER_FENCE.items():
            with self.subTest(label):
                found = " ".join(t["text"] for t in malformed_tasks(with_tasks(DONE + body)))
                self.assertIn("REAL", found)

    def test_a_mark_indented_inside_a_column_0_fence_does_not_close_it(self):
        body = DONE + "```\n    ```\n* [ ] ex\n```\n"
        self.assertEqual(malformed_tasks(with_tasks(body)), [])

    def test_only_the_tasks_section_is_judged(self):
        self.assertEqual(malformed_tasks(SPEC + "\n* [ ] fora\n"), [])


class ValidateAndWrite(_Workspace):
    def findings(self, phase):
        s = {"id": 1, "folder": phase, "path": f"{phase}/1", "phase": phase}
        return [f for f in validate_spec(self.backend, s, repo=None)
                if f["code"] == "sp-task-malformed"]

    def test_an_open_spec_errs_and_an_archived_one_only_warns(self):
        self.write_spec(with_tasks(BAD))
        for phase, severity in (("plans", "error"), ("archive", "warn")):
            found = self.findings(phase)
            self.assertEqual([f["severity"] for f in found], [severity] * len(BAD_LINES))
            self.assertIn("`- `", found[0]["remedy"])

    def test_a_legal_list_raises_nothing(self):
        self.write_spec(with_tasks(LEGAL))
        self.assertEqual(self.findings("plans"), [])

    def test_the_write_refuses_and_leaves_the_spec(self):
        for line in BAD_LINES:
            with self.subTest(line):
                code, obj = self.run_section(heading="Tasks", write=True, stdin=DONE + line + "\n")
                self.assertEqual((code, obj["code"]), (2, "sp-task-malformed"))
                self.assertIn("replace the list marker", obj["message"])
                self.assertEqual(self.state("Tasks"), "absent")

    def test_the_write_accepts_a_legal_list(self):
        code, obj = self.run_section(heading="Tasks", write=True, stdin=LEGAL)
        self.assertEqual(code, 0, obj)

    def test_another_section_is_still_writable_beside_a_malformed_task(self):
        self.write_spec(with_tasks(BAD))
        code, obj = self.run_section(heading="Risks", write=True, stdin="- none — teste\n")
        self.assertEqual(code, 0, obj)

    def test_an_approved_spec_takes_the_correction(self):
        self.write_spec(with_tasks(DONE + "* [ ] 1.2 b\n").replace(
            "date: 2026-08-15\n", "date: 2026-08-15\napproved: {date: 2026-08-15, by: human}\n"))
        code, obj = self.run_section(heading="Tasks", write=True, stdin=DONE + "- [ ] 1.2 b\n")
        self.assertEqual(code, 0, obj)


class TheVerbsThatCallWorkFinished(unittest.TestCase):
    """`next`, `promote` and `status` over a spec whose only READ task is checked."""

    def setUp(self):
        self.backend = MemoryBackend()
        for module in (next_module, promote_module, read_module):
            p = patch.object(module, "open_backend", return_value=(self.backend, {}))
            p.start()
            self.addCleanup(p.stop)

    def spec(self, tasks):
        self.backend.create_spec("plans", _document(tasks))
        return max(self.backend.docs)

    def call(self, verb, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verb(argparse.Namespace(json=True, **kw), ".", Emitter())
        return code, json.loads(buf.getvalue())

    def next(self, spec):
        return self.call(next_module.cmd_next, spec=spec, front=False)

    def promote(self, spec, **kw):
        return self.call(promote_module.cmd_promote, **{
            "spec": spec, "to": "archive", "outcome": "done", "force": False, "dry_run": True, **kw})

    def test_next_refuses_instead_of_calling_the_spec_complete(self):
        for line in BAD_LINES:
            with self.subTest(line):
                code, obj = self.next(self.spec("- [x] 1.1 a\n" + line + "\n"))
                self.assertEqual((code, obj["code"]), (2, "sp-task-malformed"))
                self.assertEqual(obj["malformedTasks"][0]["text"], line.strip())

    def test_promote_done_refuses_and_force_does_not_waive(self):
        for line in BAD_LINES:
            for kw in ({}, {"force": True}, {"dry_run": False}):
                with self.subTest(line, **kw):
                    spec = self.spec("- [x] 1.1 a\n" + line + "\n")
                    code, obj = self.promote(spec, **kw)
                    self.assertEqual((code, obj["code"]), (2, "sp-task-malformed"))
                    self.assertEqual(self.backend.docs[spec][0], "plans")

    def test_abandoned_is_still_allowed(self):
        code, obj = self.promote(self.spec(BAD), outcome="abandoned")
        self.assertEqual(code, 0, obj)

    def test_status_agrees_with_promote(self):
        for tasks, accepted in ((BAD, False), (LEGAL, True)):
            spec = self.spec(tasks)
            code, obj = self.call(read_module.cmd_status, spec=spec)
            self.assertEqual(code, 0, obj)
            self.assertEqual(obj["promote"]["ok"], accepted)
            self.assertEqual(self.promote(spec)[0] == 0, accepted)

    def test_promote_refuses_open_work_between_two_fences(self):
        for label, body in LATER_FENCE.items():
            with self.subTest(label):
                spec = self.spec("- [x] 1.1 a\n" + body)
                for code, obj in (self.next(spec), self.promote(spec)):
                    self.assertEqual((code, obj.get("code")), (2, "sp-task-malformed"))
                    self.assertIn("indented at least as far as the fence", obj["message"])

    def test_a_fenced_example_inside_a_task_blocks_no_verb(self):
        for label, fenced in FENCED.items():
            with self.subTest(label):
                spec = self.spec("- [x] 1.1 a\n" + fenced)
                code, obj = self.next(spec)
                self.assertEqual((code, obj.get("action")), (0, "promote"), obj)
                self.assertEqual(self.promote(spec)[0], 0)

    def test_a_legal_list_still_completes(self):
        code, obj = self.next(self.spec(LEGAL))
        self.assertEqual((code, obj["action"]), (0, "promote"))


if __name__ == "__main__":
    unittest.main()
