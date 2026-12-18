"""Flow metrics and the probabilistic forecast (spec 754): the policy read, the departures and
their days, the cycle start, the throughput window, the Monte Carlo with a fixed seed, the
forecast against a due date, the SLE, the aging of the work in progress, the capacity of an
iteration, and the honest `insufficient-history` below the minimum sample.

Every number is derived against a pinned day; nothing derived is stored."""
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
from quenching.specs import forecast as fc
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import doctor as doctor_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config

TODAY = "2026-11-29"
POLICY = dict(fc.FLOW)
CFG = {"people": [], "teams": [], "areas": [], "subjects": {}, "iterations": [],
       "milestones": []}


def write_repo(tmp: str, specs: dict) -> str:
    os.makedirs(os.path.join(tmp, ".agents"))
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump({"specs": specs}, fh)
    return tmp


def spec(ident, phase="archive", date="2026-11-01", **fm) -> dict:
    return {"id": ident, "phase": phase, "date": date, "stage": "approved",
            "frontmatter": {"title": f"spec {ident}", "date": date, **fm}}


def done(ident, reviewed, approved=None, **fm) -> dict:
    extra = {"approved": {"date": approved, "by": "human"}} if approved else {}
    return spec(ident, outcome="done", reviewed={"date": reviewed}, **extra, **fm)


def event(ident, at, kind, *fields) -> dict:
    return {"id": f"{at}-{ident}-{kind}", "at": at, "kind": kind, "spec": ident,
            "fields": list(fields)}


def daily(n_days: int, per_day: int, until: str = TODAY, start_id: int = 1) -> list[dict]:
    """`per_day` specs archived done on each of the `n_days` days ending at `until`."""
    out, ident = [], start_id
    for back in range(n_days):
        day = fc.add_days(until, -back)
        for _ in range(per_day):
            out.append(done(ident, day, approved=fc.add_days(day, -3)))
            ident += 1
    return out


class ThePolicy(unittest.TestCase):
    def test_nothing_declared_reads_the_defaults(self):
        self.assertEqual((POLICY, []), fc.read_flow({}))

    def test_a_declared_knob_replaces_its_default_only(self):
        policy, issues = fc.read_flow({"flow": {"minSamples": 4, "cycleStart": "execute"}})
        self.assertEqual(([], 4, "execute", 90),
                         (issues, policy["minSamples"], policy["cycleStart"],
                          policy["historyDays"]))

    def test_a_malformed_knob_keeps_the_default_and_is_reported(self):
        policy, issues = fc.read_flow({"flow": {"minSamples": 0, "slePercentile": 100,
                                                "cycleStart": "merged", "hours": 8,
                                                "trials": True}})
        self.assertEqual(["sp-flow-malformed"] * 5, [i["code"] for i in issues])
        self.assertEqual(POLICY, policy)
        self.assertEqual(["sp-flow-malformed"],
                         [i["code"] for i in fc.read_flow({"flow": []})[1]])

    def test_load_config_carries_the_policy_and_the_key_is_registered(self):
        from quenching.config.schema import REGISTRY
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"flow": {"historyDays": 30, "trials": -1}}))
        self.assertEqual((30, 2000), (cfg["flow"]["historyDays"], cfg["flow"]["trials"]))
        self.assertEqual(["sp-flow-malformed"], [i["code"] for i in cfg["flowIssues"]])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual((POLICY, []), (load_config(tmp)["flow"],
                                            load_config(tmp)["flowIssues"]))
        self.assertIn("specs.flow", REGISTRY)

    def test_config_prints_the_policy_and_doctor_reports_the_issue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"flow": {"cycleStart": "nope"}})
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                doctor_mod.cmd_config(argparse.Namespace(json=False), root, Emitter())
            self.assertIn("flow: minSamples 10, historyDays 90, cycleStart commitment",
                          buf.getvalue())
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), \
                    mock.patch.object(doctor_mod, "open_backend", return_value=(MemoryBackend(), None)):
                doctor_mod.cmd_doctor(argparse.Namespace(json=True), root, Emitter())
            self.assertIn("sp-flow-malformed", buf.getvalue())


