"""A `verify:` names a test file by path, so every test file must run its cases that way (spec 2884):
without the `__main__` block it exits 0 having run nothing, and what sits below the block is not
defined yet when `unittest.main()` runs. A helper is named `_*.py`, outside the pattern."""
from __future__ import annotations

import ast
import pathlib
import unittest


def fault(source: str) -> str | None:
    """Why running this file as a script would not run all of it, or None."""
    body = ast.parse(source).body
    mains = {"unittest.main"} | {name.asname or name.name for node in body
                                 if isinstance(node, ast.ImportFrom) and node.module == "unittest"
                                 for name in node.names if name.name == "main"}
    guards = [node for node in body if isinstance(node, ast.If)
              and ast.unparse(node.test) == "__name__ == '__main__'"
              and any(isinstance(call, ast.Call) and ast.unparse(call.func) in mains
                      for line in node.body for call in ast.walk(line))]
    if not guards:
        return "no `unittest.main()` under `if __name__ == \"__main__\":`"
    if body[-1] is not guards[-1]:
        return f"line {body[body.index(guards[-1]) + 1].lineno} sits below the `__main__` block"
    return None


class EveryTestFileRunsAsAScript(unittest.TestCase):
    def test_the_guard_sees_both_faults(self):
        block = 'if __name__ == "__main__":\n    unittest.main()\n'
        self.assertIsNone(fault("class A: pass\n" + block))
        self.assertIn("no `unittest.main()`", fault("class A: pass\n"))
        self.assertIn("no `unittest.main()`", fault('if __name__ == "__main__":\n    pass\n'))
        self.assertIn("line 3", fault(block + "def helper(): pass\n"))

    def test_the_guard_accepts_each_way_of_calling_main(self):
        guard = 'if __name__ == "__main__":\n    '
        self.assertIsNone(fault(guard + "sys.exit(unittest.main())\n"))
        self.assertIsNone(fault("from unittest import main\n" + guard + "main()\n"))
        self.assertIsNotNone(fault(guard + "main()\n"))       # some other `main`

    def test_the_tests(self):
        found = {path.name: said for path in sorted(pathlib.Path(__file__).parent.glob("test_*.py"))
                 if (said := fault(path.read_text(encoding="utf-8")))}
        self.assertEqual({}, found)


if __name__ == "__main__":
    unittest.main()
