"""What a run executes (spec 2759): `next --milestone` and `next --epic` over a declared epic."""
from __future__ import annotations

import json
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from unittest import mock

from quenching.specs.commands import epic as epic_mod
from quenching.specs.commands import next as next_mod
from quenching.specs.commands import runset as runset_mod
from quenching.specs.mcp import ToolArgs, TOOLS

from test_specs_milestone_scope import Store, doc, run_verb

APPROVED = "approved: yes"


class Runs(Store):
    """The milestone store: 1 cites `near` and depends on 2, which does not; 3 is a feature of
    `near` holding 4; 5 (not cited) asks for 6 by `after:`."""

    def setUp(self):
        super().setUp()
        for target in (next_mod, epic_mod, runset_mod):
            if hasattr(target, "open_backend"):
                patcher = mock.patch.object(target, "open_backend",
                                            return_value=(self.backend, None))
                patcher.start()
                self.addCleanup(patcher.stop)
        patcher = mock.patch("quenching.specs.backends.open_backend",
                             return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def approve(self, *numbers: int) -> None:
        for n in numbers:
            self.write(n, "date:", f"{APPROVED}\ndate:")

    def next(self, **flags) -> dict:
        return run_verb(next_mod.cmd_next, self.root,
                        **{"front": False, "spec": None, "epic": None, "milestone": None,
                           "limit": None, **flags})


class Milestone(Runs):
    def test_a_dependency_that_does_not_cite_it_runs_before_who_asks(self):
        self.approve(1, 2, 4, 6)
        got = self.next(milestone="near")
        self.assertLess(got["order"].index("2"), got["order"].index("1"))
        self.assertLess(got["order"].index("6"), got["order"].index("1"))
        by = {r["spec"]: r for r in got["rows"]}
        self.assertEqual(("dependency", ["2", "6"]), (by["2"]["via"], sorted(by["1"]["after"])))
        self.assertNotIn("1", [r["spec"] for r in got["ready"]])
        self.assertEqual([], got["leftOut"])
        self.assertFalse(got["finished"])

    def test_what_is_left_out_says_why(self):
        self.approve(1)
        self.write(4, "## Problem", "## Tasks\n\n- [!] 1.1 x\n\n## Problem")
        got = self.next(milestone="near")
        why = {r["spec"]: (r["reason"], r["waitingOn"]) for r in got["leftOut"]}
        self.assertEqual(("needs-design", []), why["2"])
        self.assertEqual("blocked", why["4"][0])
        self.assertEqual(("waiting", ["2", "6"]), (why["1"][0], sorted(why["1"][1])))
        self.assertEqual([], got["order"])

    def test_autonomy_takes_the_unapproved_and_marks_what_to_develop(self):
        got = self.next(milestone="near", autonomous=True)
        self.assertEqual([], got["leftOut"])
        self.assertTrue(all(r["needsDevelop"] for r in got["rows"]))

    def test_an_unknown_milestone_is_refused(self):
        self.assertEqual("sp-unknown-milestone", self.next(milestone="nope")["code"])

    def test_a_milestone_that_could_not_be_read_is_not_said_to_be_unknown(self):
        for issue in ({"code": "sp-store-read-refused"},
                      {"code": "sp-element-unreadable", "id": "lost"}):
            with self.subTest(issue["code"]), mock.patch.object(
                    runset_mod, "load_config",
                    return_value={"milestones": [], "planIssues": [issue]}):
                got = self.next(milestone="lost")
                self.assertEqual("sp-unknown-milestone", got["code"])
                self.assertIn("read", got["message"])
                self.assertNotIn("is no milestone of `specs.milestones`", got["message"])

    def test_it_is_its_own_question(self):
        self.assertEqual("sp-milestone-conflict",
                         self.next(milestone="near", spec="1")["code"])


class MilestoneOrder(Runs):
    """An epic over 8 (cites `far`), 9 (cites `near`, depends on 10) and 10, which cites nothing."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("in far", f"{APPROVED}\nmilestone: far"))
        b.create_spec("plans", doc("in near", f"{APPROVED}\nmilestone: near\ndependsOn: [10]"))
        b.create_spec("plans", doc("needed", APPROVED))
        b.create_spec("plans", doc("epic", "level: epic",
                                   "- [ ] S1 A — spec: #8\n- [ ] S2 B — spec: #9\n- [ ] S3 C — spec: #10"))

    def order(self, *ranked: str) -> list[str]:
        config = pathlib.Path(self.root) / ".agents" / "quenching.json"
        document = json.loads(config.read_text(encoding="utf-8"))
        for milestone in document["specs"]["milestones"]:
            milestone["order"] = ranked.index(milestone["id"]) + 1
        config.write_text(json.dumps(document), encoding="utf-8")
        return self.next(epic="11")["order"]

    def test_the_run_follows_the_milestones_with_the_dependency_ahead(self):
        self.assertEqual(["10", "9", "8"], self.order("near", "far"))
        self.assertEqual(["8", "10", "9"], self.order("far", "near"))


class DeclaredEpic(Runs):
    """8 is an epic over the feature 9 (10, 11 in item order) and the loose story 12."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("epic", "level: epic",
                                   "- [ ] S1 F — spec: #9\n- [ ] S2 L — spec: #12"))
        b.create_spec("plans", doc("feature", "", "- [ ] S1 A — spec: #10\n- [ ] S2 B — spec: #11"))
        b.create_spec("plans", doc("first", "priority: {level: 9}"))
        b.create_spec("plans", doc("second", "priority: {level: 1}"))
        b.create_spec("plans", doc("loose", "priority: {level: 5}"))

    def test_the_approved_run_in_rank_order_and_a_feature_keeps_its_own(self):
        self.approve(10, 11, 12)
        got = self.next(epic="8")
        self.assertEqual("epic", got["level"])
        # The feature holds the slots of levels 1 and 9 and fills them in item order.
        self.assertEqual(["10", "12", "11"], got["order"])
        self.assertEqual([], got["leftOut"])

    def test_the_unapproved_are_reported_and_the_epic_stays_open(self):
        self.approve(10)
        got = self.next(epic="8")
        self.assertEqual(["10"], got["order"])
        self.assertEqual({"11": "needs-design", "12": "needs-design"},
                         {r["spec"]: r["reason"] for r in got["leftOut"]})
        self.assertFalse(got["finished"])
        self.assertEqual("plans", self.backend.read_spec(8)[0]["phase"])


