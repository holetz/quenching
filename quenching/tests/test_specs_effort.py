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
from quenching.mcp import server
from quenching.specs import effort, iterations, roles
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
        self.assertEqual("history",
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
            "start": day, "end": f"{day}T~"}


def a_target(complexity: str = "low", tasks: int = 2, ident: int = 1) -> dict:
    return {"id": ident, "frontmatter": {"priority": {"complexity": complexity}},
            "tasks": [{"kind": "task"}] * tasks}


class TheHistory(unittest.TestCase):
    def test_ten_of_the_same_complexity_and_tasks_make_the_group(self):
        rows = [a_row(n, 10 * (n + 1)) for n in range(10)]
        got = effort.estimate(rows, a_target())
        self.assertEqual({"complexity": "low", "tasks": "1-3"}
                         if got["method"] == "similar" else {"complexity": None, "tasks": None},
                         got["group"])
        self.assertEqual((10, 3), (got["samples"], len(got["examples"])))
        self.assertEqual((got["p50"], 109), (got["minutes"], got["examples"][0]["id"]))
        self.assertLessEqual(got["p50"], got["p85"])

    def test_a_small_task_band_widens_to_the_complexity(self):
        rows = [a_row(n, 30, tasks="4-7" if n < 6 else "1-3") for n in range(12)]
        group, peers = effort.similar(rows, "low", "4-7")
        self.assertEqual(({"complexity": "low", "tasks": None}, 12), (group, len(peers)))

    def test_fewer_than_ten_similar_is_no_basis_and_no_number(self):
        rows = [a_row(n, 30) for n in range(9)] + [a_row(20 + n, 30, "high") for n in range(30)]
        got = effort.estimate(rows, a_target())
        self.assertEqual([None] * 3, [got[k] for k in ("minutes", "p50", "p85")])
        self.assertEqual("no basis", effort.agent_text(effort.agent_view(None, got)))

    def test_only_the_latest_specs_are_read_and_never_the_spec_itself(self):
        rows = [a_row(n, 900) for n in range(20)] + [a_row(20 + n, 10) for n in range(200)]
        self.assertEqual(10, effort.estimate(rows, a_target())["p85"])
        rows = [a_row(n, 30) for n in range(10)]
        self.assertIsNone(effort.estimate(rows, a_target(ident=100))["minutes"])

    def test_the_calibration_widens_a_range_that_ran_short(self):
        rows = [a_row(n, 1.02 ** n * (10 + n * 7 % 11)) for n in range(80)]
        test = effort.backtest(rows)
        self.assertGreater(test["calibration"]["p85"], 1)
        self.assertGreater(test["p85Coverage"], test["p85RawCoverage"])
        self.assertGreater(test["p50Coverage"], test["p50RawCoverage"])

    def test_the_similar_group_stands_only_when_it_beats_the_median(self):
        mixed = [a_row(n, 10 if n % 2 else 400, "low" if n % 2 else "high") for n in range(60)]
        self.assertEqual("similar", effort.backtest(mixed)["method"])
        self.assertEqual("median", effort.backtest([a_row(n, 30) for n in range(30)])["method"])

    def test_each_spec_is_predicted_only_from_the_ones_before_it(self):
        same_day = [{**a_row(n, 30), "start": "2026-01-01", "end": "2026-01-01T~"}
                    for n in range(30)]
        self.assertEqual(0, effort.backtest(same_day)["samples"])

    def test_the_history_is_the_done_specs_with_a_measured_time(self):
        def spec(ident, **fm):
            return {"id": ident, "frontmatter": {"priority": {"complexity": "Low"},
                                                 "reviewed": {"date": "2026-01-02"}, "outcome": "done",
                                                 **fm},
                    "tasks": [{"kind": "task"}] * 9}
        infos = [spec(1, agentTime={"total": "12.5"}), spec(2), spec(3, agentTime={"total": "0"}),
                 spec(4, agentTime={"total": "8"}, outcome="abandoned")]
        rows = effort.measured(infos, {})
        self.assertEqual([(1, 12.5, "low", "8+")],
                         [(r["spec"], r["minutes"], r["complexity"], r["tasks"]) for r in rows])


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

    def test_an_agent_cites_comparable_specs_or_is_refused(self):
        [other] = self.measure(1)
        with self.as_agent():
            for why in ("a guess", "like #999", "like #1", f"like #{other} and #999"):
                code, obj = self.effort(agent="40", why=why)
                self.assertEqual((2, "sp-effort-no-comparables"), (code, obj["code"]), why)
            self.assertIsNone(self.record("agentEffort"))
            self.assertEqual(0, self.effort(agent="40", why=f"twice #{other}")[0])
        self.assertEqual("agent", self.record("agentEffort")["via"])

    def test_the_read_carries_the_range_beside_what_stands(self):
        self.backend.write_spec(self.backend.read_specs(["1"])["1"], SPEC.replace(
            "title: One\n", "title: One\npriority: {complexity: low}\n"))
        self.measure(9)
        agent = self.effort()[1]["effort"]["agent"]
        self.assertEqual((None, None, None), (agent["minutes"], agent["p85"], agent["origin"]))
        self.measure(1)
        agent = self.effort()[1]["effort"]["agent"]
        self.assertEqual((30, 30, 30, "history", 10, 3),
                         (agent["minutes"], agent["p50"], agent["p85"], agent["origin"],
                          agent["samples"], len(agent["examples"])))
        self.assertIn("p50 30 · p85 30 min, 10 specs", effort.agent_text(agent))
        self.effort(agent="90", why="longer")
        agent = self.effort()[1]["effort"]["agent"]
        self.assertEqual((90, 30, "human"), (agent["minutes"], agent["p50"], agent["origin"]))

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

    def discoveries(self):
        sec = self.backend.read_specs(["1"])["1"]["sections"].get("Discoveries")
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
        self.assertEqual("", self.discoveries())

    def test_the_withdrawal_leaves_who_when_why_and_the_value(self):
        self.person_fixes()
        with self.as_agent():
            code, _ = self.effort(clear=True, why="scope changed", by=effort.SPOKEN_BY)
        self.assertEqual(0, code)
        self.assertIsNone(self.record("humanEffort"))
        line = self.discoveries().strip()
        for part in ("`humanEffort` (decide 15, review 30, act 0", "two open calls, one PR",
                     f"by {effort.SPOKEN_BY} on {iterations.today()}: scope changed"):
            self.assertIn(part, line)
        self.effort(agent="40", why="w")
        self.effort(clear=True, why="again")
        self.assertEqual(2, len(self.discoveries().strip().splitlines()))

    def test_an_agent_value_nobody_pinned_goes_without_a_trail(self):
        like = f"like #{self.measure(1)[0]}"
        with self.as_agent():
            self.effort(agent="40", why=like)
            code, _ = self.effort(clear=True)
        self.assertEqual((0, ""), (code, self.discoveries()))

    def test_a_reason_with_an_e_mail_is_refused_and_not_repeated(self):
        address = "ana.souza@example.test"
        code, obj = self.effort(agent=5, why=f"ask {address}")
        self.assertEqual((2, "sp-effort-bad-why"), (code, obj["code"]))
        self.assertNotIn(address, json.dumps(obj))
        self.assertIsNone(self.record("agentEffort"))
        self.person_fixes()
        code, obj = self.effort(clear=True, why=address)
        self.assertEqual((2, "sp-effort-bad-why"), (code, obj["code"]))
        self.assertEqual(("15", ""), (self.record("humanEffort")["decide"], self.discoveries()))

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
        self.assertIn("ask <e-mail>", self.discoveries())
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
        self.assertEqual((None, None), (self.effort()[1]["effort"]["agent"]["minutes"],
                                        self.effort()[1]["effort"]["human"]["total"]))
        code, obj = self.effort(agent=40, why="w")
        self.assertEqual((0, 40), (code, obj["effort"]["agent"]["minutes"]))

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


if __name__ == "__main__":
    unittest.main()
