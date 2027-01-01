"""Flow metrics and the probabilistic forecast (spec 754): the policy read, the departures and
their days, the cycle start, the throughput window, the Monte Carlo with a fixed seed, the
forecast against a due date, the SLE, the aging of the work in progress, and the honest
`insufficient-history` below the minimum sample. The capacity of an iteration and
`--by-iteration` left with the iterations (spec 2613).

Every number is derived against a pinned day; nothing derived is stored."""
from __future__ import annotations

import argparse
import contextlib
import datetime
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
from quenching.specs import activity
from quenching.specs import forecast as fc
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import context as context_mod
from quenching.specs.commands import doctor as doctor_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config
from _bare_store import BareStore
from test_portal_marcos import in_another_day
from test_specs_git_backend import GitStoreFixture, _sh

TODAY = "2026-11-29"
POLICY = dict(fc.FLOW)
CFG = {"people": [], "teams": [], "areas": [], "subjects": {}, "milestones": []}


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


def noon(day: str) -> str:
    """The UTC stamp of the local noon of `day`: a moment that falls on `day` in any zone."""
    local = datetime.datetime.fromisoformat(f"{day}T12:00:00")
    return local.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
            event(1, noon("2026-11-12"), "archive"),
            event(1, noon("2026-11-20"), "archive")]))
        self.assertEqual(("2026-11-10", "reviewed"), fc.departure_of(a, []))
        b = spec(2, outcome="done", pr={"number": 3, "date": "2026-11-09"})
        self.assertEqual(("2026-11-09", "pr"), fc.departure_of(b, []))
        self.assertEqual((None, None), fc.departure_of(spec(3, outcome="done"), []))

    def test_abandoned_and_undated_never_count_and_scope_comes_from_the_spec(self):
        rows, counts = fc.departures(
            [done(1, "2026-11-10", approved="2026-11-08", team="core"),
             spec(2, outcome="abandoned", reviewed={"date": "2026-11-10"}),
             spec(3, outcome="done"),
             spec(4, merge={"strategy": "squash"}, reviewed={"date": "2026-11-12"})],
            {}, CFG, "commitment")
        self.assertEqual(({"abandoned": 1, "undated": 1}, [1, 4]),
                         (counts, [r["spec"] for r in rows]))
        self.assertEqual(("core", 3, "approved", "standard"),
                         (rows[0]["team"], rows[0]["cycleDays"], rows[0]["startVia"],
                          rows[0]["classOfService"]))
        self.assertTrue(fc.in_scope(done(1, "x", team="core"), CFG, "core", None))
        self.assertFalse(fc.in_scope(done(1, "x", team="docs"), CFG, "core", None))


class TheDayOfAMoment(unittest.TestCase):
    def test_a_departure_and_a_start_stamped_now_fall_on_the_local_day(self):
        in_another_day(self)
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        today = datetime.date.today().isoformat()
        evs = [event(1, now, "record", "approved"), event(1, now, "archive")]
        self.assertEqual((today, "event"), fc.departure_of(done(1, today), evs))
        self.assertEqual((today, "approved-event"), fc.cycle_start(spec(1), evs, "commitment"))

    def test_the_window_of_the_context_feed_ends_now(self):
        in_another_day(self)
        answer = ({"since": None, "events": []}, None)
        with mock.patch.object(activity, "activity_payload", return_value=answer) as feed:
            context_mod._activity(".", {}, None, datetime.date.today().isoformat())
        gap = abs(datetime.datetime.now(datetime.timezone.utc) - feed.call_args.kwargs["now"])
        self.assertLess(gap, datetime.timedelta(minutes=5))


