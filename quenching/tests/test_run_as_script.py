"""A `verify:` names a test file by path, so every test file must run its cases that way (spec 2884):
without the `__main__` block it exits 0 having run nothing, and what sits below the block is not
defined yet when `unittest.main()` runs. A helper is named `_*.py`, outside the pattern.

A script never loads `conftest.py`, so every test file also imports `_paths` (or a helper that does)
before `quenching`: that is where the suite's isolation lives (spec 2958)."""
from __future__ import annotations

import _paths  # noqa: F401
import ast
import pathlib
import unittest


def _runs(line: ast.stmt, mains: set[str]) -> bool:
    """Whether this statement of the block calls `main` itself, bare or handed to `sys.exit`."""
    call = line.value if isinstance(line, ast.Expr) else None
    if isinstance(call, ast.Call) and ast.unparse(call.func) == "sys.exit" and len(call.args) == 1:
        call = call.args[0]
    return isinstance(call, ast.Call) and ast.unparse(call.func) in mains


def fault(source: str) -> str | None:
    """Why running this file as a script would not run all of it, or None."""
    body = ast.parse(source).body
    mains = {"unittest.main"} | {name.asname or name.name for node in body
                                 if isinstance(node, ast.ImportFrom) and node.module == "unittest"
                                 for name in node.names if name.name == "main"}
    guards = [node for node in body if isinstance(node, ast.If)
              and ast.unparse(node.test) == "__name__ == '__main__'"
              and any(_runs(line, mains) for line in node.body)]
    if not guards:
        return "no `unittest.main()` under `if __name__ == \"__main__\":`"
    if body[-1] is not guards[-1]:
        return f"line {body[body.index(guards[-1]) + 1].lineno} sits below the `__main__` block"
    return None


def _imports(source: str) -> list[tuple[int, str]]:
    """(line, module) of every import a file runs on load, function and class bodies aside."""
    found, pending = [], list(ast.parse(source).body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Import):
            found += [(node.lineno, name.name) for name in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append((node.lineno, node.module or ""))
        elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            pending += ast.iter_child_nodes(node)
    return sorted(found)


def isolated(source: str, loaders: set[str]) -> bool:
    """Whether a loader of `_paths` is imported, and before the first `quenching` import."""
    modules = [module for _, module in _imports(source)]
    loads = next((i for i, module in enumerate(modules) if module in loaders), None)
    return loads is not None and not any(m.split(".")[0] == "quenching" for m in modules[:loads])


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

    def test_the_guard_refuses_a_main_that_the_block_does_not_run(self):
        guard = 'if __name__ == "__main__":\n    '
        for line in ("if False: unittest.main()", "def f(): unittest.main()", "lambda: unittest.main()",
                     "False and unittest.main()"):
            with self.subTest(line=line):
                self.assertIsNotNone(fault(guard + line + "\n"))

    def test_the_tests(self):
        found = {path.name: said for path in sorted(pathlib.Path(__file__).parent.glob("test_*.py"))
                 if (said := fault(path.read_text(encoding="utf-8")))}
        self.assertEqual({}, found)

    def test_the_isolation_guard_wants_paths_first(self):
        self.assertTrue(isolated("import _paths\nfrom quenching.common import config\n", {"_paths"}))
        self.assertFalse(isolated("from quenching.common import config\nimport _paths\n", {"_paths"}))
        self.assertFalse(isolated("def f():\n    import _paths\n", {"_paths"}))

    def test_every_test_file_loads_the_isolation(self):
        here = pathlib.Path(__file__).parent
        helpers = {path.stem: path.read_text(encoding="utf-8") for path in here.glob("_*.py")}
        loaders = {"_paths"}
        while more := {name for name, source in helpers.items()
                       if name not in loaders and isolated(source, loaders)}:
            loaders |= more
        self.assertEqual([], [path.name for path in sorted(here.glob("test_*.py"))
                              if not isolated(path.read_text(encoding="utf-8"), loaders)])


if __name__ == "__main__":
    unittest.main()
