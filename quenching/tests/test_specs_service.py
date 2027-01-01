"""Classes of service, the effective due date, the relative cost of delay and the WSJF (spec 758):
the policy read, the derivation, the order `rank` applies, the verbs that write and read them,
and the doctor's warnings.

Every state is derived against a given day; nothing derived is stored."""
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
from quenching.specs import activity
from quenching.specs import iterations as iterations_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import effort as effort_cmd
from quenching.specs.commands import doctor as doctor_mod
from quenching.specs.commands import fields as fields_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands import service as service_mod
from quenching.specs import contract
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config
from quenching.specs.milestone_scope import ScopeIndex
from quenching.specs.service import (POLICY, cost_of_delay, due_state, effective_due,
                                     job_size, order_front, rank_group, rank_key,
                                     rank_reason, read_policy, spec_service, tier_of)

TODAY = "2026-11-29"
R1 = {"id": "r1", "due": "2026-12-15"}
R0 = {"id": "r0", "due": "2026-11-01"}


def codes(issues: list[dict]) -> list[str]:
    return [i["code"] for i in issues]


def write_repo(tmp: str, specs: dict, backend: str | None = None) -> str:
    os.makedirs(os.path.join(tmp, ".agents"))
    document = {"specs": specs, **({"backend": backend} if backend else {})}
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump(document, fh)
    return tmp


def run_verb(func, root: str, as_json: bool = False, **flags) -> tuple[int, str]:
    """One `cmd_*` against `root`: its exit and its stdout."""
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": as_json, "contract": None, **flags})
    with contextlib.redirect_stdout(buf):
        code = func(args, root, Emitter())
    return code, buf.getvalue()


def info(fm: dict, date: str = "2026-11-01") -> dict:
    return {"frontmatter": {"date": date, **fm}, "date": date}


CFG = {"milestones": [R1, R0], "classesOfService": POLICY}


class ThePolicy(unittest.TestCase):
    def test_nothing_declared_reads_the_defaults(self):
        self.assertEqual((POLICY, []), read_policy({}))

    def test_a_declared_knob_replaces_its_default_only(self):
        policy, issues = read_policy({"classesOfService": {"fixed-date": {"leadDays": 7}}})
        self.assertEqual(([], 7, 1), (issues, policy["fixed-date"]["leadDays"],
                                      policy["expedite"]["wipLimit"]))

    def test_a_malformed_policy_keeps_the_default_and_is_reported(self):
        policy, issues = read_policy({"classesOfService": {
            "expedite": {"wipLimit": -1, "x": 2}, "standard": {}, "intangible": 3}})
        self.assertEqual(["sp-service-malformed"] * 4, codes(issues))
        self.assertEqual(POLICY, policy)
        self.assertEqual(["sp-service-malformed"],
                         codes(read_policy({"classesOfService": []})[1]))
        self.assertEqual(["sp-service-malformed"],
                         codes(read_policy({"classesOfService": {
                             "expedite": {"wipLimit": True}}})[1]))


class TheConfig(unittest.TestCase):
    def test_load_config_carries_the_policy_and_its_issues(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"classesOfService": {
                "expedite": {"wipLimit": 2}, "fixed-date": {"leadDays": "x"}}}))
        self.assertEqual((2, 14), (cfg["classesOfService"]["expedite"]["wipLimit"],
                                   cfg["classesOfService"]["fixed-date"]["leadDays"]))
        self.assertEqual(["sp-service-malformed"], codes(cfg["serviceIssues"]))

    def test_an_absent_config_reads_the_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(tmp)
        self.assertEqual((POLICY, []), (cfg["classesOfService"], cfg["serviceIssues"]))

    def test_the_branch_store_replaces_the_repository_value(self):
        from quenching.specs import backends as backends_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"classesOfService": {"expedite": {"wipLimit": 5}}},
                              backend="git")
            with mock.patch.object(backends_mod, "branch_config", return_value={
                    "classesOfService": {"expedite": {"wipLimit": 0}}}):
                cfg = load_config(root)
        self.assertEqual(0, cfg["classesOfService"]["expedite"]["wipLimit"])

    def test_the_key_is_registered(self):
        from quenching.config.schema import REGISTRY
        self.assertIn("specs.classesOfService", REGISTRY)