class TheDays(unittest.TestCase):
    def test_percentile_is_nearest_rank(self):
        values = [5, 1, 3, 2, 4, 6, 7, 8, 9, 10]
        self.assertEqual((5, 9, 10, 1, None),
                         (fc.percentile(values, 50), fc.percentile(values, 85),
                          fc.percentile(values, 95), fc.percentile(values, 1),
                          fc.percentile([], 50)))

    def test_a_departure_is_the_archive_event_then_the_records(self):
        a = done(1, "2026-11-10", pr={"number": 3, "date": "2026-11-09"})
        self.assertEqual(("2026-11-20", "event"), fc.departure_of(a, [
            event(1, "2026-11-12T10:00:00Z", "archive"),
            event(1, "2026-11-20T10:00:00Z", "archive")]))
        self.assertEqual(("2026-11-10", "reviewed"), fc.departure_of(a, []))
        b = spec(2, outcome="done", pr={"number": 3, "date": "2026-11-09"})
        self.assertEqual(("2026-11-09", "pr"), fc.departure_of(b, []))
        self.assertEqual((None, None), fc.departure_of(spec(3, outcome="done"), []))

    def test_abandoned_and_undated_never_count_and_scope_comes_from_the_spec(self):
        rows, counts = fc.departures(
            [done(1, "2026-11-10", approved="2026-11-08", team="core"),
             spec(2, outcome="abandoned", reviewed={"date": "2026-11-10"}),
             spec(3, outcome="done")], {}, CFG, "commitment")
        self.assertEqual(({"abandoned": 1, "undated": 1}, [1]),
                         (counts, [r["spec"] for r in rows]))
        self.assertEqual(("core", 3, "approved", "standard"),
                         (rows[0]["team"], rows[0]["cycleDays"], rows[0]["startVia"],
                          rows[0]["classOfService"]))
        self.assertTrue(fc.in_scope(done(1, "x", team="core"), CFG, "core", None))
        self.assertFalse(fc.in_scope(done(1, "x", team="docs"), CFG, "core", None))


class TheCycleStart(unittest.TestCase):
    EVENTS = [event(1, "2026-11-02T09:00:00Z", "section", "Tasks"),
              event(1, "2026-11-03T09:00:00Z", "record", "approved"),
              event(1, "2026-11-05T09:00:00Z", "section", "Tasks"),
              event(1, "2026-11-06T09:00:00Z", "record", "branch")]

    def test_each_mode_takes_its_earliest_signal(self):
        info = spec(1, phase="plans", date="2026-10-30",
                    approved={"date": "2026-11-04", "by": "human"})
        self.assertEqual(("2026-11-03", "approved-event"),
                         fc.cycle_start(info, self.EVENTS, "commitment"))
        self.assertEqual(("2026-11-05", "tasks-event"),
                         fc.cycle_start(info, self.EVENTS, "execute"))
        self.assertEqual(("2026-10-30", "captured"), fc.cycle_start(info, [], "captured"))

    def test_execute_falls_back_to_the_commitment_and_nothing_reads_none(self):
        info = spec(1, phase="plans", approved={"date": "2026-11-04", "by": "human"})
        self.assertEqual(("2026-11-04", "approved"), fc.cycle_start(info, [], "execute"))
        self.assertEqual((None, None), fc.cycle_start(spec(2, phase="plans"), [], "execute"))
        self.assertEqual(("2026-11-07", "run"), fc.cycle_start(
            spec(3, phase="plans", run={"state": "done", "date": "2026-11-07"}), [],
            "execute"))


