"""A task that only runs the repository gate but declares globbed `files:` commits nothing, and
the verifier FAILs it for the missing sha. `validate` names it before `approved`, and the tick
names the way out after it."""
import argparse
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import task as task_module
from quenching.specs.commands.output import Emitter
from quenching.specs.commands.validate import validate_spec
from quenching.specs.schema import capture_form

GATE = "bash scripts/gate.sh"
CODE = "sp-gate-task-files"


def _doc(tasks_body: str) -> str:
    doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
           .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
    return doc + "\n## Tasks\n\n### 1. Build\n\n" + tasks_body + "\n"


class GateTaskWithGlobFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        config = pathlib.Path(self.repo, ".agents", "quenching.json")
        config.parent.mkdir()
        config.write_text(json.dumps({"proof": {"cost": {"scopes": {
            "task": "make quick", "close": "SCOPE=affected " + GATE, "ci": GATE}}}}))

    def findings(self, files: str, verify: str, box: str = " ") -> list[dict]:
        backend = MemoryBackend()
        backend.create_spec("plans", _doc(f"- [{box}] 1.1 Gate\n      files: {files}\n"
                                          f"      verify: {verify}\n"))
        found = validate_spec(backend, backend.list_specs()[0], repo=self.repo)
        return [f for f in found if f["code"] == CODE]

    def test_a_declared_gate_over_globs_is_warned(self):
        for verify in (GATE, "SCOPE=affected  " + GATE):
            with self.subTest(verify=verify):
                found = self.findings("tests/**, src/*.py", verify)
                self.assertEqual([(f["severity"], f["task"]) for f in found], [("warn", "1.1")])
                self.assertIn("(operational)", found[0]["remedy"])

    def without_proof_module(self, declared: bool) -> list[tuple[str, str]]:
        if not declared:
            pathlib.Path(self.repo, ".agents", "quenching.json").write_text("{}")
        backend = MemoryBackend()
        backend.create_spec("plans", _doc(f"- [ ] 1.1 Gate\n      files: tests/**\n"
                                          f"      verify: {GATE}\n"))
        with mock.patch.dict(sys.modules, {"quenching.proof.config": None}):
            found = validate_spec(backend, backend.list_specs()[0], repo=self.repo)
        return [(f["code"], f["severity"]) for f in found if f["code"].startswith("sp-gate-task")]

    def test_without_the_proof_module_only_a_declaring_repository_is_told(self):
        self.assertEqual(self.without_proof_module(declared=True),
                         [("sp-gate-task-unchecked", "warn")])
        self.assertEqual(self.without_proof_module(declared=False), [])

    def test_the_neighbours_stay_quiet(self):
        for files, verify, box in (("(operational)", GATE, " "),
                                   ("src/a.py", GATE, " "),
                                   ("tests/**, src/a.py", GATE, " "),
                                   ("tests/**", "make quick", " "),
                                   ("tests/**", GATE, "x")):
            with self.subTest(files=files, verify=verify, box=box):
                self.assertEqual(self.findings(files, verify, box), [])


class TickWithNoCommit(unittest.TestCase):
    def check(self, body: str, *anchor: str) -> list[dict]:
        backend = MemoryBackend()
        backend.create_spec("plans", _doc(body))
        ident = backend.list_specs()[0]["id"]
        out = io.StringIO()
        with mock.patch.object(task_module, "open_backend", return_value=(backend, None)), \
                contextlib.redirect_stdout(out):
            args = argparse.Namespace(spec=str(ident), check="1.1", uncheck=None, block=None,
                                      descope=None, subject=None, commit=None, reason=None,
                                      replaced_by=None, json=True)
            for flag in anchor:
                setattr(args, flag, {"commit": "abc1234", "subject": "a subject"}[flag])
            self.assertEqual(task_module.cmd_task(args, ".", Emitter()), 0)
        return json.loads(out.getvalue())["warnings"]

    def test_a_task_with_paths_and_no_commit_names_the_way_out(self):
        found = self.check("- [ ] 1.1 Gate\n      files: tests/**\n")
        self.assertEqual([w["code"] for w in found], ["sp-task-no-commit"])
        for part in ("(operational)", "--descope 1.1", "--replaced-by"):
            self.assertIn(part, found[0]["remedy"])

    def test_an_anchored_or_operational_tick_is_quiet(self):
        paths = "- [ ] 1.1 Gate\n      files: tests/**\n"
        self.assertEqual(self.check(paths, "commit"), [])
        self.assertEqual(self.check(paths, "subject"), [])
        self.assertEqual(self.check(paths + "      commit: abc1234\n"), [])
        self.assertEqual(self.check("- [ ] 1.1 Gate\n      files: (operational)\n"), [])


if __name__ == "__main__":
    unittest.main()