class TheDue(unittest.TestCase):
    def test_the_declared_due_wins_over_the_milestone(self):
        self.assertEqual({"due": "2026-12-01", "dueVia": "declared", "dueMilestone": None,
                          "dueReason": None},
                         effective_due(info({"due": "2026-12-01", "milestone": "r1"}), CFG))

    def test_the_milestone_due_stands_in(self):
        self.assertEqual({"due": "2026-12-15", "dueVia": "milestone", "dueMilestone": "r1",
                          "dueReason": "direct"},
                         effective_due(info({"milestone": "r1", "due": "soon"}), CFG))

    def test_nothing_gives_no_due(self):
        self.assertEqual(None, effective_due(info({"milestone": "ghost"}), CFG)["due"])

    def test_the_state_on_a_day(self):
        self.assertEqual(("late", -1), due_state("2026-11-28", TODAY, 14))
        self.assertEqual(("near", 0), due_state(TODAY, TODAY, 14))
        self.assertEqual(("near", 14), due_state("2026-12-13", TODAY, 14))
        self.assertEqual(("open", 15), due_state("2026-12-14", TODAY, 14))
        self.assertEqual((None, None), due_state(None, TODAY, 14))


class TheDirection(unittest.TestCase):
    """The order of the milestones in the queue."""

    def order(self, milestones: list[dict], specs: dict[str, dict], scope=None) -> list[str]:
        infos = [{**info(fm), "id": key} for key, fm in specs.items()]
        cfg = {"milestones": milestones, "classesOfService": POLICY}
        return [i["id"] for _, i, _ in order_front(infos, cfg, TODAY, scope)]

    def test_the_milestone_order_beats_wsjf_and_the_first_one_served_counts(self):
        ms = [{"id": "a", "order": 2}, {"id": "b", "order": 1}]
        self.assertEqual(["both", "in-b", "in-a", "none"], self.order(ms, {
            "none": {"costOfDelay": COD},
            "in-a": {"milestone": "a", "costOfDelay": COD},
            "in-b": {"milestone": "b"},
            "both": {"milestones": ["a", "b"], "costOfDelay": COD}}))

    def test_ordered_first_then_the_date_then_the_id_and_a_tie_goes_by_date(self):
        ms = [{"id": "undated"}, {"id": "late", "due": "2027-03-01"},
              {"id": "soon", "due": "2027-01-01"}, {"id": "tied-late", "order": 1,
                                                     "due": "2027-02-01"},
              {"id": "tied-soon", "order": 1, "due": "2027-01-01"},
              {"id": "done", "order": 1, "delivered": "2026-11-01"}]
        specs = {m["id"]: {"milestone": m["id"]} for m in ms}
        self.assertEqual(["tied-soon", "tied-late", "soon", "late", "undated", "done"],
                         self.order(ms, specs))

    def test_a_dependency_takes_the_place_and_says_through_whom(self):
        ms = [{"id": "a", "order": 2}, {"id": "b", "order": 1, "motive": "regulatory\nrule"}]
        specs = {"1": {"milestones": ["b"], "dependsOn": ["2"]}, "2": {},
                 "3": {"milestones": ["a"], "costOfDelay": COD}}
        docs = {k: {**info(fm), "id": k, "phase": "plans", "stage": "captured", "tasks": [],
                    "sections": {}} for k, fm in specs.items()}
        cfg = {"milestones": ms, "classesOfService": POLICY}
        scope = ScopeIndex(docs, cfg)
        self.assertEqual(["1", "2", "3"], self.order(ms, specs, scope))
        reason = rank_reason(spec_service(docs["2"], cfg, TODAY, scope), POLICY)
        self.assertTrue(reason.startswith(
            "milestone b (#1: regulatory rule) through dependency of 1; standard"), reason)

    def test_without_milestones_the_queue_is_by_wsjf_level_date_and_id(self):
        specs = {"b": {}, "a": {}, "high": {"costOfDelay": COD}, "level": {"priority": {"level": 1}}}
        self.assertEqual(["high", "level", "a", "b"], self.order([], specs))