class TheHistory(unittest.TestCase):
    def test_the_window_is_cut_at_the_first_departure(self):
        rows, counts = fc.departures(daily(5, 2), {}, CFG, "commitment")
        hist = fc.history(rows, TODAY, POLICY, counts)
        self.assertEqual(("ok", "2026-11-25", 5, 10, [2] * 5, "records", 2.0),
                         (hist["status"], hist["since"], hist["days"], hist["departures"],
                          hist["samples"], hist["source"], hist["perDay"]))

    def test_below_the_minimum_it_is_insufficient_and_carries_no_number(self):
        rows, _ = fc.departures(daily(3, 1), {}, CFG, "commitment")
        hist = fc.history(rows, TODAY, POLICY)
        self.assertEqual(fc.INSUFFICIENT, hist["status"])
        block = fc.forecast_when(hist, 5, TODAY, trials=50, seed=1)
        self.assertEqual({"status": fc.INSUFFICIENT, "samples": 3, "minSamples": 10,
                          "items": 5}, block)
        self.assertNotIn("percentiles", fc.forecast_howmany(hist, "2026-12-10", TODAY,
                                                            trials=50))
        self.assertEqual(fc.INSUFFICIENT, fc.sle(hist, POLICY)["status"])

    def test_an_empty_store_has_no_window(self):
        hist = fc.history([], TODAY, POLICY)
        self.assertEqual((fc.INSUFFICIENT, None, 0), (hist["status"], hist["since"],
                                                      hist["departures"]))


class TheMonteCarlo(unittest.TestCase):
    def setUp(self):
        # Ten days alternating one and zero departures: half an item a day.
        rows = []
        for back in range(20):
            if back % 2 == 0:
                day = fc.add_days(TODAY, -back)
                rows.append(done(100 + back, day, approved=fc.add_days(day, -1)))
        self.rows, _ = fc.departures(rows, {}, CFG, "commitment")
        self.hist = fc.history(self.rows, TODAY, POLICY)

    def test_a_fixed_seed_repeats_and_the_percentiles_grow(self):
        one = fc.forecast_when(self.hist, 6, TODAY, trials=500, seed=7)
        self.assertEqual(one, fc.forecast_when(self.hist, 6, TODAY, trials=500, seed=7))
        pct = one["percentiles"]
        self.assertLessEqual(pct["50"]["days"], pct["85"]["days"])
        self.assertLessEqual(pct["85"]["days"], pct["95"]["days"])
        self.assertEqual(fc.add_days(TODAY, pct["85"]["days"]), one["suggestedDue"])
        self.assertTrue(6 <= pct["50"]["days"] <= 20)

    def test_the_forecast_against_a_due_gives_its_probability_and_risk(self):
        far = fc.forecast_when(self.hist, 3, TODAY, due="2027-06-01", trials=300, seed=1)
        self.assertEqual((1.0, "on-track"), (far["probabilityByDue"], far["risk"]))
        near = fc.forecast_when(self.hist, 20, TODAY, due="2026-12-02", trials=300, seed=1)
        self.assertEqual((0.0, "off-track"), (near["probabilityByDue"], near["risk"]))
        late = fc.forecast_when(self.hist, 2, TODAY, due="2026-11-20", trials=50, seed=1)
        self.assertEqual(("late", -9), (late["risk"], late["daysToDue"]))
        self.assertEqual({"status": "done", "items": 0},
                         fc.forecast_when(self.hist, 0, TODAY, trials=10))

    def test_how_many_by_a_date_reads_at_least_with_confidence(self):
        block = fc.forecast_howmany(self.hist, "2026-12-19", TODAY, trials=500, seed=3)
        pct = block["percentiles"]
        self.assertEqual(20, block["days"])
        self.assertGreaterEqual(pct["50"], pct["85"])
        self.assertGreaterEqual(pct["85"], pct["95"])
        self.assertTrue(5 <= pct["50"] <= 15)

    def test_due_risk_follows_the_queue_position(self):
        items = [{"id": 1, "title": "a", "due": "2027-03-01", "dueVia": "declared"},
                 {"id": 2, "title": "b", "due": None, "dueVia": None},
                 {"id": 3, "title": "c", "due": "2026-11-30", "dueVia": "milestone"}]
        block = fc.due_risk(self.hist, items, TODAY, trials=200, seed=2)
        self.assertEqual([(1, 1, "on-track"), (3, 3, "off-track")],
                         [(r["position"], r["id"], r["risk"]) for r in block["specs"]])
        self.assertIn("rank", block["assumption"])