class AbandonedHolder(Runs):
    """8 blocks 10, an abandoned feature of epic 11 (cites `far`) that lists the open story 9."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("blocker", APPROVED))
        b.create_spec("plans", doc("story", APPROVED))
        b.create_spec("archive", doc("given up", "outcome: abandoned\ndependsOn: [8]", "- [ ] S1 A — spec: #9"))
        b.create_spec("plans", doc("epic", "level: epic", "- [ ] S1 F — spec: #10"))

    def held(self, **flags) -> tuple:
        got = self.next(**flags)
        self.assertNotIn("9", [r["spec"] for r in got["ready"]])
        return next((r["reason"], r["waitingOn"]) for r in got["leftOut"] if r["spec"] == "9")

    def test_its_dependency_holds_the_story_in_both_runs(self):
        self.write(11, "date:", "milestone: far\ndate:")
        self.assertEqual(("waiting", ["8"]), self.held(milestone="far"))
        self.assertEqual(("waiting", ["8"]), self.held(epic="11"))

    def test_it_holds_a_story_that_cites_the_milestone_itself(self):
        self.write(9, "date:", "milestone: far\ndate:")
        self.assertEqual(("waiting", ["8"]), self.held(milestone="far"))


class MovedStory(Runs):
    """Story 9 moved to the live feature 11 of epic 12 (cites `far`); the abandoned 10, which
    depends on 8, still lists it."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("blocker", APPROVED))
        b.create_spec("plans", doc("story", APPROVED))
        b.create_spec("archive", doc("given up", "outcome: abandoned\ndependsOn: [8]", "- [ ] S1 A — spec: #9"))
        b.create_spec("plans", doc("new home", "", "- [ ] S1 A — spec: #9"))
        b.create_spec("plans", doc("epic", "level: epic\nmilestone: far", "- [ ] S1 F — spec: #11"))

    def test_it_stays_held_when_only_a_release_lists_it(self):
        self.write(11, "title: new home", "title: Release 2026-12-01")
        self.write(12, "spec: #11", "spec: #10")
        for flags in ({"milestone": "far"}, {"epic": "12"}):
            (left,) = [r for r in self.next(**flags)["leftOut"] if r["spec"] == "9"]
            self.assertEqual(["8"], left["waitingOn"], flags)

    def test_the_abandoned_dependency_does_not_hold_it(self):
        for flags in ({"milestone": "far"}, {"epic": "12"}):
            self.assertIn("9", [r["spec"] for r in self.next(**flags)["ready"]], flags)

    def test_it_holds_no_more_with_the_abandoned_feature_in_the_epic(self):
        self.write(12, "spec: #11", "spec: #11\n- [ ] S2 G — spec: #10")
        for flags in ({"milestone": "far"}, {"epic": "12"}):
            self.assertIn("9", [r["spec"] for r in self.next(**flags)["ready"]], flags)


