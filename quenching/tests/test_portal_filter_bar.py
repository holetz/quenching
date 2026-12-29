"""The one filter bar of the Board, the Portfólio and the Gantt (spec 3326), drawn by the shipped modules in node over
the small DOM of `test_portal_honest_read`."""
import json
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_portfolio as portfolio
import test_portal_tarefas as store

#: An address that moves: the filters live in it and the screens listen to it.
LIVE = """
const heard = {};
window.addEventListener = (type, run) => (heard[type] ||= new Set()).add(run);
window.removeEventListener = (type, run) => heard[type] && heard[type].delete(run);
window.dispatchEvent = (event) => { for (const run of [...(heard[event.type] || [])]) run(event); };
globalThis.Event = class { constructor(type) { this.type = type; } };
globalThis.history = { state: null, replaceState(state, _, hash) { this.state = state; location.hash = hash; } };
const goTo = async (hash) => { location.hash = hash; window.dispatchEvent(new Event("hashchange")); await rest(); };
const fire = async (node, kind, value) => {
  Object.assign(node, value);
  const [type, run] = node.on[kind];
  run.call(node, { type, target: node, currentTarget: node });
  await rest();
};
const type = (value) => fire(by("filter-text")[0], "input", { value });
const pick = (name, value) => fire(by("filter-" + name)[0], "change", { value });
const chips = () => Object.fromEntries(by("filters-on").flatMap((n) => n.all((c) => c.attrs["data-filter"]))
  .map((c) => [c.attrs["data-filter"], c.text.replace(/\\s+/g, " ").replace("×", "").replace(" : ", ": ").trim()]));
const drawn = () => by("filters")[0].all((n) => (n.attrs["data-test"] || "").startsWith("filter-")).map((n) => n.attrs["data-test"].slice(7));
"""
BAR = LIVE + """
const { FilterBar, useFilters, applied } = await import(ROOT + "/js/kit.mjs");
const named = (id, name) => ({ id, name });
const offers = { project: [{ id: "p", name: "Projeto P", state: "paused" }], team: [named("core", "Time Core")], owner: [named("ana", "Ana"), named("-", "Sem responsável")],
  type: [], epic: [named("7", "Programa")], milestone: [], tag: [named("ux", "ux")] };
const ALL = ["q", "project", "team", "owner", "type", "epic", "milestone", "tag", "health", "done"];
let accepts = ALL;
const Bar = () => { const filters = useFilters(); return html`<${FilterBar} filters=${filters} accepts=${accepts} offers=${offers} done=${filters.done === "1"} />`; };
const bar = async (hash) => { render(null, page); location.hash = hash; await show(html`<${Bar} />`); };
"""