class TheSleAndTheAging(unittest.TestCase):
    def test_the_sle_is_the_cycle_percentiles_and_aging_flags_against_it(self):
        archived = [done(i, "2026-11-20", approved=fc.add_days("2026-11-20", -(i - 1)))
                    for i in range(1, 11)]
        rows, _ = fc.departures(archived, {}, CFG, "commitment")
        hist = fc.history(rows, TODAY, POLICY)
        block = fc.sle(hist, POLICY)
        self.assertEqual(("ok", {"50": 5, "85": 9, "95": 10}, 9, 10),
                         (block["status"], block["percentiles"], block["sleDays"],
                          block["count"]))
        wip = [spec(51, phase="plans", approved={"date": "2026-11-01", "by": "human"}),
               spec(52, phase="plans", approved={"date": "2026-11-23", "by": "human"}),
               spec(53, phase="plans", approved={"date": "2026-11-28", "by": "human"}),
               spec(54, phase="plans")]
        rows = fc.aging(wip, {}, block, POLICY, TODAY)
        self.assertEqual([(51, 29, "over-sle"), (52, 7, "near-sle"), (53, 2, "ok")],
                         [(r["id"], r["ageDays"], r["flag"]) for r in rows])
        thin = fc.sle(fc.history([], TODAY, POLICY), POLICY)
        self.assertEqual({fc.INSUFFICIENT},
                         {r["flag"] for r in fc.aging(wip, {}, thin, POLICY, TODAY)})


class TheLeadTimeToProduction(unittest.TestCase):
    """Spec 2594: capture → production, the release branch, and what still waits for it."""

    @staticmethod
    def shipped(ident, captured, approved, archived, released=None):
        extra = {"released": {"date": released}} if released else {}
        return spec(ident, date=captured, outcome="done", reviewed={"date": archived},
                    approved={"date": approved, "by": "human"}, **extra)

    def test_the_lead_time_runs_from_capture_to_the_release_with_three_stretches(self):
        archived = [self.shipped(i, "2026-11-01", "2026-11-03", "2026-11-10",
                                 released=fc.add_days("2026-11-20", i % 3))
                    for i in range(1, 11)]
        out = fc.production(archived, {}, POLICY, TODAY)
        lead = out["leadTime"]
        self.assertEqual(("ok", 10, {"50": 20, "85": 21, "95": 21}),
                         (lead["status"], lead["count"], lead["percentiles"]))
        seg = {k: v["percentiles"] for k, v in lead["segments"].items()}
        self.assertEqual((2, 7, 11, 12), (seg["toApproval"]["50"], seg["build"]["50"],
                                          seg["promoteWait"]["50"], seg["promoteWait"]["85"]))
        self.assertEqual((0, 0), (out["awaiting"]["count"], out["unreleased"]))

    def test_a_thin_history_carries_no_number(self):
        out = fc.production([self.shipped(1, "2026-11-01", "2026-11-03", "2026-11-10",
                                          released="2026-11-20")], {}, POLICY, TODAY)
        self.assertEqual((fc.INSUFFICIENT, 1), (out["leadTime"]["status"],
                                                out["leadTime"]["samples"]))
        self.assertNotIn("percentiles", out["leadTime"])

    def test_done_after_the_first_stamp_and_not_released_is_awaiting_and_older_is_unreleased(self):
        archived = [self.shipped(1, "2026-10-01", "2026-10-02", "2026-10-05"),
                    self.shipped(2, "2026-11-01", "2026-11-02", "2026-11-10",
                                 released="2026-11-20"),
                    self.shipped(3, "2026-11-10", "2026-11-11", "2026-11-22"),
                    self.shipped(4, "2026-11-15", "2026-11-16", "2026-11-25"),
                    spec(5, outcome="abandoned", reviewed={"date": "2026-11-26"})]
        out = fc.production(archived, {}, POLICY, TODAY)
        self.assertEqual([(3, 7), (4, 4)], [(r["id"], r["waitDays"])
                                            for r in out["awaiting"]["specs"]])
        self.assertEqual((2, 7, 1, "2026-11-20"),
                         (out["awaiting"]["count"], out["awaiting"]["maxWaitDays"],
                          out["unreleased"], out["firstReleased"]))

    def test_with_no_stamp_anywhere_nothing_is_awaiting(self):
        out = fc.production([self.shipped(1, "2026-11-01", "2026-11-02", "2026-11-10")], {},
                            POLICY, TODAY)
        self.assertEqual((0, 1, None), (out["awaiting"]["count"], out["unreleased"],
                                        out["firstReleased"]))


