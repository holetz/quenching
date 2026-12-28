"""A merge verb that loses a race against a concurrent merge reports the PR as already merged."""
from __future__ import annotations

import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import azure_pull, pull
from test_git_azure_merge import BUILD, BUILT, ORIGIN, PR, URL as AZURE_URL

GH_URL = "https://github.com/o/r/pull/7"
GREEN = [{"name": "gate", "bucket": "pass"}]


def run_github(*, view, merge_code=0, merged_after, merges=None):
    """`view` answers `headRefOid,mergeStateStatus` reads; `merged_after` answers `state` reads."""
    states = iter(merged_after)
    views = iter(view)
    merges = [] if merges is None else merges

    def gh(*argv):
        if argv[:2] == ("pr", "merge"):
            merges.append(argv)
            return merge_code, "", "Pull request is already merged"
        if argv[-1] == "state,url":
            return 0, json.dumps({"state": next(states), "url": GH_URL}), ""
        if "state" in argv:
            done = merges and not merge_code
            return 0, json.dumps({"state": "MERGED" if done else next(states)}), ""
        return 0, json.dumps(next(views)), ""

    with mock.patch.object(pull, "_gh", side_effect=gh), \
            mock.patch.object(pull, "_checks", return_value=("green", GREEN, "")), \
            contextlib.redirect_stdout(io.StringIO()) as out:
        code = pull.cmd_pr(SimpleNamespace(action="merge", url=GH_URL, wait=0, json=True))
    return code, json.loads(out.getvalue())


CLEAN = {"headRefOid": "abc", "mergeStateStatus": "CLEAN", "baseRefName": "main"}



_SYNC_STUBS = [mock.patch(target, return_value={"ok": True, "skipped": "test"})
               for target in ("quenching.git.pull.sync_store",
                              "quenching.git.azure_pull.sync_store",
                              "quenching.specs.commands.push.sync_store")]
_SYNC_STUBS.append(mock.patch("quenching.git.pull._head_on_remote", return_value={}))
# A PR into `develop` would read the release window from this checkout's real `origin`.
_SYNC_STUBS.append(mock.patch("quenching.git.window.read", return_value=(None, None)))


def setUpModule():
    """The code-side sync points would send this checkout's own pending store writes; every
    test here stubs them (`test_specs_push.py` proves the sync itself on a fixture remote).
    The window read is stubbed too (`test_git_window.py` proves it on a fixture remote)."""
    for patcher in _SYNC_STUBS:
        patcher.start()


def tearDownModule():
    for patcher in _SYNC_STUBS:
        patcher.stop()


class GithubRaceTests(unittest.TestCase):
    def test_merge_refused_after_a_concurrent_merge_is_already_merged(self):
        code, result = run_github(view=[CLEAN, CLEAN], merge_code=1,
                                  merged_after=["OPEN", "MERGED"])
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"] and result["alreadyMerged"])

    def test_merge_state_after_a_concurrent_merge_is_already_merged(self):
        code, result = run_github(view=[CLEAN, {"headRefOid": "abc", "mergeStateStatus": "UNKNOWN"}],
                                  merged_after=["OPEN", "MERGED"])
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"] and result["alreadyMerged"])

    def test_an_open_pull_request_is_still_refused(self):
        code, result = run_github(view=[CLEAN, CLEAN], merge_code=1, merged_after=["OPEN", "OPEN"])
        self.assertEqual((code, result["ok"], result["reason"]), (1, False, "merge-refused"))
        code, result = run_github(view=[CLEAN, {"headRefOid": "abc", "mergeStateStatus": "BEHIND"}],
                                  merged_after=["OPEN", "OPEN"])
        self.assertEqual((code, result["reason"]), (1, "merge-state"))


class GithubRetargetTests(unittest.TestCase):
    DEV = {**CLEAN, "baseRefName": "develop"}
    MAIN = {**CLEAN, "baseRefName": "main"}

    def test_a_base_that_changed_during_the_wait_is_not_merged(self):
        merges = []
        code, result = run_github(view=[self.DEV, self.MAIN], merged_after=["OPEN", "OPEN"],
                                  merges=merges)
        self.assertEqual(merges, [])
        self.assertEqual((code, result.get("reason"), result.get("message")),
                         (1, "merge-state", "base develop -> main"), result)

    def test_a_merged_pull_request_with_another_base_is_already_merged(self):
        code, result = run_github(view=[self.DEV, self.MAIN], merged_after=["OPEN", "MERGED"])
        self.assertEqual((code, result.get("alreadyMerged")), (0, True), result)

    def test_an_unreadable_base_is_not_a_change_with_the_window_simulated(self):
        no_base = {k: v for k, v in CLEAN.items() if k != "baseRefName"}
        for view in ([self.DEV, no_base], [no_base, self.MAIN]):
            # Only holds with the window simulated: under a declared integration flow the real code
            # refuses a PR with no base (`release-window-unreadable`). This judges the comparison.
            with mock.patch("quenching.git.window.merge_refusal", return_value=None):
                code, result = run_github(view=view, merged_after=["OPEN"])
            self.assertEqual((code, result["ok"]), (0, True), (view, result))


class AzureRaceTests(unittest.TestCase):
    def run_merge(self, final):
        reads = iter([PR, PR, final])

        def az(*argv):
            if argv[:4] == ("repos", "pr", "policy", "list"):
                return 0, json.dumps([BUILD]), ""
            if argv[:3] == ("pipelines", "build", "show"):
                return 0, json.dumps(BUILT), ""
            if argv[:2] == ("rest", "--method=patch"):
                return 1, "", "already completed"
            return 0, json.dumps(next(reads)), ""

        with mock.patch.object(azure_pull, "_az", side_effect=az), \
                mock.patch.object(azure_pull, "origin_remote", return_value=ORIGIN), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(SimpleNamespace(action="merge", url=AZURE_URL, wait=0, json=True))
        return code, json.loads(out.getvalue())

    def test_patch_refused_after_a_concurrent_completion_is_already_merged(self):
        code, result = self.run_merge({**PR, "status": "completed"})
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"] and result["alreadyMerged"])

    def test_patch_refused_on_an_active_pull_request_is_still_refused(self):
        code, result = self.run_merge(PR)
        self.assertEqual((code, result["reason"]), (1, "merge-refused"))


if __name__ == "__main__":
    unittest.main()