class TheCycleStart(unittest.TestCase):
    EVENTS = [event(1, noon("2026-11-02"), "section", "Tasks"),
              event(1, noon("2026-11-03"), "record", "approved"),
              event(1, noon("2026-11-05"), "section", "Tasks"),
              event(1, noon("2026-11-06"), "record", "branch")]

    def test_each_mode_takes_its_earliest_signal(self):
        info = spec(1, phase="plans", date="2026-10-30",
                    approved={"date": "2026-11-04", "by": "human"})
        self.assertEqual(("2026-11-03", "approved-event"),
                         fc.cycle_start(info, self.EVENTS, "commitment"))
        self.assertEqual(("2026-11-05", "tasks-event"),
                         fc.cycle_start(info, self.EVENTS, "execute"))
        self.assertEqual(("2026-10-30", "captured"), fc.cycle_start(info, [], "captured"))

    def test_after_a_revocation_the_commitment_is_the_approval_in_force(self):
        revoked = event(1, noon("2026-11-07"), "record", "approved")
        revoked["fields"] = ["approved", "revoked"]
        again = event(1, noon("2026-11-08"), "record", "approved")
        info = spec(1, phase="plans", approved={"date": "2026-11-09", "by": "human"})
        evs = [*self.EVENTS, revoked, again]
        self.assertEqual(("2026-11-08", "approved-event"),
                         fc.cycle_start(info, evs, "commitment"))
        self.assertEqual((None, None), fc.cycle_start(spec(1, phase="plans"),
                                                      [*self.EVENTS, revoked], "commitment"))

    def test_execute_falls_back_to_the_commitment_and_nothing_reads_none(self):
        info = spec(1, phase="plans", approved={"date": "2026-11-04", "by": "human"})
        self.assertEqual(("2026-11-04", "approved"), fc.cycle_start(info, [], "execute"))
        self.assertEqual((None, None), fc.cycle_start(spec(2, phase="plans"), [], "execute"))
        self.assertEqual(("2026-11-07", "run"), fc.cycle_start(
            spec(3, phase="plans", run={"state": "done", "date": "2026-11-07"}), [],
            "execute"))


class TheHistory(unittest.TestCase):
    def test_a_departure_keeps_the_size_from_before_attention(self):
        infos = daily(1, 1)
        infos[0]["frontmatter"]["humanEffort"] = {"decide": 120, "review": 0, "act": 0,
                                                  "via": "human"}
        row = fc.departures(infos, {}, CFG, "commitment")[0][0]
        self.assertNotEqual("attention", row["jobSizeVia"])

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


class TheComparison(unittest.TestCase):
    """Two queues over one draw (spec 2791)."""

    def setUp(self):
        rows, _ = fc.departures(daily(8, 1) + daily(4, 3, fc.add_days(TODAY, -8), 100), {}, CFG,
                                "commitment")
        self.hist = fc.history(rows, TODAY, POLICY)

    def compare(self, before, after, **kw):
        flags = {"base": 0, "seed": 7, "trials": 200, **kw}
        return fc.compare_queues(self.hist, before, after, TODAY, **flags)

    def row(self, ident, position, due="2026-12-10"):
        return {"id": ident, "position": position, "items": 1, "due": due}

    def test_an_unchanged_queue_differs_by_nothing_under_any_seed(self):
        rows = [self.row("a", 3), self.row("b", 30, None), self.row("c", 12)]
        for seed in (None, 1, 99):
            block = self.compare(rows, list(rows), seed=seed)
            self.assertEqual([], block["worse"])
            for m in block["milestones"]:
                self.assertEqual((m["before"], 0, False, False),
                                 (m["after"], m["moved"], m["riskChanged"], m["worse"]))
                self.assertEqual(0, m.get("delta", 0))

    def test_the_places_up_to_the_base_read_what_the_dues_read(self):
        items = [{"id": "a", "due": "2026-12-05"}, {"id": "b"}, {"id": "c", "due": "2026-12-12"}]
        dues = fc.due_risk(self.hist, items, TODAY, seed=7, trials=200)["specs"]
        now = [self.row("a", 1, "2026-12-05"), self.row("c", 3, "2026-12-12")]
        block = self.compare(now, now + [self.row("far", 40)], base=3)
        for dated, m in zip(dues, block["milestones"]):
            for key in ("position", "p50", "p85", "probabilityByDue", "risk"):
                self.assertEqual(dated[key], m["before"][key], key)

    def test_going_first_helps_it_and_helps_nobody_it_passed(self):
        before = [self.row("a", 6), self.row("b", 14), self.row("c", 20)]
        after = [self.row("c", 6), self.row("a", 12), self.row("b", 20)]
        block = self.compare(before, after)
        got = {m["id"]: m for m in block["milestones"]}
        self.assertGreater(got["c"]["delta"], 0)
        self.assertEqual((-14, False), (got["c"]["moved"], got["c"]["worse"]))
        for ident in ("a", "b"):
            self.assertLessEqual(got[ident]["delta"], 0)
            self.assertGreater(got[ident]["moved"], 0)
        self.assertEqual(["a", "b"], block["worse"])

    def test_a_milestone_on_one_side_only_has_nothing_to_compare(self):
        block = self.compare([], [self.row("new", 4)])
        (m,) = block["milestones"]
        self.assertEqual((None, None, 4, False),
                         (m["before"], m["moved"], m["after"]["position"], m["worse"]))

    def test_a_thin_history_carries_no_number(self):
        thin = fc.history([], TODAY, POLICY)
        block = fc.compare_queues(thin, [self.row("a", 1)], [], TODAY, base=0, trials=10)
        self.assertEqual((fc.INSUFFICIENT, [], 0, 10),
                         (block["status"], block["milestones"], block["samples"],
                          block["minSamples"]))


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