class TheCapacity(unittest.TestCase):
    ITERATIONS = [{"id": "s1", "team": "core", "start": "2026-11-02", "end": "2026-11-15"},
                  {"id": "s2", "team": "core", "start": "2026-11-16", "end": "2026-12-06"},
                  {"id": "x1", "team": "docs", "start": "2026-11-02", "end": "2026-11-15"}]

    def test_the_load_is_counted_and_sized_and_the_verdict_follows_the_forecast(self):
        rows, _ = fc.departures(daily(20, 1), {}, CFG, "commitment")
        hist = fc.history(rows, TODAY, POLICY)
        past = fc.iteration_history(rows, self.ITERATIONS, "core", TODAY)
        self.assertEqual([("s1", 6, 30)], [(p["id"], p["done"], p["jobSize"]) for p in past])
        planned = [{"id": i, "title": "t", "open": i > 1, "jobSize": 3, "jobSizeVia": "size"}
                   for i in range(1, 5)]
        out = fc.capacity(self.ITERATIONS[1], "core", planned, hist, past, TODAY,
                          trials=200, seed=1)
        self.assertEqual(("current", 7, {"count": 4, "open": 3, "done": 1, "jobSize": 12,
                                         "openJobSize": 9}, "fits"),
                         (out["state"], out["days"], out["load"], out["verdict"]))
        heavy = [dict(p, open=True) for p in planned] * 5
        self.assertEqual("over", fc.capacity(self.ITERATIONS[1], "core", heavy, hist, past,
                                             TODAY, trials=200, seed=1)["verdict"])
        self.assertEqual("past", fc.capacity(self.ITERATIONS[0], "core", [], hist, past,
                                             TODAY, trials=10)["verdict"])
        thin = fc.history([], TODAY, POLICY)
        self.assertEqual(fc.INSUFFICIENT, fc.capacity(self.ITERATIONS[1], "core", planned,
                                                      thin, [], TODAY, trials=10)["verdict"])


class TheStoreRead(unittest.TestCase):
    def test_a_store_without_a_feed_reads_only_the_records(self):
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: one\ndate: 2026-11-01\n---\n\n# one\n\n"
                                     "## Problem\n\nx\n")
        store = fc.read_store(backend)
        self.assertEqual(("unsupported", 1, 0, {}),
                         (store["feed"], len(store["open"]), len(store["archived"]),
                          store["events"]))


def doc(title: str, *, date: str = "2026-10-01", **fm) -> str:
    lines = [f"title: {title}", f"date: {date}"]
    lines += [f"{k}: {v}" for k, v in fm.items()]
    return "---\n" + "\n".join(lines) + f"\n---\n\n# {title}\n\n## Problem\n\nx\n"


class FeedBackend(MemoryBackend):
    """A memory store that also holds an activity feed."""

    def __init__(self):
        super().__init__()
        self.events: list[dict] = []

    def list_events(self, since=None, until=None):
        return list(self.events), 0


