"""Effort (spec 2800): the agent's time and the human attention, the closed bands, who may
replace a fixed value, and what `effort` and `status` show."""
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
from test_specs_git_backend import GitStoreFixture
from quenching.mcp import server
from quenching.specs.parse.fields import set_frontmatter_record  # noqa: E402
from quenching.specs import backends as backends_mod
from quenching.specs import effort, iterations, roles, service, waiting
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli
from quenching.specs.commands import effort as effort_mod
from quenching.specs.commands import fields as fields_mod
from quenching.specs.commands import forecast as forecast_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands.output import Emitter
from quenching.mcp import cli as mcp_cli

SPEC = "---\ntitle: One\ndate: 2026-12-01\n---\n\n## Problem\n\nx\n"


def run_verb(func, root: str, **flags) -> tuple[int, str]:
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": False, "contract": None, **flags})
    with contextlib.redirect_stdout(buf):
        code = func(args, root, Emitter())
    return code, buf.getvalue()


class TheViews(unittest.TestCase):
    def test_a_fixed_value_stands_over_the_history(self):
        view = effort.agent_view({"minutes": "30", "via": "agent", "why": "w"},
                                 {"minutes": 90})
        self.assertEqual((30, "agent"), (view["minutes"], view["origin"]))

    def test_without_a_record_the_history_stands_and_without_it_no_basis(self):
        self.assertEqual("history", effort.agent_view(None, {"minutes": 90})["origin"])
        self.assertEqual("no basis", effort.agent_text(effort.agent_view(None)))
        self.assertEqual("no basis", effort.human_text(effort.human_view(None)))
        self.assertEqual("default",
                         effort.human_view(None, {"decide": 5, "review": 5, "act": 0})["origin"])

    def test_the_attention_total_is_the_sum_of_the_ceilings(self):
        view = effort.human_view({"decide": "15", "review": "30", "act": "0", "via": "human"})
        self.assertEqual((45, "human"), (view["total"], view["origin"]))

    def test_an_off_scale_part_leaves_the_total_unknown(self):
        view = effort.human_view({"decide": "20", "review": "30", "act": "0", "via": "human"})
        self.assertEqual((None, None), (view["decide"], view["total"]))

    def test_status_of_a_spec_with_no_record_builds_the_same_no_basis(self):
        self.assertEqual(effort.effort_of({}), read_mod._effort({}))

    def test_the_parser_offers_the_bands_and_the_one_authority(self):
        parser, sub = cli.build_parser()
        actions = {a.dest: a for a in sub.choices["effort"]._actions}
        for part in effort.PARTS:
            self.assertTrue(actions[part].help.endswith(", ".join(map(str, effort.BANDS))), part)
        self.assertEqual([effort.SPOKEN_BY], actions["by"].choices)

    def test_a_tool_call_takes_minutes_as_a_number_or_as_text(self):
        surface = mcp_cli.surface()
        for given in ({"agent": 30, "decide": "5", "clear": "false"}, {"agent": "30", "decide": 5}):
            with mock.patch.object(surface.inner, "call_tool",
                                   return_value=({"ok": True}, False)) as call:
                surface.call_tool("specs_write", {"verb": "effort", "spec": "1", **given},
                                  "/x", None)
            got = call.call_args.args[1]
            self.assertEqual((30, 5), (got["agent"], got["decide"]))

    def test_the_line_never_sums_the_two_fields(self):
        line = effort.effort_line(effort.effort_of({"frontmatter": {
            "agentEffort": {"minutes": "60", "via": "agent"},
            "humanEffort": {"decide": "5", "review": "5", "act": "5", "via": "human"}}}))
        self.assertIn("agent 60 min", line)
        self.assertIn("= 15 min", line)
        self.assertNotIn("75", line)


def a_row(n: int, minutes: float, complexity: str = "low", tasks: str = "1-3") -> dict:
    day = (datetime.date(2026, 1, 1) + datetime.timedelta(days=n)).isoformat()
    return {"spec": 100 + n, "minutes": minutes, "complexity": complexity, "tasks": tasks,
            "start": day, "end": f"{day}T~", "captured": day}


def a_target(complexity: str = "low", tasks: int = 2, ident: int = 1) -> dict:
    return {"id": ident, "frontmatter": {"priority": {"complexity": complexity}},
            "tasks": [{"kind": "task"}] * tasks}


def mixed_sizes(count: int = 120) -> list[dict]:
    """One spec a day, short ones near 10 minutes and long ones near 100."""
    return [a_row(n, 100 + n % 7, "high", "8+") if n % 2 else a_row(n, 10 + n % 3)
            for n in range(count)]


