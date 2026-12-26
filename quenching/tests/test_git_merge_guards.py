"""`cq git pr merge` says merged only of what it read, of the spec's own PR, in this repository."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import backmerge, pull
from quenching.mcp.catalog import CATALOG
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.parse.records import spec_records

URL = "https://github.com/o/r/pull/7"
GREEN = [{"name": "gate", "bucket": "pass"}]
SPEC = "---\ntitle: S\ndate: 2026-10-25\n{extra}---\n## Problem\nx\n{tasks}"


class Gh:
    """One repository's `gh`: PR #7, `states` answered in turn by the reads of its state."""

    def __init__(self, *, head="plan/1-x", base="develop", states=("OPEN", "MERGED"),
                 merge_states=("CLEAN",), shas=("abc",), merge=(0, "", ""), url=URL,
                 fork=False):
        self.head, self.base, self.url, self.fork, self.merge = head, base, url, fork, merge
        self.states, self.merge_states, self.shas = list(states), list(merge_states), list(shas)
        self.calls: list[tuple] = []

    @staticmethod
    def _next(values):
        return values.pop(0) if len(values) > 1 else values[0]

    def merges(self):
        return [c for c in self.calls if c[:2] == ("pr", "merge")]

    def __call__(self, *argv, stdin=None):
        self.calls.append(argv)
        if argv[:2] == ("pr", "merge"):
            return self.merge
        fields = argv[argv.index("--json") + 1].split(",")
        data = {}
        if "state" in fields:
            state = self._next(self.states)
            if state is None:
                return 1, "", "HTTP 502"
            data["state"] = state
        if "mergeStateStatus" in fields:
            data["mergeStateStatus"] = self._next(self.merge_states)
            data["headRefOid"] = self._next(self.shas)
        data.update(url=self.url, number=7, headRefName=self.head, baseRefName=self.base,
                    isCrossRepository=self.fork)
        return 0, json.dumps({k: v for k, v in data.items() if k in fields}), ""


class Base(unittest.TestCase):
    def setUp(self):
        self.backend = MemoryBackend()
        backend = lambda *a, **k: (self.backend, {})  # noqa: E731
        self.clock = [0.0]
        synced = {"ok": True, "skipped": "test"}
        for patcher in (
                mock.patch.object(pull, "open_backend", side_effect=backend),
                mock.patch("quenching.specs.commands.fields.open_backend", side_effect=backend),
                mock.patch.object(pull, "sync_store", return_value=synced),
                mock.patch.object(pull, "_provider", return_value="github"),
                mock.patch.object(pull, "_checks", return_value=("green", GREEN, "")),
                # `pull`'s own `time`: patching the shared module's `sleep` reaches every thread.
                mock.patch.object(pull, "time", SimpleNamespace(monotonic=lambda: self.clock[0],
                                                                sleep=self._sleep)),
                mock.patch("quenching.git.window.merge_refusal", return_value=None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _sleep(self, seconds):
        self.clock[0] += seconds

    def spec(self, extra="", tasks=""):
        return str(self.backend.create_spec("plans", SPEC.format(extra=extra, tasks=tasks)))

    def run_pr(self, gh, *, action="merge", url=URL, wait=0, spec=None):
        # No remote of this checkout holds the simulated head.
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_head_on_remote", return_value={}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(SimpleNamespace(action=action, url=url, wait=wait, json=True,
                                               spec=spec, number=None))
        return code, json.loads(out.getvalue())

    def stamped(self, number=1):
        return spec_records(self.backend.read_spec(number)[0]["frontmatter"]).get("merge")


