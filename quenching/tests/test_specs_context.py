"""The chat context (spec 757): the budget and its cut, the summaries, and the `context` verb."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_forecast import FeedBackend, run_verb, write_repo
from quenching.specs import context as ctx_mod
from quenching.specs import contract
from quenching.specs import forecast as fc
from quenching.specs import iterations as iterations_mod
import _preimport

_preimport.command_modules()  # before the fixture patches `backends.open_backend`

TODAY = "2026-11-29"
ANA = {"id": "ana", "name": "Ana", "handles": {"github": "ana-gh"}, "roles": ["po"]}
BOB = {"id": "bob", "name": "Bob", "handles": {}, "roles": ["dev"]}
BODY = "A secret problem body."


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
        self.assertIn("milestone_order", tools["write"])
        # `confirm` covers every `write` verb: `effort` reads and fixes, so a chat proposes it.
        self.assertIn("effort", tools["write"])
        self.assertNotIn("effort", tools["read"])
        self.assertFalse(set(tools["read"]) & set(tools["write"]))


def doc(title: str, **fm) -> str:
    lines = [f"title: {title}", "date: 2026-10-01"] + [f"{k}: {v}" for k, v in fm.items()]
    return "---\n" + "\n".join(lines) + f"\n---\n\n# {title}\n\n## Problem\n\n{BODY}\n"


class Fixture(unittest.TestCase):
    """Twelve specs archived done over the last twelve days (team core); open: 1 `old` (core,
    owner ana, due 2026-12-01), 2 `fresh` (core, assigned to bob), 3 and 4 expedite (docs);
    feed events by ana and bob this week. A leftover `specs.iterations` and `iteration:` (spec
    2613) change nothing."""

    def setUp(self):
        from quenching.specs.commands import context as cmd_mod
        from quenching.specs.commands import forecast as fcmd
        self.cmd = cmd_mod
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = write_repo(tmp.name, {
            "people": [ANA, BOB],
            "teams": [{"id": "core", "name": "Core", "members": ["ana", "bob"]},
                      {"id": "docs", "name": "Docs", "members": []}],
            "iterations": [{"id": "s1", "team": "core", "start": "2026-11-16",
                            "end": "2026-12-06"}]})
        b = self.backend = FeedBackend()
        for n in range(12):
            day = fc.add_days(TODAY, -n)
            b.create_spec("archive", doc(f"done {n}", outcome="done", team="core",
                                         approved=f"{{date: {fc.add_days(day, -2)}, by: human}}",
                                         reviewed=f"{{date: {day}}}"))
        b.create_spec("plans", doc("old", team="core", owner="ana", due="2026-12-01",
                                   iteration="s1", approved="{date: 2026-10-20, by: human}"))
        b.create_spec("plans", doc("fresh", team="core", assignees='["bob"]', iteration="s1"))
        b.create_spec("plans", doc("hot one", team="docs", classOfService="expedite"))
        b.create_spec("plans", doc("hot two", team="docs", classOfService="expedite"))
        self.open_ids = [s["id"] for s in b.list_specs("plans")]
        b.events = [{"id": f"e{n}", "at": f"2026-11-2{n}T10:00:00Z", "kind": kind,
                     "spec": self.open_ids[0], "actor": who, "fields": ["title"]}
                    for n, (kind, who) in enumerate([("create", "ana"), ("field", "bob"),
                                                     ("record", "ana")], 7)]
        patcher = mock.patch.object(fcmd, "open_backend", return_value=(b, None))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch("quenching.specs.backends.open_backend", return_value=(b, {}))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, as_json: bool = True, **flags):
        flags = {"person": None, "budget": None, "seed": 1, "trials": 200, **flags}
        code, raw = run_verb(self.cmd.cmd_context, self.root, as_json=as_json, **flags)
        return code, (json.loads(raw) if as_json else raw)


class TheVerb(Fixture):
    def test_the_snapshot_validates_and_fits_its_budget(self):
        code, obj = self.call(contract="management/v1")
        self.assertEqual((0, "chatContext", []), (code, obj["kind"], contract.validate(obj)))
        self.assertLessEqual(obj["budget"]["used"], obj["budget"]["tokens"])
        self.assertEqual(("ana", ["po"], "Ana"),
                         (obj["actor"]["id"], obj["actor"]["roles"], obj["actor"]["name"]))
        self.assertEqual(["core", "docs"], [t["id"] for t in obj["teams"]["items"]])
        self.assertFalse({"iterations", "capacity"} & set(obj))
        self.assertEqual(4, obj["demand"]["count"])
        self.assertEqual({"count": 2, "limit": 1, "over": True,
                          "items": self.open_ids[2:]}, obj["risks"]["expedite"])
        self.assertEqual(["old"], [r["title"] for r in obj["risks"]["aging"]["items"]])
        self.assertEqual((3, {"ana": 2, "bob": 1}),
                         (obj["activity"]["count"], obj["activity"]["byActor"]))
        self.assertEqual("propose-then-confirm", obj["tools"]["confirm"])

    def test_the_snapshot_counts_what_is_new(self):
        """Spec 2794: counts only; a store that holds no notes says so instead of zero."""
        code, obj = self.call(contract="management/v1")
        self.assertEqual((0, []), (code, contract.validate(obj)))
        self.assertEqual({"unplaced": 3, "unread": None, "open": None}, obj["news"])
        notes = [json.dumps({"id": f"n{n}", "at": "2026-11-28T00:00:00Z", "author": "bob",
                             "agent": True, "subject": s, "refs": [], "text": "secret text",
                             "replyTo": None, "target": {"kind": "spec", "id": 1}})
                 for n, s in enumerate(("question", "risk"))]
        reads = [json.dumps({"id": "r", "note": "n1", "reader": "ana"})]
        type(self.backend).read_log = lambda _, kind: ["\n".join(notes if kind == "notes"
                                                                  else reads)]
        self.addCleanup(delattr, type(self.backend), "read_log")
        own = {**json.loads(notes[1]), "id": "n2", "author": "ana", "agent": False}
        notes.append(json.dumps(own))            # the reader's own word is no news
        obj = self.call()[1]
        self.assertEqual({"unplaced": 3, "unread": 1, "open": 1}, obj["news"])
        self.assertNotIn("secret text", json.dumps(obj))

    def test_the_open_release_window_is_a_risk_with_its_age(self):
        """Spec 2698: the release, its members, who opened it and for how many days; the remote is
        not asked where no integration branch is declared."""
        from quenching.git import window
        self.assertNotIn("window", self.call()[1]["risks"])
        opened = {"spec": "90", "members": ["11", "12"], "files": ["tables/a.sql"],
                  "openedAt": "2026-11-26T10:00:00Z", "openedBy": "abc:-"}
        at = window.claims._parse("2026-11-29T12:00:00Z")
        with mock.patch.object(window, "declared_flow", return_value=("develop", "main")), \
                mock.patch.object(window, "_has_remote", return_value=True), \
                mock.patch.object(window.claims, "now", return_value=at), \
                mock.patch.object(window, "read", return_value=("sha", opened)) as read:
            self.assertEqual(
                {"status": "open", "release": "90", "members": ["11", "12"], "ageDays": 3,
                 "openedBy": "abc:-", "openedAt": "2026-11-26T10:00:00Z"},
                self.call()[1]["risks"]["window"])
            self.assertEqual([], contract.validate(self.call(contract="management/v1")[1]))
            self.assertIn("release window: 90 open for 3 day(s)", self.call(as_json=False)[1])
            read.side_effect = window.WindowError("offline")
            self.assertEqual({"status": "unreadable", "message": "offline"},
                             self.call()[1]["risks"]["window"])
            self.assertIn("unreadable — offline", self.call(as_json=False)[1])

    def test_the_release_calendar_adds_its_risks_and_only_when_declared(self):
        self.assertEqual({"dues", "expedite", "aging"}, set(self.call()[1]["risks"]))
        b = self.backend
        for title, days, extra in (("first", 60, {"released": f"{{date: {TODAY}}}"}),
                                   ("base", 70, {"released": "{date: 2026-09-01}"}),
                                   *((f"late {n}", 50 - n, {"assignees": '["bob"]'})
                                     for n in range(7))):
            b.create_spec("archive", doc(title, outcome="done", team="core",
                                         reviewed=f"{{date: {fc.add_days(TODAY, -days)}}}",
                                         **extra))
        path = os.path.join(self.root, ".agents", "quenching.json")
        with open(path, encoding="utf-8") as fh:
            document = json.load(fh)
        document["specs"]["release"] = {"maxAgeDays": 40,
                                        "cadence": {"days": 7, "anchor": "2026-11-02"}}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(document, fh)
        code, obj = self.call(contract="management/v1")
        over = obj["risks"]["overAge"]
        self.assertEqual((0, [], 7, 5, 40),
                         (code, contract.validate(obj), over["count"], len(over["items"]),
                          over["maxAgeDays"]))
        self.assertEqual(("late 0", 50, None), tuple(over["items"][0][k] for k in
                                                     ("title", "waitDays", "decision")))
        self.assertEqual((False, "2026-11-30"),
                         (obj["risks"]["releaseDue"], obj["risks"]["nextRelease"]))
        self.assertEqual(7, self.call(person="bob")[1]["risks"]["overAge"]["count"])
        self.assertEqual(0, self.call(person="ana")[1]["risks"]["overAge"]["count"])
        self.assertIn("7 over age on integration", self.call(as_json=False)[1])
        cut = ctx_mod.fit({"risks": {"overAge": over}}, 60)
        self.assertEqual(("risks.overAge.items", 7), (cut["budget"]["truncated"][0]["section"],
                                                      cut["risks"]["overAge"]["count"]))

    def test_the_demand_is_the_rank_order(self):
        from quenching.specs.commands import service as service_mod
        with mock.patch.object(service_mod, "open_backend", return_value=(self.backend, None)):
            _, raw = run_verb(service_mod.cmd_rank, self.root, owner=None, assignee=None,
                              milestone=None, service=None)
        ranked = [r["id"] for r in json.loads(raw)["specs"]]
        self.assertEqual(ranked, [r["id"] for r in self.call()[1]["demand"]["items"]])

    def test_no_email_and_no_section_body(self):
        raw = json.dumps(self.call()[1], ensure_ascii=False)
        self.assertNotIn("@", raw)
        self.assertNotIn(BODY, raw)

    def test_team_area_and_person_narrow_every_block(self):
        _, obj = self.call(team="docs")
        self.assertEqual({"team": "docs"}, obj["scope"])
        self.assertEqual(self.open_ids[2:], [r["id"] for r in obj["demand"]["items"]])
        self.assertEqual(["docs"], [t["id"] for t in obj["teams"]["items"]])
        _, obj = self.call(person="@me")
        self.assertEqual({"person": "ana"}, obj["scope"])
        self.assertEqual([self.open_ids[0]], [r["id"] for r in obj["demand"]["items"]])
        self.assertEqual(["core"], [t["id"] for t in obj["teams"]["items"]])
        self.assertEqual({"ana": 2}, obj["activity"]["byActor"])
        _, obj = self.call(person="bob")
        self.assertEqual([self.open_ids[1]], [r["id"] for r in obj["demand"]["items"]])
        self.assertEqual(0, self.call(area="nowhere")[1]["demand"]["count"])

    def test_the_activity_window_follows_the_snapshot_day_not_the_clock(self):
        _, obj = self.call()
        self.assertEqual((TODAY, fc.add_days(TODAY, -7)),
                         (obj["day"], obj["activity"]["since"][:10]))

    def test_a_small_budget_cuts_with_markers(self):
        _, obj = self.call(budget=500)
        self.assertTrue(obj["budget"]["truncated"])
        self.assertTrue(obj["budget"].get("over") or obj["budget"]["used"] <= 500)
        self.assertEqual("activity.recent", obj["budget"]["truncated"][0]["section"])

    def test_bad_arguments_refuse(self):
        for flags, code in (({"person": "zoe"}, "sp-unknown-person"),
                            ({"budget": 10}, "sp-context-bad-budget"),
                            ({"trials": 0}, "sp-forecast-bad-trials")):
            exit_code, obj = self.call(**flags)
            self.assertEqual((2, code), (exit_code, obj["code"]), flags)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "nobody"}):
            self.assertEqual("sp-unknown-person", self.call(person="@me")[1]["code"])

    def test_the_text_and_the_published_read(self):
        from quenching.mcp.catalog import CATALOG
        code, text = self.call(as_json=False)
        self.assertEqual(0, code)
        self.assertIn("actor: ana (po)", text)
        self.assertIn("expedite 2/1", text)
        self.assertEqual("read", CATALOG["specs_context"].cls)


class TheFixtureLeavesNoMock(unittest.TestCase):
    """A module first imported while a name is patched takes the mock by `from ... import` and
    keeps it after the patch stops, so the scan starts from a process that imported none."""

    SCAN = """
import sys, unittest
from unittest import mock
sys.path.insert(0, sys.argv[1])
import test_specs_context
suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_specs_context.TheVerb)
suite = unittest.defaultTestLoader.suiteClass([suite])
if not unittest.TextTestRunner().run(suite).wasSuccessful():
    sys.exit("TheVerb failed")
left = sorted(f"{name}.{key}" for name, module in list(sys.modules.items())
              if name.startswith("quenching.") for key, value in list(vars(module).items())
              if isinstance(value, mock.NonCallableMock))
sys.exit(", ".join(left) or 0)
"""

    def test_no_quenching_module_holds_a_mock_after_the_fixture(self):
        here = str(pathlib.Path(__file__).resolve().parent)
        run = subprocess.run([sys.executable, "-c", self.SCAN, here], capture_output=True,
                             text=True, timeout=300)
        self.assertEqual(0, run.returncode, run.stderr[-2000:])


def setUpModule():
    patcher = mock.patch.object(iterations_mod, "today", return_value=TODAY)
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


if __name__ == "__main__":
    unittest.main()
