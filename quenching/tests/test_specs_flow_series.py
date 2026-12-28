"""The weekly series `cq specs flow` answers for the indicators (spec 3264), against a pinned day."""
from __future__ import annotations

import unittest

import _paths  # noqa: F401
from quenching.specs import forecast as fc
from test_specs_forecast import CFG, POLICY, TODAY, daily, done, event, noon, spec

POLICY = {**POLICY, "minSamples": 3}


def series(open_specs=(), archived=(), events=(), policy=POLICY, day=TODAY) -> dict:
    evs = fc.events_by_spec(list(events))
    rows, counts = fc.departures(list(archived), evs, CFG, policy["cycleStart"])
    block = fc.sle(fc.history(rows, day, policy, counts), policy)
    return fc.series(list(open_specs), list(archived), evs, rows, block, policy, day)


class TheWeeks(unittest.TestCase):
    def test_twelve_weeks_end_today(self):
        found = series()
        self.assertEqual((12, TODAY, fc.add_days(TODAY, -77)),
                         (len(found["weeks"]), found["weeks"][-1], found["weeks"][0]))

    def test_an_empty_store_says_nothing(self):
        found = series()
        for name in ("deliveries", "leadTime", "cycleTime", "decisionWait", "overSle"):
            self.assertEqual([None] * 12, found[name], name)

    def test_a_week_before_the_first_departure_is_none_and_not_zero(self):
        found = series(archived=daily(21, 1))
        self.assertEqual([None] * 9 + [7, 7, 7], found["deliveries"])


class TheMedians(unittest.TestCase):
    def test_the_last_point_is_the_median_of_the_window_that_ends_today(self):
        found = series(archived=daily(21, 1))
        self.assertEqual(4, found["cycleTime"][-1])     # approved 3 days before, both ends count
        self.assertIsNone(found["cycleTime"][0])

    def test_the_lead_time_comes_from_the_released_records(self):
        archived = [done(n, "2026-11-27", released={"date": "2026-11-28"}) for n in (1, 2, 3)]
        self.assertEqual(27, series(archived=archived)["leadTime"][-1])


class TheWaiting(unittest.TestCase):
    def test_a_spec_counts_from_refined_until_approved_or_gone(self):
        first = spec(1, phase="plans", refined={"date": "2026-11-01"})
        second = spec(2, phase="plans", refined={"date": "2026-11-01"},
                      approved={"date": "2026-11-20"})
        gone = done(3, "2026-11-10", refined={"date": "2026-11-01"})
        found = series(open_specs=[first, second], archived=[gone])["decisionWait"]
        self.assertEqual([3, 2, 1, 1], found[-4:])
        self.assertIsNone(found[0])


class OverTheUsualTime(unittest.TestCase):
    def test_the_open_specs_older_than_today_s_sle_are_rebuilt(self):
        old = spec(100, phase="plans", approved={"date": "2026-11-01"})
        new = spec(101, phase="plans", approved={"date": "2026-11-28"})
        found = series(open_specs=[old, new], archived=daily(21, 1))["overSle"]
        self.assertEqual((1, 1), (found[-1], found[-2]))
        aged = fc.aging([old, new], {}, fc.sle(fc.history(
            fc.departures(daily(21, 1), {}, CFG, "commitment")[0], TODAY, POLICY), POLICY),
            POLICY, TODAY)
        self.assertEqual(sum(1 for r in aged if r["flag"] == "over-sle"), found[-1])

    def test_an_archived_spec_stops_counting_on_its_departure(self):
        left = done(100, "2026-11-25", approved="2026-10-01")
        events = [event(100, noon("2026-11-25"), "archive")]
        found = series(archived=[*daily(21, 1), left], events=events)["overSle"]
        self.assertEqual((0, 1), (found[-1], found[-2]))


if __name__ == "__main__":
    unittest.main()