class OnlyAMergedPullRequestIsMerged(Base):
    def test_a_queued_pull_request_is_a_wait_and_stamps_nothing(self):
        self.spec()
        gh = Gh(states=("OPEN",))
        code, result = self.run_pr(gh, spec="1")
        self.assertEqual((code, result["ok"], result.get("reason")), (1, False, "queued"), result)
        self.assertIsNone(self.stamped())

    def test_queued_then_merged_then_ejected(self):
        self.spec()
        code, result = self.run_pr(Gh(states=("OPEN", "OPEN")), spec="1")
        self.assertEqual(result.get("reason"), "queued", result)
        code, result = self.run_pr(Gh(states=("OPEN", "OPEN")), spec="1")
        self.assertEqual(result.get("reason"), "queued", result)
        self.assertIsNone(self.stamped())
        code, result = self.run_pr(Gh(states=("MERGED",)), spec="1")
        self.assertEqual((code, result.get("alreadyMerged")), (0, True), result)
        self.assertIsNotNone(self.stamped())

    def test_an_exit_0_with_an_error_text_is_not_a_merge(self):
        code, result = self.run_pr(Gh(states=("OPEN",), merge=(0, "", "! failed to merge")))
        self.assertEqual((code, result["ok"]), (1, False), result)
        self.assertIn("failed to merge", result["message"])

    def test_a_lost_answer_claims_nothing_and_the_next_call_recovers(self):
        self.spec()
        code, result = self.run_pr(Gh(states=("OPEN", None)), spec="1")
        self.assertEqual((code, result["ok"], result.get("reason")), (1, False, "unknown"), result)
        self.assertIsNone(self.stamped())
        code, result = self.run_pr(Gh(states=("MERGED",)), spec="1")
        self.assertEqual((code, result.get("alreadyMerged")), (0, True), result)

    def test_a_normal_merge_reads_the_state_once_more_after_merging(self):
        gh = Gh()
        code, result = self.run_pr(gh)
        self.assertEqual((code, result["ok"]), (0, True), result)
        self.assertEqual(len(gh.calls), 5, gh.calls)   # state, view, view, merge, state

    def test_the_state_is_read_again_within_the_wait(self):
        self.spec()
        gh = Gh(states=("OPEN", "OPEN", "OPEN", "MERGED"))
        code, result = self.run_pr(gh, spec="1", wait=90)
        self.assertEqual((code, result["ok"], len(gh.merges())), (0, True, 1), result)
        self.assertIsNotNone(self.stamped())
        code, result = self.run_pr(Gh(states=("OPEN", "CLOSED")), wait=90)
        self.assertEqual((code, result.get("reason")), (1, "merge-refused"), result)
        self.clock[0] = 0.0
        code, result = self.run_pr(Gh(states=("OPEN",)), wait=90)
        self.assertEqual(result.get("reason"), "queued", result)
        self.assertTrue(60 <= self.clock[0] <= 90, self.clock)

    def test_both_waits_are_waits_to_the_mcp_tool_and_the_back_merge(self):
        self.assertLessEqual({"queued", "unknown"}, CATALOG["git_pr_merge"].waits)
        self.assertLessEqual({"queued", "unknown"}, set(backmerge.TRANSIENT))


class UnknownIsReadAgain(Base):
    def test_unknown_that_settles_within_the_wait_merges(self):
        gh = Gh(merge_states=("CLEAN", "UNKNOWN", "UNKNOWN", "CLEAN"))
        code, result = self.run_pr(gh, wait=90)
        self.assertEqual((code, result["ok"], len(gh.merges())), (0, True, 1), result)

    def test_unknown_past_the_wait_is_a_wait(self):
        gh = Gh(merge_states=("CLEAN", "UNKNOWN"), states=("OPEN",))
        code, result = self.run_pr(gh, wait=90)
        self.assertEqual((result.get("reason"), gh.merges()), ("unknown", []), result)
        self.assertLessEqual(self.clock[0], 90)

    def test_a_head_that_moves_during_the_wait_is_never_merged(self):
        gh = Gh(merge_states=("CLEAN", "UNKNOWN", "CLEAN"), shas=("abc", "abc", "def"),
                states=("OPEN",))
        code, result = self.run_pr(gh, wait=90)
        self.assertEqual((result.get("reason"), gh.merges()), ("merge-state", []), result)


