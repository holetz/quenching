"""`cq git audit` does not report `deployRemoved`: the deploy's deleted mirrors stay in `changed`.

The field was a discount inferred from the diff and was removed (spec 2482): a mirror the task's own
deploy deletes is declared in `files:` like any other deleted path."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # run by path from the root too
import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import audit

ROOT = pathlib.Path(__file__).resolve().parents[2]
Q = "quen" + "ching/"  # built, never spelled: no citation names these fixture paths


class DeployRemovedAbsent(unittest.TestCase):
    def test_audit_has_no_deploy_removed(self):
        source = pathlib.Path(audit.__file__).read_text(encoding="utf-8")
        self.assertNotIn("deployRemoved", source)
        self.assertFalse(hasattr(audit, "_deploy_removed"))

    def test_check_4_does_not_cite_it(self):
        text = (ROOT / (Q + "agents/spec-verifier.md")).read_text(encoding="utf-8")
        self.assertNotIn("deployRemoved", text)

    def test_runner_does_not_cite_it(self):
        text = (ROOT / (Q + "agents/spec-runner.md")).read_text(encoding="utf-8")
        self.assertNotIn("deployRemoved", text)


if __name__ == "__main__":
    unittest.main()
