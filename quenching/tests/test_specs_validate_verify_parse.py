"""`validate_spec` refuses a task whose `verify:` bash cannot parse.

The execute loop runs `verify:` in bash; a backtick left open inside double quotes only failed
at the baseline, after `approved` was stamped."""
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.validate import validate_spec
from quenching.specs.schema import capture_form

CODE = "sp-verify-unparseable"


def _findings(tasks_body: str) -> list[dict]:
    doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
           .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
    doc += "\n## Tasks\n\n### 1. Build\n\n" + tasks_body + "\n"
    b = MemoryBackend()
    b.create_spec("plans", doc)
    return [f for f in validate_spec(b, b.list_specs()[0]) if f["code"] == CODE]


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class VerifyParse(unittest.TestCase):
    def test_a_backtick_open_inside_double_quotes_is_an_error(self):
        found = _findings('- [ ] 1.1 Prova\n      files: []\n'
                          '      verify: python3 -c "import re; re.sub(r\'[`_]+\', 1, 2)" x\n')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")
        self.assertEqual(found[0]["task"], "1.1")

    def test_a_well_formed_verify_is_clean(self):
        self.assertEqual(_findings("- [ ] 1.1 Prova\n      files: []\n"
                                   "      verify: python3 -c 'print(1)'\n"), [])

    def test_a_checked_task_is_not_judged(self):
        self.assertEqual(_findings('- [x] 1.1 Prova\n      files: []\n'
                                   '      verify: echo "`"\n'), [])

    def test_an_archived_spec_is_not_judged(self):
        doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
               .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
        doc += ("\n## Tasks\n\n### 1. Build\n\n- [ ] 1.1 Prova\n      files: []\n"
                '      verify: echo "`"\n')
        b = MemoryBackend()
        b.create_spec("archive", doc)
        found = [f for f in validate_spec(b, b.list_specs()[0]) if f["code"] == CODE]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
