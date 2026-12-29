"""The filters and the quarter grouping of the Portfólio's table (specs 3157 and 3326), drawn in node with the screen's
own module."""
import _paths  # noqa: F401
import shutil
import unittest

from test_portal_screens import run

STUBS = """
const slots = [];
let at = 0;
const useState = (first) => { const i = at++; if (!(i in slots)) slots[i] = first; return [slots[i], (v) => { slots[i] = v; }]; };
const html = (parts, ...values) => ({parts, values});
const Segmented = () => null;
const write = async (name, body) => { globalThis.sent && globalThis.sent.push([name, body]); };
const HEALTH = {"on-time": ["No prazo", "ok"], unread: ["Não julgada", "attention"]};
const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const dayMonth = (d) => d || "";
"""
OWN = ("html", "useState", "Segmented", "HEALTH", "byText", "dayMonth", "write")
TABLE = """
const node = (id, level, extra = {}) => ({id, level, parent: null, title: "E" + id, health: undefined, team: null, team_id: "", person: null,
  person_id: null, type_id: undefined, in_epics: [], milestones: [], tags: [], also: [], tasks: {done: 0, total: 0}, ...extra});
const epic = (id, extra = {}) => node(id, "epic", {health: "on-time", segments: {done: 0, build: 1, design: 0, blocked: 0},
  open_releases: 0, ...extra});
let rows = [], tree, can = {}, filters = {};
// o que o painel oferece: os valores das linhas
const offers = () => Object.fromEntries([["team", (r) => [r.team_id]], ["owner", (r) => [r.person_id || "-"]], ["type", (r) => [r.type_id]],
  ["epic", (r) => r.in_epics], ["milestone", (r) => r.milestones], ["tag", (r) => r.tags]]
  .map(([name, of]) => [name, [...new Set(rows.flatMap(of))].filter(Boolean).map((id) => ({id, name: id}))]));
const render = () => { at = 0; tree = Table({rows, filters, offers: offers(), milestones: [], projects: [], allPeople: [], allTeams: [], can, onDone() {}}); };
const draw = (given) => { rows = given; render(); };
const nodes = (node, found = []) => {
  if (Array.isArray(node)) node.forEach((part) => nodes(part, found));
  else if (node && node.parts) { found.push(node); nodes(node.values, found); }
  return found;
};
// um template leva vários componentes: os atributos de um são os que vêm depois dele
const prop = (node, name, from = 0) => node.values[node.parts.findIndex((p, i) => i >= from && i < node.values.length && p.endsWith(" " + name + "="))];
const control = (label) => nodes(tree).flatMap((n) => n.values.flatMap((v, i) => (v === Segmented ? [[n, i]] : [])))
  .find(([n, i]) => prop(n, "label", i) === label);
const attr = (label, name) => { const [n, i] = control(label); return prop(n, name, i); };
const choose = (given) => { filters = given; render(); };
const pick = (label, value) => { attr(label, "onPick")(value); render(); };
const options = (label) => attr(label, "options").map(([id, text]) => text);
const drawn = () => nodes(tree).filter((n) => n.values[0] === Row).map((n) => prop(n, "row"));
const ids = () => drawn().map((r) => r.id);
// cada linha da tabela, na ordem: o título de um grupo ou o id de uma spec
const table = () => nodes(tree).flatMap((n) => (n.values[0] === Row ? [prop(n, "row").id]
  : n.parts.some((p) => p.includes('class="pf-group"')) ? [n.values[n.parts.findIndex((p) => p.endsWith("<strong>"))]] : []));
const bar = (name) => { const [n, i] = nodes(tree).flatMap((n) => n.values.flatMap((v, i) => (v === FilterBar ? [[n, i]] : [])))[0]; return prop(n, name, i); };
const counts = () => Object.fromEntries(bar("offers").health.map((o) => [o.id, o.count]));
const context = () => nodes(tree).filter((n) => n.values[0] === Row).filter((n) => prop(n, "context")).map((n) => prop(n, "row").id);
const tree3 = () => [epic("1"), node("2", "feature", {parent: "1", segments: {done: 0, build: 0, design: 1, blocked: 0}}),
  node("3", "story", {parent: "2", title: "Alvo"}), node("4", "story")];
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Table(unittest.TestCase):
    def table(self, body: str) -> None:
        run("portfolio.js", TABLE + body, STUBS, OWN)


class ByFilter(Table):
    def test_each_filter_leaves_its_rows_with_their_parents_as_context(self):
        self.table("""
draw([...tree3().slice(0, 2), node("3", "story", {parent: "2", title: "Alvo", team_id: "x", person_id: "ana", type_id: "bug", in_epics: ["1"],
  milestones: ["m"], tags: ["ux"], health: "unread"}), node("4", "story", {team_id: "y", person_id: "bia", type_id: "feat", milestones: ["n"], tags: ["api"]})]);
for (const given of [{q: "alvo"}, {q: "#3"}, {team: "x"}, {owner: "ana"}, {type: "bug"}, {milestone: "m"}, {tag: "ux"}, {health: "unread"}]) {
  choose(given);
  assert.deepEqual([ids(), context()], [["1", "2", "3"], ["1", "2"]], JSON.stringify(given));
}
choose({epic: "1"});
assert.deepEqual([ids(), context()], [["1", "2", "3"], ["2"]]);
choose({team: "x", owner: "bia"});
assert.deepEqual(ids(), []);
""")

    def test_a_value_that_is_gone_filters_nothing(self):
        self.table("""
