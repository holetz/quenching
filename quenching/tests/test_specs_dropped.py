"""`(dropped → <id>)` — an abandoned task names the task that replaced it; `validate` refuses a target that is not a live task of the document and the verifier body carries the check-2 rule."""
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

from _surface import assert_contract
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import estimate as estimate_module
from quenching.specs.commands import granular as granular_module
from quenching.specs.commands import next as next_module
from quenching.specs.commands import parallel as parallel_module
from quenching.specs.commands import task as task_module
from quenching.specs.commands import validate as validate_module
from quenching.specs.commands.cli import DISPATCH
from quenching.specs.commands.output import Emitter


DOC = """---
title: Operational
date: 2026-11-03
verification: per-section
---

# Operational

## Problem

The task writes no repository file.

## Proposal

Declare it operational.

## Out of Scope

- none — the test document is the whole subject.

## Impact

- none — no standard is written here.

## Validation

- none — the verify of each task is the proof.

## Design

- none — the annotation is the design under test.

## Alternatives Considered

- none — the alternatives are recorded in the spec that owns the annotation.

## Open Decisions

- none — nothing is left open.

## Risks

- none — the guards are what the suite proves.

## Tasks

{tasks}
"""


class Workspace(unittest.TestCase):
    """One spec document in the memory backend, driven through the CLI's own DISPATCH.

    Every consumer reads the SAME parsed row, which is what makes `(operational)` one
    declaration rather than four readings of it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.backend = MemoryBackend()

    def write(self, tasks: str) -> int:
        self.backend.create_spec("plans", DOC.format(tasks=tasks))
        return max(self.backend.docs)

    def dispatch(self, verb: str, module, **kwargs):
        args = argparse.Namespace(json=True, **kwargs)
        buf = io.StringIO()
        with mock.patch.object(module, "open_backend",
                               lambda _root: (self.backend, {})), \
                contextlib.redirect_stdout(buf):
            code = DISPATCH[verb](args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def validate(self, ident: int):
        return self.dispatch("validate", validate_module, spec=str(ident), phase=None,
                             by_code=False)

    def parallel(self, ident: int):
        return self.dispatch("parallel", parallel_module, spec=str(ident))

    def next(self, ident: int):
        return self.dispatch("next", next_module, spec=str(ident), front=False, table=False,
                             columns=None, order="rank")

    def estimate(self, ident: int, task: str | None = None):
        return self.dispatch("estimate", estimate_module, spec=str(ident),
                             worker_budget=100000, task=task)

    def codes(self, ident: int) -> list[str]:
        return [f["code"] for f in self.validate(ident)[1]["findings"]]


class Dropped(Workspace):
    PLAIN = ("### 1. A\n\n"
             "- [x] 1.3 Old {m}\n      files: a.py\n      verify: true\n"
             "- [x] 1.6 New\n      files: b.py\n      verify: true\n      commit: abc1234\n")

    def test_valid_marker_passes_and_shows(self):
        ident = self.write(self.PLAIN.format(m="(dropped → 1.6)"))
        self.assertNotIn("sp-dropped-target", self.codes(ident))
        _, payload = self.dispatch("show", granular_module, spec=str(ident), task=["1.3"],
                                   full=False, section=None, line=None, grep=None)
        self.assertEqual(payload["tasks"][0]["dropped"], "1.6")

    def test_ascii_arrow_and_no_marker(self):
        ident = self.write(self.PLAIN.format(m="(dropped -> 1.6)"))
        self.assertNotIn("sp-dropped-target", self.codes(ident))
        _, payload = self.dispatch("show", granular_module, spec=str(ident), task=["1.3", "1.6"],
                                   full=False, section=None, line=None, grep=None)
        self.assertEqual([t["dropped"] for t in payload["tasks"]], ["1.6", None])

    def test_duplicate_task_id_is_an_error(self):
        ident = self.write("### 1. A\n\n- [ ] 1.1 One\n      verify: true\n"
                           "- [ ] 1.1 Two\n      verify: true\n")
        self.assertIn("sp-task-duplicate-id", self.codes(ident))

    def test_missing_target_is_refused(self):
        ident = self.write(self.PLAIN.format(m="(dropped → 9.9)"))
        self.assertIn("sp-dropped-target", self.codes(ident))

    def test_self_target_is_refused(self):
        ident = self.write(self.PLAIN.format(m="(dropped → 1.3)"))
        self.assertIn("sp-dropped-target", self.codes(ident))

    def chain(self, *tasks: str) -> list[str]:
        ident = self.write("### 1. A\n\n" + "".join(f"- [x] {t}\n      verify: true\n" for t in tasks))
        return [f["task"] for f in self.validate(ident)[1]["findings"]
                if f["code"] == "sp-dropped-target"]

    def test_a_chain_ending_in_a_live_task_passes(self):
        self.assertEqual(self.chain("1.3 Old (dropped → 1.4)", "1.4 Mid (dropped → 1.5)",
                                    "1.5 Next (dropped → 1.6)", "1.6 New"), [])

    def test_a_chain_ending_in_no_task_is_refused_at_every_link(self):
        self.assertEqual(self.chain("1.3 Old (dropped → 1.4)", "1.4 Mid (dropped → 9.9)"),
                         ["1.3", "1.4"])

    def test_a_loop_is_refused(self):
        self.assertEqual(self.chain("1.3 Old (dropped → 1.4)", "1.4 Mid (dropped → 1.5)",
                                    "1.5 New (dropped → 1.4)"), ["1.3", "1.4", "1.5"])

    def test_a_chain_ending_in_a_task_descoped_with_no_replacement_is_refused(self):
        self.assertEqual(self.chain("1.3 Old (dropped → 1.4)", "1.4 Mid (dropped → 1.6)",
                                    "1.6 New — descoped: not built"), ["1.3", "1.4"])


class DescopeReplacedBy(Workspace):
    TWO = ("### 1. A\n\n"
           "- [ ] 1.1 Old\n      files: a.py\n      verify: true\n"
           "- [x] 1.2 New\n      files: b.py\n      verify: true\n      commit: abc1234\n")

    def descope(self, ident: int, **kw):
        return self.dispatch("task", task_module, spec=str(ident), check=None, uncheck=None,
                             block=None, descope="1.1", reason="rebuilt as 1.2", subject=None,
                             commit=None, **kw)

    def test_replaced_by_writes_the_dropped_marker_the_verifier_reads(self):
        ident = self.write(self.TWO)
        code, payload = self.descope(ident, replaced_by="1.2")
        self.assertEqual(code, 0, payload)
        self.assertIn("- [x] 1.1 Old (dropped → 1.2) — descoped: rebuilt as 1.2",
                      self.backend.docs[ident][1])
        _, shown = self.dispatch("show", granular_module, spec=str(ident), task=["1.1"],
                                 full=False, section=None, line=None, grep=None)
        self.assertEqual(shown["tasks"][0]["dropped"], "1.2")
        self.assertNotIn("sp-dropped-target", self.codes(ident))

    def test_reopening_removes_the_descoped_suffix_and_its_drop_marker(self):
        for replaced_by in ("1.2", None):
            with self.subTest(replaced_by=replaced_by):
                ident = self.write(self.TWO)
                self.descope(ident, replaced_by=replaced_by)
                code, payload = self.dispatch(
                    "task", task_module, spec=str(ident), check=None, uncheck="1.1", block=None,
                    descope=None, reason="needed after all", subject=None, commit=None)
                self.assertEqual(code, 0, payload)
                self.assertEqual(payload["text"], "1.1 Old")
                self.assertIn("task 1.1 descoped: rebuilt as 1.2", self.backend.docs[ident][1])

    def test_without_replaced_by_the_line_carries_no_marker(self):
        ident = self.write(self.TWO)
        code, _ = self.descope(ident, replaced_by=None)
        self.assertEqual(code, 0)
        self.assertNotIn("dropped →", self.backend.docs[ident][1])

    def test_an_unknown_or_own_target_is_refused_and_writes_nothing(self):
        ident = self.write(self.TWO)
        before = self.backend.docs[ident][1]
        for target in ("9.9", "1.1"):
            code, payload = self.descope(ident, replaced_by=target)
            self.assertEqual(code, 1)
            self.assertFalse(payload["ok"])
        self.assertEqual(self.backend.docs[ident][1], before)

    def test_an_operational_replacement_is_a_valid_target_the_readers_mark(self):
        ident = self.write("### 1. A\n\n"
                           "- [x] 1.1 Old\n      verify: true\n"
                           "- [x] 1.2 Ops\n      files: (operational)\n      verify: true\n")
        code, payload = self.descope(ident, replaced_by="1.2")
        self.assertEqual(code, 0, payload)
        self.assertNotIn("sp-dropped-target", self.codes(ident))
        _, shown = self.dispatch("show", granular_module, spec=str(ident), task=["1.1", "1.2"],
                                 full=False, section=None, line=None, grep=None)
        old, ops = shown["tasks"]
        self.assertEqual(old["dropped"], "1.2")
        self.assertTrue(ops["operational"])

    def test_a_descope_without_replacement_shows_descoped_and_no_drop_target(self):
        ident = self.write(self.TWO)
        code, payload = self.descope(ident, replaced_by=None)
        self.assertEqual(code, 0, payload)
        _, shown = self.dispatch("show", granular_module, spec=str(ident), task=["1.1", "1.2"],
                                 full=False, section=None, line=None, grep=None)
        old, live = shown["tasks"]
        self.assertTrue(old["descoped"])
        self.assertIsNone(old["dropped"])
        self.assertFalse(live["descoped"])

    def test_replacing_the_replacement_leaves_no_finding(self):
        ident = self.write("### 1. A\n\n"
                           "- [ ] 1.1 Old\n      verify: true\n"
                           "- [ ] 1.2 Mid\n      verify: true\n"
                           "- [x] 1.3 New\n      verify: true\n      commit: abc1234\n")
        self.assertEqual(self.descope(ident, replaced_by="1.2")[0], 0)
        code, payload = self.dispatch("task", task_module, spec=str(ident), check=None,
                                      uncheck=None, block=None, descope="1.2", subject=None,
                                      reason="rebuilt as 1.3", commit=None, replaced_by="1.3")
        self.assertEqual(code, 0, payload)
        self.assertNotIn("sp-dropped-target", self.codes(ident))

    def test_replaced_by_without_descope_is_refused(self):
        ident = self.write(self.TWO)
        code, payload = self.dispatch("task", task_module, spec=str(ident), check="1.1",
                                      uncheck=None, block=None, descope=None, reason=None,
                                      subject=None, commit=None, replaced_by="1.2")
        self.assertEqual(code, 1)
        self.assertFalse(payload["ok"])

    def test_a_descoped_task_with_a_stale_annotation_is_not_flagged(self):
        ident = self.write("### 1. A\n\n"
                           "- [x] 1.1 Old (dropped → 1.2) — descoped: rebuilt\n"
                           "      files: a.py (comentario velho)\n      verify: true\n"
                           "- [x] 1.2 New\n      files: b.py\n      verify: true\n"
                           "      commit: abc1234\n")
        self.assertNotIn("sp-files-annotation", self.codes(ident))
        live = self.write("### 1. A\n\n- [ ] 1.1 Old\n"
                          "      files: a.py (comentario velho)\n      verify: true\n")
        self.assertIn("sp-files-annotation", self.codes(live))


class CheckWithoutFiles(Workspace):
    def check(self, ident: int, task: str):
        return self.dispatch("task", task_module, spec=str(ident), check=task, uncheck=None,
                             block=None, descope=None, reason=None, subject=None, commit=None,
                             replaced_by=None)

    def test_a_task_with_no_files_is_ticked_and_warned(self):
        ident = self.write("### 1. A\n\n- [ ] 1.1 Bare\n      verify: true\n"
                           "- [ ] 1.2 Empty\n      files: []\n      verify: true\n")
        for task in ("1.1", "1.2"):
            code, payload = self.check(ident, task)
            self.assertEqual(code, 0, payload)
            self.assertEqual([w["code"] for w in payload["warnings"]], ["sp-task-no-files"])
            self.assertIn("--replaced-by", payload["warnings"][0]["remedy"])
        self.assertIn("- [x] 1.1 Bare", self.backend.docs[ident][1])

    def test_declared_or_operational_files_carry_no_warning(self):
        ident = self.write("### 1. A\n\n- [ ] 1.1 Code\n      files: a.py\n      verify: true\n"
                           "      commit: abc1234\n"
                           "- [ ] 1.2 Ops\n      files: (operational)\n      verify: true\n")
        for task in ("1.1", "1.2"):
            code, payload = self.check(ident, task)
            self.assertEqual(code, 0, payload)
            self.assertEqual(payload["warnings"], [])


class VerifierBody(unittest.TestCase):
    """The verifier's check 2 reads the task-line marker and the `show` fields the code above emits.

    A surface test pins what breaks, never how a sentence reads
    (`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin): the marker
    and the field names are contracts between `cq specs show` and the verifier. When an abandoned or
    descoped task owes no sha is behavior left to an eval (spec 2618 task 1.5)."""

    ROOT = pathlib.Path(__file__).resolve().parents[1]

    def setUp(self):
        self.verifier = (self.ROOT / "agents" / "spec-verifier.md").read_text(encoding="utf-8")
        self.doctrine = (self.ROOT / "references" / "specs-develop" / "artifacts.md").read_text(
            encoding="utf-8")

    def test_check_two_carries_the_dropped_rule(self):
        assert_contract(self, self.verifier, "(dropped →", reader="quenching.specs.parse.tasks")
        assert_contract(self, self.verifier, '"dropped"', reader="cq specs show (tasks[].dropped)")

    def test_an_operational_replacement_anchors_the_dropped_task(self):
        assert_contract(self, self.verifier, '`"operational": true`',
                        reader="cq specs show (tasks[].operational)")
        assert_contract(self, self.doctrine, "`(operational)`", reader="quenching.specs.parse.tasks")

    def test_a_descoped_task_with_no_replacement_owes_no_sha(self):
        for doc in (self.verifier, self.doctrine):
            assert_contract(self, doc, '`"descoped": true`', reader="cq specs show (tasks[].descoped)")
        assert_contract(self, self.verifier, '`"dropped": null`',
                        reader="cq specs show (tasks[].dropped)")

if __name__ == "__main__":
    unittest.main()
