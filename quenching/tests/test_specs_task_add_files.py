"""`task --add-files` — the one way the `files:` of an approved, still open task grows: it only
adds, records why in `## Discoveries`, and the `sp-tasks-frozen` refusal hands the ready call."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.commands import task as task_module
from quenching.specs.commands.output import Emitter
from quenching.specs.mcp import ToolArgs, _w_task
from quenching.specs.parse.tasks import parse_tasks
from test_specs_section_write import APPROVED_SPEC, _Workspace

SPEC = APPROVED_SPEC.replace("files: a.py\n", "files: src/a.py\n") + (
    "- [x] 2.2 Pronta\n      files: src/b.py\n"
    "- [x] 2.3 Fora — descoped: não vale\n      files: src/c.py\n"
    "- [ ] 2.4 Sem repositório\n      files: (operational)\n"
    "- [ ] 2.5 Na linha — files: man/x.md\n")


class AddFiles(_Workspace):
    spec_text = SPEC

    def add(self, ident="2.1", files=("src/d.py",), reason="o teste mora ali", **kw):
        self.write_spec(SPEC)
        values = dict(spec="1", json=True, check=None, uncheck=None, block=None, descope=None,
                      add_files=ident, file=list(files), reason=reason, subject=None,
                      commit=None, replaced_by=None)
        buf = io.StringIO()
        with mock.patch.object(task_module, "open_backend", lambda _r: (self.backend, {})), \
                redirect_stdout(buf):
            code = task_module.cmd_task(SimpleNamespace(**{**values, **kw}), self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def files_of(self, ident):
        text = self.run_section(heading="Tasks")[1]["body"]
        return next(t["files"] for t in parse_tasks(f"## Tasks\n\n{text}\n") if t["id"] == ident)

    def test_adds_and_records_when_and_by_whom(self):
        self.backend.author = lambda: "pessoa"
        code, obj = self.add(files=("src/d.py", "new/dir/e.py"))
        self.assertEqual(code, 0, obj)
        self.assertEqual(self.files_of("2.1"), ["src/a.py", "src/d.py", "new/dir/e.py"])
        self.assertRegex(self.run_section(heading="Discoveries")[1]["body"],
                         r"files-added: task 2\.1 \+ src/d\.py, new/dir/e\.py — o teste mora ali "
                         r"\(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ, pessoa\)")

    def test_an_odd_author_name_stays_out_of_the_line(self):
        for name in ("a\rb", "a\u2028b", "a (2020-01-01T00:00:00Z, b)"):
            self.backend.author = lambda name=name: name
            _, got = self.add(files=(f"src/{len(name)}.py",))
            self.assertTrue(got["ok"], got)
            said = self.run_section(heading="Discoveries")[1]["body"]
            for odd in ("\r", "\u2028", "(2020-01-01"):
                self.assertNotIn(odd, said)

    def test_a_file_added_first_widens_nothing(self):
        self.assertEqual(self.add(files=("pkg/zz",))[0], 0)
        for path in ("pkg/**", "pkg/*", "pkg/"):
            with self.subTest(path=path):
                text = self.run_section(heading="Tasks")[1]["body"]
                self.assertIn("pkg/zz", text)
                values = dict(spec="1", json=True, check=None, uncheck=None, block=None,
                              descope=None, add_files="2.1", file=[path], reason="r",
                              subject=None, commit=None, replaced_by=None)
                buf = io.StringIO()
                with mock.patch.object(task_module, "open_backend",
                                       lambda _r: (self.backend, {})), redirect_stdout(buf):
                    code = task_module.cmd_task(SimpleNamespace(**values), self.root, Emitter())
                self.assertEqual((code, json.loads(buf.getvalue())["code"]),
                                 (2, "sp-files-path-refused"))

    def test_an_existing_directory_is_refused(self):
        os.makedirs(os.path.join(self.root, "src", "sub"), exist_ok=True)
        self.assertEqual(self.add(files=("src/sub",))[1]["code"], "sp-files-path-refused")

    def test_the_placeholder_is_not_a_reason(self):
        self.assertEqual(self.add(reason="<why>")[1]["code"], "sp-no-reason")

    def test_an_inline_declaration_keeps_its_entries_and_text(self):
        code, obj = self.add("2.5", ("man/y.md",))
        self.assertEqual(code, 0, obj)
        self.assertEqual(self.files_of("2.5"), ["man/x.md", "man/y.md"])

    def test_refusals_write_nothing(self):
        cases = (("2.2", "src/d.py"), ("2.3", "src/d.py"), ("2.4", "src/d.py"),
                 ("2.1", "../x.py"), ("2.1", "/etc/passwd"), ("2.1", "~/x"),
                 ("2.1", "src/../../x"), ("2.1", "*"), ("2.1", "**/*.py"), ("2.1", "src*/x"),
                 ("2.1", "src/*.py"), ("2.1", "src/"), ("2.1", "."), ("2.1", "s?c/x"),
                 ("2.1", "src/x.py — verify: true"), ("2.1", "src/x.py, y.py"),
                 ("2.1", "src/x (operational)"), ("2.1", "src/x\ny"))
        for ident, path in cases:
            with self.subTest(ident=ident, path=path):
                code, obj = self.add(ident, (path,))
                self.assertNotEqual(code, 0, obj)
                self.assertNotIn("files-added",
                                 self.run_section(heading="Discoveries")[1].get("body", ""))

    def test_reason_is_required(self):
        code, obj = self.add(reason=None)
        self.assertEqual(obj["code"], "sp-no-reason")

    def test_the_tool_passes_each_file(self):
        argv = _w_task({"spec": 1, "action": "add-files", "task": "2.1", "reason": "r",
                        "files": ["src/d.py", "src/e.py"]})
        self.assertEqual(argv[3:], ["--add-files", "2.1", "--reason", "r",
                                    "--file=src/d.py", "--file=src/e.py"])

    def test_the_tool_refuses_an_empty_reason_and_a_string_for_the_list(self):
        call = {"spec": 1, "action": "add-files", "task": "2.1", "reason": "r",
                "files": ["src/d.py"]}
        for label, change, said in (("empty reason", {"reason": ""}, "`reason` is required"),
                                    ("blank reason", {"reason": " "}, "`reason` must be"),
                                    ("string", {"files": "src/d.py"}, "`files` must be a list")):
            with self.subTest(label), self.assertRaisesRegex(ToolArgs, said):
                _w_task({**call, **change})

    def test_an_absent_task_is_refused(self):
        code, obj = self.add("9.9")
        self.assertEqual((code, obj["code"]), (1, "sp-unknown-task"), obj)


class TheFrozenRefusalHandsTheCall(_Workspace):
    spec_text = SPEC

    def rewrite(self, old, new):
        self.write_spec(SPEC)
        tasks = self.run_section(heading="Tasks")[1]["body"]
        return self.run_section(heading="Tasks", write=True, stdin=tasks.replace(old, new))[1]

    def test_only_added_files(self):
        obj = self.rewrite("files: src/a.py", "files: src/a.py, src/d.py")
        self.assertEqual(obj["code"], "sp-tasks-frozen")
        self.assertEqual(obj["calls"], [{"verb": "task", "spec": 1, "action": "add-files",
                                         "task": "2.1", "files": ["src/d.py"],
                                         "reason": "<why>"}])
        self.assertIn('action="add-files"', obj["message"])

    def test_added_files_on_an_inline_declaration(self):
        obj = self.rewrite("files: man/x.md", "files: man/x.md, man/y.md")
        self.assertEqual([c["files"] for c in obj["calls"]], [["man/y.md"]])

    def test_anything_else_gets_no_call(self):
        for label, old, new in (
                ("removed", "files: src/a.py", "files: src/d.py"),
                ("verify too", "files: src/a.py\n      verify: python -m unittest",
                 "files: src/a.py, src/d.py\n      verify: true"),
                ("checked", "files: src/b.py", "files: src/b.py, src/d.py"),
                ("wide", "files: src/a.py", "files: src/a.py, **")):
            with self.subTest(label):
                obj = self.rewrite(old, new)
                self.assertEqual(obj["code"], "sp-tasks-frozen")
                self.assertNotIn("calls", obj)


if __name__ == "__main__":
    unittest.main()
