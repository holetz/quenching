"""`cq git release status` (spec 2701): which stages of a release the configuration turns on, the
durable signal of each, and the next step, over throwaway repositories and an in-memory store."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import main as git_main, release_status
from quenching.specs.backends.base import SpecBackend
from quenching.specs.backends.memory import MemoryBackend
from test_git_inventory import Flow, failing_git, git

COST = {"threshold": 100, "currency": "BRL", "estimate": "make estimate"}
INTEGRATION = {"integrationBranch": "develop", "releaseBranch": "main"}


class NoArtifacts(MemoryBackend):
    """A tracker store: the artifact calls are the interface's own refusals."""
    list_artifacts = SpecBackend.list_artifacts


class Release(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.store = MemoryBackend()
        for patcher in (
                mock.patch.dict(os.environ, {
                    "QUENCHING_USER_CONFIG": os.path.join(self.flow.root, "none.json")}),
                mock.patch.object(release_status, "open_backend", lambda _root: (self.store, {}))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def configure(self, shared: dict, release: dict | None = None) -> None:
        self.flow.declare({"shared": {"git": shared}, "specs": {"release": release or {}}})

    def cq(self, *argv: str) -> tuple[int, dict]:
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = git_main([*argv, "--json"])
        finally:
            os.chdir(before)
        return code, json.loads(out.getvalue())

    def status(self, spec: str | None = None, *, code: int = 0) -> dict:
        got, payload = self.cq("release", "status", *(["--spec", spec] if spec else []))
        self.assertEqual(code, got, payload)
        return payload

    def enabled(self, payload: dict) -> list[str]:
        return [s["name"] for s in payload["stages"] if s["enabled"]]

    def signal(self, payload: dict, name: str) -> dict:
        return next(s["signal"] for s in payload["stages"] if s["name"] == name)

    def write_spec(self, spec: int, phase: str, title: str, records: str = "",
                   members: tuple[int, ...] = ()) -> None:
        items = "".join(f"- [ ] S{n} Member — spec: #{m}\n" for n, m in enumerate(members, 1))
        self.store.docs[spec] = (phase, f"---\ntitle: {title}\ndate: 2026-12-21\n{records}---\n\n"
                                        f"# {title}\n\n## Problem\n\nx\n\n## Tasks\n\n{items}")

    def member(self, spec: int, *, released: str = "", phase: str = "archive") -> None:
        self.write_spec(spec, phase, f"Member {spec}",
                        "outcome: done\n" + (f"released: {released}\n" if released else ""))


class WhatIsOn(Release):
    def test_the_trunk_flow_only_publishes(self):
        self.flow.hotfix({"CHANGELOG.md": "# Changelog\n"})
        self.configure({"releaseBranch": "main"})
        payload = self.status()
        self.assertEqual((["publish"], "publish"), (self.enabled(payload), payload["next"]))

    def test_merge_without_a_test_cost_promotes_publishes_and_returns(self):
        self.flow.direct({"CHANGELOG.md": "# Changelog\n"}, "log")
        self.configure(INTEGRATION)
        payload = self.status()
        self.assertEqual((["promote", "publish", "return"], "promote"),
                         (self.enabled(payload), payload["next"]))

    def test_selective_with_a_test_cost_and_no_changelog(self):
        self.configure({**INTEGRATION, "promotion": "selective"}, {"testCost": COST})
        payload = self.status()
        self.assertEqual((["select", "test", "promote", "return"], "select"),
                         (self.enabled(payload), payload["next"]))

    def test_the_run_command_carries_the_id_of_a_known_release_only(self):
        self.configure(INTEGRATION, {"run": "make tests R={id} D=$HOME/{ids}"})
        self.member(11)
        settings = self.status("11")["settings"]
        self.assertEqual(("make tests R=11 D=$HOME/{ids}", None),
                         (settings["run"], settings.get("templates")))
        settings = self.status()["settings"]
        self.assertEqual((None, {"run": "make tests R={id} D=$HOME/{ids}"}),
                         (settings["run"], settings["templates"]))

    def test_only_a_bare_id_is_the_placeholder(self):
        kept = "t ${id} {{id}} ${{id}}"
        self.member(11)
        self.configure(INTEGRATION, {"run": kept})
        for spec in ("11", None):
            settings = self.status(spec)["settings"]
            self.assertEqual(["testIndex", "executorRoot", "run", "workItemType"], list(settings))
            self.assertEqual(kept, settings["run"], spec)
        mixed = "for id in a; do t ${id}; done; r {id} '{\"r\": {id}}'"
        self.configure(INTEGRATION, {"run": mixed})
        self.assertEqual("for id in a; do t ${id}; done; r 11 '{\"r\": 11}'",
                         self.status("11")["settings"]["run"])
        self.assertEqual({"run": mixed}, self.status()["settings"]["templates"])

    def test_the_declared_publish_wins_over_the_changelog(self):
        self.configure(INTEGRATION, {"publish": True})
        self.assertIn("publish", self.enabled(self.status()))
        self.flow.direct({"CHANGELOG.md": "# Changelog\n"}, "log")
        self.configure(INTEGRATION, {"publish": False})
        self.assertNotIn("publish", self.enabled(self.status()))

    def test_a_store_without_artifacts_turns_the_test_off_with_a_finding(self):
        self.store = NoArtifacts()
        self.configure(INTEGRATION, {"run": "make tests"})
        payload = self.status(code=1)
        self.assertNotIn("test", self.enabled(payload))
        self.assertEqual(["git-release-test-no-artifacts"], [f["code"] for f in payload["findings"]])
        self.member(11)
        self.assertEqual("promote", self.status("11", code=1)["next"])

    def test_the_trunk_flow_turns_the_test_off_with_a_finding(self):
        self.configure({"releaseBranch": "main"}, {"testCost": COST})
        payload = self.status(code=1)
        self.assertEqual([], self.enabled(payload))
        self.assertEqual("git-release-test-trunk", payload["findings"][0]["code"])

    def test_refusals(self):
        self.configure(INTEGRATION, {"publish": "no"})
        self.assertEqual("sp-selective-config-invalid", self.status(code=2)["code"])
        self.configure({"releaseBranch": "main", "promotion": "selective"})
        self.assertEqual("git-promotion-needs-integration", self.status(code=2)["code"])
        for wrong in ({**INTEGRATION, "releaseBranch": ["main"]}, {"integrationBranch": ["develop"]}):
            with self.subTest(git=wrong):
                self.configure(wrong)
                self.assertEqual("git-config-value-invalid", self.status(code=2)["code"])
        for wrong in ({"integrationBranch": ""}, ["develop"]):
            with self.subTest(git=wrong):
                self.configure(wrong)
                self.assertEqual("git-release-config-invalid", self.status(code=2)["code"])
        self.configure(INTEGRATION)
        self.assertEqual("git-release-spec-unknown", self.status("99", code=2)["code"])
        self.assertEqual("git-release-remote-unknown", self.cq("release", "status", "--remote", "no")[1]["code"])


class OpenReleases(Release):
    def test_without_a_spec_the_open_release_specs_are_listed(self):
        self.configure({"integrationBranch": "develop", "releaseBranch": "main"})
        self.write_spec(90, "plans", "Release 2026-12-21 — 2")
        self.write_spec(80, "archive", "Release 2026-12-01 — 1")
        self.write_spec(11, "plans", "Member 11")
        out = self.status()
        self.assertEqual([{"spec": "90", "title": "Release 2026-12-21 — 2"}], out["openReleases"])
        self.assertNotIn("openReleases", self.status("90"))

    def test_a_store_that_does_not_answer_is_said_never_read_as_none_open(self):
        self.configure({"releaseBranch": "main"})
        refusal = ({}, {"code": "x", "message": "no store here"})
        with mock.patch.object(release_status, "open_backend", lambda _root: refusal):
            out = self.status()
        self.assertEqual((None, "no store here"), (out["openReleases"], out["openReleasesError"]))


class VulnerabilityCheck(Release):
    """With `select` off, the status says when the release owes `cq toolchain outdated`."""

    BLOCK = {"blockVulnerabilityFrom": "high"}

    def committed(self, shared: dict, release: dict, branch: str = "develop") -> str:
        """Declare, and put the declaration on `branch`: the policy is read from a commit."""
        git(self.repo, "checkout", "-q", branch)
        self.configure(shared, release)
        git(self.repo, "add", "-f", ".agents/quenching.json")
        git(self.repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", "declare")
        self.flow.push()
        return self.flow.head()

    def due(self, spec: str | None = None) -> tuple:
        payload = self.status(spec)
        return payload["next"], payload["vulnerabilityCheck"]

    def test_due_before_the_promotion_and_not_after_it(self):
        self.flow.direct({"CHANGELOG.md": "# Changelog\n", ".gitignore": ".agents/\n"}, "log")
        self.configure(INTEGRATION)
        self.assertEqual(("promote", False), self.due())
        self.configure(INTEGRATION, self.BLOCK)
        self.assertEqual(("promote", False), self.due(), "a block only in the checkout")
        sha = self.committed(INTEGRATION, self.BLOCK)
        self.assertEqual(("promote", True), self.due())
        self.configure(INTEGRATION)
        payload = self.status()
        self.assertEqual((True, sha), (payload["vulnerabilityCheck"], payload["vulnerabilityCommit"]),
                         "a block the checkout misses")
        git(self.repo, "checkout", "-q", "--", ".agents/quenching.json")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        self.flow.push()
        self.assertEqual(("publish", False), self.due())
        pathlib.Path(self.repo, "CHANGELOG.md").write_text("# Changelog\n\n## 1.0.0\n\nx\n",
                                                           encoding="utf-8")
        self.assertEqual(0, self.cq("release", "tag", "1.0.0")[0])
        git(self.repo, "push", "-q", "origin", "main", "1.0.0")
        self.assertEqual(("return", False), self.due())
        self.flow.back_merge()
        self.assertEqual((None, False), self.due())

    def test_due_before_the_test(self):
        self.member(11)
        self.flow.direct({"new.txt": "1\n"}, "new")
        self.committed(INTEGRATION, {"testCost": COST, **self.BLOCK})
        self.assertEqual(("test", True), self.due())

    def test_due_before_the_publication_of_the_trunk_flow(self):
        self.flow.hotfix({"CHANGELOG.md": "# Changelog\n"})
        self.committed({"releaseBranch": "main"}, self.BLOCK, "main")
        self.assertEqual(("publish", True), self.due())
        # a commit of the local primary that is not pushed is what gets tagged
        self.configure({"releaseBranch": "main"}, {})
        git(self.repo, "add", "-f", ".agents/quenching.json")
        git(self.repo, "commit", "-q", "--no-verify", "-m", "no block")
        self.configure({"releaseBranch": "main"}, self.BLOCK)
        self.assertEqual(("publish", False), self.due())

    def test_not_due_with_select_on(self):
        self.configure({**INTEGRATION, "promotion": "selective"}, {"testCost": COST, **self.BLOCK})
        self.assertEqual(("select", False), self.due())
        self.member(11)
        self.assertFalse(self.status("11")["vulnerabilityCheck"])

    def test_an_invalid_policy_of_the_commit_due_refuses(self):
        for wrong in ({"blockVulnerabilityFrom": "severe"}, {"blockVulnerabilityfrom": "high"}):
            with self.subTest(release=wrong):
                self.committed(INTEGRATION, wrong)
                self.configure(INTEGRATION, self.BLOCK)
                refusal = self.status(code=2)
                self.assertEqual("sp-selective-config-invalid", refusal["code"])
                self.assertNotIn("cq-policy-", refusal["message"])
                git(self.repo, "checkout", "-q", "--", ".agents/quenching.json")


class ReleaseOfTwo(Release):
    """Release 90 carries 11 and 12; 13 stays on the integration branch."""

    def setUp(self):
        super().setUp()
        self.configure({**INTEGRATION, "promotion": "selective"},
                       {"testCost": COST, "publish": True})
        self.flow.hotfix({"CHANGELOG.md": "# Changelog\n"})
        git(self.repo, "tag", "-a", "1.0.0", "-m", "1.0.0", "main")
        git(self.repo, "push", "-q", "origin", "1.0.0")
        self.flow.back_merge()
        self.commits = {n: self.flow.spec(f"plan/{n}-x", {f"src/{n}.txt": "1\n"})["commit"]
                        for n in (11, 12, 13)}
        for n in (11, 12, 13):
            self.member(n)
        self.release()

    def release(self, records: str = "", members: tuple[int, ...] = (11, 12),
                phase: str = "plans") -> None:
        self.write_spec(90, phase, "Release 2026-12-22 — 2", records, members)

    def promotion_branch(self, *specs: int) -> None:
        git(self.repo, "checkout", "-q", "-B", "promote/r", "main")
        for spec in specs:
            git(self.repo, "cherry-pick", "-x", self.commits[spec])
        git(self.repo, "push", "-q", "-f", "origin", "promote/r")

    def promote_both(self) -> None:
        for spec in (11, 12):
            self.flow.copy(self.commits[spec])
        self.flow.back_merge()

    def tested(self) -> None:
        self.store.artifacts[("90", "test-cost.json")] = '{"version": 1, "tests": []}'
        self.release("testCost: {verdict: pass, by: human, actual: 40}\n")

    def tested_and_archived(self) -> None:
        self.release("outcome: done\ntestCost: {verdict: pass, by: human, actual: 40}\n",
                     phase="archive")


class VulnerabilityCheckOfTheBranch(ReleaseOfTwo):
    """With `select` on, the pushed promotion branch is checked before its PR."""

    def push_branch(self, release: dict) -> str:
        shared = {**INTEGRATION, "promotion": "selective"}
        declared = {"testCost": COST, "publish": True}
        self.promotion_branch(11, 12)
        self.configure(shared, {**declared, **release})
        git(self.repo, "add", "-f", ".agents/quenching.json")
        git(self.repo, "commit", "-q", "--no-verify", "-m", "declare")
        git(self.repo, "push", "-q", "-f", "origin", "promote/r")
        sha = self.flow.head()
        git(self.repo, "checkout", "-q", "develop")
        self.configure(shared, declared)
        return sha

    def due(self) -> tuple:
        payload = self.status("90")
        return payload["next"], payload["vulnerabilityCheck"], payload["vulnerabilityCommit"]

    def test_only_a_pushed_branch_that_declares_the_block_is_owed_the_check(self):
        self.tested()
        self.assertEqual(("promote", False, None), self.due(), "no promotion branch yet")
        self.push_branch({})
        self.assertEqual(("promote", False, None), self.due())
        sha = self.push_branch({"blockVulnerabilityFrom": "high"})
        self.assertEqual(("promote", True, sha), self.due())


class TheWay(ReleaseOfTwo):
    def test_a_branch_that_carries_only_part_of_the_members_is_named_by_code(self):
        self.tested()
        self.assertNotIn("partial", self.signal(self.status("90"), "promote"), "nothing pushed")
        self.promotion_branch(11)
        seen = self.signal(self.status("90"), "promote")
        self.assertEqual((None, {"code": "git-release-branch-partial", "branch": "promote/r",
                                 "specs": ["12"]}), (seen["branch"], seen["partial"]))
        self.promotion_branch(11, 12)
        seen = self.signal(self.status("90"), "promote")
        self.assertEqual("promote/r", seen["branch"])
        self.assertNotIn("partial", seen)

    def test_a_release_spec_with_no_member_is_still_selecting(self):
        self.release(members=())
        self.assertEqual("select", self.status("90")["next"])

    def test_a_spec_that_conducts_its_own_release_is_selected(self):
        self.write_spec(11, "archive", "Release único por estágios", "outcome: done\n")
        payload = self.status("11")
        self.assertEqual(("test", ["11"]), (payload["next"], self.signal(payload, "select")["members"]))

    def test_the_whole_way(self):
        payload = self.status("90")
        self.assertEqual(("test", ["11", "12"]),
                         (payload["next"], [m["spec"] for m in payload["members"]]))
        self.assertIsNone(self.signal(payload, "test")["branch"])

        self.promotion_branch(11)
        self.assertIsNone(self.signal(self.status("90"), "test")["branch"])
        self.promotion_branch(11, 12)
        self.store.artifacts[("90", "test-cost.json")] = '{"version": 1, "tests": []}'
        self.release("testCost: {verdict: pass, by: human, estimated: 42}\n")
        payload = self.status("90")
        self.assertEqual("test", payload["next"])
        seen = self.signal(payload, "test")
        self.assertEqual((True, "human", None, "promote/r"),
                         (seen["table"], seen["approvedBy"], seen["actual"], seen["branch"]))

        self.tested()
        payload = self.status("90")
        self.assertEqual("promote", payload["next"])
        self.assertEqual(["11", "12"], self.signal(payload, "promote")["waiting"])

        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge promote/r", "promote/r")
        self.flow.push()
        payload = self.status("90")          # merged, not stamped yet
        self.assertEqual(("promote", [], ["11", "12"]),
                         (payload["next"], self.signal(payload, "promote")["waiting"],
                          self.signal(payload, "promote")["unreleased"]))

        self.member(11, released="{date: 2026-12-22}")
        self.member(12, released="{date: 2026-12-22}")
        self.assertEqual("publish", self.status("90")["next"])

        git(self.repo, "tag", "-a", "1.1.0", "-m", "1.1.0", "main")
        self.assertEqual("publish", self.status("90")["next"])   # a tag only here is not published
        git(self.repo, "push", "-q", "origin", "1.1.0")
        payload = self.status("90")          # the tag is out, the provider's release is not
        self.assertEqual(("publish", 0, ["11", "12"]),
                         (payload["next"], self.signal(payload, "publish")["commitsAfter"],
                          self.signal(payload, "publish")["unstamped"]))
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22, version: 1.1.0}")
        payload = self.status("90")
        self.assertEqual(("return", False), (payload["next"],
                                             self.signal(payload, "return")["contained"]))

        self.flow.back_merge()
        self.assertEqual("return", self.status("90")["next"])    # the release spec is still open
        self.tested_and_archived()
        self.assertIsNone(self.status("90")["next"])

    def test_a_reopened_member_goes_back_to_the_test_and_its_fix_is_missing(self):
        self.promotion_branch(11, 12)
        self.tested()
        self.member(12, phase="plans")
        payload = self.status("90")
        self.assertEqual(("test", ["12"]), (payload["next"], self.signal(payload, "test")["reopened"]))
        self.member(12)
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "branch", "-D", "plan/12-x")
        fix = self.flow.spec("plan/12-x", {"src/12.txt": "2\n"})["commit"]
        self.assertEqual([fix], self.signal(self.status("90"), "promote")["missing"])

    def test_the_window_of_this_release_holds_the_return(self):
        code, _payload = self.cq("window", "open", "--spec", "90", "--specs", "11,12")
        self.assertEqual(0, code)
        self.assertEqual("90", self.signal(self.status("90"), "test")["window"])
        self.promote_both()
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22, version: 1.0.0}")
        self.tested_and_archived()
        self.assertEqual("return", self.status("90")["next"])
        self.cq("window", "close", "--spec", "90")
        self.assertIsNone(self.status("90")["next"])


