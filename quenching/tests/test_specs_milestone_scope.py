"""The scope of a milestone (spec 2758): composition, `dependsOn` and `after:`, the effective due
it gives, and the verbs that read it."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.specs import contract
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends import open_backend
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import forecast as forecast_mod
from quenching.specs.commands import plan as plan_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands import service as service_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config
from quenching.specs.milestone_scope import load_scope

TODAY = "2026-11-29"
NEAR = {"id": "near", "due": "2026-12-05"}
FAR = {"id": "far", "due": "2026-12-20"}


def doc(title: str, extra: str = "", tasks: str = "") -> str:
    head = f"---\ntitle: {title}\ndate: {TODAY}\n{extra}\n---\n\n# {title}\n\n## Problem\n\nP.\n"
    return head + (f"\n## Tasks\n\n{tasks}\n" if tasks else "")


def run_verb(func, root: str, **flags) -> dict:
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": True, "contract": None, "team": None, "area": None,
                                 **flags})
    with contextlib.redirect_stdout(buf):
        func(args, root, Emitter())
    return json.loads(buf.getvalue())


class Store(unittest.TestCase):
    """1 story in both milestones; 2 a dependency of 1; 3 a feature of `near` holding 4;
    5 asks for 6 by `after:`; 7 abandoned and cited."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name)
        (root / ".agents").mkdir()
        (root / ".agents" / "quenching.json").write_text(
            json.dumps({"specs": {"milestones": [NEAR, FAR]}}), encoding="utf-8")
        self.root = str(root)
        self.backend = b = MemoryBackend()
        b.create_spec("plans", doc("story", "milestones: [far, near]\ndependsOn: [2]"))
        b.create_spec("plans", doc("needed"))
        b.create_spec("plans", doc("feature", "milestone: near",
                                   "- [ ] S1 One — spec: #4"))
        b.create_spec("plans", doc("child"))
        b.create_spec("plans", doc("late", "",
                                   "- [ ] S1 A — spec: #6\n- [ ] S2 B — spec: #1 — after: S1"))
        b.create_spec("plans", doc("before"))
        b.create_spec("archive", doc("gone", "milestone: near\noutcome: abandoned"))
        for target in (read_mod, service_mod, forecast_mod, plan_mod):
            patcher = mock.patch.object(target, "open_backend", return_value=(b, None))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(iterations_mod, "today", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def scope(self, milestone: str) -> dict:
        index = load_scope(self.backend, load_config(self.root))
        return {int(k): (w["via"], w["because"]) for k, w in index.of(milestone).items()}

    def write(self, number: int, old: str, new: str) -> None:
        info = self.backend.read_spec(number)[0]
        self.backend.write_spec(info, info["text"].replace(old, new))


class TheScope(Store):
    def test_every_way_in_is_named(self):
        self.assertEqual({1: ("direct", ""), 2: ("dependency", "1"), 3: ("direct", ""),
                          4: ("feature", "3"), 6: ("dependency", "1")}, self.scope("near"))

    def test_a_story_added_to_a_linked_feature_enters(self):
        self.backend.create_spec("plans", doc("added later"))
        self.write(3, "spec: #4", "spec: #4\n- [ ] S2 Two — spec: #8")
        self.assertEqual(("feature", "3"), self.scope("near")[8])

    def test_an_epic_reaches_its_stories_and_a_direct_citation_wins(self):
        self.write(5, "date:", "milestone: far\ndate:")
        self.assertEqual(("feature", "5"), self.scope("far")[6])
        self.write(5, "- [ ] S2 B", "### 2. Next\n\n- [ ] S2 B")
        self.assertEqual(("feature", "5"), self.scope("far")[6])   # a second wave declares nothing
        self.write(5, "date:", "level: epic\ndate:")
        scope = self.scope("far")
        self.assertEqual(("epic", "5"), scope[6])
        self.assertEqual(("direct", ""), scope[1])

    def test_the_stories_of_an_abandoned_feature_stay(self):
        self.backend.create_spec("plans", doc("kept"))
        self.backend.create_spec("archive", doc("given up", "milestone: near\noutcome: abandoned",
                                                "- [ ] S1 Kept — spec: #8"))
        self.assertFalse({8, 9} & set(self.scope("near")), "its own link brings nothing")
        self.assertEqual({}, load_scope(self.backend, load_config(self.root)).for_spec(8))
        self.write(3, "spec: #4", "spec: #4\n- [ ] S2 Two — spec: #9")
        self.assertEqual(("feature", "3"), self.scope("near")[8])

    def test_the_stories_of_an_abandoned_sub_epic_stay(self):
        self.backend.create_spec("archive", doc("sub", "level: epic\noutcome: abandoned",
                                                "- [ ] S1 A — spec: #10"))          # 8
        self.backend.create_spec("plans", doc("top", "level: epic\nmilestone: far",
                                              "- [ ] S1 A — spec: #8"))             # 9
        self.backend.create_spec("plans", doc("under the sub-epic"))                 # 10
        index = load_scope(self.backend, load_config(self.root))
        self.assertIn("10", index.of("far"))
        self.assertNotIn("8", index.of("far"))
        self.assertIn("10", index.of_project({"id": "p", "epics": ["9"]}))
        self.assertEqual(([], []), index.composition(9))

    def test_a_story_with_a_live_holder_follows_it(self):
        self.backend.create_spec("plans", doc("moved"))
        self.backend.create_spec("archive", doc("given up", "outcome: abandoned", "- [ ] S1 A — spec: #8"))
        self.backend.create_spec("plans", doc("new home", "", "- [ ] S1 A — spec: #8"))
        self.write(3, "spec: #4", "spec: #4\n- [ ] S2 Two — spec: #9")
        self.assertNotIn(8, self.scope("near"))
        self.write(3, "spec: #9", "spec: #9\n- [ ] S3 Three — spec: #10")
        self.assertEqual(("feature", "3"), self.scope("near")[8])

    def test_a_cycle_does_not_stop_the_read(self):
        self.write(2, "date:", "dependsOn: [1]\ndate:")
        self.assertIn(2, self.scope("near"))


class TheDue(Store):
    def status(self, spec: int) -> dict:
        return run_verb(read_mod.cmd_status, self.root, spec=str(spec), epic=None,
                        no_fetch=False)

    def test_the_nearest_date_defines_it_and_the_next_takes_over(self):
        self.assertEqual(("near", "2026-12-05"), (self.status(1)["milestone"],
                                                  self.status(1)["milestoneDue"]))
        self.write(1, "milestones: [far, near]", "milestones: [far]")
        self.assertEqual("2026-12-20", self.status(1)["service"]["due"])

    def test_a_dependency_and_a_member_carry_the_due_with_their_reason(self):
        for spec, why in ((2, "dependency"), (4, "feature")):
            service = self.status(spec)["service"]
            self.assertEqual(("2026-12-05", why), (service["due"], service["dueReason"]))

    def test_a_declared_due_wins(self):
        self.write(2, "date:", "due: 2027-01-01\ndate:")
        self.assertEqual("declared", self.status(2)["service"]["dueVia"])

    def test_forecast_rank_and_list_use_the_whole_scope(self):
        target = run_verb(forecast_mod.cmd_forecast, self.root, milestone="near", items=None,
                          epic=None, by=None, dues=False, due=None, seed=1, trials=10)["target"]
        self.assertEqual([1, 2, 4, 6], sorted(target["specs"]))
        ranked = run_verb(service_mod.cmd_rank, self.root, milestone="near", owner=None,
                          assignee=None, service=None, limit=None)
        self.assertEqual([1, 2, 3, 4, 6], sorted(r["id"] for r in ranked["specs"]))
        listed = run_verb(read_mod.cmd_list, self.root, milestone="near", phase=None, lean=False,
                          full=False, limit=None, offset=None, owner=None, assignee=None)
        self.assertEqual([1, 2, 3, 4, 6], sorted(r["id"] for r in listed["specs"]
                                                 if r["phase"] == "plans"))


class TheVerbs(Store):
    def field(self, spec: int, **flags) -> dict:
        return run_verb(plan_mod.cmd_plan_field, self.root, field="milestone", spec=str(spec),
                        **{"value": None, "clear": False, "add": None, "remove": None, **flags})

    def test_the_list_is_edited_and_the_old_key_leaves(self):
        self.assertEqual(["near", "far"], self.field(3, add=["far"])["milestones"])
        self.assertNotIn("milestone:", self.backend.read_spec(3)[0]["text"])
        self.assertEqual(["far"], self.field(3, remove=["near"])["milestones"])
        self.assertEqual(["near", "far"], self.field(3, value="near,far")["milestones"])
        self.assertEqual("sp-unknown-milestone", self.field(3, add=["ghost"])["code"])
        self.assertEqual([], self.field(3, clear=True)["milestones"])

    def test_the_view_answers_what_is_missing(self):
        view = run_verb(plan_mod.cmd_milestones, self.root, milestone="near",
                        contract="management/v1")
        self.assertEqual([], contract.validate(view, "milestoneDetail"))
        self.assertEqual({"total": 4, "done": 0, "remaining": 4, "blocked": 0}, view["totals"])
        rows = {r["id"]: r for r in view["missing"]}
        self.assertEqual(("dependency", "1", ["far"]),
                         (rows[2]["via"], rows[2]["because"], rows[2]["otherMilestones"]))
        self.assertEqual(["far"], rows[1]["otherMilestones"])

    def test_what_impedes_it_is_listed_even_from_another_milestone(self):
        self.write(6, "## Problem", "## Tasks\n\n- [!] 1.1 x\n\n## Problem")
        view = run_verb(plan_mod.cmd_milestones, self.root, milestone="near",
                        contract="management/v1")
        self.assertEqual([], contract.validate(view, "milestoneDetail"))
        rows = {r["id"]: (r["why"], r["waiting"], r["otherMilestones"])
                for r in view["impediments"]}
        self.assertEqual({2: ("dependency", ["1"], ["far"]), 6: ("blocked", ["1"], ["far"])},
                         rows)

    def test_a_delivered_milestone_stops_charging(self):
        config = pathlib.Path(self.root) / ".agents" / "quenching.json"
        config.write_text(json.dumps({"specs": {"milestones": [
            {**NEAR, "delivered": "2026-11-30"}, FAR]}}), encoding="utf-8")
        status = run_verb(read_mod.cmd_status, self.root, spec="1", epic=None, no_fetch=False)
        self.assertEqual("2026-12-20", status["service"]["due"])


class TheElement(store.GitStoreFixture):
    """`milestone-set` over the git store: the element, its history and the old list entry."""

    OLD = {"id": "r1", "name": "One", "due": "2027-01-01", "doneWhen": ["[x] a", "b"]}

    def repo(self, name: str, milestones: list | None = None) -> str:
        path = self.clone(name)
        os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
        with open(os.path.join(path, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": "git"}, fh)
        if milestones is not None:
            GitBackend(path).write_config({"milestones": milestones})
        return path

    def set(self, root: str, ident: str = "r1", **flags) -> dict:
        given = dict.fromkeys(("name", "due", "owner", "done_when", "delivered", "motive",
                               "text", "why"))
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "false"}):
            return run_verb(plan_mod.cmd_milestone_set, root, milestone=ident,
                            **{**given, "remove": False, **flags})

    def listed(self, root: str) -> list:
        return run_verb(plan_mod.cmd_milestones, root, milestone=None)["milestones"]

    def test_the_first_edit_moves_the_entry_into_an_element_with_its_history(self):
        a = self.repo("a", [self.OLD])
        before = self.listed(a)
        made = self.set(a, due="2027-02-01", why="the vendor slipped")
        self.assertEqual((False, {"due": "2027-01-01"}), (made["created"], made["replaced"]))
        element = json.loads(self.remote_file("specs/artifacts/_milestones/r1.json"))
        self.assertEqual([], json.loads(self.remote_file("quenching.json"))["specs"]["milestones"])
        self.assertEqual({"actor": "fixture", "agent": False, "field": "due",
                          "from": "2027-01-01", "to": "2027-02-01", "why": "the vendor slipped"},
                         {k: v for k, v in element["history"][0].items() if k != "at"})
        after = self.listed(self.repo("b"))[0]
        self.assertEqual({**before[0], "due": "2027-02-01"},
                         {k: v for k, v in after.items() if k != "history"})

    def test_an_edit_that_changes_nothing_leaves_the_entry_where_it_is(self):
        a = self.repo("a", [self.OLD])
        tip = self.remote_tip()
        self.assertEqual({}, self.set(a, due="2027-01-01")["replaced"])
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual("sp-scope-conflict", self.set(a, why="no field")["code"])

    def test_create_edit_deliver_and_remove(self):
        a = self.repo("a")
        made = self.set(a, "v2", name="Two", due="2026-12-10", done_when=["a", "[x] b"],
                        motive="the audit", text="line one\nline two")
        self.assertEqual((True, "the audit", "line one\nline two"),
                         (made["created"], made["milestone"]["motive"], made["milestone"]["text"]))
        self.assertEqual([], contract.validate(
            run_verb(plan_mod.cmd_milestones, a, milestone="v2", contract="management/v1"),
            "milestoneDetail"))
        edited = self.set(a, "v2", done_when=["b", "c"], motive="")["milestone"]
        self.assertEqual([("b", True), ("c", False)],
                         [(r["text"], r["done"]) for r in edited["doneWhen"]])
        self.assertNotIn("motive", edited)
        self.assertEqual("sp-bad-due", self.set(a, "v2", due="soon")["code"])
        self.assertEqual("sp-bad-scalar", self.set(a, "v2", text="ana@example.test")["code"])
        self.assertEqual("delivered",
                         self.set(a, "v2", delivered="2026-11-30")["milestone"]["state"])
        open_backend(a)[0].create_spec("plans", doc("story", "milestones: [v2]"))
        self.assertEqual("sp-milestone-in-use", self.set(a, "v2", remove=True)["code"])
        self.assertEqual("sp-scope-conflict", self.set(a, "v2", remove=True, why="x")["code"])
        self.assertEqual("v3", self.set(a, "v3", name="Three")["milestone"]["id"])
        self.assertEqual("v3", self.set(a, "v3", remove=True)["removed"])
        self.assertEqual(["v2"], [m["id"] for m in self.listed(a)])

    def test_removing_a_declared_milestone_takes_its_entry(self):
        a = self.repo("a", [self.OLD, {"id": "r2"}])
        self.assertEqual("r1", self.set(a, remove=True)["removed"])
        self.assertEqual(["r2"], [m["id"] for m in self.listed(a)])

    def test_an_id_of_the_old_format_stays_in_the_list(self):
        a = self.repo("a", [{"id": "Q4 2026"}])
        self.assertEqual("delivered",
                         self.set(a, "Q4 2026", delivered="2026-11-30")["milestone"]["state"])
        self.assertEqual("sp-milestone-id-format",
                         self.set(a, "Q4 2026", motive="m")["code"])
        self.assertEqual("Q4 2026", self.set(a, "Q4 2026", remove=True)["removed"])
        for ident in ("Q4 2026", "a/b", "março"):
            self.assertEqual("sp-bad-scalar", self.set(a, ident, due="2026-12-30")["code"], ident)

    def test_two_clones_keep_both_changes_and_the_second_says_what_it_replaced(self):
        a = self.repo("a", [self.OLD])
        b = self.repo("b")
        self.listed(b)                      # b has read the entry before a moves it
        self.set(a, name="First")
        second = self.set(b, due="2027-03-01")
        self.assertEqual(("First", "2027-03-01"),
                         (second["milestone"]["name"], second["milestone"]["due"]))
        third = self.set(a, due="2027-04-01")
        self.assertEqual({"due": "2027-03-01"}, third["replaced"])
        self.assertEqual(3, len(third["milestone"]["history"]))


if __name__ == "__main__":
    unittest.main()
