"""A task that only runs the repository gate but declares globbed `files:` commits nothing, and
the verifier FAILs it for the missing sha. `validate` names it before `approved`."""
import json
import pathlib
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.memory import MemoryBackend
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

    def test_the_neighbours_stay_quiet(self):
        for files, verify, box in (("(operational)", GATE, " "),
                                   ("src/a.py", GATE, " "),
                                   ("tests/**, src/a.py", GATE, " "),
                                   ("tests/**", "make quick", " "),
                                   ("tests/**", GATE, "x")):
            with self.subTest(files=files, verify=verify, box=box):
                self.assertEqual(self.findings(files, verify, box), [])


if __name__ == "__main__":
    unittest.main()