class TheHistory(unittest.TestCase):
    def test_the_range_grows_with_the_number_of_tasks(self):
        rows = mixed_sizes()
        short, long = (effort.estimate(rows, a_target(tasks=n)) for n in (2, 12))
        self.assertLess(short["p85"], long["p85"])
        self.assertEqual((short["p50"], 3), (short["minutes"], len(short["examples"])))

    def test_the_method_is_chosen_on_the_earlier_cases_and_scored_on_the_later(self):
        test = effort.backtest(mixed_sizes())
        self.assertIn(test["method"], effort.METHODS)
        self.assertEqual(110, test["chosenOn"] + test["scoredOn"])
        self.assertEqual(test["scoredOn"], test["departure"]["samples"])
        self.assertEqual({"1-3", "8+"}, set(test["departure"]["bands"]))

    def test_the_calibration_never_reads_a_spec_that_had_not_finished(self):
        one_day = [{**a_row(40, 100), "spec": 500 + n} for n in range(30)]
        test = effort.backtest([a_row(n, 10) for n in range(30)] + one_day)
        self.assertEqual(0.0, test.get("departure", test)["p85Coverage"])

    def test_the_capture_cut_predicts_only_from_what_had_left_before_it(self):
        rows = [{**r, "captured": "2026-01-01"} for r in mixed_sizes()]
        test = effort.backtest(rows)
        self.assertEqual(0, test["capture"]["samples"])
        self.assertGreater(test["departure"]["samples"], 0)

    def test_fewer_than_ten_measured_specs_is_no_basis_and_no_number(self):
        got = effort.estimate([a_row(n, 30) for n in range(9)], a_target())
        self.assertEqual([None] * 3, [got[k] for k in ("minutes", "p50", "p85")])
        self.assertEqual("no basis", effort.agent_text(effort.agent_view(None, got)))

    def test_a_complexity_with_no_measure_gets_the_fallback_and_a_warning(self):
        got = effort.estimate([a_row(n, 30) for n in range(20)], a_target("trivial"))
        self.assertEqual(30, got["minutes"])
        self.assertIn("trivial", " ".join(got["warnings"]))
        self.assertIn(got["method"], effort.METHODS)

    def test_the_one_builder_warning_counts_the_builders_of_unmeasured_specs_too(self):
        def warned(other):
            done = [{"id": n, "date": "2026-01-01", "frontmatter": {
                        "outcome": "done", "owner": "ana", "released": {"date": "2026-01-02"},
                        "agentTime": {"total": "30"}}} for n in range(20)]
            unmeasured = {"id": 99, "frontmatter": {"outcome": "done", "owner": other}}
            events = {str(i["id"]): [{"kind": "archive", "at": "2026-01-02T00:00:00Z"}] for i in done}
            rows = effort.measured([*done, unmeasured], events)
            self.assertEqual(20, len(rows))
            return "built by one person" in " ".join(effort.estimate(rows, a_target())["warnings"])

        self.assertTrue(warned("bia"))
        self.assertFalse(warned("ana"))

    def test_the_estimate_says_it_covers_active_time_and_a_done_spec_keeps_the_background_apart(self):
        got = effort.estimate([a_row(n, 30) for n in range(20)], a_target())
        self.assertEqual("active", got["covers"])
        self.assertIn("active time only", effort.range_text(effort.agent_view(None, got)))
        done = {"id": 1, "frontmatter": {"agentTime": {"total": "20.0", "backgroundOpen": "2"}}}
        said = effort.concluded([], done, [])
        self.assertEqual((20, None, 2), (said["measured"], said["background"], said["backgroundOpen"]))

    def test_a_done_spec_is_compared_with_the_estimate_recorded_before_its_build(self):
        def said(events, **rec):
            done = {"id": 1, "frontmatter": {"agentTime": {"total": "60"}, "agentEffort": {
                "minutes": "40", "via": "agent", "date": "2026-03-01", **rec}}}
            got = effort.concluded([], done, events)
            return got["recorded"]["notCounted"], got["ratio"]

        def wrote(hour, name):
            return {"kind": "record", "at": f"2026-03-01T{hour:02}:00:00Z", "fields": [name]}

        left = {"kind": "archive", "at": "2026-03-05T12:00:00Z"}
        self.assertEqual((None, 1.5), said([wrote(10, "agentEffort"), wrote(12, "branch"), left]))
        self.assertEqual(("after-start", None),
                         said([wrote(10, "branch"), wrote(12, "agentEffort"), left]))
        self.assertEqual((None, 1.5), said([left]))
        self.assertEqual(("start-unknown", None), said([left], date="2026-03-05"))
        self.assertIsNone(effort.recorded_of({"frontmatter": {}}, []))

    def test_the_builder_is_who_ran_the_build_else_the_owner_or_only_assignee(self):
        event = {"kind": "record", "actor": "ana", "fields": ["branch"]}
        owned = {"frontmatter": {"owner": "bia", "assignees": ["caio"]}}
        self.assertEqual("ana", effort.builder_of(owned, [event]))
        self.assertEqual("bia", effort.builder_of(owned, [{**event, "fields": ["priority"]}]))
        self.assertEqual("caio", effort.builder_of({"frontmatter": {"assignees": ["caio"]}}, []))
        self.assertIsNone(effort.builder_of({"frontmatter": {"assignees": ["caio", "bia"]}}, []))

    def test_a_band_the_range_runs_short_on_is_said_in_the_answer(self):
        rows = [a_row(n, 10 * 1.05 ** n if n % 2 else 10, tasks="8+" if n % 2 else "1-3")
                for n in range(120)]
        got = effort.estimate(rows, a_target(tasks=12))
        self.assertIn("underestimate", " ".join(got["warnings"]))
        self.assertIn("underestimate", effort.agent_text(effort.agent_view(None, got)))

    def test_only_the_latest_specs_are_read_and_never_the_spec_itself(self):
        rows = [a_row(n, 900) for n in range(20)] + [a_row(20 + n, 10) for n in range(200)]
        self.assertEqual(10, effort.estimate(rows, a_target())["p85"])
        rows = [a_row(n, 30) for n in range(10)]
        self.assertIsNone(effort.estimate(rows, a_target(ident=100))["minutes"])

    def test_the_calibration_widens_a_range_that_ran_short(self):
        rows = [a_row(n, 1.02 ** n * (10 + n * 7 % 11)) for n in range(80)]
        got = effort.estimate(rows, a_target())
        self.assertGreater(got["p85"], effort.percentile([r["minutes"] for r in rows], 85))

    def test_an_absurd_stored_time_is_left_out_and_nothing_raises(self):
        def spec(ident, total):
            return {"id": ident, "tasks": [{"kind": "task"}], "frontmatter": {
                "outcome": "done", "reviewed": {"date": f"2026-01-{ident:02}"},
                "priority": {"complexity": "low"}, "agentTime": {"total": total}}}
        infos = [spec(n, "30") for n in range(1, 16)] + [
            spec(16, "1e-320"), spec(17, "1e308"), spec(18, "9" * 6000), spec(19, ["1"])]
        rows = effort.measured(infos, {})
        self.assertEqual(15, len(rows))
        self.assertEqual(30, effort.estimate(rows, a_target())["p85"])
        for stored in ("1" + "0" * 308, "9" * 6000, "1e308"):
            view = effort.agent_view({"minutes": stored, "via": "human"})
            self.assertEqual((None, None), (view["minutes"], view["origin"]), stored[:8])

    def test_the_history_is_the_done_specs_with_a_measured_time(self):
        def spec(ident, **fm):
            return {"id": ident, "date": "2026-01-01",
                    "frontmatter": {"priority": {"complexity": "Low"},
                                    "reviewed": {"date": "2026-01-02"}, "outcome": "done",
                                    **fm},
                    "tasks": [{"kind": "task"}] * 9}
        infos = [spec(1, agentTime={"total": "12.5"}), spec(2), spec(3, agentTime={"total": "0"}),
                 spec(4, agentTime={"total": "8"}, outcome="abandoned")]
        rows = effort.measured(infos, {})
        self.assertEqual([(1, 12.5, "low", "8+", "2026-01-01")],
                         [(r["spec"], r["minutes"], r["complexity"], r["tasks"], r["captured"])
                          for r in rows])


