"""The person filter and the quarter grouping of the Portfólio's epics table (spec 3157), drawn in node with the
screen's own module."""
import _paths  # noqa: F401
import shutil
import unittest

from test_portal_screens import run

STUBS = """
const slots = [];
let at = 0;
const useState = (first) => { const i = at++; if (!(i in slots)) slots[i] = first; return [slots[i], (v) => { slots[i] = v; }]; };
const html = (parts, ...values) => ({parts, values});
const Select = () => null, Segmented = () => null, SearchField = () => null;
const write = async (name, body) => { globalThis.sent && globalThis.sent.push([name, body]); };
const HEALTH = {"on-time": ["No prazo", "ok"], unread: ["Não julgada", "attention"]};
const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const dayMonth = (d) => d || "";
"""
OWN = ("html", "useState", "Select", "Segmented", "SearchField", "HEALTH", "byText", "dayMonth", "write")
TABLE = """
const node = (id, level, extra = {}) => ({id, level, parent: null, title: "E" + id, health: undefined, team: null, person: null,
  type_id: undefined, milestones: [], tags: [], also: [], tasks: {done: 0, total: 0}, ...extra});
const epic = (id, extra = {}) => node(id, "epic", {health: "on-time", segments: {done: 0, build: 1, design: 0, blocked: 0},
  open_releases: 0, ...extra});
let rows = [], tree, can = {};
const render = () => { at = 0; tree = Table({rows, milestones: [], projects: [], allPeople: [], allTeams: [], can, onDone() {}}); };
const draw = (given) => { rows = given; render(); };
const nodes = (node, found = []) => {
  if (Array.isArray(node)) node.forEach((part) => nodes(part, found));
  else if (node && node.parts) { found.push(node); nodes(node.values, found); }
  return found;
};
// um template leva vários componentes: os atributos de um são os que vêm depois dele
const prop = (node, name, from = 0) => node.values[node.parts.findIndex((p, i) => i >= from && i < node.values.length && p.endsWith(" " + name + "="))];
const control = (label) => nodes(tree).flatMap((n) => n.values.flatMap((v, i) => (v === Select || v === Segmented ? [[n, i]] : [])))
  .find(([n, i]) => prop(n, "label", i) === label);
const attr = (label, name) => { const [n, i] = control(label); return prop(n, name, i); };
const pick = (label, value) => { attr(label, "onPick")(value); render(); };
const options = (label) => attr(label, "options").map(([id, text]) => text);
const drawn = () => nodes(tree).filter((n) => n.values[0] === Row).map((n) => prop(n, "row"));
const ids = () => drawn().map((r) => r.id);
// cada linha da tabela, na ordem: o título de um grupo ou o id de uma spec
const table = () => nodes(tree).flatMap((n) => (n.values[0] === Row ? [prop(n, "row").id]
  : n.parts.some((p) => p.includes('class="pf-group"')) ? [n.values[n.parts.findIndex((p) => p.endsWith("<strong>"))]] : []));
const count = (word) => attr("Saúde", "options").find(([, text]) => text === word)[2];
const search = (value) => {
  const [n, i] = nodes(tree).flatMap((n) => n.values.flatMap((v, i) => (v === SearchField ? [[n, i]] : [])))[0];
  prop(n, "onInput", i)(value); render();
};
const context = () => nodes(tree).filter((n) => n.values[0] === Row).filter((n) => prop(n, "context")).map((n) => prop(n, "row").id);
const tree3 = () => [epic("1"), node("2", "feature", {parent: "1", segments: {done: 0, build: 0, design: 1, blocked: 0}}),
  node("3", "story", {parent: "2", title: "Alvo"}), node("4", "story")];
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Table(unittest.TestCase):
    def table(self, body: str) -> None:
        run("portfolio.js", TABLE + body, STUBS, OWN)


class GoneOption(Table):
    def test_a_team_or_type_that_is_no_longer_offered_stops_filtering(self):
        self.table("""
const typed = (id, team, kind) => epic(id, {team, type_id: kind, type: kind.toUpperCase()});
for (const [label, chosen] of [["Time", "B"], ["Tipo", "bug"]]) {
  draw([typed("1", "A", "feat"), typed("2", "B", "bug")]);
  pick(label, chosen);
  assert.deepEqual(ids(), ["2"]);
  draw([typed("1", "A", "feat"), typed("3", "C", "docs")]);
  assert.deepEqual(ids(), ["1", "3"]);
  assert.equal(attr(label, "value"), "");
  pick(label, "");
}
""")


class ByPerson(Table):
    def test_the_filter_is_offered_only_with_two_named_people(self):
        self.table("""
for (const given of [[epic("1")], [epic("1", {person: "Ana"}), epic("2", {person: "Ana"}), epic("3")]]) {
  draw(given);
  assert.equal(control("Responsável"), undefined);
}
draw([epic("1", {person: "Bia"}), epic("2", {person: "Ana"})]);
assert.deepEqual(options("Responsável"), ["Ana", "Bia"]);
""")

    def test_a_choice_leaves_that_persons_epics_and_the_health_counts_follow(self):
        self.table("""
draw([epic("1", {person: "Ana"}), epic("2", {person: "Bia"}), epic("3"), epic("4", {person: "Ana", error: "x", health: "unread"})]);
assert.deepEqual(options("Responsável"), ["Ana", "Bia", "Sem responsável"]);
pick("Responsável", "p:Ana");
assert.deepEqual(ids(), ["1", "4"]);
assert.deepEqual([count("Todos"), count("No prazo"), count("Não julgada")], [2, 1, 1]);
pick("Responsável", "-");
assert.deepEqual(ids(), ["3"]);
assert.equal(count("Todos"), 1);
pick("Responsável", "");
assert.deepEqual(ids(), ["1", "2", "3", "4"]);
""")

    def test_a_name_never_collides_with_the_other_options(self):
        self.table("""
draw([epic("1", {person: "-"}), epic("2", {person: "Bia"}), epic("3")]);
pick("Responsável", "p:-");
assert.deepEqual(ids(), ["1"]);
""")

    def test_a_choice_whose_option_is_gone_filters_nothing(self):
        self.table("""
draw([epic("1", {person: "Ana"}), epic("2", {person: "Bia"}), epic("3", {person: "Cida"})]);
pick("Responsável", "p:Cida");
draw([epic("1", {person: "Ana"}), epic("2", {person: "Bia"})]);
assert.deepEqual(ids(), ["1", "2"]);
assert.equal(attr("Responsável", "value"), "");
pick("Responsável", "p:Bia");
draw([epic("1"), epic("2", {person: "Bia"})]);
assert.deepEqual(ids(), ["1", "2"]);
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
search("alvo");
assert.deepEqual(ids(), ["1", "2", "3"]);
assert.deepEqual(context(), ["1", "2"]);
assert.deepEqual(nodes(tree).flatMap((n) => n.values).filter((v) => typeof v === "string" && v.startsWith("1 de ")), ["1 de 4 specs"]);
""")

    def test_with_more_than_twenty_roots_the_epics_open_folded_and_a_filter_opens_them(self):
        self.table("""
const many = Array.from({length: 20}, (_, i) => node(String(100 + i), "story"));
draw([...tree3(), ...many]);
assert.equal(ids().includes("2"), false);
search("alvo");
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
assert.equal(tags('data-test="bulk-team"').length, 0);
const owner = tags('data-test="bulk-owner"')[0];
await prop(owner, "onChange", owner.parts.findIndex((p) => p.includes("bulk-owner")))({target: {value: "-"}});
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
pick("Saúde", "unread");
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