class TheSpecOwnsThePullRequest(Base):
    def refused(self, gh, spec="1"):
        code, result = self.run_pr(gh, spec=spec)
        self.assertEqual((code, result.get("code"), gh.merges()),
                         (2, "git-pr-spec-head-mismatch", []), result)

    def merged(self, gh, spec="1"):
        code, result = self.run_pr(gh, spec=spec)
        self.assertEqual((code, result.get("ok")), (0, True), result)
        self.assertIsNotNone(self.stamped(int(spec)))

    def test_another_specs_pull_request_is_refused_before_the_merge(self):
        self.spec()
        self.refused(Gh(head="plan/2-y"))

    def test_an_already_merged_one_is_not_stamped(self):
        self.spec()
        self.refused(Gh(head="plan/2-y", states=("MERGED",)))
        self.assertIsNone(self.stamped())

    def test_a_forks_pull_request_of_another_name_is_refused(self):
        self.spec()
        self.refused(Gh(head="patch-1", fork=True))

    def test_hotfix_and_slot_branches_merge(self):
        self.spec()
        self.merged(Gh(head="hotfix/1-x", base="main"))
        self.spec()
        self.merged(Gh(head="2-slot"), spec="2")

    def test_a_recorded_branch_of_another_prefix_and_a_renamed_one_merge(self):
        self.spec("branch: {base: develop, work: wip/anything}\n")
        self.merged(Gh(head="wip/anything"))
        self.spec("branch: {base: develop, work: plan/2-old}\n")
        self.merged(Gh(head="plan/2-new"), spec="2")

    def test_the_pull_request_the_spec_recorded_merges_under_any_name(self):
        self.spec("pr: {number: 7, url: " + URL + ", date: 2026-10-25}\n")
        self.merged(Gh(head="renamed"))

    def test_a_composite_merges_its_release_pull_request(self):
        self.spec()
        self.spec(tasks="## Tasks\n\n- [x] S1 S — spec: #1\n")
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "main"}
        with mock.patch("quenching.git.base.branch_flow", return_value=flow):
            self.merged(Gh(head="develop", base="main"), spec="2")
            self.refused(Gh(head="plan/1-x", base="main"), spec="2")

    def test_the_exceptions_refuse_forks_release_and_hotfix_names_and_stray_release_heads(self):
        self.spec("branch: {base: develop, work: plan/1-old}\n"
                  "pr: {number: 7, url: " + URL + ", date: 2026-10-25}\n")
        self.refused(Gh(head="renamed", fork=True))
        self.spec("branch: {base: develop, work: plan/2-old}\n")
        for head in ("plan/2-new", "release/2-0", "hotfix/2-urgent"):
            self.refused(Gh(head=head, fork=head == "plan/2-new"), spec="2")
        self.spec(tasks="## Tasks\n\n- [x] S1 S — spec: #1\n")
        flow = {"flow": "integration", "base": "develop", "releaseBranch": "main"}
        with mock.patch("quenching.git.base.branch_flow", return_value=flow):
            for head in ("dependabot/pip/x-1.2", "hotfix/urgent", "plan/9-release-2026-10-25"):
                self.refused(Gh(head=head, base="main"), spec="3")
            self.merged(Gh(head="plan/release-2026-10-25", base="main"), spec="3")

    def test_a_hotfix_record_keeps_its_renamed_hotfix(self):
        self.spec("branch: {base: main, work: hotfix/1-old}\n")
        self.merged(Gh(head="hotfix/1-new", base="main"))

    def test_without_a_spec_nothing_is_asked(self):
        gh = Gh(head="anything")
        code, result = self.run_pr(gh)
        self.assertEqual(code, 0, result)


class TheTextsBoundTheRepeat(unittest.TestCase):
    ROOT = pathlib.Path(__file__).resolve().parents[1]

    def test_every_text_that_repeats_pr_merge_carries_the_ceiling(self):
        for name in ("agents/spec-orchestrator.md", "skills/quenching-specs/references/autopilot.md",
                     "skills/quenching-git/references/promote.md",
                     "skills/quenching-git/references/release-stages/step-3-test.md"):
            text = " ".join((self.ROOT / name).read_text(encoding="utf-8").split())
            self.assertIn("`queued`", text, name)
            self.assertIn("up to 30 minutes in all", text, name)
        self.assertIn("up to 30 minutes in all", pull.CALL_AGAIN)


class TheUrlIsThisRepositorys(Base):
    OTHER = "https://github.com/else/where/pull/7"

    def test_another_repositorys_url_is_not_merged(self):
        gh = Gh()
        code, result = self.run_pr(gh, url=self.OTHER)
        self.assertEqual((code, result.get("code"), gh.merges()),
                         (2, "git-pr-url-invalid", []), result)

    def test_its_checks_are_not_read(self):
        code, result = self.run_pr(Gh(), action="checks", url=self.OTHER)
        self.assertEqual((code, result.get("code")), (2, "git-pr-url-invalid"), result)

    def test_case_is_not_another_repository(self):
        code, result = self.run_pr(Gh(), url="https://GitHub.com/O/R/pull/7")
        self.assertEqual(code, 0, result)

    def test_an_unreadable_pull_request_is_not_merged(self):
        gh = Gh(states=(None,))
        code, result = self.run_pr(gh)
        self.assertEqual((code, result.get("reason"), gh.merges()), (1, "unreadable", []), result)


class NoChecksIsNotALoginError(unittest.TestCase):
    def test_a_branch_named_like_a_login_error(self):
        for name in ("feat/oauth-login", "fix/403-page", "fix/connect-timeout"):
            err = f"no checks reported on the '{name}' branch"
            self.assertEqual(pull.explain_none(err)[0], "no-workflow", name)

    def test_real_errors_keep_their_reason(self):
        for err in ("HTTP 403: Resource not accessible by personal access token",
                    "HTTP 401: Bad credentials", "To get started, please run:  gh auth login"):
            self.assertEqual(pull.explain_none(err)[0], "permission", err)

    def test_the_probe_reads_a_repository_named_oauth_as_no_route(self):
        for message, reason in (("could not resolve to a Repository named 'o/oauth-app'", "no-route"),
                                ("please run:  gh auth login", "unauthenticated")):
            with mock.patch.object(pull, "_provider", return_value="github"), \
                    mock.patch.object(pull, "_gh", return_value=(1, "", message)), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                pull.cmd_pr(SimpleNamespace(action="probe", json=True))
            self.assertEqual(json.loads(out.getvalue())["reason"], reason, message)


if __name__ == "__main__":
    unittest.main()
