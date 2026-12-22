"""The scope of a milestone (spec 2758): composition, `dependsOn` and `after:`, the effective due
it gives, and the verbs that read it."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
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
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import forecast as forecast_mod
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
        for target in (read_mod, service_mod, forecast_mod):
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
        scope = self.scope("far")
        self.assertEqual(("epic", "5"), scope[6])
        self.assertEqual(("direct", ""), scope[1])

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


if __name__ == "__main__":
    unittest.main()