class PartialBranch(ReleaseOfTwo):
    """A branch with copies of only part of the members is named only where it would be the head of
    the release PR: under selective promotion (spec 3319)."""

    def seen(self, promotion: str | None, branch: str = "hotfix/urgent", *specs: int) -> dict:
        shared = {**INTEGRATION, **({"promotion": promotion} if promotion else {})}
        self.configure(shared, {"testCost": COST, "publish": True})
        self.tested()
        git(self.repo, "checkout", "-q", "-B", branch, "main")
        for spec in specs or (11,):
            git(self.repo, "cherry-pick", "-x", self.commits[spec])
        git(self.repo, "push", "-q", "-f", "origin", branch)
        return self.signal(self.status("90"), "promote")

    def test_a_leftover_hotfix_branch_is_not_partial_with_no_promotion_declared(self):
        self.assertNotIn("partial", self.seen(None))

    def test_a_leftover_hotfix_branch_is_not_partial_under_merge(self):
        self.assertNotIn("partial", self.seen("merge"))

    def named_branches(self, spec: str) -> list:
        payload = self.status(spec)
        return [self.signal(payload, "promote")["branch"], self.signal(payload, "promote")["missing"],
                self.signal(payload, "test")["branch"]]

    def test_a_hotfix_branch_with_every_member_is_not_the_branch_under_merge(self):
        self.seen("merge", "hotfix/urgent", 11, 12)
        self.assertEqual([None, [], None], self.named_branches("90"))

    def test_a_hotfix_branch_of_the_only_member_is_not_the_branch_with_no_promotion_declared(self):
        self.seen(None)
        self.member(11)
        self.assertEqual([None, [], None], self.named_branches("11"))

    def test_a_hotfix_branch_is_still_partial_under_selective(self):
        self.assertEqual(["12"], self.seen("selective")["partial"]["specs"])

    def test_a_whole_branch_is_not_partial_under_selective(self):
        self.assertNotIn("partial", self.seen("selective", "promote/r", 11, 12))


