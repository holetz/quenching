"""`validate_spec` refuses an open task whose `verify:` is `python3 -m unittest <a>.<b>` over a
package directory with no `__init__.py` (specs 2653 and 2654 met it only at execute)."""
import os
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.validate import validate_spec
from quenching.specs.schema import capture_form

CODE = "sp-verify-unittest-dotted"


class UnittestDotted(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        for rel in ("pkg/tests/test_a.py", "ok/tests/__init__.py", "ok/__init__.py",
                    "ok/tests/test_b.py"):
            os.makedirs(os.path.join(self.repo, os.path.dirname(rel)), exist_ok=True)
            open(os.path.join(self.repo, rel), "w").close()

    def tearDown(self):
        self._tmp.cleanup()

    def _findings(self, verify: str, box: str = " ", repo: str | None = "") -> list[dict]:
        doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
               .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
        doc += (f"\n## Tasks\n\n### 1. Build\n\n- [{box}] 1.1 Prova\n"
                f"      files: src/x.py\n      verify: {verify}\n\n")
        b = MemoryBackend()
        b.create_spec("plans", doc)
        found = validate_spec(b, b.list_specs()[0], repo=self.repo if repo == "" else repo)
        return [f for f in found if f["code"] == CODE]

    def test_dotted_over_a_package_without_init_is_refused(self):
        found = self._findings("python3 -m unittest pkg.tests.test_a")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")
        self.assertEqual(found[0]["targets"], ["pkg.tests.test_a"])
        self.assertIn("discover", found[0]["remedy"])

    def test_discover_and_packages_with_init_are_silent(self):
        self.assertEqual(self._findings(
            "python3 -m unittest discover -s pkg/tests -p test_a.py"), [])
        self.assertEqual(self._findings("python3 -m unittest ok.tests.test_b"), [])

    def test_checked_task_and_repo_less_call_are_silent(self):
        self.assertEqual(self._findings("python3 -m unittest pkg.tests.test_a", box="x"), [])
        self.assertEqual(self._findings("python3 -m unittest pkg.tests.test_a", repo=None), [])


if __name__ == "__main__":
    unittest.main()