class Bar(honest.Screens):
    def bar(self, body: str) -> None:
        self.node(BAR + body)

    def test_the_filters_come_in_one_order_and_one_with_nothing_to_choose_is_not_drawn(self):
        self.bar("""
await bar("#/portfolio");
assert.deepEqual(drawn(), ["text", "project", "team", "owner", "epic", "tag", "health", "done"]);
assert.equal(by("filters-on").length, 0);
assert.match(by("filter-project")[0].text, /Projeto P \\(Pausado\\)/);
accepts = ["q", "team"];
await bar("#/portfolio");
assert.deepEqual(drawn(), ["text", "team"]);
""")

    def test_the_owner_filter_stays_with_nobody_to_choose_and_says_why_only_when_the_list_was_read(self):
        self.bar("""
const lines = () => by("filter-owner")[0].all((n) => n.tagName === "OPTION" || n.localName === "option")
  .map((o) => [o.text.trim(), Boolean(o.disabled || o.attrs.disabled)]);
offers.owner = [];
await bar("#/portfolio");
assert.deepEqual(drawn(), ["text", "project", "team", "owner", "epic", "tag", "health", "done"]);
assert.deepEqual(lines(), [["Todos", false], ["nenhum responsável declarado", true]]);
await bar("#/portfolio?owner=none");
assert.deepEqual(applied({ owner: "none" }, ALL, offers), {});
offers.unread = true;
await bar("#/portfolio");
assert.deepEqual(lines(), [["Todos", false]]);
offers.unread = false;
offers.owner = [named("ana", "Ana")];
await bar("#/portfolio");
assert.deepEqual(lines(), [["Todos", false], ["Ana", false]]);
accepts = ["q", "team"];
await bar("#/portfolio");
assert.equal(by("filter-owner").length, 0);
""")

    def test_a_choice_goes_to_the_address_beside_the_open_item_and_its_chip_takes_it_out(self):
        self.bar("""
await bar("#/portfolio?d=spec:9");
await pick("team", "core");
await pick("owner", "-");
await fire(by("filter-done")[0], "change", { checked: true });
assert.equal(location.hash, "#/portfolio?team=core&owner=-&done=1&d=spec:9");
assert.deepEqual(chips(), { team: "Time: Time Core", owner: "Responsável: Sem responsável", done: "Mostrar concluídas: sim" });
assert.match(by("filters-fold")[0].text, /Filtros · 3 ligados/);
await page.all((n) => n.attrs["aria-label"] === "Tirar o filtro Time")[0].click();
await rest();
assert.equal(location.hash, "#/portfolio?owner=-&done=1&d=spec:9");
await by("filters-clear")[0].click();
await rest();
assert.equal(location.hash, "#/portfolio?d=spec:9");
assert.equal(by("filters-on").length, 0);
""")

    def test_an_unknown_value_filters_nothing_and_is_said_with_its_way_out(self):
        self.bar("""
await bar("#/portfolio?team=gone&health=zzz&done=7&owner=ana");
assert.deepEqual(applied({ team: "gone", health: "zzz", done: "7", owner: "ana", q: " " }, ALL, offers), { owner: "ana" });
assert.deepEqual(chips(), { team: "Time: gone não encontrado aqui", owner: "Responsável: Ana", health: "Saúde: zzz não encontrado aqui",
  done: "Mostrar concluídas: 7 não encontrado aqui" });
await page.all((n) => n.attrs["aria-label"] === "Tirar o filtro Time")[0].click();
await rest();
assert.equal(location.hash, "#/portfolio?owner=ana&health=zzz&done=7");
""")

    def test_a_missing_value_stays_in_force_and_is_said_as_not_read_when_the_lists_were_not_read(self):
        self.bar("""
offers.unread = true;
const asked = { project: "p9", team: "gone", owner: "caio", type: "chore", epic: "999", milestone: "m9", tag: "legacy" };
await bar("#/portfolio?" + new URLSearchParams(asked));
assert.deepEqual(applied(asked, ALL, offers), asked);
const said = chips();
assert.deepEqual(Object.keys(said), Object.keys(asked));
for (const [name, text] of Object.entries(said)) assert.ok(text.endsWith(asked[name] + " não lido aqui"), text);
""")

    def test_a_value_the_lists_hold_is_said_as_itself_beside_one_that_was_not_read(self):
        self.bar("""
offers.unread = true;
await bar("#/portfolio?milestone=gone&team=core&q=x");
assert.deepEqual(applied({ milestone: "gone", team: "core", q: " ", owner: "" }, ALL, offers), { milestone: "gone", team: "core" });
assert.deepEqual(chips(), { q: "Texto: x", team: "Time: Time Core", milestone: "Marco: gone não lido aqui" });
""")

    def test_the_lists_of_the_code_are_always_whole_and_a_filter_out_of_its_screen_says_that(self):
        self.bar("""
offers.unread = true;
accepts = ["health", "done"];
await bar("#/portfolio?team=gone&health=zzz&done=7");
assert.deepEqual(applied({ team: "gone", health: "zzz", done: "7" }, accepts, offers), {});
assert.deepEqual(chips(), { team: "Time: gone não se aplica aqui", health: "Saúde: zzz não encontrado aqui", done: "Mostrar concluídas: 7 não encontrado aqui" });
""")

    def test_a_filter_this_screen_does_not_apply_stays_in_the_address_and_is_said(self):
        self.bar("""
accepts = ["q", "team"];
await bar("#/tarefas/board?health=late&team=core");
await type("a");
assert.equal(location.hash, "#/tarefas/board?q=a&team=core&health=late");
assert.deepEqual(chips(), { q: "Texto: a", team: "Time: Time Core", health: "Saúde: Atrasado não se aplica aqui" });
""")

    def test_typing_loses_no_letter_and_the_field_is_never_drawn_again(self):
        self.bar("""
await bar("#/portfolio");
const field = by("filter-text")[0];
let text = "";
for (const letter of "R&D 100% é?") { text += letter; await type(text); assert.ok(by("filter-text")[0] === field); assert.equal(field.value, text); }
for (const next of ["a", "ab", "abc"]) { field.value = next; const [kind, run] = field.on.input; run.call(field, { type: kind, target: field }); }
await rest();
assert.deepEqual([field.value, location.hash], ["abc", "#/portfolio?q=abc"]);
""")

    def test_the_fold_says_whether_it_is_open(self):
        self.bar("""
await bar("#/portfolio");
const fold = by("filters-fold")[0], fields = () => page.all((n) => (n.attrs.class || "").includes("filters-fields"))[0].attrs.class;
assert.equal(fold.attrs["aria-expanded"], "false");
assert.doesNotMatch(fields(), /open/);
await fold.click();
await rest();
assert.equal(fold.attrs["aria-expanded"], "true");
assert.match(fields(), /open/);
""")