draw([epic("1", {team_id: "A"}), epic("2", {team_id: "B"})]);
choose({team: "C", owner: "x", health: "zzz", done: "7"});
assert.deepEqual(ids(), ["1", "2"]);
""")

    def test_the_health_counts_follow_the_other_choices(self):
        self.table("""
draw([epic("1", {person_id: "ana"}), epic("2", {person_id: "bia"}), epic("3"), epic("4", {person_id: "ana", error: "x", health: "unread"})]);
choose({owner: "ana", health: "unread"});
assert.deepEqual(ids(), ["4"]);
assert.deepEqual(counts(), {"on-time": 1, unread: 1});
choose({owner: "-"});
assert.deepEqual(ids(), ["3"]);
assert.deepEqual(counts(), {"on-time": 1, unread: 0});
""")

    def test_the_concluded_start_hidden_and_the_address_shows_them(self):
        self.table("""
draw([epic("1", {segments: {done: 1, build: 0, design: 0, blocked: 0}}), node("4", "story")]);
for (const [given, found] of [[{}, ["4"]], [{done: "1"}, ["1", "4"]], [{done: "0"}, ["4"]]]) {
  choose(given);
  assert.deepEqual([ids(), bar("done")], [found, given.done === "1"]);
}
""")


class Nested(Table):
    def test_children_sit_under_their_parent_in_order(self):
        self.table("""
draw(tree3());
assert.deepEqual(ids(), ["1", "2", "3", "4"]);
assert.deepEqual(nodes(tree).filter((n) => n.values[0] === Row).map((n) => prop(n, "depth")), [0, 1, 2, 0]);
""")

    def test_a_filter_that_matches_a_story_shows_its_parents_as_context_and_out_of_the_count(self):
        self.table("""
draw(tree3());
choose({q: "alvo"});
assert.deepEqual(ids(), ["1", "2", "3"]);
assert.deepEqual(context(), ["1", "2"]);
assert.deepEqual(nodes(tree).flatMap((n) => n.values).filter((v) => typeof v === "string" && v.startsWith("1 de ")), ["1 de 4 specs"]);
""")

    def test_with_more_than_twenty_roots_the_epics_open_folded_and_a_filter_opens_them(self):
        self.table("""
const many = Array.from({length: 20}, (_, i) => node(String(100 + i), "story"));
draw([...tree3(), ...many]);
assert.equal(ids().includes("2"), false);
choose({q: "alvo"});
assert.deepEqual(ids(), ["1", "2", "3"]);
""")

    def test_an_epic_with_everything_done_is_hidden_with_its_stories_still_open(self):
        self.table("""
draw([epic("1", {segments: {done: 1, build: 0, design: 0, blocked: 0}}), node("4", "story")]);
assert.deepEqual(ids(), ["4"]);
""")


class TheSelectionBar(Table):
    def test_the_bar_offers_only_what_the_role_allows_and_sends_one_place(self):
        self.table("""
const sent = [];
globalThis.sent = sent;
can = {place: true, owner: true};
draw([node("1", "story", {owner: "ana"}), node("2", "story")]);
const box = () => nodes(tree).filter((n) => n.values[0] === Row).map((n) => prop(n, "pick"));
box()[0].toggle(); render(); box()[1].toggle(); render();
const tags = (name) => nodes(tree).filter((n) => n.parts.some((p) => p.includes(name)));
assert.equal(tags('test="bulk-team"').length, 0);
const owner = tags('test="bulk-owner"')[0];
await prop(owner, "onApply")("-");
assert.deepEqual(sent[0], ["owner", {specs: ["1", "2"], owner: "", shown: {1: "ana", 2: ""}}]);
""")


class ByQuarter(Table):
    def test_the_grouping_is_offered_only_when_an_epic_has_a_date_of_its_own(self):
        self.table("""
draw([epic("1", {due: "2027-02-10", due_is: "member"}), epic("2", {error: "x", due: null})]);
assert.equal(control("Agrupar"), undefined);
draw([epic("1", {due: "2027-02-10", due_is: "epic"})]);
assert.deepEqual(options("Agrupar"), ["Prioridade", "Trimestre"]);
""")

    def test_the_groups_come_earliest_first_and_hold_every_epic_the_filters_let_through(self):
        self.table("""
const own = (due) => ({due, due_is: "epic"});
draw([epic("1", own("2027-10-01")), epic("2", {error: "x", due: null, health: "unread"}), epic("3", {due: "2026-01-05", due_is: "member"}),
      epic("4", own("2027-03-31")), epic("5", {due: null, due_is: "member"}), epic("6", own("2026-12-31")), epic("7", own("2027-01-01"))]);
pick("Agrupar", "quarter");
assert.deepEqual(table(), ["4º trimestre de 2026", "6", "1º trimestre de 2027", "4", "7", "4º trimestre de 2027", "1",
                           "Sem data própria", "3", "5", "Não lidos", "2"]);
choose({health: "unread"});
assert.deepEqual(table(), ["Não lidos", "2"]);
""")

    def test_a_grouping_whose_option_is_gone_goes_back_to_priority(self):
        self.table("""
draw([epic("1", {due: "2027-02-10", due_is: "epic"}), epic("2", {team: "T"})]);
pick("Agrupar", "quarter");
draw([epic("1"), epic("2", {team: "T"})]);
assert.equal(attr("Agrupar", "value"), "none");
assert.deepEqual(table(), ["1", "2"]);
""")


if __name__ == "__main__":
    unittest.main()