class TheCostOfDelay(unittest.TestCase):
    def test_the_three_components_and_their_sum(self):
        self.assertEqual({"business": 8, "time": 5, "risk": 3, "costOfDelay": 16,
                          "missing": []},
                         cost_of_delay({"business": "8", "time": "5", "risk": "3"}))

    def test_a_missing_or_off_scale_component_leaves_no_sum(self):
        cod = cost_of_delay({"business": "8", "time": "4"})
        self.assertEqual((None, ["time", "risk"]), (cod["costOfDelay"], cod["missing"]))
        self.assertEqual(["business", "time", "risk"], cost_of_delay(None)["missing"])

    def test_the_job_size_reads_size_then_complexity_then_the_default(self):
        self.assertEqual({"size": "m", "jobSize": 3, "jobSizeVia": "size"},
                         job_size({"costOfDelay": {"size": "m"},
                                   "priority": {"complexity": "xhigh"}}))
        self.assertEqual({"size": None, "jobSize": 2, "jobSizeVia": "complexity"},
                         job_size({"priority": {"complexity": "low"}}))
        self.assertEqual({"size": None, "jobSize": 5, "jobSizeVia": "default"}, job_size({}))

    def test_the_service_carries_every_component(self):
        svc = spec_service(info({"classOfService": "fixed-date", "milestone": "r1",
                                 "costOfDelay": {"business": "8", "time": "13", "risk": "5",
                                                 "size": "s"}}), CFG, TODAY)
        self.assertEqual({"classOfService": "fixed-date", "classVia": "declared",
                          "due": "2026-12-15", "dueVia": "milestone", "dueMilestone": "r1",
                          "dueReason": "direct", "dueState": "open", "daysToDue": 16, "business": 8, "time": 13,
                          "risk": 5, "costOfDelay": 26, "size": "s", "jobSize": 2,
                          "jobSizeVia": "size", "wsjf": 13.0, "missing": [], "ageDays": 28,
                          "direction": {"milestone": "r1", "position": 2, "order": None,
                                        "due": "2026-12-15", "motive": None, "via": "direct",
                                        "because": ""}},
                         svc)

    def test_an_undeclared_class_reads_standard_by_default(self):
        svc = spec_service(info({"classOfService": "urgent"}), CFG, TODAY)
        self.assertEqual(("standard", "default", None),
                         (svc["classOfService"], svc["classVia"], svc["wsjf"]))


def svc(fm: dict, date: str = "2026-11-01") -> dict:
    return spec_service(info(fm, date), CFG, TODAY)


COD = {"business": "8", "time": "5", "risk": "3"}


def human(total: int, via: str = "human") -> dict:
    return {"decide": total, "review": 0, "act": 0, "via": via, "by": "ana", "why": "x",
            "date": "2026-11-20"}


class TheAttention(unittest.TestCase):
    COD = {"business": "8", "time": "8", "risk": "8"}

    def spec(self, ident: str, fm: dict) -> dict:
        return {**info({"costOfDelay": self.COD, **fm}), "id": ident}

    def ids(self, infos: list[dict], **kwargs) -> list[str]:
        return [i["id"] for _, i, _ in order_front(infos, CFG, TODAY, **kwargs)]

    def test_the_scale_and_the_precedence(self):
        sizes = [job_size({"humanEffort": human(m)})["jobSize"] for m in (0, 5, 15, 30, 60, 120)]
        self.assertEqual([1, 1, 2, 3, 5, 8], sizes)
        fm = {"priority": {"complexity": "xhigh"}, "humanEffort": human(15)}
        self.assertEqual("attention", job_size(fm)["jobSizeVia"])
        self.assertEqual("size", job_size({**fm, "costOfDelay": {"size": "xl"}})["jobSizeVia"])
        self.assertEqual("complexity", job_size(fm, attention=False)["jobSizeVia"])
        partial = {"humanEffort": {"decide": 5, "via": "human"}}
        self.assertEqual("default", job_size(partial)["jobSizeVia"])

    def test_less_attention_first_then_less_agent_time(self):
        def agent(minutes):
            return {"minutes": minutes, "via": "agent", "by": "agent", "why": "#1",
                    "date": "2026-11-20"}
        infos = [self.spec("1", {"humanEffort": human(60)}),
                 self.spec("2", {"humanEffort": human(5), "agentEffort": agent(90)}),
                 self.spec("3", {"humanEffort": human(5), "agentEffort": agent(20)})]
        self.assertEqual(["3", "2", "1"], self.ids(infos))

    def test_agent_time_alone_changes_nothing_and_asks_no_history(self):
        asked = []
        infos = [self.spec(str(n), {"agentEffort": {"minutes": 100 - n, "via": "human"}})
                 for n in (1, 2, 3)]
        plain = [self.spec(str(n), {}) for n in (1, 2, 3)]
        def history(i):
            return asked.append(i) or {"minutes": 1}
        self.assertEqual(self.ids(plain), self.ids(infos, history=history))
        self.assertEqual([], asked)
        key = order_front(infos, CFG, TODAY)[0][0]
        self.assertEqual(5, len(rank_group(key)))
        self.assertNotIn("agentMinutes", order_front(infos, CFG, TODAY)[0][2])

    def test_the_history_breaks_the_tie_and_the_reason_names_it(self):
        infos = [self.spec(n, {"humanEffort": human(5)}) for n in ("1", "2")]
        def history(i):
            return {"minutes": {"1": 50, "2": 7}[i["id"]], "method": "median"}
        key, first, service = order_front(infos, CFG, TODAY, history=history)[0]
        self.assertEqual("2", first["id"])
        self.assertEqual(7, rank_group(key)[-1])
        reason = rank_reason(service, POLICY)
        self.assertIn("24/1 (attention); attention 5 min (human), agent 7 min "
                      "(history, method median)", reason)


