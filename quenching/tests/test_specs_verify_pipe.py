"""A task `verify:` behind a pipe hides its own exit (spec 775).

`make test | tail -1` returns `tail`'s exit, so the task commits green over a red suite — the
shape of spec 750's commit 397b23e. The detector is static and shared: `validate` reports it on
open tasks, `task --check` refuses to tick them, and the writes of `## Tasks` refuse a new or
changed one (spec 2943).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import create as create_module
from quenching.specs.commands import granular as granular_module
from quenching.specs.commands import task as task_module
from quenching.specs.commands import validate as validate_module
from quenching.specs.commands.cli import DISPATCH, build_parser
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.tasks import verify_pipe_early_close, verify_pipe_masked

DOC = """---
title: Piped verify
date: 2026-12-12
verification: per-section
---

# Piped verify

## Problem

A verify behind a pipe.

## Proposal

Refuse it.

## Out of Scope

- none — the test document is the whole subject.

## Impact

- none — no standard is written here.

## Validation

- none — the verify of each task is the proof.

## Design

- none — the detector is the design under test.

## Alternatives Considered

- none — recorded in the spec that owns the detector.

## Open Decisions

- none — nothing is left open.

## Risks

- none — the guards are what the suite proves.

## Tasks

### 1. One

- [ ] 1.1 Gate
      files: (operational)
      verify: {verify}