class NotOver(ReleaseOfTwo):
    """What still waits on the integration branch keeps the promotion open, stamped or not (spec 2772)."""

    def setUp(self):
        super().setUp()
        self.configure({**INTEGRATION, "promotion": "selective"}, {"publish": True})

    def promoted(self, payload: dict, *keys: str) -> tuple:
        seen = self.signal(payload, "promote")
        return (payload["next"], *(seen[key] for key in keys))

    def tag(self, version: str) -> None:
        git(self.repo, "tag", "-a", version, "-m", version, "main")
        git(self.repo, "push", "-q", "origin", version)

    def test_a_reopened_spec_is_released_again(self):
        self.flow.copy(self.commits[11])
        self.tag("1.1.0")
        self.flow.back_merge()
        released = "{date: 2026-12-22, version: 1.1.0}"
        self.member(11, released=released)
        self.assertIsNone(self.status("11")["next"])
        git(self.repo, "branch", "-D", "plan/11-x")
        self.flow.spec("plan/11-x", {"src/11.txt": "2\n"})
        for phase in ("plans", "archive"):
            with self.subTest(phase=phase):
                self.member(11, released=released, phase=phase)
                self.assertEqual(("promote", ["11"]), self.promoted(self.status("11"), "waiting"))

    def test_a_member_reverted_on_the_integration_branch_is_never_taken_as_promoted(self):
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "revert", "--no-edit", self.commits[11])
        self.flow.push()
        self.flow.copy(self.commits[12])
        payload = self.status("90")
        self.assertEqual(("promote", ["11"], ["11", "12"]),
                         self.promoted(payload, "waiting", "unreleased"))
        self.assertEqual(["11"], self.signal(payload, "promote")["reverted"])
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22}")
        self.assertEqual("promote", self.status("90")["next"])
        self.release(members=(12,))
        self.assertEqual(("publish", [], []),
                         self.promoted(self.status("90"), "waiting", "reverted"))

    def test_a_tag_without_the_version_stamped_is_a_publication_still_pending(self):
        self.flow.copy(self.commits[11])
        self.tag("1.1.0")
        self.flow.back_merge()
        self.member(11, released="{date: 2026-12-22}")
        self.assertEqual("publish", self.status("11")["next"])
        self.member(11, released="{date: 2026-12-22, version: 1.1.0}")
        self.assertIsNone(self.status("11")["next"])

    def test_a_copy_known_only_by_its_patch_never_ends_the_promotion(self):
        self.flow.hotfix({"other.txt": "x\n"})
        self.flow.copy(self.commits[11], trailer=False)
        self.flow.copy(self.commits[12])
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22}")
        self.assertEqual(("promote", ["11"], ["11"]),
                         self.promoted(self.status("90"), "waiting", "doubtful"))

    def test_without_a_spec_a_doubt_keeps_the_promotion_open_over_equal_trees(self):
        self.flow.hotfix({"other.txt": "x\n"})
        for n in (11, 12, 13):
            self.flow.copy(self.commits[n], trailer=False)
        self.flow.back_merge()
        seen = self.signal(self.status(), "promote")
        self.assertEqual((True, ["11", "12", "13"]), (seen["ahead"], seen["doubtful"]))

    def test_an_empty_commit_with_the_trailer_settles_a_copy_that_came_out_empty(self):
        self.flow.hotfix({"src/11.txt": "1\n", "other.txt": "x\n"})
        self.flow.copy(self.commits[12])
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22}")
        self.assertEqual(("promote", ["11"]), self.promoted(self.status("90"), "waiting"))
        git(self.repo, "commit", "-q", "--allow-empty", "-m",
            f"copy of 11\n\n(cherry picked from commit {self.commits[11]})")
        self.flow.push()
        self.assertEqual(("publish", []), self.promoted(self.status("90"), "waiting"))


