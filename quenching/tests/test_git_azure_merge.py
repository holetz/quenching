"""Azure completion must preserve the GitHub route's CI, head and cleanup fences."""
from __future__ import annotations

import contextlib
import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import azure_pull, pull
from quenching.specs.backends.memory import MemoryBackend
from _tools import fake_sleep


URL = "https://dev.azure.com/org/Some%20Project/_git/repo/pullrequest/226343"
HEAD = "a" * 40
ORIGIN = "https://dev.azure.com/org/Some%20Project/_git/repo"
REPOSITORY = {"id": "11111111-1111-1111-1111-111111111111"}
PR = {"pullRequestId": 226343, "status": "active", "isDraft": False,
      "mergeStatus": "succeeded", "repository": REPOSITORY, "lastMergeSourceCommit": {"commitId": HEAD},
      "sourceRefName": "refs/heads/plan/spec", "targetRefName": "refs/heads/master"}
BUILD = {"configuration": {"id": 1, "isEnabled": True, "isBlocking": True,
                           "type": {"id": azure_pull.BUILD_POLICY,
                                    "displayName": "Repository gate"}},
         "status": "approved", "context": {"buildId": 5}}
#: `az pipelines build show` for the build behind `BUILD`: it ran for `HEAD`.
BUILT = {"triggerInfo": {"pr.sourceSha": HEAD}}



_SYNC_STUBS = [mock.patch(target, return_value={"ok": True, "skipped": "test"})
               for target in ("quenching.git.pull.sync_store",
                              "quenching.git.azure_pull.sync_store",
                              "quenching.specs.commands.push.sync_store")]
# No remote of this checkout holds the simulated head (`test_git_pr_checks_head.py` compares it).
_SYNC_STUBS.append(mock.patch("quenching.git.pull._head_on_remote", return_value={}))


def setUpModule():
    """The code-side sync points would send this checkout's own pending store writes; every
    test here stubs them (`test_specs_push.py` proves the sync itself on a fixture remote)."""
    for patcher in _SYNC_STUBS:
        patcher.start()


def tearDownModule():
    for patcher in _SYNC_STUBS:
        patcher.stop()


OWNS = "branch: {base: master, work: plan/spec}\n"
OTHERS = "branch: {base: master, work: plan/other}\n"