def run_verb(func, root: str, as_json: bool = True, **flags) -> tuple[int, str]:
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": as_json, "contract": None, "team": None,
                                 "area": None, **flags})
    with contextlib.redirect_stdout(buf):
        code = func(args, root, Emitter())
    return code, buf.getvalue()


class Fixture(unittest.TestCase):
    """A store with twelve specs archived done over the last twelve days — ten of team core,
    approved two to eleven days before — one abandoned, and three open specs."""

    def setUp(self):
        from quenching.specs.commands import forecast as cmd_mod
        self.cmd = cmd_mod
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = write_repo(self.tmp.name, {
            "teams": [{"id": "core", "name": "Core", "members": []},
                      {"id": "docs", "name": "Docs", "members": []}],
            "iterations": [
                {"id": "s0", "team": "core", "start": "2026-11-02", "end": "2026-11-15"},
                {"id": "s1", "team": "core", "start": "2026-11-16", "end": "2026-12-06"}],
            "milestones": [{"id": "r1", "due": "2026-12-20"}]})
        self.backend = FeedBackend()
        for n in range(12):
            day = fc.add_days(TODAY, -n)
            team = "core" if n < 10 else "docs"
            self.backend.create_spec("archive", doc(
                f"done {n}", outcome="done", team=team,
                approved=f"{{date: {fc.add_days(day, -(n % 10) - 1)}, by: human}}",
                reviewed=f"{{date: {day}}}"))
        self.backend.create_spec("archive", doc("gave up", outcome="abandoned",
                                                reviewed="{date: 2026-11-20}"))
        self.open_ids = [
            self.backend.create_spec("plans", doc(
                "old", team="core", approved="{date: 2026-10-20, by: human}",
                milestone="r1", iteration="s1", due="2026-12-01")),
            self.backend.create_spec("plans", doc(
                "fresh", team="core", approved="{date: 2026-11-28, by: human}",
                milestone="r1", iteration="s1")),
            self.backend.create_spec("plans", doc("unapproved", team="docs"))]
        patcher = mock.patch.object(cmd_mod, "open_backend",
                                    return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, func, **flags) -> tuple[int, dict]:
        code, raw = run_verb(func, self.root, **flags)
        return code, json.loads(raw)


class TheFlowVerb(Fixture):
    def test_flow_reads_throughput_sle_and_aging(self):
        code, obj = self.call(self.cmd.cmd_flow)
        self.assertEqual((0, 12, 1, "records", "ok"),
                         (code, obj["history"]["departures"], obj["history"]["abandoned"],
                          obj["history"]["source"], obj["sle"]["status"]))
        self.assertEqual({"50": 5, "85": 10, "95": 11}, obj["sle"]["percentiles"])
        flags = {r["title"]: r["flag"] for r in obj["aging"]["specs"]}
        self.assertEqual({"old": "over-sle", "fresh": "ok"}, flags)
        self.assertEqual(1, obj["aging"]["overSle"])

    def test_the_production_block_names_the_lead_time_and_the_wait_for_the_promote(self):
        code, obj = self.call(self.cmd.cmd_flow)
        prod = obj["production"]
        self.assertEqual((0, fc.INSUFFICIENT, 0, 12),
                         (code, prod["leadTime"]["status"], prod["awaiting"]["count"],
                          prod["unreleased"]))
        code, text = run_verb(self.cmd.cmd_flow, self.root, as_json=False)
        self.assertIn("lead time to production: insufficient history", text)
        self.assertIn("awaiting production: 0 done since the first release stamp; "
                      "12 older without a stamp", text)

    def test_the_scope_narrows_history_and_wip_and_says_when_it_is_thin(self):
        code, obj = self.call(self.cmd.cmd_flow, team="docs")
        self.assertEqual((0, {"team": "docs"}, 2, fc.INSUFFICIENT, []),
                         (code, obj["scope"], obj["history"]["departures"],
                          obj["sle"]["status"], obj["aging"]["specs"]))
        self.assertNotIn("percentiles", obj["sle"])
        code, text = run_verb(self.cmd.cmd_flow, self.root, as_json=False, team="docs")
        self.assertIn("insufficient history — 2 of the 10 samples needed", text)

    def test_the_contract_envelope_validates(self):
        from quenching.specs import contract
        code, obj = self.call(self.cmd.cmd_flow, contract="management/v1")
        self.assertEqual((0, "flow", []), (code, obj["kind"], contract.validate(obj)))

    def test_the_feed_dates_a_departure_before_the_records(self):
        archived = self.backend.list_specs("archive")[0]["id"]
        self.backend.events.append(event(archived, "2026-11-29T08:00:00Z", "archive"))
        _, obj = self.call(self.cmd.cmd_flow)
        self.assertEqual("events+records", obj["history"]["source"])

    def test_the_catalog_publishes_it_as_a_read(self):
        from quenching.mcp import catalog
        self.assertEqual("read", catalog.CATALOG["specs_flow"].cls)


