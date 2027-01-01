"""The concluded specs on the Gantt (spec 3253): which ones the panel marks `hidden`, and what the screen does with
them."""
import datetime
import json
import os
import shutil
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _bare_store import BareStore
from test_portal_gantt_bars import check
from test_portal_portfolio import CAPTURED, StoreCase
from test_specs_epics import archive
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands import read as read_cmd

TODAY = datetime.date.today()


class Fixture(StoreCase):
    STORE = BareStore   # no feed: a spec is closed on the day its record says

    def setUp(self):
        super().setUp()
        self.recent = self.close("Recent", 2)
        self.old = self.close("Old", 40)
        self.dropped = self.close("Dropped", 2, "outcome: abandoned\n")

    def close(self, title, days, extra=""):
        day = (TODAY - datetime.timedelta(days=days)).isoformat()
        text = CAPTURED.format(title=title).replace("\n---", f"\n{extra}reviewed:\n  date: {day}\n---", 1)
        self.backend.create_spec("plans", text)
        spec = str(self.backend.list_specs("plans")[-1]["id"])
        archive(self.backend, int(spec))
        return spec

    def declare(self, **gantt):
        path = os.path.join(self.root, ".agents", "quenching.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"shared": {"portal": {"gantt": gantt}}}, handle)


class Panel(Fixture):
    def hidden(self, **query):
        data = self.panel.gantt(self.ctx, query)
        items = data["items"]
        self.assertNotIn("hidden", items[self.loose], "an open spec is never hidden")
        return data["done"]["shown"], {i for i in items if items[i].get("hidden")}

    def test_the_concluded_are_hidden_by_default(self):
        self.assertEqual((False, {self.recent, self.old, self.dropped}), self.hidden())

    def test_a_visit_or_the_setting_shows_the_ones_the_rule_holds(self):
        self.assertEqual((True, {self.old}), self.hidden(done="1"))
        self.declare(showDone=True)
        self.assertEqual((True, {self.old}), self.hidden())
        self.assertEqual((False, {self.recent, self.old, self.dropped}), self.hidden(done="0"))

    def test_the_rule_of_release_is_the_gantts_own(self):
        self.close("Shipped", 60, "released:\n  date: %s\n" % (TODAY - datetime.timedelta(days=50)).isoformat())
        _, hidden = self.hidden(done="1")
        self.assertNotIn(self.old, hidden, "closed since the last release and not shipped")
        self.assertNotIn(self.dropped, hidden)
        self.declare(keepUnreleased=False, doneDays=0)
        _, hidden = self.hidden(done="1")
        self.assertLessEqual({self.recent, self.old, self.dropped}, hidden)


ITEMS = """
const spec = (id, extra) => item(id, {hidden: false, start: "2026-01-05", end: "2026-01-09", ...extra});
const done = spec("1", {state: "done", hidden: true, concluded: true, team: "T", team_id: "t"});
const open = spec("2", {team: "T", team_id: "t"});
const data = (items) => ({items, epics: [{id: "7", title: "E"}], milestones: [{id: "m", name: "M", due: "2026-03-01",
  stories: Object.keys(items), done: false, totals: {total: 2, remaining: 1, done: 1}}]});
"""


class PullRequests(Fixture):
    """An archived spec is concluded whatever its PR says, unless the PR is proven unmerged."""

    PR = "pr:\n  number: 7\n  url: u\n  date: 2026-01-01\n"

    def setUp(self):
        super().setUp()
        self.merged, self.unread, self.unmerged = (self.close(t, 2, self.PR) for t in ("Merged", "Unread", "Open"))
        self.stale = self.close("Stale", 40, self.PR)

    def read(self, **query):
        answers = {self.merged: "MERGED", self.unmerged: "OPEN"}
        with mock.patch.object(read_cmd, "pr_states", return_value=answers), \
                mock.patch.object(epic_cmd, "pr_states", return_value=answers):
            items = self.panel.gantt(self.ctx, query)["items"]
        asked = (self.merged, self.unread, self.recent, self.unmerged, self.stale)
        return {i: (items[i]["state"], items[i].get("hidden", False)) for i in asked}

    def test_hidden_whatever_the_pull_request_says_unless_proven_unmerged(self):
        self.assertEqual({self.merged: ("done", True), self.unread: ("unread", True), self.recent: ("done", True),
                          self.unmerged: ("unmerged", False), self.stale: ("unread", True)}, self.read())

    def test_shown_the_days_rule_holds_the_unread_and_it_is_still_said_unread(self):
        found = self.read(done="1")
        self.assertEqual(("unread", False), found[self.unread])
        self.assertEqual(("done", False), found[self.merged])
        self.assertEqual(("done", False), found[self.recent])
        self.assertEqual(("unread", True), found[self.stale])

    def test_shown_the_release_rule_holds_the_unread_too(self):
        day = (TODAY - datetime.timedelta(days=50)).isoformat()
        self.close("Shipped", 60, "released:\n  date: %s\n" % day)
        self.assertEqual(("unread", False), self.read(done="1")[self.stale])
        self.declare(keepUnreleased=False)
        self.assertEqual(("unread", True), self.read(done="1")[self.stale])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Screen(unittest.TestCase):
    def test_a_hidden_line_leaves_every_view_and_stays_in_the_progress(self):
        check(ITEMS + """
const ids = (g) => g.rows.map((r) => r.item.id);
for (const mode of ["marcos", "epicos", "times"]) {
  const [group] = groupsOf(data({1: done, 2: open}), mode, {});
  assert.deepEqual(ids(group), ["2"], mode);
  const [all] = groupsOf(data({1: {...done, hidden: false}, 2: open}), mode, {});
  assert.deepEqual(ids(all).sort(), ["1", "2"], mode);
}
assert.equal(groupsOf(data({1: done, 2: open}), "epicos", {})[0].bar.share, 0.5);
assert.equal(groupsOf(data({1: done, 2: open}), "marcos", {})[0].bar.share, 0.5);
""")

    def test_a_group_with_every_line_hidden_keeps_its_row(self):
        check(ITEMS + """
const [epic, ...rest] = groupsOf(data({1: done}), "epicos", {});
assert.deepEqual([epic.rows.length, epic.bar.share, rest.length], [0, 1, 0]);
assert.match(epic.sub, /100%/);
assert.match(GroupRow({group: epic, axis}), /gantt-epic/);
for (const [mode, from] of [["epicos", {...data({1: {...done, epics: []}}), epics: []}], ["times", data({1: done})]]) {
  assert.deepEqual(groupsOf(from, mode, {}).map((g) => [g.rows.length, g.bar]), [[0, null]], mode);
}
""")

    def test_a_feature_counts_its_hidden_story_and_one_not_done_stays(self):
        check(ITEMS + """
const feature = spec("9", {level: "feature", state: "done", hidden: true, concluded: true});
const items = {9: feature, 1: {...done, features: ["9"]}, 2: {...open, features: ["9"]}};
const [epic] = groupsOf(data(items), "epicos", {});
assert.deepEqual(epic.rows.map((r) => r.item.id), ["9"]);
assert.deepEqual(epic.rows[0].item.tasks, {done: 1, total: 2});
""")

    def test_an_unread_concluded_line_leaves_every_view_and_comes_back_saying_so(self):
        check(ITEMS + """
const unread = {...done, state: "unread"};
for (const mode of ["marcos", "epicos", "times"]) {
  assert.deepEqual(groupsOf(data({1: unread, 2: open}), mode, {})[0].rows.map((r) => r.item.id), ["2"], mode);
  const [all] = groupsOf(data({1: {...unread, hidden: false}, 2: open}), mode, {});
  const row = all.rows.find((r) => r.item.id === "1");
  assert.equal(row.item.state, "unread", mode);
  assert.match(SpecRow({row, axis, zoom: "week"}), /Não lida/, mode);
}
""")

    def test_an_archived_feature_stays_only_while_a_story_of_it_is_open(self):
        check(ITEMS + """
const feature = spec("9", {level: "feature", state: "unread", hidden: true, concluded: true, team: "T", team_id: "t"});
const story = {...done, state: "unread", features: ["9"]};
for (const mode of ["epicos", "times"]) {
  const rows = (items) => groupsOf(data(items), mode, {}).flatMap((g) => g.rows.map((r) => r.item.id));
  assert.deepEqual(rows({9: feature, 1: story}), [], mode);
  assert.deepEqual(rows({9: feature, 1: story, 2: {...open, features: ["9"]}}), ["9"], mode);
}
""")


if __name__ == "__main__":
    unittest.main()