def a_spec(ident: int, fm: dict | None = None, done: bool = False) -> dict:
    return {"id": ident, "phase": "archive" if done else "plans", "tasks": [{"kind": "task"}],
            "frontmatter": {"priority": {"complexity": "low"},
                            **({"outcome": "done"} if done else {}), **(fm or {})}}


class TheTotals(unittest.TestCase):
    HUMAN = {"decide": 5, "review": 15, "act": 0, "via": "human"}

    def total(self, specs: list[dict], history=None) -> dict:
        return effort.totals([(s["id"], effort.spec_minutes(s, history)) for s in specs])

    def test_agent_and_human_apart_and_no_basis_counted(self):
        got = self.total([
            a_spec(1, {"agentTime": {"total": "12"}, "humanEffort": self.HUMAN}, done=True),
            a_spec(2, {"agentEffort": {"minutes": 30, "via": "human"}}),
            a_spec(3)])
        self.assertEqual({"minutes": 42, "done": 12, "ahead": 30, "noBasis": 1},
                         {k: got["agent"][k] for k in ("minutes", "done", "ahead", "noBasis")})
        self.assertEqual({"minutes": 20, "done": 20, "ahead": None, "noBasis": 2}, got["human"])
        self.assertEqual(3, got["specs"])

    def test_no_base_is_never_a_zero(self):
        got = self.total([a_spec(1), a_spec(2, done=True)])
        self.assertEqual((None, 2, None, 2), (got["agent"]["minutes"], got["agent"]["noBasis"],
                                              got["human"]["minutes"], got["human"]["noBasis"]))
        self.assertIn("agent no basis (2 of 2 specs)", effort.totals_text(got))

    def test_a_total_of_the_history_is_the_sum_of_the_means(self):
        history = effort.estimator([a_row(n, 30 if n % 4 else 150) for n in range(20)])
        got = history(a_spec(1))
        # 60 raw, under the replayed factor: the later specs ran short of their prior means.
        self.assertEqual((30, 51), (got["p50"], got["mean"]))
        self.assertEqual(102, self.total([a_spec(1), a_spec(2)], history)["agent"]["minutes"])

    def test_the_mean_is_calibrated_by_the_replay_and_never_below_the_p50(self):
        def read(minutes) -> tuple:
            rows = [a_row(n, minutes(n)) for n in range(60)]
            got = effort.estimate(rows, a_target())
            raw = sum(r["minutes"] for r in rows) / len(rows)
            return got["p50"], got["mean"], round(raw)

        p50, mean, raw = read(lambda n: 10 + 5 * n)
        self.assertGreater(mean, raw)
        self.assertGreaterEqual(mean, p50)
        p50, mean, raw = read(lambda n: 305 - 5 * n)
        self.assertLess(mean, raw)
        self.assertGreaterEqual(mean, p50)
        # Skewed low: the mean of the group is under its median.
        p50, mean, _ = read(lambda n: 1 if n % 4 == 0 else 100)
        self.assertEqual(p50, mean)

    def test_a_band_the_real_history_underestimates_warns_the_total(self):
        rows = [a_row(n, 10 + n % 3) for n in range(150)] + [
            a_row(150 + n, 100 * 1.08 ** n, "low", "8+") for n in range(60)]
        history = effort.estimator(rows)
        specs = [{**a_spec(1), "tasks": [{"kind": "task"}] * 9}]
        self.assertTrue(any(w.startswith(effort.UNDERESTIMATES)
                            for w in history(specs[0])["warnings"]))
        got = self.total(specs, history)["agent"]
        self.assertTrue(got["warnings"], got)
        self.assertIn(effort.UNDERESTIMATES, got["warnings"][-1])

    def test_a_history_spec_enters_the_sum_at_the_mean_with_the_widest_range(self):
        def history(info):
            short = [f"{effort.UNDERESTIMATES} 1-3 tasks: x"] if info["id"] == 1 else []
            p50, p85, mean = {1: (100, 110, 120), 2: (10, 400, 90)}[info["id"]]
            return {"minutes": p50, "p50": p50, "p85": p85, "mean": mean, "method": "median",
                    "warnings": short}
        got = self.total([a_spec(1), a_spec(2)], history)["agent"]
        self.assertEqual((210, "median", {"id": 2, "p50": 10, "p85": 400}, 2, "mean"),
                         (got["minutes"], got["method"], got["largestRange"], got["estimated"],
                          got["estimatedBy"]))
        self.assertIn("120 of 210", got["warnings"][0])
        self.assertIn(effort.UNDERESTIMATES, got["warnings"][1])
        text = effort.totals_text(self.total([a_spec(1), a_spec(2)], history))
        self.assertIn("at the mean of their group, method median", text)
        self.assertIn("warning:", text)


