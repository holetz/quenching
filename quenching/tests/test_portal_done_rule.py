"""How long a concluded spec stays on a screen (spec 3253): the two rules that add up, their settings, the board
step and the home count."""
import contextlib
import datetime
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as base
from quenching.config import done as done_rules
from quenching.config.effective import effective
from quenching.config.schema import validate
from quenching.portal.panels import reading, tarefas
from quenching.portal.panels.reading import Window
from quenching.specs import store_loan

TODAY = datetime.date.today()


def ago(days: int) -> str:
    return (TODAY - datetime.timedelta(days=days)).isoformat()


def row(phase="archive", outcome="done", released=None):
    records = {"released": {"date": released} if released else None}
    return {"phase": phase, "outcome": outcome, "records": records}


class TheRule(unittest.TestCase):
    def window(self, rows, days=7, unreleased=True):
        return reading.window(done_rules.Rule(days, unreleased), rows)

    def test_inside_the_days_a_spec_stays_whatever_the_release(self):
        held = self.window([row(released=ago(0))])
        self.assertTrue(held.holds(row(released=ago(0)), ago(0)))
        self.assertTrue(held.holds(row(outcome="abandoned"), ago(7)))

    def test_outside_the_days_only_what_no_release_shipped_since_the_last_one_stays(self):
        rows = [row(released=ago(30)), row(released=ago(60))]
        held = self.window(rows)
        self.assertEqual(ago(30), held.release)
        self.assertEqual(ago(30), held.earliest)
        self.assertTrue(held.holds(row(), ago(10)))
        self.assertFalse(held.holds(row(released=ago(10)), ago(10)))
        self.assertFalse(held.holds(row(outcome="abandoned"), ago(10)))
        self.assertFalse(held.holds(row(), ago(31)), "closed before the last release")

    def test_the_day_of_the_last_release_holds_what_carries_no_release(self):
        held = self.window([row(released=ago(30))])
        self.assertTrue(held.holds(row(), ago(30)))
        self.assertFalse(held.holds(row(released=ago(30)), ago(30)))

    def test_a_store_with_no_release_has_only_the_days(self):
        held = self.window([row(), {"phase": "archive", "records": ["spec:released"]}])
        self.assertEqual("", held.release)
        self.assertTrue(held.holds(row(), ago(7)))
        self.assertFalse(held.holds(row(), ago(8)))

    def test_a_reopened_spec_is_not_concluded_and_its_release_still_dates_the_last_one(self):
        reopened = row(phase="plans", released=ago(3))
        held = self.window([reopened])
        self.assertEqual(ago(3), held.release)
        self.assertFalse(held.holds(reopened, ago(1)))

    def test_no_days_turns_that_rule_off_and_both_off_hold_nothing(self):
        held = self.window([row(released=ago(30))], days=0)
        self.assertEqual(Window("", ago(30)), held)
        self.assertFalse(held.holds(row(released=ago(0)), ago(0)))
        self.assertEqual("", self.window([row(released=ago(30))], days=0, unreleased=False).earliest)
        self.assertEqual("", self.window([row()], days=0).earliest)


