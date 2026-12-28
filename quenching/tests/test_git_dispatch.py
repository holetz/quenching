"""`cq git` imports a verb's module only when it runs: the table and the parser name the same verbs,
every row resolves, and every module of the package imports first, in an order nothing fixes."""
import _paths  # noqa: F401
import argparse
import contextlib
import io
import pathlib
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

from quenching import git

BIN = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"


class GitDispatch(unittest.TestCase):
    def test_parser_and_table_name_the_same_verbs(self):
        sub = next(a for a in git.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
        self.assertEqual(set(sub.choices), set(git.DISPATCH))

    def test_every_row_resolves_to_a_handler(self):
        for verb, row in git.DISPATCH.items():
            with self.subTest(verb=verb):
                self.assertTrue(callable(row.load()))

    def test_a_missing_or_unknown_verb_keeps_its_exit(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(git.main([]), 2)
            with self.assertRaises(SystemExit) as caught:
                git.main(["nope"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("usage: cq git", err.getvalue())

    def test_every_module_imports_first(self):
        modules = ["quenching.git"] + sorted(f"quenching.git.{p.stem}" for p in (BIN / "quenching" / "git").glob("*.py")
                                             if p.stem != "__init__")

        def first(module: str) -> tuple[str, str]:
            code = f"import sys; sys.path.insert(0, sys.argv[1]); import {module}"
            done = subprocess.run([sys.executable, "-c", code, str(BIN)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=120)
            return module, done.stderr[-800:] if done.returncode else ""

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual([(m, e) for m, e in pool.map(first, modules) if e], [])


if __name__ == "__main__":
    unittest.main()
