"""`cq git pr checks|merge` answer for one commit: the PR's head, never an earlier one (spec 3140)."""
from __future__ import annotations

import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import pull

URL = "https://github.com/o/r/pull/7"
OLD = "d" * 40
NEW = "a" * 40


def setUpModule():
    """No store sync and no release window: neither is what this file proves."""
    global _STUBS
    _STUBS = [mock.patch("quenching.git.pull.sync_store", return_value={"ok": True}),
              mock.patch("quenching.git.window.merge_refusal", return_value=None)]
    for stub in _STUBS:
        stub.start()


def tearDownModule():
    for stub in _STUBS:
        stub.stop()


def view(head: str, *, state: str = "OPEN", fork: bool = False) -> dict:
    return {"headRefOid": head, "headRefName": "plan/x", "baseRefName": "develop",
            "isCrossRepository": fork, "state": state, "mergeStateStatus": "CLEAN"}


class Github(unittest.TestCase):
    def run_verb(self, action: str, *, heads=(OLD,), tip: str | None = None, bucket: str = "pass",
                 state: str = "OPEN", fork: bool = False, expect: str | None = None,
                 enforce: str = "required", after_checks_tip: str | None = None):
        """`heads` answers the PR head reads in order, the last one repeating; `tip` is the
        branch on the remote."""
        reads = list(heads)
        merges: list = []
        tips = [tip]

        def gh(*argv, **_):
            if argv[:2] == ("pr", "merge"):
                merges.append(argv)
                return 0, "", ""
            if argv[:2] == ("pr", "checks"):
                if after_checks_tip:
                    tips[0] = after_checks_tip
                return 0, json.dumps([{"name": "gate", "bucket": bucket}]), ""
            if argv[-1] == "state,url":
                return 0, json.dumps({"state": "OPEN", "url": URL}), ""
            if argv[-1] == "state":
                return 0, json.dumps({"state": "MERGED"}), ""
            head = reads.pop(0) if len(reads) > 1 else reads[0]
            return 0, json.dumps(view(head, state=state, fork=fork) if head else {}), ""

        args = SimpleNamespace(action=action, url=URL, wait=0, json=True, expect_head=expect)
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_head_on_remote",
                                  side_effect=lambda *_: {"sha": tips[0]} if tips[0] else {}), \
                mock.patch("quenching.config.ci.read", return_value=(enforce, [])), \
                mock.patch("quenching.config.ci.proven_exit", return_value=0), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(args)
        self.merges = merges
        return code, json.loads(out.getvalue())

    def assertStale(self, payload: dict) -> None:
        self.assertEqual((payload["state"], payload["reason"]), ("pending", "stale-head"), payload)
        self.assertEqual((payload["checks"], payload["results"]), ([], []), payload)

    def test_the_answer_names_its_commit(self):
        _, payload = self.run_verb("checks", tip=OLD)
        self.assertEqual((payload["state"], payload["headSha"]), ("green", OLD))

    def test_a_pr_the_host_has_not_moved_is_pending(self):
        for bucket in ("pass", "fail"):
            _, payload = self.run_verb("checks", tip=NEW, bucket=bucket)
            self.assertStale(payload)
            self.assertEqual((payload["headSha"], payload["branchSha"]), (OLD, NEW))

    def test_another_commit_than_the_expected_one_is_pending(self):
        _, payload = self.run_verb("checks", expect=NEW)
        self.assertStale(payload)
        self.assertEqual(payload["expectedHead"], NEW)
        _, payload = self.run_verb("checks", expect=OLD[:12])
        self.assertEqual(payload["state"], "green")

    def test_a_head_that_moves_during_the_read_is_pending(self):
        _, payload = self.run_verb("checks", heads=(OLD, NEW))
        self.assertStale(payload)

    def test_an_unreadable_head_is_no_answer(self):
        _, payload = self.run_verb("checks", heads=("",))
        self.assertEqual((payload["state"], payload["headSha"], payload["results"]),
                         ("error", None, []))

    def test_a_closed_or_fork_pr_has_no_branch_to_compare(self):
        for extra in ({"state": "MERGED"}, {"fork": True}):
            _, payload = self.run_verb("checks", tip=NEW, **extra)
            self.assertEqual(payload["state"], "green", extra)

    def test_a_short_or_malformed_expected_sha_is_refused(self):
        for value in ("abc", "not-a-sha"):
            code, payload = self.run_verb("checks", expect=value)
            self.assertEqual((code, payload["code"]), (2, "git-pr-expect-head-invalid"))

    def test_merge_refuses_a_stale_head_under_every_enforcement(self):
        for enforce in ("required", "when-present", "off"):
            code, payload = self.run_verb("merge", tip=NEW, enforce=enforce)
            self.assertEqual((code, payload["reason"], payload["headSha"]), (1, "pending", OLD),
                             (enforce, payload))
            self.assertEqual(self.merges, [], enforce)

    def test_merge_refuses_a_push_the_host_has_not_shown_after_the_checks(self):
        code, payload = self.run_verb("merge", tip=OLD, after_checks_tip=NEW)
        self.assertEqual((code, payload["reason"], self.merges), (1, "pending", []), payload)

    def test_merge_pins_the_head_it_judged(self):
        code, payload = self.run_verb("merge", tip=OLD)
        self.assertEqual(code, 0, payload)
        self.assertEqual(self.merges[0][-1], f"--match-head-commit={OLD}")


if __name__ == "__main__":
    unittest.main()
