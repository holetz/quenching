"""What the specs pillar lends the portal (`quenching.specs.store_loan`, specs 2691 and 2692): `verb`
runs `cq specs <verb> --json` in this process and answers what the CLI answers."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import find_repo_root
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.cli import main

SPEC = """---
title: {title}
date: 2026-01-01
tags: ["alpha"]
---

## Problem

Something is wrong.
"""


class StoreCase(unittest.TestCase):
    """A memory store behind `open_backend(root)` for a scratch root."""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-loan-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for title in ("Alpha", "Beta"):
            self.backend.create_spec("plans", SPEC.format(title=title))
        self.ids = [str(s["id"]) for s in self.backend.list_specs("plans")]

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", self.root, *argv, "--json"])
        return json.loads(out.getvalue())


class Verb(StoreCase):
    def test_a_read_answers_the_payload_the_cli_prints(self):
        code, payload = store_loan.verb(self.root, ["rank"])
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in payload["specs"]], [r["id"] for r in self.cli("rank")["specs"]])

    def test_a_write_takes_stdin_and_lands_in_the_store(self):
        code, payload = store_loan.verb(self.root, ["section", self.ids[0], "Proposal", "--write"],
                                        stdin="Do the thing.\n")
        self.assertEqual((code, payload["ok"]), (0, True))
        body = self.cli("section", self.ids[0], "Proposal")["sections"][0]["body"]
        self.assertIn("Do the thing.", body)

    def test_a_refusal_keeps_the_cli_code_and_exit(self):
        code, payload = store_loan.verb(self.root, ["status", "999999"])
        self.assertNotEqual(code, 0)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["code"].startswith("sp-"))

    def test_a_usage_error_is_a_refusal_never_an_exception(self):
        code, payload = store_loan.verb(self.root, ["no-such-verb"])
        self.assertNotEqual(code, 0)
        self.assertEqual((payload["ok"], payload["code"]), (False, "sp-portal-verb"))

    def test_the_process_stdio_is_restored(self):
        held = (sys.stdin, sys.stdout, sys.stderr)
        store_loan.verb(self.root, ["list", "--lean"])
        self.assertEqual((sys.stdin, sys.stdout, sys.stderr), held)


if __name__ == "__main__":
    unittest.main()
