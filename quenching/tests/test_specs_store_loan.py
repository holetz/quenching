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
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import find_repo_root
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_mod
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


MEMBER = """---
title: Member {n}
date: 2026-01-01
outcome: done
pr: {{number: {n}, url: https://github.com/o/r/pull/{n}}}
{extra}---

## Problem

Something is wrong.
"""


class DeferredPr(StoreCase):
    """The portal answers an epic's status without waiting on the provider."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, epic_mod, "_DEFERRED", None)
        members = []
        for n, extra in ((7, ""), (8, "merge: {strategy: merge, pr: 8}\n")):
            self.backend.create_spec("archive", MEMBER.format(n=n, extra=extra))
            members.append(str(self.backend.list_specs("archive")[-1]["id"]))
        self.backend.create_spec("plans", SPEC.format(title="Epic") + "\n## Tasks\n\n"
                                 f"- [ ] S1 a — spec: #{members[0]}\n"
                                 f"- [ ] S2 b — spec: #{members[1]}\n")
        self.epic = str(self.backend.list_specs("plans")[-1]["id"])

    def _states(self):
        code, payload = store_loan.verb(self.root, ["status", self.epic])
        self.assertEqual(code, 0)
        return [i["status"] for i in payload["composition"]["items"]]

    def test_the_read_does_not_wait_and_each_pr_is_asked_once(self):
        release, asked = threading.Event(), []

        def provider(member, *_):
            asked.append(member["frontmatter"]["pr"]["number"])
            release.wait(10)
            return "MERGED", "", ""

        with mock.patch.object(epic_mod, "_pr_view", provider):
            epic_mod.defer_lookups()
            self.assertEqual(self._states(), ["unverified", "done"])
            self.assertEqual(self._states(), ["unverified", "done"])
            self.assertEqual(epic_mod.deferred_lookups().unanswered(), 1)
            release.set()
            deadline = time.monotonic() + 10
            while epic_mod.deferred_lookups().answers < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(self._states(), ["done", "done"])
        self.assertEqual([str(n) for n in asked], ["7"])


if __name__ == "__main__":
    unittest.main()
