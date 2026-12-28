"""The Gantt's recorded span (spec 3252): what the store recorded of a spec's time, kept apart from its plan."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal.panels import portfolio
from test_portal_portfolio import CAPTURED, StoreCase
from test_specs_epics import archive

TODAY = "2026-02-01"


def row(date="2026-01-01", **records):
    return {"date": date, "records": {k: (v if isinstance(v, dict) else {"date": v}) for k, v in records.items()}}


class Recorded(unittest.TestCase):
    def span(self, held, archived=False, closed=None):
        return portfolio._recorded(held, archived, closed, TODAY)

    def test_an_open_spec_not_started_waits_from_its_capture(self):
        for held in (row(), row(priority="2026-01-09", refined="2026-01-10")):
            self.assertEqual({"start": "2026-01-01", "end": TODAY, "kind": "waiting", "open": True}, self.span(held))

    def test_a_started_spec_runs_from_its_approval_else_its_first_work_record(self):
        for held, start in ((row(approved="2026-01-05", pr="2026-01-09"), "2026-01-05"),
                            (row(pr="2026-01-09", run="2026-01-07"), "2026-01-07"),
                            (row(branch={"work": "b"}), "2026-01-01")):
            self.assertEqual({"start": start, "end": TODAY, "kind": "recorded", "open": True}, self.span(held))

    def test_an_archived_spec_ends_on_its_archive_day_else_its_review_or_pull_request(self):
        held = row(approved="2026-01-05", reviewed="2026-01-12", pr="2026-01-11")
        for closed, end in (("2026-01-15", "2026-01-15"), (None, "2026-01-12")):
            self.assertEqual({"start": "2026-01-05", "end": end, "kind": "recorded"}, self.span(held, True, closed))
        self.assertEqual("2026-01-11", self.span(row(pr="2026-01-11"), True)["end"])

    def test_an_abandoned_spec_never_started_runs_from_capture_to_its_archive(self):
        self.assertEqual({"start": "2026-01-01", "end": "2026-01-03", "kind": "recorded"},
                         self.span(row(), True, "2026-01-03"))

    def test_with_no_closing_day_only_the_start_is_known(self):
        self.assertEqual({"start": "2026-01-01", "end": "2026-01-01", "kind": "recorded", "unended": True},
                         self.span(row(), True))

    def test_a_spec_with_no_date_at_all_has_no_span(self):
        self.assertIsNone(self.span(row(date=None)))
        self.assertIsNone(self.span({}, True, "2026-01-03"))


class Ahead(unittest.TestCase):
    """A writer east of the reader stamps a day the reader has not reached yet."""
    WRITTEN = "2026-02-02"
    #: (which date of the spec is `WRITTEN`, the spec, archived, the archive day)
    CASES = (("capture", row(date=WRITTEN), False, None),
             ("approval", row(approved=WRITTEN), False, None),
             ("work record", row(date=None, run=WRITTEN), False, None),
             ("archive", row(), True, WRITTEN))

    def spans(self, today):
        for name, held, archived, closed in self.CASES:
            with self.subTest(name, today=today):
                yield name, portfolio._recorded(held, archived, closed, today)

    def test_a_reader_a_day_behind_draws_it_as_today_and_keeps_the_day_to_say(self):
        for name, span in self.spans("2026-02-01"):
            self.assertIsNotNone(span)
            self.assertEqual("2026-02-01", span["end"])
            self.assertEqual("2026-01-01" if name == "archive" else "2026-02-01", span["start"])
            self.assertEqual(self.WRITTEN, span["said"]["end" if name == "archive" else "start"])

    def test_a_reader_a_day_ahead_reads_it_as_written(self):
        for name, span in self.spans("2026-02-03"):
            self.assertNotIn("said", span)
            self.assertEqual(self.WRITTEN, span["end" if name == "archive" else "start"])

    def test_further_ahead_is_not_recorded(self):
        for name, span in self.spans("2026-01-31"):
            if name == "archive":
                self.assertTrue(span["unended"])
            elif name == "approval":
                self.assertEqual("2026-01-01", span["start"])
            else:
                self.assertIsNone(span)


class Gantt(StoreCase):
    def test_the_plan_and_the_record_are_apart_and_the_bars_stay_planned(self):
        self.backend.create_spec("plans", CAPTURED.format(title="Feita"))
        done = self.backend.list_specs("plans")[-1]["id"]
        archive(self.backend, done)
        data = self.panel.gantt(self.ctx, {})
        planned, waiting = data["items"][self.alfa], data["items"][self.loose]
        self.assertEqual(("2026-01-05", "2026-01-20", "2026-01-01"),
                         (planned["start"], planned["end"], planned["recorded"]["start"]))
        self.assertEqual((None, None, "waiting"), (waiting["start"], waiting["end"], waiting["recorded"]["kind"]))
        archived = data["items"][str(done)]
        self.assertEqual((None, "recorded"), (archived["start"], archived["recorded"]["kind"]))
        self.assertNotIn("open", archived["recorded"])
        self.assertEqual({self.alfa, self.beta, self.gama}, {b["id"] for b in data["bars"]})
        self.assertIn(self.loose, [s["id"] for s in data["undated"]])


if __name__ == "__main__":
    unittest.main()