class UndoneOnThePrimary(ReleaseOfTwo):
    """A promote reverted on the primary is never done, and nothing asks for a date (spec 2816)."""

    def setUp(self):
        super().setUp()
        self.configure(INTEGRATION, {"publish": False})
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #5 from x/develop", "develop")
        self.flow.push()
        git(self.repo, "revert", "--no-edit", "-m", "1", "HEAD")
        self.flow.push()
        self.revert = self.flow.head()

    def test_without_a_spec_the_promote_stays_open_until_the_revert_is_reverted(self):
        for backmerged in (False, True):
            with self.subTest(backmerged=backmerged):
                payload = self.status()
                seen = self.signal(payload, "promote")
                self.assertEqual(("promote", ["11", "12", "13"]), (payload["next"], seen["undone"]))
                self.flow.back_merge()
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "revert", "--no-edit", self.revert)
        self.flow.push()
        self.assertNotIn("undone", self.signal(self.status(), "promote"))

    def test_without_a_spec_only_what_was_undone_is_read(self):
        with mock.patch.object(release_status, "build_inventory", side_effect=AssertionError("whole")):
            self.assertEqual(["11", "12", "13"], self.signal(self.status(), "promote")["undone"])

    def test_the_text_names_the_undone_specs(self):
        payload = release_status.release_status(self.repo, "origin", None)
        self.assertIn("undone on the primary: 11, 12, 13", release_status._human(payload))

    def test_a_member_is_not_ready_to_be_stamped_even_when_it_already_was(self):
        for released in ("", "{date: 2026-12-22}"):
            with self.subTest(released=released):
                for n in (11, 12):
                    self.member(n, released=released)
                payload = self.status("90")
                self.assertEqual(("promote", ["11", "12"]),
                                 (payload["next"], self.signal(payload, "promote")["undone"]))

    def test_a_member_outside_the_revert_is_not_held(self):
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "revert", "--no-edit", self.revert)
        git(self.repo, "revert", "--no-edit", self.commits[13])
        self.flow.push()
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22}")
        self.assertNotIn("undone", self.signal(self.status("90"), "promote"))

    def test_a_message_edited_by_hand_keeps_it_open(self):
        git(self.repo, "commit", "-q", "--amend", "-m", "take it back")
        self.flow.push()
        payload = self.status()
        self.assertEqual(("promote", [self.flow.head()]),
                         (payload["next"], self.signal(payload, "promote")["undoneDoubtful"]))