"""


class Detector(unittest.TestCase):
    def test_a_pipe_without_pipefail_is_masked(self):
        self.assertIsNotNone(verify_pipe_masked("make test | tail -1"))
        self.assertIsNotNone(verify_pipe_masked("python3 -m unittest discover -s t 2>&1 | head"))

    def test_pipefail_or_pipestatus_reads_the_real_exit(self):
        self.assertIsNone(verify_pipe_masked("set -o pipefail; make test | tail -1"))
        self.assertIsNone(verify_pipe_masked("make test | tail -1; test ${PIPESTATUS[0]} -eq 0"))

    def test_no_pipe_is_clean(self):
        self.assertIsNone(verify_pipe_masked("make test"))
        self.assertIsNone(verify_pipe_masked(None))
        self.assertIsNone(verify_pipe_masked("make a || make b"))

    def test_a_pipe_inside_quotes_is_not_a_pipe(self):
        self.assertIsNone(verify_pipe_masked("grep -E 'a|b' file"))
        self.assertIsNone(verify_pipe_masked('grep -E "a|b" file'))
        self.assertIsNotNone(verify_pipe_masked("grep -E 'a|b' file | wc -l"))


class EarlyClose(unittest.TestCase):
    def test_a_reader_that_closes_early_is_reported(self):
        for command in ("set -o pipefail; unzip -l a.apk | grep -q 'assets/x'",
                        "set -euo pipefail; a | grep -Fxq x", "set -o pipefail; a | grep --quiet x",
                        "set -o pipefail; a 2>&1 |& grep -m1 x", "set -o pipefail; a | head -1",
                        "set -o pipefail; a | head -n 3 | grep x",
                        "set -o pipefail; a | LC_ALL=C egrep -e x -q",
                        "set -o pipefail; (a | grep -q x) && b",
                        "set -o pipefail; a | grep -q x || exit 1",
                        "set -o pipefail; if a | grep -q x; then exit 1; fi",
                        "set -euo pipefail; a | grep -q x; b"):
            with self.subTest(command=command):
                self.assertIsNotNone(verify_pipe_early_close(command))

    def test_a_reader_to_the_end_or_a_discarded_status_is_silent(self):
        for command in ("set -o pipefail; a | grep x >/dev/null", "set -o pipefail; a | tail -1",
                        "set -o pipefail; a | head -n -1", "set -o pipefail; a | grep -e -q",
                        "set -o pipefail; a | grep -- -q", "set -o pipefail; a | grep 'x | head'",
                        "set -o pipefail; a | sed 's/q/x/'", "grep -q x file && head -1 file",
                        'set -o pipefail; test "$(a | head -1)" = x',
                        "set -o pipefail; v=$(a | head -1) && b",
                        "set -o pipefail; a | head -3; b", "set -o pipefail; a | grep -q x || true",
                        "set +o pipefail; a | grep -q x", "a | grep -q x"):
            with self.subTest(command=command):
                self.assertIsNone(verify_pipe_early_close(command))


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.backend = MemoryBackend()

    def write(self, verify: str) -> int:
        self.backend.create_spec("plans", DOC.format(verify=verify))
        return max(self.backend.docs)

    def dispatch(self, verb: str, module, **kwargs):
        args = argparse.Namespace(json=True, **kwargs)
        buf = io.StringIO()
        with mock.patch.object(module, "open_backend", lambda _root: (self.backend, {})), \
                contextlib.redirect_stdout(buf):
            code = DISPATCH[verb](args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def validate(self, ident: int):
        return self.dispatch("validate", validate_module, spec=str(ident), phase=None,
                             by_code=False)

    def check(self, ident: int):
        return self.dispatch("task", task_module, spec=str(ident), check="1.1", uncheck=None,
                             block=None, descope=None, reason=None, subject=None, commit=None,
                             replaced_by=None)


class Guards(Workspace):
    def test_validate_reports_a_masked_verify_on_an_open_task(self):
        ident = self.write("make test | tail -1")
        code, payload = self.validate(ident)
        self.assertEqual(code, 1)
        self.assertIn("sp-verify-pipe-masked", [f["code"] for f in payload["findings"]])

    def test_validate_is_silent_when_the_pipe_is_under_pipefail(self):
        ident = self.write("set -o pipefail; make test | tail -1")
        codes = [f["code"] for f in self.validate(ident)[1]["findings"]]
        self.assertNotIn("sp-verify-pipe-masked", codes)

    def test_both_findings_name_a_form_that_reads_to_the_end(self):
        early = self.validate(self.write("set -o pipefail; make test | grep -q ok"))[1]
        masked = self.validate(self.write("make test | grep -q ok"))[1]
        for payload, code, severity in ((early, "sp-verify-pipe-early-close", "warn"),
                                        (masked, "sp-verify-pipe-masked", "error")):
            found = [f for f in payload["findings"] if f["code"].startswith("sp-verify-pipe")]
            self.assertEqual([(code, severity)], [(f["code"], f["severity"]) for f in found])
            self.assertIn("grep … >/dev/null", found[0]["remedy"])

    def test_check_refuses_a_masked_verify_and_leaves_the_box(self):
        ident = self.write("make test | tail -1")
        code, payload = self.check(ident)
        self.assertEqual(code, 1)
        self.assertEqual(payload["code"], "sp-verify-pipe-masked")
        self.assertIn("- [ ] 1.1", self.backend.docs[ident][1])

    def test_check_ticks_a_verify_without_a_pipe(self):
        ident = self.write("make test")
        code, payload = self.check(ident)
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])

class Writes(Workspace):
    PIPED = "- [ ] 1.1 Gate\n      files: (operational)\n      verify: make test | tail -1\n"

    def run_verb(self, module, argv: list[str], stdin: str):
        args = build_parser()[0].parse_args([*argv, "--json"])
        buf = io.StringIO()
        with mock.patch.object(module, "open_backend", lambda _root: (self.backend, {})), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(buf):
            code = DISPATCH[argv[0]](args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def rewrite(self, ident: int, body: str):
        return self.run_verb(granular_module, ["section", str(ident), "Tasks", "--write"], body)

    def task(self, box: str, ident: str, verify: str) -> str:
        return f"- [{box}] {ident} Gate\n      files: (operational)\n      verify: {verify}\n"

    def test_the_section_write_refuses_and_names_the_task_and_the_form(self):
        ident = self.write("make test")
        before = self.backend.docs[ident][1]
        code, payload = self.rewrite(ident, self.task(" ", "1.1", "make test")
                                     + self.task(" ", "1.2", "make test | tail -1"))
        self.assertEqual((code, payload["code"], payload["tasks"]),
                         (2, "sp-verify-pipe-masked", ["1.2"]))
        for part in ("task 1.2", "make test | tail -1", "set -o pipefail;", "grep … >/dev/null"):
            self.assertIn(part, payload["message"])
        self.assertEqual(self.backend.docs[ident][1], before)

    def test_a_changed_or_blocked_open_task_is_refused(self):
        for box, verify in ((" ", "make other | tail -1"), ("!", "make test | tail -1")):
            with self.subTest(box=box):
                ident = self.write("make test")
                self.assertEqual(2, self.rewrite(ident, self.task(box, "1.1", verify))[0])

    def test_the_accepted_forms_are_written(self):
        for verify in ("make test || true", "grep -E 'a|b' f",
                       "set -o pipefail; make test | tee log",
                       "make test | tail -1; test ${PIPESTATUS[0]} -eq 0"):
            with self.subTest(verify=verify):
                ident = self.write("make test")
                self.assertEqual(0, self.rewrite(ident, self.task(" ", "1.1", verify))[0])

    def test_a_spec_that_already_carries_a_pipe_stays_writable(self):
        for box in ("x", " "):
            with self.subTest(box=box):
                ident = self.write("make test | tail -1")
                self.backend.docs[ident] = (self.backend.docs[ident][0],
                                            self.backend.docs[ident][1].replace("- [ ]", f"- [{box}]"))
                old = self.task(box, "1.1", "make test | tail -1")
                code, _ = self.rewrite(ident, old + self.task(" ", "1.2", "make test"))
                self.assertEqual(0, code)

    def test_new_refuses_a_piped_task_and_creates_nothing(self):
        code, payload = self.run_verb(create_module, ["new", "piped"],
                                      "## Problem\n\nx\n\n## Tasks\n\n### 1. One\n\n" + self.PIPED)
        self.assertEqual((code, payload["code"]), (2, "sp-verify-pipe-masked"))
        self.assertEqual({}, self.backend.docs)


if __name__ == "__main__":
    unittest.main()
