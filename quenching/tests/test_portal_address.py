"""The address of a screen: its filters beside the open item, and what Back keeps of them (spec 3326)."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
from test_portal_detail_panel import Frame

READ = """
const a = await import(ROOT + "/js/address.mjs");
globalThis.Event = class { constructor(type) { this.type = type; } };
const at = (hash) => { location.hash = hash; };
"""
SHELL = """
const { setFilters } = await import(ROOT + "/js/address.mjs");
const choose = async (filters) => { setFilters(filters); await rest(); };
await open(data());
await goTo("#/tarefas/board?team=x");
"""


class Query(honest.Screens):
    def test_the_query_holds_the_filters_and_the_item_and_drops_what_it_does_not_know(self):
        self.node(READ + """
at("#/portfolio?team=x&zzz=1&owner=&d=spec:12&q=a%26b%3Fc+d");
assert.deepEqual(a.filtersOf(), { q: "a&b?c d", team: "x" });
assert.deepEqual(a.openOf(), { kind: "spec", id: "12" });
assert.equal(a.detailHref("milestone", "m 1"), "#/portfolio?q=a%26b%3Fc+d&team=x&d=milestone:m%201");
assert.equal(a.itemHref("#/tarefas/board?d=project:p1"), "#/portfolio?q=a%26b%3Fc+d&team=x&d=project:p1");
assert.equal(a.itemHref("#/okrs"), "#/okrs");
assert.equal(a.carried("#/portfolio/gantt"), "#/portfolio/gantt?q=a%26b%3Fc+d&team=x");
at("#/portfolio");
assert.equal(a.detailHref("spec", "12"), "#/portfolio?d=spec:12");
at("");
assert.equal(a.detailHref("spec", "12"), "#/?d=spec:12");
""")

    def test_every_text_typed_comes_back_as_it_was(self):
        self.node(READ + """
globalThis.history = { state: null, replaceState(state, _, hash) { at(hash); } };
for (const q of ["R&D", "a+b", "100%41", "50% / é", "x?d=spec:1", "#12", " a "]) {
  at("#/portfolio?d=spec:9");
  a.setFilters({ q });
  assert.deepEqual([a.filtersOf(), a.openOf().id], [{ q }, "9"], q);
}
""")

    def test_a_row_passes_only_what_every_filter_asks(self):
        self.node(READ + """
const row = { id: "12", title: "Um Alvo", team_id: "x", person_id: null, type_id: "bug", in_epics: ["7"], milestones: ["m"], tags: ["ux"], health: "late" };
const held = { q: "alvo", team: "x", owner: "-", type: "bug", epic: "7", milestone: "m", tag: "ux", health: "late" };
assert.ok(a.passes(row, {}));
assert.ok(a.passes(row, held));
assert.ok(a.passes(row, { q: "#12", epic: "12" }));
for (const name of Object.keys(held)) assert.ok(!a.passes(row, { ...held, [name]: "outro" }), name);
assert.ok(!a.passes({ ...row, person_id: "ana" }, { owner: "-" }));
""")


class Back(Frame):
    def test_the_item_opens_changes_and_closes_over_the_filters(self):
        self.shell(SHELL + """
await goTo("#/tarefas/board?team=x&d=spec:1");
await goTo("#/tarefas/board?team=x&d=spec:2");
assert.equal(panels()[0].attrs["data-item"], "2");
await click(one("detail-close"));
assert.deepEqual([location.hash, at, panels().length], ["#/tarefas/board?team=x", 1, 0]);
""")

    def test_a_filter_changed_with_the_panel_open_outlives_every_way_of_closing_it(self):
        for how in ('await click(one("detail-close"));', 'await press("Escape");', "history.go(-1); await rest();"):
            with self.subTest(how=how):
                self.shell(SHELL + """
await goTo("#/tarefas/board?team=x&d=spec:1");
await choose({ team: "y", q: "a" });
assert.equal(location.hash, "#/tarefas/board?q=a&team=y&d=spec:1");
""" + how + """
assert.deepEqual([location.hash, at, panels().length], ["#/tarefas/board?q=a&team=y", 1, 0]);
await choose({ owner: "ana" });
history.go(1);
await rest();
assert.equal(location.hash, "#/tarefas/board?owner=ana&d=spec:1");
""")

    def test_a_filter_adds_no_entry_and_back_finds_the_ones_of_the_screen_it_returns_to(self):
        self.shell(SHELL + """
await choose({ team: "y" });
assert.equal(entries.length, 2);
await goTo("#/portfolio?team=y");
await choose({ team: "z" });
history.go(-1);
await rest();
assert.equal(location.hash, "#/tarefas/board?team=y");
""")

    def test_an_address_typed_with_the_panel_open_is_kept_as_typed(self):
        self.shell(SHELL + """
await goTo("#/tarefas/board?team=x&d=spec:1");
await goTo("#/tarefas/board?owner=ana&d=spec:1");
assert.equal(location.hash, "#/tarefas/board?owner=ana&d=spec:1");
""")

    def test_an_old_address_and_a_shared_one_keep_their_filters(self):
        self.shell("""
arrive("#/tarefas/spec:12?team=x");
await open(data());
assert.equal(location.hash, "#/tarefas/board?team=x&d=spec:12");
await click(one("detail-close"));
assert.equal(location.hash, "#/tarefas/board?team=x");
""")

    def test_the_menu_keeps_the_filters_of_the_open_screen_and_opens_another_clean(self):
        self.shell(SHELL + """
const to = (view, panel) => tagged("a").find((n) => n.attrs["data-view"] === view && n.attrs["data-panel"] === panel).attrs.href;
assert.deepEqual([to("board", "tarefas"), to("decide", "tarefas"), to("", "portfolio")],
  ["#/tarefas/board?team=x", "#/tarefas/decide", "#/portfolio"]);
await choose({ team: "y" });
assert.equal(to("board", "tarefas"), "#/tarefas/board?team=y");
""")


if __name__ == "__main__":
    unittest.main()
