"""`promote --outcome` on a spec already in the archive records the outcome it is missing (spec
2743): nothing else changes, `done` needs a proven merge, and the `sp-no-outcome` remedy runs."""
import argparse
import contextlib
import io
import json
import pathlib
import re
import shlex
import subprocess
import tempfile
import unittest
from unittest import mock
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _azure_case import AzureCase
from quenching.common.frontmatter import parse_frontmatter
from quenching.specs import backends
from quenching.specs.backends import github as gh_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli, epic, promote as promote_module
from quenching.specs.commands.output import Emitter
from quenching.specs.backends.git import GitBackend
from test_specs_backends import GithubRemoteFixture
from test_specs_git_backend import GitStoreFixture

DELIVERY = ("branch:\n  base: main\n  work: plan/1-gone\npr:\n  number: 42\n"
            "merge:\n  strategy: squash\n  subject: Deliver (#42)\n")
UNPROVEN = "branch:\n  base: main\n  work: plan/1-x\n"


def _document(records: str = "") -> str:
    return (f"---\ntitle: Outcome fixture\ndate: 2026-08-11\n{records}---\n\n"
            "## Problem\n\nx\n")


class CompleteTheOutcome(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.git("init", "--initial-branch=main")
        self.commit("Base")
        self.git("checkout", "-b", "plan/1-x")
        self.commit("Work")
        self.backend = MemoryBackend()
        self.addCleanup(patch.stopall)
        patch.object(promote_module, "open_backend", return_value=(self.backend, {})).start()
        patch.object(epic, "_pr_view", return_value=None).start()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True,
                       timeout=30)

    def commit(self, subject):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "--allow-empty", "-m", subject)

    def promote(self, records="", *, outcome="done", to=None, force=False, dry_run=False):
        self.backend.create_spec("archive", _document(records))
        self.spec_id = max(self.backend.docs)
        self.before = self.backend.docs[self.spec_id]
        args = argparse.Namespace(json=True, spec=self.spec_id, to=to, outcome=outcome,
                                  force=force, dry_run=dry_run)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = promote_module.cmd_promote(args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def after(self):
        phase, text = self.backend.docs[self.spec_id]
        return phase, parse_frontmatter(text)

    def test_a_proven_merge_takes_done_and_keeps_every_record(self):
        for to in (None, "archive"):
            with self.subTest(to=to):
                code, payload = self.promote(DELIVERY, to=to)
                self.assertEqual(0, code, payload)
                before = parse_frontmatter(self.before[1])
                self.assertEqual(("archive", {**before, "outcome": "done"}), self.after())

    def test_an_unproven_merge_refuses_done_even_forced(self):
        cases = (("", "it has no `merge` record and no work ref to check"),
                 (UNPROVEN, "plan/1-x is not in origin/main and no merged PR is recorded"))
        for records, reason in cases:
            with self.subTest(records=records):
                code, payload = self.promote(records, force=True)
                self.assertEqual((2, "sp-not-merged", reason),
                                 (code, payload["code"], payload["reason"]))
                self.assertIn("record the delivery", payload["message"])
                self.assertEqual(self.before, self.backend.docs[self.spec_id])

    def test_abandoned_needs_no_merge(self):
        code, payload = self.promote(UNPROVEN, outcome="abandoned")
        self.assertEqual(0, code, payload)
        self.assertEqual("abandoned", self.after()[1]["outcome"])

    def test_an_outcome_already_there_is_never_replaced(self):
        for to, refusal in ((None, "sp-terminal-phase"), ("archive", "sp-same-phase")):
            with self.subTest(to=to):
                code, payload = self.promote("outcome: abandoned\n" + DELIVERY, to=to)
                self.assertEqual((2, refusal), (code, payload["code"]))
                self.assertIn("'abandoned'", payload["message"])
                self.assertEqual(self.before, self.backend.docs[self.spec_id])

    def test_without_outcome_the_refusal_is_the_old_one(self):
        for to, refusal in ((None, "sp-terminal-phase"), ("archive", "sp-same-phase")):
            with self.subTest(to=to):
                code, payload = self.promote(DELIVERY, outcome=None, to=to)
                self.assertEqual((2, refusal), (code, payload["code"]))

    def test_dry_run_reports_and_writes_nothing(self):
        code, payload = self.promote(DELIVERY, dry_run=True)
        self.assertEqual((0, True, "done"), (code, payload["dryRun"], payload["outcome"]))
        self.assertEqual(self.before, self.backend.docs[self.spec_id])


class GithubCompletesTheOutcome(unittest.TestCase):
    def test_the_issue_gains_the_outcome_and_stays_closed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        transport = GithubRemoteFixture()
        backend = gh_mod.GitHubBackend("owner/repo", tmp.name,
                                       types={"incidente": "Bug"}, open_issues=0)
        with mock.patch.object(gh_mod, "_gh_run", side_effect=transport), \
                patch.object(promote_module, "open_backend", return_value=(backend, {})):
            backend.create_spec("archive", _document("assignee: dev\n" + DELIVERY))
            number = max(transport.issues)
            transport.issues[number]["state"] = "closed"
            args = argparse.Namespace(json=True, spec=number, to=None, outcome="done",
                                      force=False, dry_run=False)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = promote_module.cmd_promote(args, tmp.name, Emitter())
            self.assertEqual(0, code, out.getvalue())
            info = backend.read_spec(number)[0]
        self.assertEqual("closed", transport.issues[number]["state"])
        self.assertEqual(("archive", "done"), (info["phase"], info["frontmatter"]["outcome"]))
        self.assertEqual(42, int(info["frontmatter"]["pr"]["number"]))


class AzureCompletesTheOutcome(AzureCase):
    def test_the_work_item_gains_the_outcome_and_stays_closed(self):
        self.specs("new", "Alpha", stdin="## Problem\n\nx\n")
        with mock.patch.dict(backends._BACKEND_CACHE, clear=True):
            backend = backends.open_backend(str(self.repo))[0]
            backend.move_spec(backend.read_spec(101)[0], "archive")
        self.assertEqual("Closed", self.item(101)["fields"]["System.State"])
        self.assertEqual(0, self.specs("record", "101", "merge", "--set", "strategy=squash",
                                       "--set", "subject=Deliver (#42)")[0])
        code, payload = self.specs("promote", "101", "--outcome", "done")
        self.assertEqual(0, code, payload)
        self.assertEqual("Closed", self.item(101)["fields"]["System.State"])
        code, payload = self.specs("status", "101")
        self.assertEqual(("archive", "done", "squash"),
                         (payload["phase"], payload["records"]["outcome"],
                          payload["records"]["merge"]["strategy"]))


class TheNoOutcomeRemedyRunsOnTheGitStore(GitStoreFixture):
    """The finding's own command, run as printed on a disposable `git` store."""

    def specs(self, *argv, stdin=""):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.repo, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def test_the_named_command_exits_zero_on_the_spec_it_accuses(self):
        self.repo = self.clone("a")
        backend = GitBackend(self.repo)
        backends._BACKEND_CACHE[self.repo] = backend
        sid = pathlib.PurePosixPath(backend.create_spec("archive", _document())).stem
        _, report = self.specs("validate", "--spec", sid)
        self.assertIn("findings", report, report)
        found = [f for f in report["findings"] if f["code"] == "sp-no-outcome"]
        self.assertEqual(1, len(found), report)
        command = shlex.split(re.search(r"`cq specs ([^`]+)`", found[0]["remedy"]).group(1))
        code, payload = self.specs(*command)
        self.assertEqual(0, code, payload)
        info = backend.read_spec(payload["id"])[0]
        self.assertEqual(("archive", "abandoned"),
                         (info["phase"], info["frontmatter"]["outcome"]))


if __name__ == "__main__":
    unittest.main()