class AzureMergeTests(unittest.TestCase):
    def run_merge(self, *, prs=None, policies=None, policy_code=0, patch_code=0,
                  url=URL, wait=0, unreadable=False, allow_no_checks=False, spec=None,
                  origin=ORIGIN, origin_repository=None, records=""):
        snapshots = iter(prs if prs is not None else [PR, PR, {**PR, "status": "completed"}])
        self.calls, self.bodies = [], []
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: S\ndate: 2026-10-25\n" + records
                            + "---\n## Problem\nx\n")
        opened = mock.Mock(return_value=(backend, {}))

        def az(*argv):
            self.calls.append(list(argv))
            if "--resource=repositories" in argv:
                found = origin_repository
                return (0, json.dumps(found), "") if found else (1, "", "not found")
            if argv[:4] == ("repos", "pr", "policy", "list"):
                return policy_code, json.dumps([BUILD] if policies is None else policies), "denied"
            if argv[:3] == ("pipelines", "build", "show"):
                return 0, json.dumps(BUILT), ""
            if argv[:2] == ("rest", "--method=patch"):
                self.assertIn("--url=https://", argv[2])
                self.assertIn("/_apis/git/repositories/repo/pullrequests/226343?", argv[2])
                path = next(a.split("=@", 1)[1] for a in argv if a.startswith("--body=@"))
                self.bodies.append(json.loads(Path(path).read_text(encoding="utf-8")))
                return patch_code, "{}", "policy refused"
            return 0, "not json" if unreadable else json.dumps(next(snapshots)), ""

        # `shared.ci.enforce` is read from the cwd's config; pin the default (`required`) so this
        # checkout's own declaration never changes what these fences assert.
        with mock.patch.object(azure_pull, "_az", side_effect=az), \
                mock.patch("quenching.config.ci.read", return_value=("required", [])), \
                mock.patch.object(pull, "_gh") as gh, \
                mock.patch.object(azure_pull, "origin_remote", return_value=origin), \
                mock.patch.object(pull, "open_backend", opened), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(SimpleNamespace(action="merge", url=url, wait=wait, json=True,
                                               allow_no_checks=allow_no_checks, spec=spec))
        gh.assert_not_called()
        return code, json.loads(out.getvalue())

    def test_green_build_completes_with_pinned_head_and_fixed_options(self):
        code, result = self.run_merge()
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "azure-boards")
        self.assertEqual(self.bodies, [{
            "status": "completed", "lastMergeSourceCommit": {"commitId": HEAD},
            "completionOptions": {"mergeStrategy": "noFastForward", "squashMerge": False,
                                  "bypassPolicy": False, "deleteSourceBranch": False,
                                  "transitionWorkItems": False}}])
        for call in self.calls:
            if call[0] == "rest":  # the completion goes to the repository-scoped route
                self.assertTrue(call[2].startswith("--url=https://dev.azure.com/org/"), call)
            else:
                self.assertIn("--org=https://dev.azure.com/org", call)
        reads = [call for call in self.calls if "--http-method=GET" in call]
        self.assertEqual(len(reads), 3)
        self.assertIn("project=Some Project", reads[0])
        self.assertIn("repositoryId=repo", reads[0])
        self.assertIn("pullRequestId=226343", reads[0])
        path = next(a.split("=@", 1)[1] for call in self.calls for a in call
                    if a.startswith("--body=@"))
        self.assertFalse(Path(path).exists())

    def test_already_completed_is_read_only_even_without_ci(self):
        code, result = self.run_merge(prs=[{**PR, "status": "completed"}])
        self.assertEqual(code, 0, result)
        self.assertTrue(result["alreadyMerged"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.bodies, [])

    def test_legacy_visualstudio_url_uses_its_own_organization(self):
        for prefix in ("", "DefaultCollection/"):
            code, result = self.run_merge(
                url=f"https://org.visualstudio.com/{prefix}Project/_git/repo/pullrequest/226343",
                origin="https://dev.azure.com/org/Project/_git/repo")
            self.assertEqual(code, 0, result)
            self.assertIn("--org=https://org.visualstudio.com", self.calls[0])

    def test_missing_ci_never_means_green(self):
        review = copy.deepcopy(BUILD)
        review["configuration"]["type"]["id"] = "minimum-reviewers"
        disabled = copy.deepcopy(BUILD)
        disabled["configuration"]["isEnabled"] = False
        for policies in ([], [review], [disabled]):
            code, result = self.run_merge(policies=policies)
            self.assertEqual((code, result["reason"]), (1, "no-checks"))
            self.assertEqual(self.bodies, [])

    def test_allow_no_checks_no_longer_relaxes_the_exigence(self):
        """The per-call flag is inert: `shared.ci.enforce` (`test_ci_enforce.py`) is the only
        way to accept a PR with no build policy, and the default still demands CI."""
        code, result = self.run_merge(policies=[], allow_no_checks=True)
        self.assertEqual((code, result["reason"]), (1, "no-checks"))
        self.assertEqual(self.bodies, [])
        red = {**BUILD, "status": "rejected"}
        running = {**BUILD, "status": "running"}
        for policies in ([red], [running]):
            code, result = self.run_merge(policies=policies, allow_no_checks=True)
            self.assertEqual(code, 1, result)
            self.assertEqual(self.bodies, [])

    def test_spec_is_stamped_with_the_azure_subject_after_completion(self):
        with mock.patch.object(pull, "_stamp_merge",
                               return_value={"ok": True, "stamped": True}) as stamp:
            code, result = self.run_merge(spec="1", records=OWNS)
        self.assertEqual(code, 0, result)
        stamp.assert_called_once_with(
            "1", 226343, URL,
            subject="Merge pull request 226343 from plan/spec into master")

    def test_a_head_that_only_carries_the_spec_completes_and_stamps_nothing(self):
        pr = {**PR, "status": "completed", "sourceRefName": "refs/heads/develop",
              "lastMergeTargetCommit": {"commitId": "b" * 40}}
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "master"}
        with mock.patch("quenching.git.base.branch_flow", return_value=flow), \
                mock.patch("quenching.git.carried.carries", return_value=(True, "")) as read, \
                mock.patch.object(pull, "_stamp_merge") as stamp:
            code, result = self.run_merge(prs=[pr], spec="1", records=OTHERS)
        self.assertEqual((code, result.get("merge")),
                         (0, {"ok": True, "stamped": False, "reason": "carried"}), result)
        self.assertEqual(read.call_args.args[2:], ("b" * 40, HEAD))
        stamp.assert_not_called()

    def test_a_carried_head_is_proven_once_and_not_denied_after_the_merge(self):
        pr = {**PR, "sourceRefName": "refs/heads/develop"}
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "master"}
        found = {"remote": "origin", "sha": "b" * 40, "error": None}
        with mock.patch("quenching.git.base.branch_flow", return_value=flow), \
                mock.patch.object(pull, "_head_on_remote", return_value=found), \
                mock.patch.object(azure_pull, "_branch_moved", return_value=None), \
                mock.patch("quenching.git.carried.carries",
                           side_effect=[(True, ""), (False, "gone")]) as read, \
                mock.patch.object(pull, "_stamp_merge") as stamp:
            code, result = self.run_merge(prs=[pr, pr, {**pr, "status": "completed"}],
                                          spec="1", records=OTHERS)
        self.assertEqual((code, result["ok"], read.call_count), (0, True, 1), result)
        stamp.assert_not_called()

    def long_branch(self, **changes):
        """Azure's merge of `develop` into `master` with a spec that only carries it."""
        pr = {**PR, "sourceRefName": "refs/heads/develop", **changes}
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "master"}
        with mock.patch("quenching.git.base.branch_flow", return_value=flow), \
                mock.patch("quenching.git.carried.carries", return_value=(True, "")), \
                mock.patch.object(pull, "_stamp_merge") as stamp:
            code, result = self.run_merge(prs=[pr], spec="1", records=OTHERS)
        stamp.assert_not_called()
        self.assertEqual(self.bodies, [])
        return code, result

    def test_a_forks_long_branch_is_refused(self):
        for status in ("active", "completed"):
            code, result = self.long_branch(status=status, forkSource={"name": "fork"},
                                            lastMergeTargetCommit={"commitId": "b" * 40})
            self.assertEqual((code, result["code"]), (2, "git-pr-spec-head-mismatch"), result)

    def test_a_completed_one_with_no_merge_range_is_refused(self):
        code, result = self.long_branch(status="completed")
        self.assertEqual((code, result["code"]), (2, "git-pr-spec-carry-unread"), result)
        self.assertIn("no merge range", result["message"])

    def test_record_of_a_completed_one_reads_its_merge_range(self):
        pr = {**PR, "status": "completed", "lastMergeTargetCommit": {"commitId": "b" * 40}}
        with mock.patch.object(pull, "_provider", return_value="azure-boards"), \
                mock.patch.object(pull, "_az", return_value=(0, json.dumps(pr), "")):
            *_, ends = pull._pr_ends(226343, URL, "develop")
        self.assertEqual(ends(), ("b" * 40, HEAD))

    def test_another_specs_pull_request_is_refused_before_the_policies(self):
        with mock.patch.object(pull, "_stamp_merge") as stamp:
            for status in ("active", "completed"):
                code, result = self.run_merge(prs=[{**PR, "status": status}], spec="1",
                                              records=OTHERS)
                self.assertEqual((code, result["code"]), (2, "git-pr-spec-head-mismatch"), status)
                self.assertEqual(len(self.calls), 1)
        stamp.assert_not_called()

    def test_another_specs_pull_request_is_refused_on_every_reread(self):
        for final, patch_code in (({**PR, "status": "completed"}, 0), (PR, 0),
                                  ({**PR, "status": "completed"}, 1)):
            reads = [PR, PR, final] if patch_code else [PR, final]
            answers = iter([None, {"code": "git-pr-spec-head-mismatch", "message": "other"}]
                           if not patch_code else
                           [None, None, {"code": "git-pr-spec-head-mismatch", "message": "other"}])
            with mock.patch.object(azure_pull, "_spec_vs_merge",
                                   side_effect=lambda *a: next(answers)), \
                    mock.patch.object(pull, "_stamp_merge") as stamp:
                code, result = self.run_merge(prs=reads, spec="1", patch_code=patch_code)
            self.assertEqual((code, result["code"]), (2, "git-pr-spec-head-mismatch"))
            self.assertEqual(len(self.bodies), patch_code)
            stamp.assert_not_called()

    def test_another_repositorys_pull_request_is_never_completed(self):
        theirs = {**PR, "repository": {"id": "22222222-2222-2222-2222-222222222222"}}
        for url in (URL.replace("/_git/repo/", "/_git/theirs/"),
                    URL.replace("Some%20Project", "Theirs"), URL.replace("/org/", "/theirs/")):
            for status in ("active", "completed"):
                code, result = self.run_merge(url=url, prs=[{**theirs, "status": status}],
                                              origin_repository=REPOSITORY)
                self.assertEqual((code, result["code"]), (2, "git-pr-url-invalid"), url)
                self.assertEqual(self.bodies, [])
        for origin in ("https://github.com/o/r", ""):
            code, result = self.run_merge(origin=origin)
            self.assertEqual((code, result["code"]), (2, "git-pr-url-invalid"), origin)
        # `origin` the provider cannot read proves nothing either way.
        code, result = self.run_merge(url=URL.replace("/_git/repo/", "/_git/theirs/"))
        self.assertEqual((code, result["reason"]), (1, "unreadable"))
        self.assertEqual(self.bodies, [])

    def test_every_spelling_of_origin_merges_its_own_pull_request(self):
        for origin in (ORIGIN, "https://org@dev.azure.com/ORG/Some%20Project/_git/Repo",
                       "git@ssh.dev.azure.com:v3/org/Some%20Project/repo",
                       "work-alias:v3/org/Some%20Project/repo",
                       "https://org.visualstudio.com/DefaultCollection/Some%20Project/_git/repo",
                       "org@vs-ssh.visualstudio.com:v3/org/Some%20Project/repo"):
            code, result = self.run_merge(origin=origin)
            self.assertEqual(code, 0, (origin, result))
            self.assertFalse(any("--resource=repositories" in call for call in self.calls))

    def test_a_renamed_repository_is_known_by_its_id(self):
        old = "https://dev.azure.com/org/Old%20Project/_git/old"
        code, result = self.run_merge(origin=old, origin_repository=REPOSITORY)
        self.assertEqual(code, 0, result)
        asked = next(call for call in self.calls if "--resource=repositories" in call)
        self.assertIn("project=Old Project", asked)
        self.assertIn("repositoryId=old", asked)

    def test_red_pending_skipped_and_unreadable_evidence_never_complete(self):
        for status, reason in (("rejected", "failed"), ("queued", "pending"),
                               ("running", "pending"), ("notApplicable", "skipped-required"),
                               ("broken", "checks-unreadable"), (None, "checks-unreadable")):
            with self.subTest(status=status):
                code, result = self.run_merge(policies=[{**BUILD, "status": status}])
                self.assertEqual((code, result["reason"]), (1, reason))
                self.assertEqual(self.bodies, [])
        for policies in ([None], [{"configuration": None}], [{**BUILD, "context": []}]):
            code, result = self.run_merge(policies=policies)
            self.assertEqual((code, result["reason"]), (1, "checks-unreadable"))
        code, result = self.run_merge(policy_code=1)
        self.assertEqual((code, result["reason"]), (1, "checks-unreadable"))
        code, result = self.run_merge(unreadable=True)
        self.assertEqual((code, result["reason"]), (1, "merge-state"))

    def test_expired_build_and_pending_review_block_an_approved_build(self):
        code, result = self.run_merge(
            policies=[{**BUILD, "context": {"buildId": 5, "isExpired": True}}])
        self.assertEqual((code, result["reason"]), (1, "pending"))
        review = copy.deepcopy(BUILD)
        review["configuration"]["type"]["id"] = "minimum-reviewers"
        review["status"] = "running"
        code, result = self.run_merge(policies=[BUILD, review])
        self.assertEqual((code, result["reason"]), (1, "pending"))
        self.assertEqual(self.bodies, [])

    def test_moved_head_target_draft_conflicts_or_closed_pr_never_complete(self):
        changes = ({"lastMergeSourceCommit": {"commitId": "b" * 40}},
                   {"targetRefName": "refs/heads/other"}, {"isDraft": True},
                   {"mergeStatus": "conflicts"}, {"status": "abandoned"},
                   {"pullRequestId": 99}, {"isDraft": None})
        for change in changes:
            with self.subTest(change=change):
                code, result = self.run_merge(prs=[PR, {**PR, **change}])
                self.assertEqual((code, result["reason"]), (1, "merge-state"))
                self.assertEqual(self.bodies, [])

    def test_refused_or_asynchronous_patch_is_not_success(self):
        code, result = self.run_merge(prs=[PR, PR, PR], patch_code=1)
        self.assertEqual((code, result["reason"]), (1, "merge-refused"))
        for change, reason in (({"mergeStatus": "queued"}, "pending"),
                               ({"mergeStatus": "succeeded"}, "pending"),
                               ({"mergeStatus": "rejectedByPolicy"}, "merge-refused"),
                               ({"lastMergeSourceCommit": {"commitId": "b" * 40}}, "merge-state"),
                               ({"pullRequestId": 99}, "merge-state")):
            code, result = self.run_merge(prs=[PR, PR, {**PR, **change}])
            self.assertEqual((code, result["reason"]), (1, reason))
            self.assertFalse(result["ok"])

    def test_pending_policies_are_polled_before_writing(self):
        answers = iter([("pending", ["gate"], ""), ("green", [], "")])
        with mock.patch.object(azure_pull, "_checks", side_effect=lambda *args: next(answers)), \
                fake_sleep(azure_pull) as sleep, \
                contextlib.redirect_stderr(io.StringIO()):
            code, result = self.run_merge(wait=60)
        self.assertEqual(code, 0, result)
        sleep.assert_called_once_with(azure_pull.POLL_S)

    def test_asynchronous_completion_is_polled_until_confirmed(self):
        with fake_sleep(azure_pull) as sleep:
            code, result = self.run_merge(wait=60, prs=[PR, PR,
                {**PR, "mergeStatus": "queued"}, {**PR, "status": "completed"}])
        self.assertEqual(code, 0, result)
        sleep.assert_called_once_with(azure_pull.POLL_S)
        self.assertEqual(len(self.bodies), 1)

    def test_malformed_urls_and_invalid_wait_do_not_reach_az(self):
        for url, wait in ((URL + "\n", 0), (URL + "?x=1", 0), (URL + " --bypass-policy", 0),
                          (URL.replace("226343", "0"), 0), (URL, -1), (URL, 600)):
            code, _ = self.run_merge(url=url, wait=wait)
            self.assertEqual(code, 2)
            self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