class AbandonedEpic(Runs):
    """8 (cites `far`) lists the abandoned epic 9, which lists the approved story 10; 11 is open."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", doc("epic", "level: epic\nmilestone: far", "- [ ] S1 E — spec: #9"))
        b.create_spec("archive", doc("given up", "level: epic\noutcome: abandoned", "- [ ] S1 A — spec: #10"))
        b.create_spec("plans", doc("story", APPROVED))
        b.create_spec("plans", doc("blocker"))

    def assert_held(self):
        got = self.next(milestone="far")
        self.assertNotIn("10", got["order"])
        (left,) = [r for r in got["leftOut"] if r["spec"] == "10"]
        self.assertEqual(("waiting", ["11"]), (left["reason"], left["waitingOn"]))

    def test_the_milestone_waits_for_what_it_depends_on(self):
        self.write(9, "date:", "dependsOn: [11]\ndate:")
        self.assert_held()

    def test_the_milestone_waits_for_what_it_was_after(self):
        self.write(8, "- [ ] S1 E — spec: #9", "- [ ] S1 B — spec: #11\n- [ ] S2 E — spec: #9 — after: S1")
        self.assert_held()

    def test_a_live_feature_between_keeps_the_wait(self):
        self.write(9, "date:", "dependsOn: [11]\ndate:")
        self.write(9, "spec: #10", "spec: #12")
        self.backend.create_spec("plans", doc("feature", "", "- [ ] S1 A — spec: #10"))
        self.assert_held()

    def test_a_feature_moved_to_a_live_epic_leaves_the_wait_behind(self):
        self.write(9, "date:", "dependsOn: [11]\ndate:")
        self.write(9, "spec: #10", "spec: #12")
        self.write(8, "spec: #9", "spec: #9\n- [ ] S2 F — spec: #12")
        self.backend.create_spec("plans", doc("feature", "", "- [ ] S1 A — spec: #10"))
        self.assertIn("10", self.next(milestone="far")["order"])

    def test_a_delivered_dependency_frees_it(self):
        self.write(9, "date:", "dependsOn: [11]\ndate:")
        self.backend.move_spec(self.backend.read_spec(11)[0], "archive")
        self.write(11, "date:", "outcome: done\ndate:")
        self.assertEqual(["10"], self.next(milestone="far")["order"])

    def test_the_epic_run_answers_as_before(self):
        self.write(9, "date:", "dependsOn: [11]\ndate:")
        got = self.next(epic="8")
        self.assertEqual([], got["order"])
        self.assertEqual([("10", "blocked", [])],
                         [(r["spec"], r["reason"], r["waitingOn"]) for r in got["leftOut"]])


class AbandonedDependency(Runs):
    """An abandoned dependency holds under a live feature and under an abandoned one alike."""

    def test_both_wait_on_it_in_both_runs(self):
        b = self.backend
        b.create_spec("archive", doc("blocker", "outcome: abandoned"))
        b.create_spec("plans", doc("story", APPROVED))
        b.create_spec("plans", doc("holder", "dependsOn: [8]", "- [ ] S1 A — spec: #9"))
        b.create_spec("plans", doc("epic", "level: epic\nmilestone: far", "- [ ] S1 F — spec: #10"))
        for abandoned in (False, True):
            if abandoned:
                self.backend.move_spec(self.backend.read_spec(10)[0], "archive")
                self.write(10, "date:", "outcome: abandoned\ndate:")
            for flags in ({"milestone": "far"}, {"epic": "11"}):
                (left,) = [r for r in self.next(**flags)["leftOut"] if r["spec"] == "9"]
                self.assertEqual(("waiting", ["8"]), (left["reason"], left["waitingOn"]), (abandoned, flags))


class DependencyOutsideTheEpic(Runs):
    """An epic over one story that depends on a delivered feature the epic does not hold."""

    def test_its_members_pr_is_looked_up_so_the_story_runs(self):
        b = self.backend
        b.create_spec("plans", doc("epic", "level: epic", "- [ ] S1 A — spec: #9"))
        b.create_spec("plans", doc("story", f"{APPROVED}\ndependsOn: [10]"))
        b.create_spec("plans", doc("feature", "", "- [ ] S1 B — spec: #11"))
        b.create_spec("archive", doc("merged", "outcome: done\npr: {number: 7}"))
        with mock.patch.object(runset_mod, "pr_states",
                               side_effect=lambda members, root: {
                                   k: "MERGED" for k in members}):
            got = self.next(epic="8")
        self.assertEqual(["9"], got["order"])


class Tool(unittest.TestCase):
    def test_specs_next_takes_a_milestone(self):
        build = TOOLS["specs_next"][2]
        self.assertEqual(["next", "--milestone", "v9.1"], build({"milestone": "v9.1"})[:3])
        with self.assertRaises(ToolArgs):
            build({"milestone": "v9.1", "epic": "1"})


if __name__ == "__main__":
    unittest.main()