class WhatGitDoesNotAnswer(ReleaseOfTwo):
    """A git call that fails is exit 2, never a stage done."""

    def over(self) -> None:
        self.promote_both()
        for n in (11, 12):
            self.member(n, released="{date: 2026-12-22, version: 1.0.0}")
        self.tested_and_archived()

    def refused(self, *needles: str, spec: str | None = "90") -> None:
        with self.subTest(git=needles), failing_git(*needles):
            payload = self.status(spec, code=2)
            self.assertEqual("git-release-git-failed", payload["code"])

    def test_a_failed_count_never_ends_a_release(self):
        self.promote_both()
        self.member(11, released="{date: 2026-12-22}")
        self.member(12, released="{date: 2026-12-22}")
        self.tested_and_archived()
        self.flow.hotfix({"new.txt": "1\n"})
        self.flow.back_merge()
        self.assertEqual("publish", self.status("90")["next"])
        self.refused("rev-list", "--count")

    def test_every_other_read_refuses_too(self):
        self.promotion_branch(11, 12)
        self.refused("rev-list", "--topo-order")
        self.refused("log", "--format=%B")
        self.refused("merge-base", "--is-ancestor")
        self.refused("diff", "--quiet", spec=None)
        self.configure({**INTEGRATION, "promotion": "selective"})
        self.refused("CHANGELOG.md")

    def test_the_window_is_read_on_origin_whatever_the_remote(self):
        git(self.repo, "remote", "add", "upstream", self.flow.bare)
        self.assertEqual(0, self.cq("window", "open", "--spec", "90", "--specs", "11")[0])
        self.over()
        code, payload = self.cq("release", "status", "--spec", "90", "--remote", "upstream")
        self.assertEqual((0, "return", "90"), (code, payload["next"],
                                               self.signal(payload, "return")["window"]))
        with failing_git("ls-remote", release_status.window.REF):
            self.assertEqual(2, self.cq("release", "status", "--spec", "90",
                                        "--remote", "upstream")[0])