class TheForecastVerb(Fixture):
    def test_when_n_items_repeats_with_a_seed_and_compares_a_due(self):
        flags = {"items": 4, "seed": 5, "trials": 300, "due": "2026-12-31"}
        code, one = self.call(self.cmd.cmd_forecast, **flags)
        self.assertEqual(one, self.call(self.cmd.cmd_forecast, **flags)[1])
        block = one["forecast"]
        self.assertEqual((0, "ok", 4, "on-track", "given"),
                         (code, block["status"], block["items"], block["risk"],
                          block["dueVia"]))
        self.assertEqual(block["percentiles"]["85"]["date"], block["suggestedDue"])

    def test_a_milestone_is_its_open_specs_against_its_due(self):
        _, obj = self.call(self.cmd.cmd_forecast, milestone="r1", seed=1, trials=200)
        self.assertEqual(("milestone", 2, "2026-12-20", "milestone"),
                         (obj["target"]["kind"], obj["target"]["items"],
                          obj["forecast"]["due"], obj["forecast"]["dueVia"]))
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, milestone="nope")[0])

    def test_an_epic_counts_its_open_members(self):
        member = self.backend.list_specs("plans")[0]["id"]
        epic = self.backend.create_spec("plans", doc("epic", due="2027-01-15") + (
            f"\n## Tasks\n\n### 1. W\n- [ ] S1 one — spec: #{member}\n"
            f"- [ ] S2 far — spec: acme/other#9\n"))
        _, obj = self.call(self.cmd.cmd_forecast, epic=epic.rsplit("/", 1)[1], seed=1,
                           trials=100)
        self.assertEqual(("epic", 1, ["acme/other#9"], "2027-01-15", "declared"),
                         (obj["target"]["kind"], obj["target"]["items"],
                          obj["target"]["foreign"], obj["target"]["due"],
                          obj["target"]["dueVia"]))

    def test_how_many_by_a_day_or_the_end_of_an_iteration(self):
        code, obj = self.call(self.cmd.cmd_forecast, by="2026-12-09", seed=1, trials=200)
        pct = obj["forecast"]["percentiles"]
        self.assertEqual((0, 10), (code, obj["forecast"]["days"]))
        self.assertGreaterEqual(pct["50"], pct["95"])
        _, obj = self.call(self.cmd.cmd_forecast, by_iteration="s1", seed=1, trials=50)
        self.assertEqual(("iteration", "2026-12-06"), (obj["target"]["kind"],
                                                       obj["target"]["until"]))
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, by="2026-11-20")[0])
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, by_iteration="s0")[0])

    def test_dues_forecast_each_due_at_its_rank_place(self):
        _, obj = self.call(self.cmd.cmd_forecast, dues=True, seed=1, trials=200)
        rows = obj["forecast"]["specs"]
        self.assertEqual([("old", "2026-12-01")], [(r["title"], r["due"]) for r in rows[:1]])
        self.assertIn(rows[0]["risk"], ("on-track", "at-risk", "off-track"))

    def test_one_question_at_a_time_and_a_thin_history_says_so(self):
        self.assertEqual(2, self.call(self.cmd.cmd_forecast)[0])
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, items=3, by="2026-12-20")[0])
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, items=3, trials=0)[0])
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, items=3, due="2026-02-31")[0])
        code, obj = self.call(self.cmd.cmd_forecast, items=3, team="docs")
        self.assertEqual((0, fc.INSUFFICIENT), (code, obj["forecast"]["status"]))
        self.assertNotIn("percentiles", obj["forecast"])

    def test_the_contract_envelope_validates_and_the_catalog_reads(self):
        from quenching.mcp import catalog
        from quenching.specs import contract
        for flags in ({"items": 2}, {"by": "2026-12-20"}, {"dues": True}):
            _, obj = self.call(self.cmd.cmd_forecast, contract="management/v1", seed=1,
                               trials=20, **flags)
            self.assertEqual(("forecast", []), (obj["kind"], contract.validate(obj)))
        self.assertEqual("read", catalog.CATALOG["specs_forecast"].cls)

    def test_the_text_names_the_percentiles(self):
        _, text = run_verb(self.cmd.cmd_forecast, self.root, as_json=False, items=3, seed=1,
                           trials=50, due="2026-12-31")
        self.assertRegex(text, r"3 item\(s\): 50% by 2026-1\d-\d\d")
        self.assertIn("due 2026-12-31", text)


