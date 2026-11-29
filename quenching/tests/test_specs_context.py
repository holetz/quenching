"""The chat context (spec 757): the budget and its cut, the summaries, and the `context` verb."""

import json
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import context as ctx_mod


def _big(n: int) -> dict:
    rows = [{"rank": i, "id": i, "title": f"spec number {i} " * 4} for i in range(1, n + 1)]
    return {"ok": True, "demand": ctx_mod.listed(rows),
            "activity": {"count": n, "recent": [{"at": "2026-11-29T00:00:00Z", "spec": i,
                                                 "kind": "create", "actor": None}
                                                for i in range(n)]},
            "teams": ctx_mod.listed([{"id": "core", "name": "Core"}])}


class TheBudget(unittest.TestCase):
    def test_tokens_are_the_compact_json_chars_over_four_rounded_up(self):
        self.assertEqual(4, ctx_mod.tokens_of({"a": 1, "b": 2}))  # {"a":1,"b":2}: 13 chars

    def test_the_budget_is_clamped_to_its_range(self):
        self.assertEqual(ctx_mod.DEFAULT_BUDGET, ctx_mod.clamp_budget(None))
        self.assertEqual(800, ctx_mod.clamp_budget(800))
        for bad in (10, 10 ** 6, "800", True):
            self.assertIsNone(ctx_mod.clamp_budget(bad), bad)

    def test_a_payload_inside_the_budget_is_left_whole(self):
        out = ctx_mod.fit(_big(3), 2000)
        self.assertEqual([], out["budget"]["truncated"])
        self.assertEqual(3, len(out["demand"]["items"]))
        self.assertEqual(ctx_mod.tokens_of(out), out["budget"]["used"])

    def test_the_cut_takes_the_tails_in_order_and_marks_each_section(self):
        payload = _big(40)
        out = ctx_mod.fit(payload, 600)
        self.assertLessEqual(ctx_mod.tokens_of(out), 600)
        self.assertEqual(ctx_mod.tokens_of(out), out["budget"]["used"])
        cuts = {c["section"]: c for c in out["budget"]["truncated"]}
        self.assertEqual({"section": "activity.recent", "kept": 0, "dropped": 40},
                         cuts["activity.recent"])
        self.assertEqual(40, out["demand"]["count"])
        self.assertEqual(cuts["demand.items"]["kept"], len(out["demand"]["items"]))
        self.assertEqual([1, 2], [r["id"] for r in out["demand"]["items"][:2]])
        self.assertNotIn("teams.items", cuts)
        self.assertEqual(40, len(payload["demand"]["items"]))  # the input is not touched

    def test_a_head_that_cannot_fit_is_marked_over(self):
        payload = {"ok": True, "note": "x" * 4000, "demand": ctx_mod.listed([{"id": 1}])}
        out = ctx_mod.fit(payload, 500)
        self.assertTrue(out["budget"]["over"])
        self.assertEqual([], out["demand"]["items"])


class TheSummaries(unittest.TestCase):
    def test_activity_counts_by_kind_and_actor_and_keeps_the_newest(self):
        events = [{"at": f"2026-11-2{n}T00:00:00Z", "spec": n, "kind": k, "actor": a,
                   "fields": ["title"]}
                  for n, (k, a) in enumerate([("create", "ana"), ("record", None),
                                              ("field", "ana")], 1)]
        out = ctx_mod.activity_summary(events, recent=2)
        self.assertEqual((3, {"create": 1, "record": 1, "field": 1}, {"ana": 2, "—": 1}),
                         (out["count"], out["byKind"], out["byActor"]))
        self.assertEqual([3, 2], [e["spec"] for e in out["recent"]])
        self.assertNotIn("fields", out["recent"][0])

    def test_dues_keep_the_rows_at_risk_and_say_insufficient_history(self):
        block = {"status": "ok", "specs": [
            {"id": 1, "title": "a", "due": "2026-12-01", "p85": "2026-12-10",
             "probabilityByDue": 0.2, "risk": "off-track", "position": 1},
            {"id": 2, "title": "b", "due": "2027-01-01", "p85": "2026-12-10",
             "probabilityByDue": 0.99, "risk": "on-track", "position": 2}]}
        out = ctx_mod.dues_at_risk(block)
        self.assertEqual((1, [1]), (out["count"], [r["id"] for r in out["items"]]))
        self.assertNotIn("position", out["items"][0])
        self.assertEqual("insufficient-history",
                         ctx_mod.dues_at_risk({"status": "insufficient-history"})["status"])

    def test_aging_keeps_the_flagged_rows_and_expedite_counts_against_the_limit(self):
        rows = [{"id": 1, "title": "a", "ageDays": 9, "sleDays": 3, "flag": "over-sle"},
                {"id": 2, "title": "b", "ageDays": 1, "sleDays": 3, "flag": "ok"}]
        self.assertEqual([1], [r["id"] for r in ctx_mod.aging_alerts(rows, "ok")["items"]])
        services = [(1, {"classOfService": "expedite"}), (2, {"classOfService": "expedite"}),
                    (3, {"classOfService": "standard"})]
        self.assertEqual({"count": 2, "limit": 1, "over": True, "items": [1, 2]},
                         ctx_mod.expedite_wip(services, 1))

    def test_the_tool_contract_names_reads_writes_and_the_confirmation(self):
        tools = ctx_mod.CHAT_TOOLS
        self.assertEqual("propose-then-confirm", tools["confirm"])
        self.assertIn("context", tools["read"])
        self.assertIn("record", tools["write"])
        self.assertFalse(set(tools["read"]) & set(tools["write"]))


if __name__ == "__main__":
    unittest.main()