class TheVerb(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, ".agents"))
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"specs": {}}, fh)
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", SPEC)
        for module in (effort_mod, read_mod, fields_mod, forecast_mod):
            patcher = mock.patch.object(module, "open_backend",
                                        return_value=(self.backend, None))
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0"})
        env.start()
        self.addCleanup(env.stop)

    def effort(self, **flags):
        base = {"spec": "1", "agent": None, "decide": None, "review": None, "act": None,
                "why": None, "by": None, "clear": False, "only": None, "json": True}
        code, out = run_verb(effort_mod.cmd_effort, self.root, **{**base, **flags})
        return code, json.loads(out)

    def as_agent(self):
        return mock.patch.dict(os.environ, {roles.AGENT_ENV: "1"})

    def record(self, name):
        return self.backend.read_specs(["1"])["1"]["frontmatter"].get(name)

    def test_the_history_read_counts_a_second_builder_among_the_unmeasured_specs(self):
        def archive(owner, timed):
            self.backend.create_spec("archive", "---\ntitle: T\ndate: 2026-01-01\n"
                                     f"owner: {owner}\noutcome: done\nreviewed: {{date: 2026-01-02}}\n"
                                     + ("agentTime: {total: 30}\n" if timed else "") + "---\n")

        for _ in range(10):
            archive("ana", True)

        def warned():
            rows = effort_mod._history(self.backend)
            self.assertEqual(10, len(rows))
            return "built by one person" in " ".join(effort.estimate(rows, a_target())["warnings"])

        self.assertFalse(warned())
        archive("bia", False)
        self.assertTrue(warned())
        archive("bia", True)
        # Two builders among the measured: the unmeasured change nothing and are not read.
        timed = self.backend.read_archived_marked("agentTime")
        with mock.patch.object(self.backend, "list_specs", side_effect=AssertionError), \
                mock.patch.object(self.backend, "read_archived_marked", return_value=timed) as read:
            effort_mod._history(self.backend)
        read.assert_called_once_with("agentTime")

    def person_fixes(self):
        code, _ = self.effort(decide="15", review="30", act="0", why="two open calls, one PR")
        self.assertEqual(0, code)

    def test_a_person_fixes_each_field_apart(self):
        self.person_fixes()
        code, obj = self.effort(agent="40", why="three tasks")
        self.assertEqual(0, code)
        self.assertEqual((40, 45), (obj["effort"]["agent"]["minutes"],
                                    obj["effort"]["human"]["total"]))
        self.assertEqual(("human", "human"), (self.record("agentEffort")["via"],
                                              self.record("humanEffort")["via"]))

    def test_a_value_with_no_reason_is_refused(self):
        code, obj = self.effort(agent="40", why="  ")
        self.assertEqual((2, "sp-effort-no-why"), (code, obj["code"]))
        self.assertIsNone(self.record("agentEffort"))

    def test_a_part_off_the_bands_or_missing_is_refused(self):
        code, obj = self.effort(decide="20", review="5", act="0", why="w")
        self.assertEqual((2, "sp-effort-bad-band"), (code, obj["code"]))
        code, obj = self.effort(decide="5", why="w")
        self.assertEqual((2, "sp-effort-incomplete"), (code, obj["code"]))
        self.person_fixes()
        code, obj = self.effort(decide="5", why="decided already")
        self.assertEqual((0, 35), (code, obj["effort"]["human"]["total"]))

    def test_a_person_does_not_adopt_the_parts_an_agent_fixed(self):
        with self.as_agent():
            self.effort(decide="60", review="60", act="0", why="guess")
        code, obj = self.effort(decide="5", why="only this one is mine")
        self.assertEqual((2, "sp-effort-incomplete"), (code, obj["code"]))

    def test_an_agent_does_not_replace_or_withdraw_a_persons_value(self):
        self.person_fixes()
        with self.as_agent():
            code, obj = self.effort(decide="5", review="5", act="0", why="mine")
            self.assertEqual((2, "sp-effort-pinned", "human", "two open calls, one PR"),
                             (code, obj["code"], obj["by"], obj["why"]))
            code, obj = self.effort(clear=True)
            self.assertEqual((2, "sp-effort-pinned"), (code, obj["code"]))
        self.assertEqual("15", self.record("humanEffort")["decide"])

    def test_a_tool_call_is_an_agent_run_whatever_the_environment_says(self):
        self.person_fixes()
        code, _, _ = server.dispatch(lambda argv: self.effort(clear=True)[0], [])
        self.assertEqual(2, code)

    def test_an_agent_records_the_word_a_person_said(self):
        self.person_fixes()
        with self.as_agent():
            code, _ = self.effort(decide="5", why="they said so", by=effort.SPOKEN_BY)
        self.assertEqual(0, code)
        self.assertEqual(("human", effort.SPOKEN_BY), (self.record("humanEffort")["via"],
                                                       self.record("humanEffort")["by"]))

    def measure(self, count: int, minutes: int = 30) -> list[str]:
        """`count` done specs of low complexity with a measured time."""
        ids = []
        for _ in range(count):
            text = SPEC.replace("title: One\n", "title: Done\npriority: {complexity: low}\n"
                                f"agentTime: {{total: {minutes}}}\noutcome: done\n"
                                "reviewed: {date: 2026-11-01}\n")
            ids.append(self.backend.create_spec("archive", text).rsplit("/", 1)[1])
        return ids

    def low(self):
        self.backend.write_spec(self.backend.read_specs(["1"])["1"], SPEC.replace(
            "title: One\n", "title: One\npriority: {complexity: low}\n"))

    def test_with_a_base_an_agent_cites_a_measured_spec_or_is_refused(self):
        self.low()
        other = self.measure(10)[0]
        with self.as_agent():
            for why in ("a guess", "like #999", "like #1", "as PR #1326"):
                code, obj = self.effort(agent="40", why=why)
                self.assertEqual((2, "sp-effort-no-comparables"), (code, obj["code"]), why)
                self.assertNotIn("imilar", obj["message"])
            self.assertIsNone(self.record("agentEffort"))
            with mock.patch.object(effort, "backtest", side_effect=AssertionError("not asked")):
                code, obj = self.effort(agent="40", why=f"like #{other}, #999, PR #1326")
        self.assertEqual(0, code, obj)
        self.assertNotIn("basis", self.record("agentEffort"))

    def test_without_a_base_an_agent_sets_a_value_recorded_as_such(self):
        self.measure(9)
        with self.as_agent():
            code, obj = self.effort(agent="40", why="three tasks, PR #1326")
        self.assertEqual((0, "none"), (code, self.record("agentEffort")["basis"]), obj)
        self.assertEqual("none", obj["effort"]["agent"]["basis"])
        self.assertIn("no base", effort.agent_text(obj["effort"]["agent"]))

    def test_the_read_carries_the_range_beside_what_stands(self):
        self.low()
        self.measure(9)
        agent = self.effort()[1]["effort"]["agent"]
        self.assertEqual((None, None, None), (agent["minutes"], agent["p85"], agent["origin"]))
        self.measure(1)
        agent = self.effort()[1]["effort"]["agent"]
        self.assertEqual((30, 30, 30, "history", 10, 3),
                         (agent["minutes"], agent["p50"], agent["p85"], agent["origin"],
                          agent["samples"], len(agent["examples"])))
        self.assertIn("p50 30 · p85 30 min, 10 specs", effort.agent_text(agent))
        self.assertIn(agent["method"], effort.agent_text(agent))
        self.effort(agent="90", why="longer")
        agent = self.effort()[1]["effort"]["agent"]
        self.assertEqual((90, 30, "human"), (agent["minutes"], agent["p50"], agent["origin"]))

    def done(self, minutes: int, written: str, left: str) -> str:
        """A done spec written on `written` that left on `left`."""
        text = SPEC.replace("2026-12-01", written).replace(
            "title: One\n", f"title: Done\nagentTime: {{total: {minutes}}}\noutcome: done\n"
                            f"reviewed: {{date: {left}}}\n")
        return self.backend.create_spec("archive", text).rsplit("/", 1)[1]

    def test_a_concluded_spec_compares_with_the_range_as_it_stood_before_it_was_written(self):
        for _ in range(10):
            self.done(30, "2026-01-01", "2026-01-05")
        for _ in range(30):
            self.done(300, "2026-02-01", "2026-03-20")     # finished after it was written
        mine = self.done(60, "2026-03-01", "2026-03-10")
        _, obj = self.effort(spec=mine)
        held = obj["concluded"]
        self.assertEqual((60, 30, 30, 2.0), (held["measured"], held["before"]["p50"],
                                             held["before"]["p85"], held["times"]))
        self.assertEqual(("2026-03-01", 10), (held["before"]["asOf"], held["before"]["samples"]))

    def test_a_concluded_spec_with_no_base_back_then_says_so_and_never_zero(self):
        for _ in range(9):
            self.done(30, "2026-01-01", "2026-01-05")
        mine = self.done(60, "2026-03-01", "2026-03-10")
        held = self.effort(spec=mine)[1]["concluded"]
        self.assertEqual((60, None, None), (held["measured"], held["before"]["p50"], held["times"]))
        self.assertIsNone(self.effort()[1]["concluded"])     # an open spec concludes nothing

    def test_outside_minutes_are_one_number_shown_beside_the_estimate(self):
        got = self.effort()[1]["attention"]
        self.assertEqual((False, None, None), (got["measured"], got["minutes"], got["outside"]))
        self.person_fixes()
        code, obj = self.effort(outside="30")
        self.assertEqual((0, 30, None), (code, obj["attention"]["outside"], obj["attention"]["minutes"]))
        info = self.backend.read_specs(["1"])["1"]
        self.backend.write_spec(info, set_frontmatter_record(
            info["text"], "humanTime", {**info["frontmatter"]["humanTime"], "minutes": 12.5}))
        got = self.effort()[1]["attention"]
        self.assertEqual((12.5, 30, "session"), (got["minutes"], got["outside"], got["scope"]))
        self.assertEqual(got["estimate"], self.effort()[1]["effort"]["human"]["total"])
        self.effort(outside="0")
        self.assertNotIn("outside", self.record("humanTime"))
        self.assertEqual("sp-effort-conflict", self.effort(outside="5", why="w")[1]["code"])
        self.assertEqual("sp-effort-bad-value", self.effort(outside="99999")[1]["code"])

    def test_record_takes_the_outside_minutes_effort_takes(self):
        def record(value):
            args = {"spec": "1", "name": "humanTime", "set": [f"outside={value}"], "json": True}
            code, out = run_verb(fields_mod.cmd_record, self.root, **args)
            return code, json.loads(out)

        for bad in ("abc", "-5", "1.5", "99999"):
            code, obj = record(bad)
            self.assertEqual((2, "sp-invalid-record-value"), (code, obj.get("code")), bad)
        self.assertIsNone(self.record("humanTime"))
        self.assertEqual(0, record("30")[0])

    def test_an_agent_replaces_its_own_value(self):
        like = f"like #{self.measure(1)[0]}"
        with self.as_agent():
            self.effort(agent="40", why=like)
            code, obj = self.effort(agent="50", why=like)
        self.assertEqual((0, 50, "agent"), (code, obj["effort"]["agent"]["minutes"],
                                            obj["effort"]["agent"]["origin"]))

    def test_withdrawing_goes_back_to_no_basis(self):
        self.person_fixes()
        self.effort(agent="40", why="w")
        code, obj = self.effort(clear=True, only="human", why="redo")
        self.assertEqual((None, 40), (obj["effort"]["human"]["origin"],
                                      obj["effort"]["agent"]["minutes"]))
        code, obj = self.effort(clear=True, why="redo")
        self.assertEqual((0, None), (code, obj["effort"]["agent"]["origin"]))
        self.assertIsNone(self.record("agentEffort"))

    def trail(self):
        sec = self.backend.read_specs(["1"])["1"]["sections"].get("Execution")
        return sec["body"] if sec else ""

    def test_withdrawing_a_persons_value_takes_a_reason(self):
        self.person_fixes()
        for extra in ({}, {"by": effort.SPOKEN_BY}):
            with self.as_agent() if extra else contextlib.nullcontext():
                code, obj = self.effort(clear=True, **extra)
            self.assertEqual((2, "sp-effort-no-why"), (code, obj["code"]))
        with self.as_agent():
            code, obj = self.effort(clear=True, why="mine")
        self.assertEqual((2, "sp-effort-pinned"), (code, obj["code"]))
        self.assertEqual("15", self.record("humanEffort")["decide"])
        self.assertEqual("", self.trail())

    def test_the_withdrawal_leaves_who_when_why_and_the_value(self):
        self.person_fixes()
        with self.as_agent():
            code, _ = self.effort(clear=True, why="scope changed", by=effort.SPOKEN_BY)
        self.assertEqual(0, code)
        self.assertIsNone(self.record("humanEffort"))
        line = self.trail().strip()
        for part in ("`humanEffort` (decide 15, review 30, act 0", "two open calls, one PR",
                     f"by {effort.SPOKEN_BY} on {iterations.today()}: scope changed"):
            self.assertIn(part, line)
        self.effort(agent="40", why="w")
        self.effort(clear=True, why="again")
        self.assertEqual(2, len(self.trail().strip().splitlines()))

    def test_an_agent_value_nobody_pinned_goes_without_a_trail(self):
        like = f"like #{self.measure(1)[0]}"
        with self.as_agent():
            self.effort(agent="40", why=like)
            code, _ = self.effort(clear=True)
        self.assertEqual((0, ""), (code, self.trail()))

    def test_a_reason_with_an_e_mail_is_refused_and_not_repeated(self):
        address = "ana.souza@example.test"
        code, obj = self.effort(agent=5, why=f"ask {address}")
        self.assertEqual((2, "sp-effort-bad-why"), (code, obj["code"]))
        self.assertNotIn(address, json.dumps(obj))
        self.assertIsNone(self.record("agentEffort"))
        self.person_fixes()
        code, obj = self.effort(clear=True, why=address)
        self.assertEqual((2, "sp-effort-bad-why"), (code, obj["code"]))
        self.assertEqual(("15", ""), (self.record("humanEffort")["decide"], self.trail()))

    def test_an_old_reason_with_an_e_mail_is_not_repeated(self):
        address = "ana.souza@example.test"
        old = SPEC.replace("title: One\n", "title: One\nagentEffort: {minutes: 5, via: human, "
                           f'by: human-in-context, why: "ask {address}", date: 2026-12-01}}\n')
        self.backend.write_spec(self.backend.read_specs(["1"])["1"], old)
        with self.as_agent():
            code, obj = self.effort(agent=9, why="mine")
        self.assertEqual((2, "sp-effort-pinned", "ask <e-mail>"), (code, obj["code"], obj["why"]))
        self.assertNotIn(address, json.dumps(obj))
        self.assertEqual(0, self.effort(clear=True, why="redo")[0])
        self.assertIn("ask <e-mail>", self.trail())
        self.assertNotIn(address, self.backend.read_specs(["1"])["1"]["text"])

    def test_negative_minutes_answer_the_verbs_code_through_the_cli_and_the_mcp(self):
        surface = mcp_cli.surface()
        for flags, code in (({"agent": -5}, "sp-effort-bad-value"),
                            ({"agent": "-5"}, "sp-effort-bad-value"),
                            ({"decide": -5, "review": 0, "act": 0}, "sp-effort-bad-band")):
            with self.subTest(flags=flags):
                payload, failed = surface.call_tool("specs_write", {
                    "verb": "effort", "spec": "1", "why": "w", **flags}, self.root, None)
                self.assertEqual((True, code), (failed, payload["code"]))
        parser, _ = cli.build_parser()
        self.assertEqual(-5, parser.parse_args(["effort", "1", "--agent", "-5"]).agent)
        self.assertIsNone(self.record("agentEffort"))

    def test_the_agents_minutes_have_a_ceiling(self):
        code, obj = self.effort(agent=effort.AGENT_MAX + 1, why="w")
        self.assertEqual((2, "sp-effort-bad-value"), (code, obj["code"]))
        self.assertIsNone(self.record("agentEffort"))
        self.assertEqual(0, self.effort(agent=effort.AGENT_MAX, why="w")[0])

    def test_the_cli_reads_digits_alone(self):
        parser, _ = cli.build_parser()
        for flag in ("--agent", "--decide"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(["effort", "1", flag, "5_000"])
        self.assertEqual(5000, parser.parse_args(["effort", "1", "--agent", "5000"]).agent)

    def test_the_mcp_refuses_an_e_mail_and_a_separated_number(self):
        surface = mcp_cli.surface()
        payload, failed = surface.call_tool("specs_write", {
            "verb": "effort", "spec": "1", "agent": "5_000", "why": "w"}, self.root, None)
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))
        payload, failed = surface.call_tool("specs_write", {
            "verb": "effort", "spec": "1", "agent": 5, "why": "ana@example.test"},
            self.root, None)
        self.assertEqual((True, "sp-effort-bad-why"), (failed, payload["code"]))
        self.assertNotIn("ana@", json.dumps(payload))

    def test_the_help_says_the_reason_is_public(self):
        _, sub = cli.build_parser()
        why = next(a for a in sub.choices["effort"]._actions if a.dest == "why")
        self.assertIn("public where the store is", why.help)
        self.assertIn(str(effort.AGENT_MAX),
                      next(a for a in sub.choices["effort"]._actions if a.dest == "agent").help)

    def test_the_record_verb_does_not_write_an_effort_record(self):
        code, out = run_verb(fields_mod.cmd_record, self.root, spec="1", name="humanEffort",
                             set=["via=agent"], supersede=None, json=True)
        self.assertEqual((2, "sp-record-not-writable"), (code, json.loads(out)["code"]))

    def test_status_shows_the_two_side_by_side_once_fixed(self):
        _, text = run_verb(read_mod.cmd_status, self.root, spec="1", epic=None, no_fetch=False)
        self.assertNotIn("effort:", text)
        self.person_fixes()
        _, text = run_verb(read_mod.cmd_status, self.root, spec="1", epic=None, no_fetch=False)
        self.assertIn("effort: agent no basis · attention decide 15, review 30, act 0 = 45 min "
                      "(human)", text)

    def test_the_measured_time_is_neither_field(self):
        text = SPEC.replace("title: One\n", "title: One\nagentTime: {total: 90, elapsed: 60, "
                            "sessions: 2, runtime: opencode, scope: build, date: 2026-12-22}\n")
        self.backend.write_spec(self.backend.read_specs(["1"])["1"], text)
        read = self.effort()[1]["effort"]
        self.assertEqual((None, "default"), (read["agent"]["minutes"], read["human"]["origin"]))
        code, obj = self.effort(agent=40, why="w")
        self.assertEqual((0, 40), (code, obj["effort"]["agent"]["minutes"]))

    def tasks(self, count: int):
        tail = "".join(f"- [ ] 1.{n} t\n" for n in range(1, count + 1))
        self.backend.write_spec(self.backend.read_specs(["1"])["1"],
                                SPEC + (f"\n## Tasks\n\n{tail}" if count else ""))

    def attention(self):
        view = self.effort()[1]["effort"]["human"]
        return view["decide"], view["review"], view["act"], view["total"], view["origin"]

    def test_the_attention_with_no_record_is_a_default_by_the_task_count(self):
        for count, part in ((1, 15), (3, 15), (4, 30), (0, 30)):
            with self.subTest(tasks=count):
                self.tasks(count)
                before = self.backend.read_specs(["1"])["1"]["text"]
                self.assertEqual((part, part, 0, 2 * part, "default"), self.attention())
                self.assertEqual(before, self.backend.read_specs(["1"])["1"]["text"])

    def test_a_descoped_task_does_not_count_for_the_default_and_still_counts_for_the_history(self):
        self.tasks(4)
        info = self.backend.read_specs(["1"])["1"]
        band = effort.bucket_of(info)
        self.backend.write_spec(info, info["text"].replace(
            "- [ ] 1.4 t\n", "- [x] 1.4 t — descoped: not needed\n"))
        info = self.backend.read_specs(["1"])["1"]
        self.assertTrue(info["tasks"][-1]["descoped"])
        self.assertEqual((15, 15, 0, 30, "default"), self.attention())
        self.assertEqual(("4-7", "4-7"), (band, effort.bucket_of(info)))

    def test_a_fixed_attention_hides_the_default_until_it_is_withdrawn(self):
        self.tasks(2)
        self.person_fixes()
        self.assertEqual((15, 30, 0, 45, "human"), self.attention())
        self.effort(clear=True, why="redo")
        self.assertEqual("default", self.attention()[-1])
        with self.as_agent():
            self.effort(decide="5", review="5", act="5", why="a credential")
        self.assertEqual((5, 5, 5, 15, "agent"), self.attention())

    def test_the_default_attention_is_never_counted_outside_the_read(self):
        self.tasks(2)
        self.assertEqual("default", self.attention()[-1])
        info = self.backend.read_specs(["1"])["1"]
        row = effort.spec_minutes(info)
        self.assertEqual((None, 1), (row["human"],
                                     effort.totals([("1", row)])["human"]["noBasis"]))
        self.assertIsNone(effort.totals([("1", row)])["human"]["minutes"])
        self.assertIsNone(service.attention_of(info["frontmatter"]))
        self.assertNotEqual("attention", service.job_size(info["frontmatter"])["jobSizeVia"])
        self.assertIsNone(waiting._minutes(info))

    def test_the_load_takes_the_recorded_attention_else_the_default_marked(self):
        self.tasks(2)

        def load():
            return effort.load_of(self.backend.read_specs(["1"])["1"])

        self.assertEqual({"minutes": 30, "origin": "default"}, load())
        self.person_fixes()
        self.assertEqual({"minutes": 45, "origin": "recorded"}, load())
        parser, _ = cli.build_parser()
        for flags, expected in ((["--full"], load()), ([], None)):
            args = parser.parse_args(["list", "--json", *flags])
            given = {k: v for k, v in vars(args).items() if k != "root"}
            _, raw = run_verb(read_mod.cmd_list, self.root, **given)
            self.assertEqual(expected, json.loads(raw)["specs"][0].get("load"))

    def test_the_date_forecast_does_not_read_the_minutes(self):
        def forecast():
            parser, _ = cli.build_parser()
            args = parser.parse_args(["forecast", "--items", "3", "--seed", "7", "--json"])
            flags = {k: v for k, v in vars(args).items() if k != "root"}
            return run_verb(forecast_mod.cmd_forecast, self.root, **flags)

        before = forecast()
        self.person_fixes()
        self.effort(agent="400", why="w")
        self.assertEqual(before, forecast())


