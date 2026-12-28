"""`cq git pr checks|merge` answer for one commit: the PR's head, never an earlier one (spec 3140)."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import azure_pull, pull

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


def evaluation(source: str = NEW, **extra) -> dict:
    """A build policy evaluation's `context` as measured on a real Azure pull request (ids
    invented); its build carries no `pr.sourceSha`."""
    return {"buildAfterMerge": True, "buildDefinitionId": 41, "buildDefinitionName": "gate",
            "buildId": 5, "buildIsNotCurrent": False, "isExpired": False,
            "lastMergeCommitId": "b" * 40, "lastMergeSourceCommitId": source,
            "lastMergeTargetCommitId": "c" * 40, "wasAutoRequeued": False, **extra}


AZURE_URL = "https://dev.azure.com/org/project/_git/repo/pullrequest/9"


class Azure(unittest.TestCase):
    def run_verb(self, action: str, *, head: str = NEW, built: str | None = NEW,
                 build_id: int | None = 5, tip: str | None = None, enforce: str = "required",
                 expect: str | None = None, context: dict | None = None, status: str = "approved",
                 refused: str = ""):
        """`built` is the commit of the build behind the approved policy, `context` the
        evaluation's own, `refused` the host's answer to the completion call."""
        pr = {"pullRequestId": 9, "status": "active", "isDraft": False, "mergeStatus": "succeeded",
              "lastMergeSourceCommit": {"commitId": head},
              "sourceRefName": "refs/heads/plan/x", "targetRefName": "refs/heads/develop"}
        policy = {"configuration": {"id": 1, "isEnabled": True, "isBlocking": True,
                                    "type": {"id": azure_pull.BUILD_POLICY,
                                             "displayName": "gate"}},
                  "status": status,
                  "context": context if context is not None
                  else {} if build_id is None else {"buildId": build_id}}
        calls: list = []
        self.bodies: list = []

        def az(*argv):
            calls.append(argv)
            if argv[:4] == ("repos", "pr", "policy", "list"):
                return 0, json.dumps([policy]), ""
            if argv[:3] == ("pipelines", "build", "show"):
                if not built:
                    return 1, "", "denied"
                return 0, json.dumps({"triggerInfo": {"pr.sourceSha": built}}), ""
            if argv[0] == "rest":
                body = next(a.split("=@", 1)[1] for a in argv if a.startswith("--body=@"))
                self.bodies.append(json.loads(Path(body).read_text(encoding="utf-8")))
                if refused:
                    return 1, "", refused
                pr["status"] = "completed"
                return 0, "{}", ""
            return 0, json.dumps(pr), ""

        args = SimpleNamespace(action=action, url=AZURE_URL, wait=0, json=True,
                               expect_head=expect)
        with mock.patch.object(azure_pull, "_az", side_effect=az), \
                mock.patch.object(azure_pull, "origin_remote",
                                  return_value="https://dev.azure.com/org/project/_git/repo"), \
                mock.patch.object(azure_pull, "sync_store", return_value={"ok": True}), \
                mock.patch.object(pull, "_head_on_remote",
                                  return_value={"sha": tip} if tip else {}), \
                mock.patch("quenching.config.ci.read", return_value=(enforce, [])), \
                mock.patch("quenching.config.ci.proven_exit", return_value=0), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(args)
        self.patched = any(c[0] == "rest" for c in calls)
        self.build_reads = sum(c[:3] == ("pipelines", "build", "show") for c in calls)
        return code, json.loads(out.getvalue())

    def test_an_approval_of_the_head_is_green(self):
        _, payload = self.run_verb("checks", expect=NEW)
        self.assertEqual((payload["state"], payload["headSha"]), ("green", NEW))

    def test_an_approval_of_an_earlier_commit_is_pending(self):
        _, payload = self.run_verb("checks", built=OLD)
        self.assertEqual((payload["state"], payload["results"]),
                         ("pending", [{"name": "gate", "result": "pending"}]))
        code, payload = self.run_verb("merge", built=OLD)
        self.assertEqual((code, payload["reason"], self.patched), (1, "pending", False), payload)

    def test_an_approval_whose_commit_cannot_be_read_is_no_answer(self):
        for extra in ({"built": None}, {"build_id": None}):
            _, payload = self.run_verb("checks", **extra)
            self.assertEqual(payload["state"], "error", extra)
            code, payload = self.run_verb("merge", **extra)
            self.assertEqual((code, self.patched), (1, False), (extra, payload))

    def test_a_pr_the_host_has_not_moved_is_pending_and_not_merged(self):
        _, payload = self.run_verb("checks", head=OLD, built=OLD, tip=NEW)
        self.assertEqual((payload["state"], payload["reason"], payload["results"]),
                         ("pending", "stale-head", []))
        for enforce in ("required", "off"):
            code, payload = self.run_verb("merge", head=OLD, built=OLD, tip=NEW, enforce=enforce)
            self.assertEqual((code, payload["reason"], self.patched), (1, "pending", False),
                             (enforce, payload))

    def test_merge_completes_the_head_it_judged(self):
        code, payload = self.run_verb("merge", tip=NEW)
        self.assertEqual((code, self.patched), (0, True), payload)

    def test_the_evaluation_names_the_commit_of_a_healthy_build(self):
        _, payload = self.run_verb("checks", built=None, context=evaluation(), expect=NEW)
        self.assertEqual((payload["state"], payload["results"]),
                         ("green", [{"name": "gate", "result": "pass"}]), payload)
        code, payload = self.run_verb("merge", built=None, context=evaluation())
        self.assertEqual((code, self.patched, self.build_reads), (0, True, 0), payload)

    def test_a_target_that_moved_leaves_the_policy_pending(self):
        context = evaluation(buildIsNotCurrent=True, isExpired=True)
        _, payload = self.run_verb("checks", context=context, status="queued")
        self.assertEqual(payload["state"], "pending", payload)
        code, payload = self.run_verb("merge", context=context, status="queued")
        self.assertEqual((code, payload["reason"], self.patched), (1, "pending", False), payload)

    def test_an_evaluation_of_an_earlier_commit_is_pending_whatever_its_build_says(self):
        _, payload = self.run_verb("checks", context=evaluation(OLD))
        self.assertEqual((payload["state"], self.build_reads), ("pending", 0), payload)

    def test_the_completion_pins_the_judged_head_and_a_head_that_moved_is_not_merged(self):
        code, payload = self.run_verb("merge", context=evaluation(),
                                      refused="TF401289: the source branch was modified")
        self.assertEqual((code, payload["reason"]), (1, "merge-refused"), payload)
        self.assertEqual([b["lastMergeSourceCommit"] for b in self.bodies], [{"commitId": NEW}])


if __name__ == "__main__":
    unittest.main()