class TheOrder(unittest.TestCase):
    def test_the_tiers(self):
        self.assertEqual(0, tier_of(svc({"classOfService": "expedite"}), POLICY))
        self.assertEqual(1, tier_of(svc({"classOfService": "fixed-date", "due": "2026-12-01"}),
                                    POLICY))
        self.assertEqual(1, tier_of(svc({"classOfService": "fixed-date", "milestone": "r0"}),
                                    POLICY))
        self.assertEqual(3, tier_of(svc({"classOfService": "fixed-date", "due": "2027-01-30"}),
                                    POLICY))
        self.assertEqual(3, tier_of(svc({"classOfService": "fixed-date"}), POLICY))
        self.assertEqual(3, tier_of(svc({}), POLICY))
        self.assertEqual(2, tier_of(svc({"milestone": "r1"}), POLICY))
        self.assertEqual(4, tier_of(svc({"classOfService": "intangible", "milestone": "r1"}),
                                    POLICY))
        self.assertEqual(3, tier_of(svc({"classOfService": "intangible"}, "2026-06-01"),
                                    POLICY))
        self.assertEqual(2, tier_of(svc({"classOfService": "intangible", "milestone": "r1"},
                                        "2026-06-01"), POLICY))

    def test_the_order_class_first_then_due_then_wsjf_then_level(self):
        rows = {
            "intangible": ({"classOfService": "intangible", "costOfDelay": COD}, None),
            "std-low": ({"costOfDelay": {**COD, "business": "1"}}, None),
            "std-high": ({"costOfDelay": COD}, None),
            "std-none-l1": ({}, {"level": "1"}),
            "std-none-l2": ({}, {"level": "2"}),
            "fixed-late": ({"classOfService": "fixed-date", "due": "2026-11-20"}, None),
            "fixed-near": ({"classOfService": "fixed-date", "due": "2026-12-05"}, None),
            "expedite": ({"classOfService": "expedite"}, None),
        }
        order = sorted(rows, key=lambda k: rank_key(svc(rows[k][0]), POLICY, rows[k][1],
                                                    "2026-11-01", k))
        self.assertEqual(["expedite", "fixed-late", "fixed-near", "std-high", "std-low",
                          "std-none-l1", "std-none-l2", "intangible"], order)

    def test_the_reason_names_the_rule_and_the_numbers(self):
        self.assertEqual("fixed-date due 2026-12-05 (in 6d), inside the 14d lead",
                         rank_reason(svc({"classOfService": "fixed-date",
                                          "due": "2026-12-05"}), POLICY))
        self.assertEqual("standard; WSJF 3.2 = 16/5 (default)",
                         rank_reason(svc({"costOfDelay": COD}), POLICY))
        self.assertEqual("expedite, due 2026-11-28 (1d late); no cost of delay — business, "
                         "time, risk missing",
                         rank_reason(svc({"classOfService": "expedite",
                                          "due": "2026-11-28"}), POLICY))
        self.assertIn("via milestone r1", rank_reason(svc({"classOfService": "fixed-date",
                                                           "milestone": "r1"}), POLICY))
        self.assertTrue(rank_reason(svc({"classOfService": "intangible"}, "2026-06-01"),
                                    POLICY).startswith("intangible aged 181d"))


DOC = ("---\ntitle: Plan\ndate: 2026-11-01\nteam: core\n---\n\n# Plan\n\n## Problem\n\nP.\n")