ATTENDED = SPEC.replace("title: One\n", "title: One\n"
                        "humanEffort: {decide: 5, review: 5, act: 0, via: human}\n")
MEASURED = SPEC.replace("title: One\n", "title: Done\noutcome: done\n"
                        "agentTime: {total: 30}\nreviewed: {date: 2026-12-02}\n")


class TheHistoryIsReadOnlyWhenAsked(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.root = self.clone("store")
        self.backend = GitBackend(self.root)
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.pop, self.root, None)
        self.backend.create_spec("plans", ATTENDED)
        self.backend.create_spec("archive", MEASURED)
        counted = mock.patch.object(self.backend, "read_archived_marked",
                                    side_effect=self.backend.read_archived_marked)
        self.reads = counted.start()
        self.addCleanup(counted.stop)

    def served(self, *argv) -> str:
        code, out, err = server.dispatch(cli.main, ["--root", self.root, *argv])
        self.assertEqual(0, code, err or out)
        return out

    def test_the_text_listing_never_reads_the_archive(self):
        for lean in ((), ("--lean",)):
            self.served("list", "--no-fetch", *lean)
        self.assertEqual(0, self.reads.call_count)
        self.served("list", "--no-fetch", "--full", "--json")
        self.assertEqual(1, self.reads.call_count)

    def test_the_server_reads_the_archive_once_until_it_changes(self):
        for _ in range(2):
            self.served("status", "1", "--no-fetch", "--json")
        self.assertEqual(1, self.reads.call_count)
        self.backend.create_spec("archive", MEASURED)
        self.served("status", "1", "--no-fetch", "--json")
        self.assertEqual(2, self.reads.call_count)

    def samples(self) -> list[float]:
        return [r["minutes"] for r in effort_mod._history(self.backend)]

    def fresh(self) -> list[float]:
        return [r["minutes"] for r in effort_mod._history(GitBackend(self.root))]

    def test_a_refused_read_of_the_feed_is_not_kept(self):
        # Left out of the history by its status when the feed is read, so a refusal changes the answer.
        self.backend.create_spec("plans", MEASURED.replace("reviewed: {date: 2026-12-02}\n", ""))
        info, _ = self.backend.read_spec(max(int(s["id"]) for s in self.backend.list_specs("plans")))
        self.backend.move_spec(info, "archive")
        healthy = self.fresh()
        read = self.backend.list_events
        refusal = backends_mod.base.BackendRefusal({"code": "sp-git-failed", "message": "x"})
        with mock.patch.object(self.backend, "list_events", side_effect=[refusal, read(None, None)]):
            refused = self.samples()
            again = self.samples()
        self.assertNotEqual(healthy, refused)
        self.assertEqual(healthy, again)

    def test_a_write_between_the_key_and_the_read_is_not_kept(self):
        before = self.fresh()
        self.backend.fetch_on_read = False
        ref = f"refs/remotes/origin/{self.backend.branch}"
        tip = self.backend._git_ok("test", "rev-parse", ref).decode().strip()
        read = self.backend.list_events

        def written(*args):
            self.backend.create_spec("archive", MEASURED.replace("total: 30", "total: 60"))
            return read(*args)

        with mock.patch.object(self.backend, "list_events", side_effect=written):
            during = self.samples()
        self.assertEqual([30.0, 60.0], during)
        self.backend._git_ok("test", "update-ref", ref, tip)
        self.backend._tip_memo = None
        self.assertEqual(before, self.samples())


if __name__ == "__main__":
    unittest.main()