class TheCapacityVerb(Fixture):
    def test_the_current_iteration_is_checked_by_count_and_size(self):
        code, obj = self.call(self.cmd.cmd_capacity, iteration=None, seed=1, trials=300)
        self.assertEqual((0, 1), (code, obj["count"]))
        c = obj["iterations"][0]
        self.assertEqual(("s1", "core", "current", 2, 10, 7),
                         (c["iteration"], c["team"], c["state"], c["load"]["open"],
                          c["load"]["openJobSize"], c["days"]))
        self.assertEqual(("fits", [("s0", 0)]),
                         (c["verdict"], [(h["id"], h["done"]) for h in c["history"]]))
        self.assertEqual(10, c["teamHistory"]["departures"])

    def test_a_past_iteration_reports_what_it_delivered_and_unknown_refuses(self):
        _, obj = self.call(self.cmd.cmd_capacity, iteration="s0", trials=10)
        self.assertEqual("past", obj["iterations"][0]["verdict"])
        self.assertEqual(2, self.call(self.cmd.cmd_capacity, iteration="zz")[0])
        _, obj = self.call(self.cmd.cmd_capacity, iteration=None, team="docs")
        self.assertEqual(0, obj["count"])
        _, text = run_verb(self.cmd.cmd_capacity, self.root, as_json=False, iteration=None,
                           team="docs")
        self.assertIn("no iteration current on 2026-11-29 (UTC) for team docs", text)

    def test_the_contract_envelope_validates_and_the_catalog_reads(self):
        from quenching.mcp import catalog
        from quenching.specs import contract
        _, obj = self.call(self.cmd.cmd_capacity, iteration=None, contract="management/v1",
                           seed=1, trials=20)
        self.assertEqual(("capacity", []), (obj["kind"], contract.validate(obj)))
        self.assertEqual("read", catalog.CATALOG["specs_capacity"].cls)
        _, text = run_verb(self.cmd.cmd_capacity, self.root, as_json=False, iteration=None,
                           seed=1, trials=50)
        self.assertIn("never hours", text)
        self.assertRegex(text, r"\d+% likely to finish the open part in 7d")


def setUpModule():
    patcher = mock.patch.object(iterations_mod, "today", return_value=TODAY)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


if __name__ == "__main__":
    unittest.main()