class TheCapacityLeft(unittest.TestCase):
    def test_the_capacity_and_the_iteration_history_are_gone(self):
        from quenching.specs.commands import forecast as cmd_mod
        self.assertFalse([n for n in ("capacity", "iteration_history") if hasattr(fc, n)])
        self.assertFalse(hasattr(cmd_mod, "cmd_capacity"))


class TheStoreRead(unittest.TestCase):
    def test_a_store_without_a_feed_reads_only_the_records(self):
        backend = BareStore()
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
                milestone="r1", due="2026-12-01")),
            self.backend.create_spec("plans", doc(
                "fresh", team="core", approved="{date: 2026-11-28, by: human}",
                milestone="r1")),
            self.backend.create_spec("plans", doc("unapproved", team="docs"))]
        patcher = mock.patch.object(cmd_mod, "open_backend",
                                    return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, func, **flags) -> tuple[int, dict]:
        code, raw = run_verb(func, self.root, **flags)
        return code, json.loads(raw)


# develop's answer to the what-if of `TheForecastVerb`.
GOLDEN = (
    '{"day": "2026-11-29", "feed": "events", "forecast": {"assumption": "the scope pulls its '
    'open front in `rank` order, one queue", "milestones": [{"after": {"daysToDue": 21, "due": '
    '"2026-12-20", "items": 2, "p50": "2026-12-03", "p85": "2026-12-03", "position": 4, '
    '"probabilityByDue": 1.0, "risk": "on-track"}, "before": {"daysToDue": 21, "due": '
    '"2026-12-20", "items": 2, "p50": "2026-12-01", "p85": "2026-12-01", "position": 2, '
    '"probabilityByDue": 1.0, "risk": "on-track"}, "delta": 0.0, "id": "r1", "moved": 2, '
    '"riskChanged": false, "worse": true}, {"after": {"daysToDue": 11, "due": "2026-12-10", '
    '"items": 2, "p50": "2026-12-01", "p85": "2026-12-01", "position": 2, "probabilityByDue": '
    '1.0, "risk": "on-track"}, "before": null, "id": "new", "moved": null, "new": true, '
    '"riskChanged": false, "worse": false}], "scenario": ["new=2@2026-12-10"], "seed": 3, '
    '"status": "ok", "trials": 200, "worse": ["r1"]}, "history": {"abandoned": 1, "days": 12, '
    '"departures": 12, "minSamples": 10, "perDay": 1.0, "since": "2026-11-18", "source": '
    '"records", "status": "ok", "undated": 0, "until": "2026-11-29"}, "ok": true, "target": '
    '{"kind": "what-if", "scenario": ["new=2@2026-12-10"]}}'
)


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

    def test_flow_compares_the_recorded_estimates_with_the_measured_time(self):
        for n, (size, minutes) in enumerate([(1, 60)] * 9 + [(4, 30)]):
            self.backend.create_spec("archive", doc(
                f"timed {n}", outcome="done", reviewed=f"{{date: {TODAY}}}",
                agentTime=f"{{total: {minutes}}}",
                agentEffort="{minutes: 30, via: agent, date: 2026-11-01}")
                + "\n## Tasks\n\n### 1. A\n\n" + "- [x] 1.1 t\n" * size)
        _, obj = self.call(self.cmd.cmd_flow)
        got = obj["estimates"]
        self.assertEqual(({"specs": 10, "ratio": 1.9}, {"specs": 9, "ratio": None},
                          {"specs": 1, "ratio": None}, 0),
                         (got["all"], got["bySize"]["1-3"], got["bySize"]["4-7"], got["notCounted"]))
        _, text = run_verb(self.cmd.cmd_flow, self.root, as_json=False)
        self.assertIn("1.9x over 10 specs", text)
        self.assertIn("no number (9 of 10 specs needed)", text)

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
        self.backend.events.append(event(archived, noon("2026-11-29"), "archive"))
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

    def test_how_many_by_a_day(self):
        code, obj = self.call(self.cmd.cmd_forecast, by="2026-12-09", seed=1, trials=200)
        pct = obj["forecast"]["percentiles"]
        self.assertEqual((0, 10), (code, obj["forecast"]["days"]))
        self.assertGreaterEqual(pct["50"], pct["95"])
        self.assertEqual("date", obj["target"]["kind"])
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, by="2026-11-20")[0])

    def test_dues_forecast_each_due_at_its_rank_place(self):
        _, obj = self.call(self.cmd.cmd_forecast, dues=True, seed=1, trials=200)
        rows = obj["forecast"]["specs"]
        self.assertEqual([("old", "2026-12-01")], [(r["title"], r["due"]) for r in rows[:1]])
        self.assertIn(rows[0]["risk"], ("on-track", "at-risk", "off-track"))

    def test_a_what_if_with_agent_time_and_no_attention_answers_as_before_effort(self):
        # The expected block is what develop, which knows no effort in the order, answers here.
        for spec_id in [s["id"] for s in self.backend.list_specs("archive")][:12]:
            info = self.backend.read_spec(spec_id)[0]
            self.backend.write_spec(info, info["text"].replace("\n---\n", "\nagentTime: {total: 30}\n---\n", 1))
        for n, ident in enumerate(self.open_ids):
            info = self.backend.read_spec(ident.rsplit("/", 1)[1])[0]
            self.backend.write_spec(info, info["text"].replace(
                "\n---\n", f"\nagentEffort: {{minutes: {90 - n}, via: human}}\n"
                             "costOfDelay: {business: 8, time: 8, risk: 8}\n---\n", 1))
        with mock.patch.object(self.cmd.iterations, "today", return_value=TODAY):
            code, obj = self.call(self.cmd.cmd_forecast, what_if=["new=2@2026-12-10"], seed=3,
                                  trials=200)
        self.assertEqual(0, code, obj)
        got = {k: v for k, v in obj.items() if k not in ("policy",)}
        self.assertEqual(json.loads(GOLDEN), got)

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


