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
from quenching.specs.commands import fields as fields_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config
from quenching.specs.service import (POLICY, cost_of_delay, due_state, effective_due,
                                     job_size, rank_key, rank_reason, read_policy,
                                     spec_service, tier_of)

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


CFG = {"milestones": [R1, R0], "iterations": [], "classesOfService": POLICY}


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
        from quenching.specs.backends import git as git_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"classesOfService": {"expedite": {"wipLimit": 5}}},
                              backend="git")
            with mock.patch.object(git_mod, "branch_config", return_value={
                    "classesOfService": {"expedite": {"wipLimit": 0}}}):
                cfg = load_config(root)
        self.assertEqual(0, cfg["classesOfService"]["expedite"]["wipLimit"])

    def test_the_key_is_registered(self):
        from quenching.config.schema import REGISTRY
        self.assertIn("specs.classesOfService", REGISTRY)


class TheDue(unittest.TestCase):
    def test_the_declared_due_wins_over_the_milestone(self):
        self.assertEqual({"due": "2026-12-01", "dueVia": "declared", "dueMilestone": None},
                         effective_due(info({"due": "2026-12-01", "milestone": "r1"}), CFG))

    def test_the_milestone_due_stands_in(self):
        self.assertEqual({"due": "2026-12-15", "dueVia": "milestone", "dueMilestone": "r1"},
                         effective_due(info({"milestone": "r1", "due": "soon"}), CFG))

    def test_nothing_gives_no_due(self):
        self.assertEqual(None, effective_due(info({"milestone": "ghost"}), CFG)["due"])

    def test_the_state_on_a_day(self):
        self.assertEqual(("late", -1), due_state("2026-11-28", TODAY, 14))
        self.assertEqual(("near", 0), due_state(TODAY, TODAY, 14))
        self.assertEqual(("near", 14), due_state("2026-12-13", TODAY, 14))
        self.assertEqual(("open", 15), due_state("2026-12-14", TODAY, 14))
        self.assertEqual((None, None), due_state(None, TODAY, 14))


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
                          "dueState": "open", "daysToDue": 16, "business": 8, "time": 13,
                          "risk": 5, "costOfDelay": 26, "size": "s", "jobSize": 2,
                          "jobSizeVia": "size", "wsjf": 13.0, "missing": [], "ageDays": 28},
                         svc)

    def test_an_undeclared_class_reads_standard_by_default(self):
        svc = spec_service(info({"classOfService": "urgent"}), CFG, TODAY)
        self.assertEqual(("standard", "default", None),
                         (svc["classOfService"], svc["classVia"], svc["wsjf"]))


def svc(fm: dict, date: str = "2026-11-01") -> dict:
    return spec_service(info(fm, date), CFG, TODAY)


COD = {"business": "8", "time": "5", "risk": "3"}


class TheOrder(unittest.TestCase):
    def test_the_tiers(self):
        self.assertEqual(0, tier_of(svc({"classOfService": "expedite"}), POLICY))
        self.assertEqual(1, tier_of(svc({"classOfService": "fixed-date", "due": "2026-12-01"}),
                                    POLICY))
        self.assertEqual(1, tier_of(svc({"classOfService": "fixed-date", "milestone": "r0"}),
                                    POLICY))
        self.assertEqual(2, tier_of(svc({"classOfService": "fixed-date", "due": "2027-01-30"}),
                                    POLICY))
        self.assertEqual(2, tier_of(svc({"classOfService": "fixed-date"}), POLICY))
        self.assertEqual(2, tier_of(svc({}), POLICY))
        self.assertEqual(3, tier_of(svc({"classOfService": "intangible"}), POLICY))
        self.assertEqual(2, tier_of(svc({"classOfService": "intangible"}, "2026-06-01"),
                                    POLICY))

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


if __name__ == "__main__":
    unittest.main()