class Declared(base.StoreCase):
    def declare(self, portal):
        path = os.path.join(self.root, ".agents", "quenching.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"shared": {"portal": portal}}, handle)


class TheSettings(Declared):
    def test_the_defaults_and_what_is_declared(self):
        self.assertEqual(done_rules.Rule(7, True, True), done_rules.read(self.root, "board"))
        self.assertEqual(done_rules.Rule(7, True, False), done_rules.read(self.root, "gantt"))
        self.declare({"board": {"doneDays": 0, "keepUnreleased": False},
                      "gantt": {"showDone": True, "doneDays": 30}})
        self.assertEqual(done_rules.Rule(0, False, True), done_rules.read(self.root, "board"))
        self.assertEqual(done_rules.Rule(30, True, True), done_rules.read(self.root, "gantt"))

    def test_a_value_of_the_wrong_type_reads_as_the_default(self):
        self.declare({"board": {"doneDays": -1, "keepUnreleased": "no"}, "gantt": {"doneDays": True}})
        self.assertEqual(done_rules.Rule(7, True, True), done_rules.read(self.root, "board"))
        self.assertEqual(7, done_rules.read(self.root, "gantt").days)

    def test_the_registry_checks_them_and_the_effective_configuration_lists_them(self):
        self.assertEqual((0, None), validate("shared.portal.board.doneDays", 0))
        self.assertIsNotNone(validate("shared.portal.gantt.doneDays", -1)[1])
        self.assertIsNotNone(validate("shared.portal.gantt.showDone", "yes")[1])
        keys = {r["key"]: r["value"] for r in effective(self.root)["values"]}
        self.assertEqual((7, False), (keys["shared.portal.board.doneDays"], keys["shared.portal.gantt.showDone"]))


class TheBoard(Declared):
    """One archived spec of each kind, closed on the days the feed says."""

    def setUp(self):
        super().setUp()
        self.events = []
        self.shipped = self.close("Shipped", 20, "released:\n  date: %s\n" % ago(20))
        self.recent = self.close("Recent", 2)
        self.waiting = self.close("Waiting", 12)
        self.same_day = self.close("Same day", 20)
        self.older = self.close("Older", 25)
        self.dropped = self.close("Dropped", 12, "outcome: abandoned\n")
        events = self.events

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] != "activity":
                    return store_loan.verb(root, argv, stdin)
                since = argv[argv.index("--since") + 1]
                found = [e for e in events if e["at"][:10] >= since]
                return 0, {"count": len(found), "omitted": 0, "events": found}

        self.panel = tarefas.Tarefas(loan=Feed())

    def close(self, title, days, extra=""):
        text = base.CAPTURED.format(title=title).replace("date: 2026-01-01\n", "date: 2026-01-01\n" + extra)
        self.backend.create_spec("archive", text)
        spec = str(self.backend.list_specs("archive")[-1]["id"])
        self.events.append({"at": f"{ago(days)}T12:00:00Z", "spec": int(spec), "kind": "archive"})
        self.events.sort(key=lambda e: e["at"])
        return spec

    def step(self):
        data = self.panel.board(self.ctx, {})
        lane, = (lane for lane in data["lanes"] if lane["lane"] == "done")
        return lane, [c["id"] for c in data["done"]]

    def metric(self):
        metric, = (m for m in self.panel.summary(self.ctx).metrics if m.label == "Concluídas")
        return metric.value, metric.text

    def test_the_two_rules_add_up_and_the_home_says_the_same(self):
        lane, cards = self.step()
        self.assertEqual([self.recent, self.waiting, self.same_day], cards)
        self.assertEqual((3, "nos últimos 7 dias ou ainda sem release", "7 dias ou sem release"),
                         (lane["count"], lane["rule"], lane["short"]))
        self.assertEqual(("3", lane["rule"]), self.metric())

    def test_each_rule_alone(self):
        self.declare({"board": {"keepUnreleased": False}})
        lane, cards = self.step()
        self.assertEqual(([self.recent], "nos últimos 7 dias"), (cards, lane["rule"]))
        self.declare({"board": {"doneDays": 0}})
        lane, cards = self.step()
        self.assertEqual(([self.recent, self.waiting, self.same_day], "ainda sem release"), (cards, lane["rule"]))
        self.assertEqual(("3", "ainda sem release"), self.metric())

    def test_with_both_off_the_step_is_empty_and_says_why(self):
        self.declare({"board": {"doneDays": 0, "keepUnreleased": False}})
        lane, cards = self.step()
        self.assertEqual(([], 0, True), (cards, lane["count"], lane["off"]))
        self.assertIn("desligadas", lane["rule"])
        self.assertEqual("0", self.metric()[0])

    def test_no_days_and_no_release_ever_says_so(self):
        self.backend.docs.pop(int(self.shipped))
        self.declare({"board": {"doneDays": 0}})
        lane, cards = self.step()
        self.assertEqual([], cards)
        self.assertIn("nenhuma release", lane["rule"])


if __name__ == "__main__":
    unittest.main()