class TheWhatIf(Fixture):
    """`forecast --what-if` (spec 2791): the fixture's queue with a second milestone behind."""

    def setUp(self):
        super().setUp()
        self.root = write_repo(os.path.join(self.tmp.name, "w"), {
            "milestones": [{"id": "r1", "due": "2026-12-20"}, {"id": "r2", "due": "2026-12-02"}]})
        for n in range(3):
            self.backend.create_spec("plans", doc(f"later {n}", milestone="r2"))

    def ask(self, *items, **flags) -> dict:
        code, obj = self.call(self.cmd.cmd_forecast, what_if=list(items), seed=5, trials=300,
                              **flags)
        self.assertEqual(0, code, obj)
        return obj

    def rows(self, *items) -> dict:
        return {m["id"]: m for m in self.ask(*items)["forecast"]["milestones"]}

    def test_a_scenario_that_changes_nothing_differs_by_zero(self):
        for items in ((), ("",), ("due:r1=2026-12-20",)):
            block = self.ask(*items)["forecast"]
            self.assertEqual(("ok", []), (block["status"], block["worse"]))
            self.assertEqual(["r2", "r1"], [m["id"] for m in block["milestones"]])
            for m in block["milestones"]:
                self.assertEqual((m["before"], 0, 0), (m["after"], m["moved"], m["delta"]))

    def test_an_empty_scenario_reads_what_the_dues_read_under_the_same_seed(self):
        _, today = self.call(self.cmd.cmd_forecast, dues=True, seed=5, trials=300)
        dues = {r["position"]: r for r in today["forecast"]["specs"]}
        for m in self.ask("")["forecast"]["milestones"]:
            row = dues[m["before"]["position"]]
            self.assertEqual({k: row[k] for k in ("p50", "p85", "probabilityByDue", "risk")},
                             {k: m["before"][k] for k in ("p50", "p85", "probabilityByDue",
                                                          "risk")})

    def test_a_milestone_put_first_gains_and_the_one_it_passed_does_not(self):
        rows = self.rows("order=r1,r2")
        self.assertLess(rows["r1"]["moved"], 0)
        self.assertGreaterEqual(rows["r1"]["delta"], 0)
        self.assertGreater(rows["r2"]["moved"], 0)
        self.assertLessEqual(rows["r2"]["delta"], 0)
        self.assertTrue(rows["r2"]["worse"])

    def test_added_specs_push_the_milestone_and_the_ones_behind_it(self):
        rows = self.rows("add:r2=5")
        self.assertEqual((3, 8, 5), (rows["r2"]["before"]["items"], rows["r2"]["after"]["items"],
                                     rows["r2"]["moved"]))
        self.assertEqual(5, rows["r1"]["moved"])
        self.assertEqual(["r2", "r1"], self.ask("add:r2=5")["forecast"]["worse"])

    def test_a_new_demand_is_a_row_of_its_own_and_a_due_is_redated(self):
        rows = self.rows("new=4@2026-12-05", "due:r1=2026-12-03")
        self.assertEqual((True, None, 4, "2026-12-05"),
                         (rows["new"]["new"], rows["new"]["before"],
                          rows["new"]["after"]["items"], rows["new"]["after"]["due"]))
        self.assertIn("probabilityByDue", rows["new"]["after"])
        self.assertEqual(("2026-12-20", "2026-12-03"),
                         (rows["r1"]["before"]["due"], rows["r1"]["after"]["due"]))
        self.assertLess(rows["r1"]["delta"], 0)
        first = self.rows("new=4@2026-12-05", "order=new,r2,r1")
        self.assertEqual(4, first["new"]["after"]["position"])
        self.assertEqual(4, first["r2"]["moved"])

    def test_a_thin_history_answers_with_no_number(self):
        block = self.ask("add:r1=1", team="docs")["forecast"]
        self.assertEqual((fc.INSUFFICIENT, []), (block["status"], block["milestones"]))
        code, text = run_verb(self.cmd.cmd_forecast, self.root, as_json=False,
                              what_if=["add:r1=1"], team="docs")
        self.assertIn("insufficient history", text)

    def test_a_bad_scenario_is_refused(self):
        for items, code in ((["up:r1"], "sp-forecast-bad-scenario"),
                            (["add:r1=0"], "sp-forecast-bad-scenario"),
                            (["new=2@2026-02-31"], "sp-forecast-bad-scenario"),
                            (["order=r1,r1"], "sp-forecast-bad-scenario"),
                            (["order=r1", "order=r2"], "sp-forecast-bad-scenario"),
                            (["due:r1=2026-12-01", "due:r1=2026-12-02"],
                             "sp-forecast-bad-scenario"),
                            (["add:nope=1"], "sp-unknown-milestone"),
                            (["order=new,r1"], "sp-unknown-milestone")):
            exit_code, obj = self.call(self.cmd.cmd_forecast, what_if=items)
            self.assertEqual((2, code), (exit_code, obj["code"]), items)
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, what_if=[""], dues=True)[0])
        self.assertEqual(2, self.call(self.cmd.cmd_forecast, what_if=[""], due="2026-12-01")[0])

    def test_a_huge_number_or_too_many_specs_in_all_is_refused_not_crashed(self):
        huge = "9" * 5000
        half = 1000 // 2 + 1
        for items in ([f"new={huge}@2026-12-05"], [f"add:r1={huge}"],
                      [f"new={half}@2026-12-05", f"new={half}@2026-12-05"],
                      [f"add:r1={half}", f"new={half}@2026-12-05"]):
            with self.subTest(items=items[0][:20]):
                exit_code, obj = self.call(self.cmd.cmd_forecast, what_if=items)
                self.assertEqual((2, "sp-forecast-bad-scenario"), (exit_code, obj["code"]))

    def test_the_text_and_the_contract(self):
        from quenching.specs import contract
        obj = self.ask("order=r1,r2", contract="management/v1")
        self.assertEqual(("forecast", "what-if", []),
                         (obj["kind"], obj["target"]["kind"], contract.validate(obj)))
        self.assertEqual(["order=r1,r2"], obj["target"]["scenario"])
        _, text = run_verb(self.cmd.cmd_forecast, self.root, as_json=False,
                           what_if=["order=r1,r2"], seed=5, trials=300)
        self.assertRegex(text, r"r2: #\d+ 85% by .* → #\d+ 85% by .*worse")