class Board(store.StoreCase, honest.Screens):
    def test_the_board_asks_for_what_the_address_says_and_the_capture_gives_the_address_back(self):
        self.node(LIVE + """
const { default: Tarefas } = await import(ROOT + "/screens/tarefas.mjs");
routes["/api/panels/tarefas/board"] = [data];
location.hash = "#/tarefas/new?team=gone&health=late";
await show(html`<${Tarefas} view="new" tick=${0} project="p" />`);
assert.ok(calls.includes("GET /api/panels/tarefas/board?team=gone"));
assert.deepEqual(chips(), { team: "Time: gone não encontrado aqui", health: "Saúde: Atrasado não se aplica aqui" });
assert.equal(by("card").length, data.total);
await button("Cancelar").click();
await rest();
assert.equal(location.hash, "#/tarefas/board?team=gone&health=late");
""", data=json.loads(json.dumps(self.board())))


class Links(portfolio.StoreCase, honest.Screens):
    def test_the_portfolio_and_the_gantt_carry_the_whole_choice_and_not_the_open_item(self):
        read = json.loads(json.dumps({"portfolio": self.panel.portfolio(self.ctx, {}), "gantt": self.panel.gantt(self.ctx, {})}))
        self.node(LIVE + """
const { default: Portfolio } = await import(ROOT + "/screens/portfolio.mjs");
for (const [name, body] of Object.entries(read)) routes["/api/panels/portfolio/" + name] = [body];
const all = "?q=a%26b&team=gone&health=late&done=0";
for (const [view, link, to] of [["portfolio", "pf-gantt", "#/portfolio/gantt"], ["gantt", "gantt-portfolio", "#/portfolio"]]) {
  render(null, page);
  location.hash = "#/portfolio" + (view === "gantt" ? "/gantt" : "") + all + "&d=spec:1";
  await show(html`<${Portfolio} view=${view} tick=${0} />`);
  assert.equal(by(link)[0].attrs.href, to + all);
  await type("c");
  assert.equal(by(link)[0].attrs.href, to + all.replace("a%26b", "c"));
}
""", read=read)


if __name__ == "__main__":
    unittest.main()
