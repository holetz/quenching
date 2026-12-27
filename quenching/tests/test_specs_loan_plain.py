"""A read the portal borrows prints its JSON unindented; the CLI prints what it printed (spec 3246)."""
import contextlib
import io
import json
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_store_loan import StoreCase
from quenching.common import output
from quenching.specs import store_loan
from quenching.specs.commands.cli import main


class Plain(StoreCase):
    def setUp(self):
        super().setUp()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)

    def printed(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", self.root, *argv, "--json"])
        return out.getvalue()

    def test_the_borrowed_answer_is_one_line_and_the_cli_stays_indented(self):
        first = self.ids[0]
        for argv in (["list"], ["list", "--lean"], ["status", first], ["show", first, "--full"], ["rank"],
                     ["status", "999999"]):
            with self.subTest(argv=argv):
                before = self.printed(*argv)
                with mock.patch.object(store_loan.json, "loads", wraps=json.loads) as parsed:
                    code, payload = store_loan.verb(self.root, argv)
                raw = parsed.call_args.args[0]
                if argv[0] in ("list", "status"):
                    self.assertEqual(1, len(raw.strip().splitlines()), raw[:200])
                self.assertEqual(json.loads(before), payload)
                self.assertEqual(before, self.printed(*argv))
                self.assertTrue(before.startswith('{\n  "'), before[:80])
        self.assertFalse(output.PLAIN.get())


if __name__ == "__main__":
    unittest.main()