class TheTextPastTheHorizon(Fixture):
    def test_no_percentile_is_printed_as_none(self):
        side = {"position": 2, "p85": None}
        self.assertEqual("#2 85% beyond the horizon", self.cmd._side_text(side))
        pct = {p: {"date": day} for p, day in (("50", "2026-12-01"), ("85", None), ("95", None))}
        self.assertEqual(["  3 item(s): 50% by 2026-12-01 · 85% beyond the horizon · 95% beyond the horizon"],
                         self.cmd._when_text({"status": "ok", "items": 3, "percentiles": pct}))
        row = {"position": 1, "id": "r1", "due": "2026-12-20", "dueVia": "declared", "p85": None,
               "probabilityByDue": 0.0, "risk": "off-track"}
        block = {"status": "ok", "assumption": "queue", "specs": [row]}
        with mock.patch.object(self.cmd.fc, "due_risk", return_value=block):
            _, text = run_verb(self.cmd.cmd_forecast, self.root, as_json=False, dues=True)
        self.assertIn("(declared): 85% beyond the horizon — 0% off-track", text)


class TheWhatIfWritesNothing(GitStoreFixture):
    """The real CLI over a git store: no ref, config or event changes, whatever the answer."""

    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        _sh(self.path, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(self.path, "push", "--quiet", "origin", "HEAD")
        os.makedirs(os.path.join(self.path, ".agents"))
        with open(os.path.join(self.path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        backend = GitBackend(self.path)
        backend.write_config({"milestones": [{"id": "r1", "due": "2026-12-20"}]})
        for n in range(12):
            day = fc.add_days(TODAY, -n)
            backend.create_spec("archive", doc(f"done {n}", outcome="done",
                                               reviewed=f"{{date: {day}}}"))
        backend.create_spec("plans", doc("open", milestone="r1"))
        backend.push()

    def state(self) -> tuple:
        refs = tuple(_sh(where, "for-each-ref", "--format=%(refname) %(objectname)")
                     for where in (self.path, self.remote))
        with open(os.path.join(self.path, ".agents", "quenching.json"), "rb") as fh:
            config = fh.read()
        backend = GitBackend(self.path)
        return (refs, config, backend.list_events(),
                _sh(self.path, "status", "--porcelain", "--untracked-files=all"))

    def test_every_path_leaves_the_store_as_it_was(self):
        from quenching.specs.commands import cli
        before = self.state()
        for argv, expected in (
                (["--what-if", ""], 0),
                (["--what-if", "order=new,r1", "--what-if", "new=3@2026-12-10"], 0),
                (["--what-if", "add:r1=2", "--what-if", "due:r1=2026-12-01"], 0),
                (["--what-if", "add:r1=2", "--team", "nobody"], 0),
                (["--what-if", "add:nope=2"], 2),
                (["--what-if", "nonsense"], 2),
                (["--what-if", "add:r1=1", "--dues"], 2),
                (["--what-if", "add:r1=1", "--trials", "0"], 2)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["--root", self.path, "forecast", *argv, "--json"])
            self.assertEqual(expected, code, f"{argv}: {out.getvalue()}")
        self.assertEqual(before, self.state())


def setUpModule():
    patcher = mock.patch.object(iterations_mod, "today", return_value=TODAY)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


if __name__ == "__main__":
    unittest.main()
