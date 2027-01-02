"""`section --write --append`, and what a replacement that drops lines answers."""
import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as git_store
from quenching.specs import mcp
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import granular
from quenching.specs.commands.cli import build_parser
from quenching.specs.commands.output import Emitter
from test_specs_section_write import _Args, _Workspace

SPEC = """---
title: Alpha
date: 2026-08-15
---

# Alpha

## Problem

O problema.

## Design

O desenho.

- 2026-01-01: a primeira.
"""

APPROVED = SPEC.replace("date: 2026-08-15\n", "date: 2026-08-15\napproved: {date: 2026-08-15, by: human}\n") + """
## Tasks

### 1. Uma

- [ ] 1.1 Feita
      verify: true
"""


class TheAppend(_Workspace):
    spec_text = SPEC

    def text(self):
        info, error = self.backend.read_spec(1)
        self.assertFalse(error, error)
        return info["text"]

    def body(self, heading):
        return self.run_section(heading=heading)[1]["sections"][0]["body"].strip()

    def append(self, heading, addition, **kw):
        return self.run_section(heading=heading, write=True, append=True, stdin=addition, **kw)

    def test_keeps_every_line_and_ends_with_the_new_text(self):
        code, obj = self.append("Design", "- 2026-01-02: a segunda.\n")
        self.assertEqual(code, 0, obj)
        self.assertNotIn("removed", obj)
        self.assertEqual(self.body("Design"),
                         "O desenho.\n\n- 2026-01-01: a primeira.\n- 2026-01-02: a segunda.")

    def test_answers_appended_not_replaced(self):
        self.assertEqual("appended", self.append("Design", "Mais.\n")[1]["action"])

    def test_prose_is_joined_with_a_blank_line(self):
        self.append("Design", "Mais prosa.\n")
        self.assertTrue(self.body("Design").endswith("a primeira.\n\nMais prosa."))

    def test_creates_an_absent_section_and_keeps_an_explicit_none(self):
        code, obj = self.append("Risks", "- none — nada\n")
        self.assertEqual((code, obj["action"]), (0, "created"), obj)
        self.append("Risks", "- um risco\n")
        self.assertEqual(self.body("Risks"), "- none — nada\n- um risco")

    def test_every_section_of_a_stream_is_appended(self):
        code, obj = self.append("Problem,Design", "## Problem\n\nB.\n\n## Design\n\n- c\n")
        self.assertEqual(code, 0, obj)
        self.assertEqual(self.body("Problem"), "O problema.\n\nB.")
        self.assertTrue(self.body("Design").endswith("- c"))

    def test_refuses_scope_clear_and_expect_and_writes_nothing(self):
        before = self.text()
        for extra in ({"scope": "global"}, {"clear": True}, {"expect": "x"}, {"write": False}):
            with self.subTest(extra):
                args = {"heading": "Handoff" if "scope" in extra else "Design", "write": True,
                        "append": True, "stdin": "x\n", **extra}
                code, obj = self.run_section(**args)
                self.assertEqual((code, obj["code"]), (2, "sp-append-conflict"), obj)
                self.assertEqual(self.text(), before)

    def test_a_task_appended_after_approval_passes_the_frozen_check(self):
        self.write_spec(APPROVED)
        code, obj = self.append("Tasks", "- [ ] 1.2 Outra\n      verify: true\n")
        self.assertEqual(code, 0, obj)
        self.assertIn("1.1 Feita", self.text())
        self.assertIn("1.2 Outra", self.text())

    def test_the_command_line_takes_the_flag(self):
        args = build_parser()[0].parse_args(["section", "1", "Design", "--write", "--append"])
        self.assertTrue(args.append)

    def test_the_tool_appends(self):
        payload, failed = mcp.call_tool(
            "specs_section_write", {"spec": 1, "heading": "Design", "body": "- z", "append": True},
            self.root)
        self.assertFalse(failed, payload)
        self.assertTrue(self.body("Design").endswith("a primeira.\n- z"))


class TheWayBack(_Workspace):
    spec_text = SPEC

    def write(self, stdin, **kw):
        return self.run_section(write=True, stdin=stdin, **kw)

    def test_a_replacement_answers_the_lines_it_dropped_and_the_old_text(self):
        code, obj = self.write("O desenho.\nnovo\n", heading="Design")
        self.assertEqual((code, obj["removed"]), (0, 1), obj)
        self.assertEqual(obj["previous"], "O desenho.\n\n- 2026-01-01: a primeira.")

    def test_a_write_that_drops_none_answers_neither(self):
        _, obj = self.write("O desenho.\n\n- 2026-01-01: a primeira.\n- b\n", heading="Design")
        self.assertFalse({"removed", "previous", "restore"} & set(obj), obj)

    def test_the_plural_form_answers_per_row_and_clear_counts(self):
        _, obj = self.write("## Problem\n\nO problema.\n\n## Design\n\nx\n", heading="Problem,Design")
        self.assertEqual([r.get("removed") for r in obj["sections"]], [None, 2])
        _, obj = self.write("", heading="Problem", clear=True)
        self.assertEqual(obj["removed"], 1)


class TheWayBackOnTheGitStore(git_store.GitStoreFixture):
    def test_restore_prints_the_document_as_it_was_before_the_write(self):
        clone = self.clone("a")
        backend = GitBackend(clone)
        backend.create_spec("plans", SPEC)
        spec_id = 1
        before = backend.read_spec(spec_id)[0]["text"]
        buf, stream = io.StringIO(), io.StringIO("outro\n")
        args = _Args(spec=spec_id, heading="Design", write=True)
        with mock.patch.object(granular, "open_backend", lambda _root: (backend, {})), \
                mock.patch("sys.stdin", stream), redirect_stdout(buf):
            code = granular.cmd_section(args, clone, Emitter())
        obj = json.loads(buf.getvalue())
        self.assertEqual((code, obj["removed"]), (0, 2), obj)
        self.assertNotIn("previous", obj)
        back = subprocess.run(["git", "-C", clone, *obj["restore"].split()[1:]],
                              capture_output=True, text=True, check=True).stdout
        self.assertEqual(back, before)


if __name__ == "__main__":
    unittest.main()