class AnotherRemote(Release):
    def test_a_clone_without_origin_has_no_window_and_still_answers(self):
        self.configure(INTEGRATION)
        self.flow.direct({"CHANGELOG.md": "# Changelog\n"}, "log")
        git(self.repo, "remote", "rename", "origin", "upstream")
        code, payload = self.cq("release", "status", "--remote", "upstream")
        self.assertEqual((0, "promote"), (code, payload.get("next")), payload)
        self.assertIsNone(self.signal(payload, "return")["window"])


class WithoutASpec(Release):
    """The whole integration branch goes: the git alone says where the release stands."""

    def test_promote_publish_and_return(self):
        self.configure(INTEGRATION)
        self.flow.direct({"CHANGELOG.md": "# Changelog\n", ".gitignore": ".agents/\n"}, "log")
        self.assertEqual("promote", self.status()["next"])
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Promote", "develop")
        self.flow.push()
        self.assertEqual("publish", self.status()["next"])
        pathlib.Path(self.repo, "CHANGELOG.md").write_text("# Changelog\n\n## 1.0.0\n\nx\n",
                                                           encoding="utf-8")
        self.assertEqual(0, self.cq("release", "tag", "1.0.0")[0])
        git(self.repo, "push", "-q", "origin", "main", "1.0.0")
        self.assertEqual("return", self.status()["next"])
        self.flow.back_merge()
        self.assertIsNone(self.status()["next"])


if __name__ == "__main__":
    unittest.main()
