"""A record the document holds and no reader can turn into fields is a refusal, never an absence
(spec 2519): read as absent, a broken `branch` archived unmerged work as `done`."""
import argparse
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_promote_gate as gate
from quenching.git import pull
from quenching.specs.commands import cli, delegate, fields, find, promote, reconcile, validate
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.derive import derive_info
from quenching.specs.parse.epics import member_state

ISOLATED = "branch: {base: main, work: plan/1-x}\n"
# What a hand edit leaves behind: content is there, and none of it comes back as fields.
BROKEN = {
    "unclosed map": "{base: main, work: plan/1-x",
    "cut by a comment": "{base: main, work: plan/1-x, reason: PR #12",
    "plain text": "plan/1-x",
    "a list": "[main, plan/1-x]",
    "no key": "{main plan/1-x}",
    "indented prose": "\n  cut from main as plan one",
}


def _doc(records: str, tasks: str = "- [x] 1.1 Done\n") -> str:
    return gate._document(tasks).replace("date: 2026-08-11\n", f"date: 2026-08-11\n{records}", 1)


class _Store(unittest.TestCase):
    """The unmerged work branch of the promote fixture, with every verb on its backend."""

    git = gate.ArchiveWaitsForMerge.git

    def setUp(self):
        gate.ArchiveWaitsForMerge.setUp(self)
        for module in (fields, find, reconcile, delegate, pull, validate):
            patch.object(module, "open_backend", return_value=(self.backend, {})).start()

    def create(self, records):
        self.backend.create_spec("plans", _doc(records))
        return max(self.backend.docs)

    def cli(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main([*map(str, argv), "--json"])
        return code, json.loads(buf.getvalue())

    def archive(self, sid, **kw):
        args = argparse.Namespace(**{"json": True, "spec": sid, "to": "archive", "outcome": "done",
                                     "force": False, "dry_run": False, **kw})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = promote.cmd_promote(args, self.root, Emitter())
        return code, json.loads(buf.getvalue())


class TheArchive(_Store):
    def test_a_broken_branch_refuses_the_whole_promote(self):
        for label, raw in BROKEN.items():
            for force in (False, True):
                with self.subTest(label=label, force=force):
                    sid = self.create(f"branch: {raw}\n")
                    before = self.backend.docs[sid]
                    code, payload = self.archive(sid, force=force)
                    self.assertEqual((code, payload["code"]), (2, "sp-record-unreadable"), payload)
                    self.assertIn("`branch`", payload["message"])
                    self.assertEqual(self.backend.docs[sid], before)

    def test_the_branch_the_old_writer_cut_is_read_and_the_merge_is_checked(self):
        sid = self.create("branch: {base: main, work: plan/1-x, supersedes: plan/1-w, "
                          "reason: rebuilt after PR #12}\n")
        code, payload = self.archive(sid)
        self.assertEqual((code, payload["code"]), (2, "sp-not-merged"), payload)

    def test_every_other_record_the_gate_reads_refuses_too(self):
        self.git("update-ref", "refs/remotes/origin/main", self.work_tip)
        for name in ("merge", "pr", "approved", "swept"):
            with self.subTest(record=name):
                sid = self.create(f"{ISOLATED}{name}: {{by: x, number: 1\n")
                code, payload = self.archive(sid)
                self.assertEqual((code, payload["code"]), (2, "sp-record-unreadable"), payload)
                self.assertIn(f"`{name}`", payload["message"])

    def test_a_branch_without_work_is_not_taken_for_no_isolation(self):
        sid = self.create("branch: {base: main}\n")
        code, payload = self.archive(sid)
        self.assertEqual((code, payload["code"]), (2, "sp-record-unreadable"), payload)

    def test_absent_blank_and_dated_records_still_archive(self):
        for records in ("", "branch:\n", "branch: {}\n", "branch: # not cut yet\n",
                        "approved: 2026-07-27\nreviewed: 2026-07-27\n"):
            with self.subTest(records=records):
                code, payload = self.archive(self.create(records))
                self.assertEqual(code, 0, payload)

    def test_abandoned_needs_no_merge_evidence(self):
        code, payload = self.archive(self.create("branch: plan/1-x\n"), outcome="abandoned")
        self.assertEqual(code, 0, payload)


class TheOtherReaders(_Store):
    def test_reconcile_lists_it_for_a_human(self):
        sid = self.create("branch: {base: main, work: plan/1-x\n")
        for as_json in (True, False):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                reconcile.cmd_reconcile(argparse.Namespace(json=as_json, write=True,
                                                           remote="origin"), self.root, Emitter())
            if as_json:
                rows = json.loads(buf.getvalue())["specs"]
                self.assertEqual([(r["id"], r["action"]) for r in rows], [(sid, "needs-human")])
            else:
                self.assertIn("1 with a record that cannot be read", buf.getvalue())
        self.assertEqual(self.backend.docs[sid][0], "plans")

    def test_record_neither_reports_nor_overwrites_it(self):
        sid = self.create("branch: {base: main, work: plan/1-x\npr: 42\n")
        before = self.backend.docs[sid]
        for argv in (("branch",), ("branch", "--set", "work=plan/1-y"), ("pr", "--set", "number=43"),
                     ("branch", "--supersede", "why", "--set", "work=plan/1-y")):
            with self.subTest(argv=argv):
                code, payload = self.cli("record", sid, *argv)
                self.assertEqual((code, payload["code"]), (2, "sp-record-unreadable"), payload)
        self.assertEqual(self.backend.docs[sid], before)

    def test_pr_create_and_the_merge_stamp_refuse(self):
        for name in ("branch", "approved", "swept"):
            sid = self.create((ISOLATED if name != "branch" else "") + f"{name}: {{by: x\n")
            got = pull._spec_vs_head(str(sid), "plan/1-x", sweep=True)
            self.assertEqual(got["code"], "git-pr-spec-record-unreadable", name)
        sid = self.create(f"{ISOLATED}merge: {{strategy: merge\n")
        stamp = pull._stamp_merge(str(sid), 7, "https://github.com/o/r/pull/7", subject="s")
        self.assertFalse(stamp["ok"], stamp)
        self.assertIn("`merge`", stamp["message"])

    def test_delegate_refuses_an_unreadable_approval(self):
        sid = self.create(f"{ISOLATED}approved: {{by: human\n")
        code, payload = self.cli("delegate", sid)
        self.assertEqual((code, payload["code"]), (2, "sp-record-unreadable"), payload)

    def test_find_names_the_spec_that_may_own_the_ref(self):
        sid = self.create("branch: {base: main, work: plan/1-x\npr: 42\n")
        for argv in (("--branch", "plan/1-x"), ("--pr", "42")):
            code, payload = self.cli("find", *argv)
            self.assertEqual((code, payload["code"]), (1, "sp-find-no-match"), payload)
            self.assertEqual(payload["unreadable"], [sid])

    def test_validate_reports_an_error(self):
        sid = self.create("branch: plan/1-x\napproved: 2026-07-27\n")
        desc = next(s for s in self.backend.list_specs("plans") if s["id"] == sid)
        found = [f for f in validate.validate_spec(self.backend, desc)
                 if f["code"] == "sp-record-unreadable"]
        self.assertEqual([(f["severity"], f["key"]) for f in found], [("error", "branch")])

    def test_a_member_with_an_unreadable_pr_is_not_done(self):
        info = derive_info({"id": 1, "phase": "archive"}, _doc("outcome: done\npr: {number: 1\n"))
        self.assertEqual(member_state(info), "unverified")


if __name__ == "__main__":
    unittest.main()