class TheRecord(unittest.TestCase):
    """`costOfDelay` is a declared record: `cq specs record` writes, merges and refuses off the
    scale, and the write is a `record` event."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = write_repo(self.tmp.name, {})
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", DOC)
        patcher = mock.patch.object(fields_mod, "open_backend",
                                    return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, *pairs) -> tuple[int, dict]:
        code, raw = run_verb(fields_mod.cmd_record, self.root, as_json=True, spec="1",
                             name="costOfDelay", set=list(pairs), supersede=None)
        return code, json.loads(raw)

    def test_the_record_writes_and_merges(self):
        before = self.backend.docs[1][1]
        self.assertEqual(0, self.record("business=8", "time=5")[0])
        [(kind, names, _)] = activity.diff_events(before, self.backend.docs[1][1],
                                                  "plans", "plans")
        self.assertEqual(("record", ["costOfDelay"]), (kind, names))
        code, obj = self.record("risk=3", "size=m")
        self.assertEqual((0, {"business": "8", "time": "5", "risk": "3", "size": "m"}),
                         (code, obj["value"]))
        fm = self.backend.read_spec(1)[0]["frontmatter"]
        self.assertEqual(16, spec_service({"frontmatter": fm, "date": "2026-11-01"}, CFG,
                                          TODAY)["costOfDelay"])

    def test_a_value_off_the_scale_refuses(self):
        for pair in ("business=4", "time=hours", "size=xxl"):
            with self.subTest(pair=pair):
                code, obj = self.record(pair)
                self.assertEqual((2, "sp-invalid-record-value"), (code, obj["code"]))
        self.assertNotIn("costOfDelay", self.backend.read_spec(1)[0]["frontmatter"])


DIRECTORY = {"milestones": [R1, R0, {"id": "r2", "due": "2026-12-05"}]}


class Fixture(unittest.TestCase):
    """A memory store holding spec 1, a repository declaring two milestones, and today pinned
    to 2026-11-29."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = write_repo(self.tmp.name, DIRECTORY)
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", DOC)
        for target, value in self.patches():
            patcher = mock.patch.object(*target, **value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def patches(self):
        yield (service_mod, "open_backend"), {"return_value": (self.backend, None)}
        yield (fields_mod, "open_backend"), {"return_value": (self.backend, None)}
        yield (read_mod, "open_backend"), {"return_value": (self.backend, None)}
        yield (doctor_mod, "open_backend"), {"return_value": (self.backend, None)}
        yield (iterations_mod, "today"), {"return_value": TODAY}

    def run_field(self, field: str, value=None, spec="1", **flags) -> tuple[int, dict]:
        code, raw = run_verb(service_mod.cmd_service_field, self.root, as_json=True,
                             field=field, spec=spec, value=value, **{"clear": False, **flags})
        return code, json.loads(raw)

    def fm(self, spec=1) -> dict:
        return self.backend.read_spec(spec)[0]["frontmatter"]


class TheSetters(Fixture):
    def test_each_field_writes_reads_and_clears(self):
        self.assertEqual(0, self.run_field("service", "Expedite")[0])
        self.assertEqual(0, self.run_field("due", "2026-12-24")[0])
        self.assertEqual(("expedite", "2026-12-24"),
                         (self.fm()["classOfService"], self.fm()["due"]))
        code, obj = self.run_field("due")
        self.assertEqual((0, "2026-12-24", "declared", 25),
                         (code, obj["due"], obj["service"]["dueVia"],
                          obj["service"]["daysToDue"]))
        code, obj = self.run_field("service", clear=True)
        self.assertEqual((0, "expedite"), (code, obj["previous"]))
        self.assertNotIn("classOfService", self.fm())

    def test_a_read_names_the_effective_due_and_the_default_class(self):
        self.backend.create_spec("plans", DOC.replace("team: core", "milestone: r1"))
        _, text = run_verb(service_mod.cmd_service_field, self.root, field="due", spec="2",
                           value=None, clear=False)
        self.assertIn("due: (none declared; effective 2026-12-15 via milestone r1)", text)
        _, text = run_verb(service_mod.cmd_service_field, self.root, field="service", spec="2",
                           value=None, clear=False)
        self.assertIn("classOfService: (none; reads standard)", text)

    def test_a_bad_value_refuses(self):
        for field, value, code in (("service", "urgent", "sp-unknown-class"),
                                   ("due", "2026-02-30", "sp-bad-due"),
                                   ("due", "next week", "sp-bad-due")):
            with self.subTest(value=value):
                exit_code, obj = self.run_field(field, value)
                self.assertEqual((2, code), (exit_code, obj["code"]))
        self.assertFalse({"classOfService", "due"} & set(self.fm()))

    def test_fixed_date_without_a_due_writes_with_a_warning(self):
        code, obj = self.run_field("service", "fixed-date")
        self.assertEqual((0, True), (code, obj["dueMissing"]))
        self.run_field("due", "2026-12-01")
        self.assertNotIn("dueMissing", self.run_field("service", "fixed-date")[1])

    def test_expect_writes_only_over_the_declared_date_that_was_seen(self):
        self.assertEqual(0, self.run_field("due", "2026-12-01", expect="")[0])
        code, obj = self.run_field("due", "2026-12-24", expect="")
        self.assertEqual((2, "sp-due-changed", "2026-12-01"), (code, obj["code"], obj["current"]))
        self.assertEqual(2, self.run_field("due", clear=True, expect="2026-11-30")[0])
        self.assertEqual("2026-12-01", self.fm()["due"])
        self.assertEqual(0, self.run_field("due", "2026-12-24", expect="2026-12-01")[0])
        self.assertEqual("2026-12-24", self.fm()["due"])

    def test_value_and_clear_together_refuse(self):
        self.assertEqual("sp-scope-conflict",
                         self.run_field("due", "2026-12-01", clear=True)[1]["code"])

    def test_each_write_is_a_field_event(self):
        for field, value, key in (("service", "expedite", "classOfService"),
                                  ("due", "2026-12-01", "due")):
            with self.subTest(field=field):
                before = self.backend.docs[1][1]
                self.run_field(field, value)
                [(kind, names, scope)] = activity.diff_events(before, self.backend.docs[1][1],
                                                              "plans", "plans")
                self.assertEqual(("field", [key]), (kind, names))

    def test_the_verbs_are_published_as_writes(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual({"write"}, {CATALOG[f"specs_{f}"].cls for f in ("service", "due")})


def _with(doc: str, line: str) -> str:
    head, rest = doc.split("\n---\n", 1)
    return f"{head}\n{line}\n---\n{rest}"


class FiveSpecs(Fixture):
    """1 standard with no cost of delay; 2 standard WSJF 16/3 (team core, milestone r1 but its
    own due 2027-03-01); 3 fixed-date via milestone r2, due in 6 days (team docs); 4 expedite; 5 intangible."""

    def setUp(self):
        super().setUp()
        b = self.backend
        b.create_spec("plans", _with(DOC, "milestone: r1\ndue: 2027-03-01\n"
                                          "costOfDelay: {business: 8, time: 5, risk: 3, "
                                          "size: m}"))
        b.create_spec("plans", _with(DOC.replace("team: core", "team: docs"),
                                     "classOfService: fixed-date\nmilestone: r2"))
        b.create_spec("plans", _with(DOC, "classOfService: expedite"))
        b.create_spec("plans", _with(DOC, "classOfService: intangible"))

    def rank(self, **flags) -> tuple[int, dict]:
        args = {"team": None, "area": None, "owner": None, "assignee": None,
                "milestone": None, "service": None, **flags}
        code, raw = run_verb(service_mod.cmd_rank, self.root, as_json=True, **args)
        return code, json.loads(raw)


class TheRank(FiveSpecs):
    def test_the_order_is_class_first(self):
        code, obj = self.rank()
        self.assertEqual((0, 5, TODAY), (code, obj["count"], obj["day"]))
        self.assertEqual([4, 3, 2, 1, 5], [r["id"] for r in obj["specs"]])
        self.assertEqual([0, 1, 2, 3, 4], [r["tier"] for r in obj["specs"]])
        self.assertEqual([1, 2, 3, 4, 5], [r["rank"] for r in obj["specs"]])

    def test_each_row_explains_its_place(self):
        rows = {r["id"]: r for r in self.rank()[1]["specs"]}
        self.assertEqual("fixed-date due 2026-12-05 (in 6d) via milestone r2, inside the 14d "
                         "lead", rows[3]["reason"])
        self.assertEqual(("2026-12-05", "milestone"), (rows[3]["due"], rows[3]["dueVia"]))
        self.assertEqual(("2027-03-01", "declared", 5.33, 16, 3, "size"),
                         (rows[2]["due"], rows[2]["dueVia"], rows[2]["service"]["wsjf"],
                          rows[2]["service"]["costOfDelay"], rows[2]["service"]["jobSize"],
                          rows[2]["service"]["jobSizeVia"]))
        self.assertEqual("milestone r1 (#3); standard; WSJF 5.33 = 16/3 (size)",
                         rows[2]["reason"])

    def test_a_far_fixed_date_waits_in_its_milestone(self):
        with mock.patch.object(iterations_mod, "today", return_value="2026-11-01"):
            ids = [r["id"] for r in self.rank()[1]["specs"]]
        self.assertEqual([4, 3, 2, 1, 5], ids)

    def test_the_filters_narrow(self):
        self.assertEqual([3], [r["id"] for r in self.rank(team="docs")[1]["specs"]])
        self.assertEqual([2], [r["id"] for r in self.rank(milestone="r1")[1]["specs"]])
        self.assertEqual([4], [r["id"] for r in self.rank(service="expedite")[1]["specs"]])
        code, obj = self.rank(service="urgent")
        self.assertEqual((2, "sp-unknown-class"), (code, obj["code"]))

    def test_each_row_carries_the_group_a_level_move_holds_in(self):
        rows = {r["id"]: r for r in self.rank()[1]["specs"]}
        self.assertEqual([1, "2026-12-05"], rows[3]["group"][:2])
        self.assertEqual([2, "", [1, 0, "2026-12-15", "r1"], 0, -5.33], rows[2]["group"])

    def test_the_limit_keeps_the_top_rows_and_the_total(self):
        code, obj = self.rank(limit=2)
        self.assertEqual((0, 5, 2), (code, obj["count"], obj["returned"]))
        self.assertEqual([4, 3], [r["id"] for r in obj["specs"]])
        self.assertNotIn("returned", self.rank()[1])
        code, obj = self.rank(limit=0)
        self.assertEqual((2, "sp-bad-limit"), (code, obj["code"]))

    def test_the_text_names_the_tier_and_the_reason(self):
        _, text = run_verb(service_mod.cmd_rank, self.root, team=None, area=None, owner=None,
                           assignee=None, milestone=None, service=None)
        self.assertIn("1. 4        [expedite] Plan", text)
        self.assertIn("standard; no cost of delay — business, time, risk missing", text)

    def test_the_contract_validates_rank_list_and_status(self):
        payload = self.rank(contract="management/v1")[1]
        self.assertEqual(("rankList", []), (payload["kind"], contract.validate(payload)))
        args = {"phase": None, "lean": False, "full": True, "limit": None, "offset": None,
                "contract": "management/v1", "team": None, "area": None, "owner": None,
                "assignee": None, "milestone": None}
        code, raw = run_verb(read_mod.cmd_list, self.root, as_json=True, **args)
        listing = json.loads(raw)
        self.assertEqual((0, []), (code, contract.validate(listing, "specList")))
        self.assertEqual([("standard", None, None), ("standard", "2027-03-01", "declared"),
                          ("fixed-date", "2026-12-05", "milestone")],
                         [(r["classOfService"], r["due"], r["dueVia"])
                          for r in listing["specs"][:3]])
        code, raw = run_verb(read_mod.cmd_status, self.root, as_json=True, spec="3", epic=None,
                             no_fetch=False, contract="management/v1")
        status = json.loads(raw)
        self.assertEqual((0, []), (code, contract.validate(status, "specStatus")))
        self.assertEqual(("fixed-date", "near", 6),
                         (status["service"]["classOfService"], status["service"]["dueState"],
                          status["service"]["daysToDue"]))

    def test_status_prints_the_service_line(self):
        _, text = run_verb(read_mod.cmd_status, self.root, spec="2", epic=None, no_fetch=False)
        self.assertIn("service: standard · due 2027-03-01 (declared, open) · WSJF 5.33 = 16/3 "
                      "(size)", text)
        _, text = run_verb(read_mod.cmd_status, self.root, spec="1", epic=None, no_fetch=False)
        self.assertNotIn("service:", text)

    def test_the_verb_is_a_published_read_with_the_filters(self):
        from quenching.mcp.catalog import CATALOG
        self.assertEqual("read", CATALOG["specs_rank"].cls)


class OneReading(Fixture):
    """Spec 1 with recorded attention and no fixed agent time, and a history to estimate from."""

    def setUp(self):
        super().setUp()
        for n in range(12):
            self.backend.create_spec("archive", _with(
                DOC, f"outcome: done\nagentTime: {{total: {20 + n}}}\n"
                     f"reviewed: {{date: 2026-11-{n + 1:02}}}"))
        patcher = mock.patch.object(effort_cmd, "open_backend", return_value=(self.backend, None))
        patcher.start()
        self.addCleanup(patcher.stop)
        info = self.backend.read_spec(1)[0]
        self.backend.write_spec(info, _with(
            info["text"], "humanEffort: {decide: 5, review: 0, act: 0, via: human}\n"
                          "costOfDelay: {business: 8, time: 8, risk: 8}"))

    def test_rank_status_list_and_the_setter_say_the_same_agent_time(self):
        _, raw = run_verb(service_mod.cmd_rank, self.root, as_json=True, team=None, area=None,
                          owner=None, assignee=None, milestone=None, service=None, limit=None)
        ranked = json.loads(raw)["specs"][0]["service"]["agentMinutes"]
        self.assertIsNotNone(ranked)
        _, raw = run_verb(read_mod.cmd_status, self.root, as_json=True, spec="1", epic=None,
                          no_fetch=False)
        status = json.loads(raw)["service"]["agentMinutes"]
        _, raw = run_verb(read_mod.cmd_list, self.root, as_json=True, phase="plans", lean=False,
                          full=True, limit=None, offset=None, team=None, area=None,
                          owner=None, assignee=None, milestone=None)
        listed = json.loads(raw)["specs"][0]["agentMinutes"]
        shown = self.run_field("service")[1]["service"]["agentMinutes"]
        self.assertEqual([ranked] * 3, [status, listed, shown])

    def status_of_one(self, as_json: bool) -> str:
        return run_verb(read_mod.cmd_status, self.root, as_json=as_json, spec="1", epic=None,
                        no_fetch=False)[1]

    def test_the_effort_block_of_status_agrees_with_its_service_and_with_effort(self):
        said = json.loads(self.status_of_one(True))
        args = dict(spec="1", agent=None, decide=None, review=None, act=None, clear=False,
                    only=None, why=None, by=None)
        shown = json.loads(run_verb(effort_cmd.cmd_effort, self.root, as_json=True, **args)[1])
        self.assertIsNotNone(said["service"]["agentMinutes"])
        self.assertEqual([said["service"]["agentMinutes"]] * 2,
                         [said["effort"]["agent"]["minutes"], shown["effort"]["agent"]["minutes"]])
        self.assertNotIn("agent no basis", self.status_of_one(False))

    def test_status_reads_no_history_without_recorded_attention(self):
        info = self.backend.read_spec(1)[0]
        self.backend.write_spec(info, info["text"].replace("humanEffort:", "heldBack:"))
        with mock.patch.object(effort_cmd, "agent_history") as history:
            self.status_of_one(True)
        history.assert_not_called()


class TheDoctor(FiveSpecs):
    def findings(self, prefix=("sp-due-", "sp-expedite-", "sp-fixed-date-",
                               "sp-service-")) -> list[dict]:
        code, raw = run_verb(doctor_mod.cmd_doctor, self.root, as_json=True)
        self.assertEqual(0, code)
        return [f for f in json.loads(raw)["findings"] if f["code"].startswith(prefix)]

    def test_only_the_fixed_date_inside_its_lead_is_flagged(self):
        self.assertEqual([("sp-due-near", "3")],
                         [(f["code"], f["path"]) for f in self.findings()])

    def test_expedite_over_the_limit_late_near_and_undated(self):
        b = self.backend
        b.create_spec("plans", _with(DOC, "classOfService: expedite\ndue: 2026-11-20"))
        b.create_spec("plans", _with(DOC, "classOfService: fixed-date"))
        found = {f["code"]: f for f in self.findings()}
        self.assertEqual({"sp-expedite-wip-exceeded", "sp-due-late", "sp-due-near",
                          "sp-fixed-date-no-due"}, set(found))
        self.assertEqual(([4, 6], 1), (found["sp-expedite-wip-exceeded"]["specs"],
                                       found["sp-expedite-wip-exceeded"]["limit"]))
        self.assertEqual(("6", "2026-11-20"), (found["sp-due-late"]["path"],
                                               found["sp-due-late"]["due"]))
        self.assertIn("via milestone r2", found["sp-due-near"]["message"])
        self.assertEqual("7", found["sp-fixed-date-no-due"]["path"])
        self.assertEqual({"warn"}, {f["severity"] for f in found.values()})

    def test_the_policy_moves_the_thresholds_and_a_bad_one_is_reported(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"specs": {**DIRECTORY, "classesOfService": {
                "fixed-date": {"leadDays": 3}, "expedite": {"wipLimit": "two"}}}}, fh)
        self.assertEqual(["sp-service-malformed"], [f["code"] for f in self.findings()])

    def test_config_shows_the_policy(self):
        _, text = run_verb(doctor_mod.cmd_config, self.root)
        self.assertIn("classesOfService: expedite wipLimit 1, fixed-date leadDays 14, "
                      "intangible promoteAfterDays 90", text)


if __name__ == "__main__":
    unittest.main()
