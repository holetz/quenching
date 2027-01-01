"""The filters over the lines of the Gantt (spec 3326): one picks the group its mode is made of, the others pick lines, and
what a group says of itself is of the whole group."""
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
from test_portal_filter_bar import LIVE
from test_portal_screens import run

#: Two epics, two teams and two milestones. The feature 9 of epic 7 holds the story 1; the story 2 is of epic 8, and 3 of
#: no epic. The story 4 is concluded and hidden, of epic 8.
DATA = """
const item = (id, extra) => ({id, title: "S" + id, level: "story", state: "design", features: [], epics: [], in_epics: [], team: "Core", team_id: "core",
  person: null, person_id: null, type_id: "feat", type: "Feat", milestones: [], tags: [], start: "2026-01-05", end: "2026-01-09", tasks: null, hidden: false, ...extra});
const items = {
  9: item("9", {level: "feature", epics: ["7"], in_epics: ["7"]}),
  1: item("1", {features: ["9"], in_epics: ["7"], person: "Ana", person_id: "ana", type_id: "bug", tags: ["ux"], milestones: ["m"]}),
  2: item("2", {title: "Alvo", epics: ["8"], in_epics: ["8"], team: "Web", team_id: "web", milestones: ["m", "n"]}),
  3: item("3", {title: "Solta", person: "Bia", person_id: "bia", milestones: ["n"]}),
  4: item("4", {epics: ["8"], in_epics: ["8"], team: "Web", team_id: "web", state: "done", hidden: true, tags: ["api"], milestones: ["n"]})};
const stone = (id, stories) => ({id, name: id, due: "2026-03-01", stories, done: false, situation: null, totals: {total: stories.length, remaining: 1, done: 1}});
const data = {items, epics: [{id: "7", title: "E7"}, {id: "8", title: "E8"}], milestones: [stone("m", ["1", "2"]), stone("n", ["2", "3", "4"])]};
"""
GROUPS = DATA + """
const lines = (mode, filters) => Object.fromEntries(groupsOf(data, mode, filters).map((g) => [g.key, g.rows.map((r) => r.item.id).join()]));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Lines(unittest.TestCase):
    def check(self, body):
        run("portfolio/gantt.js", GROUPS + body)

    def test_the_filter_that_names_the_groups_picks_one_and_the_others_pick_lines(self):
        self.check("""
assert.deepEqual(lines("marcos", {}), {m: "1,2", n: "2,3"});
assert.deepEqual(lines("marcos", {milestone: "n"}), {n: "2,3"});
assert.deepEqual(lines("marcos", {team: "core"}), {m: "1", n: "3"});
assert.deepEqual(lines("epicos", {}), {7: "9", 8: "2", none: "3"});
assert.deepEqual(lines("epicos", {epic: "8"}), {8: "2"});
assert.deepEqual(lines("epicos", {milestone: "n"}), {8: "2", none: "3"});
assert.deepEqual(lines("times", {}), {core: "9,3", web: "2"});
assert.deepEqual(lines("times", {team: "web"}), {web: "2"});
assert.deepEqual(lines("times", {epic: "7"}), {core: "9"});
""")

    def test_a_concluded_spec_of_concluded_epics_is_outside_every_epic(self):
        self.check("""
data.epics = [{id: "7", title: "E7"}];
assert.deepEqual(lines("epicos", {}), {7: "9", none: "2,3"});
assert.match(groupsOf(data, "epicos", {}).find((g) => g.key === "none").sub, /\\S/);
items[4].hidden = false;
assert.deepEqual(lines("epicos", {}), {7: "9", none: "2,3,4"});
""")

    def test_each_filter_chooses_by_the_id_and_a_feature_stays_for_a_story_of_it(self):
        self.check("""
for (const given of [{owner: "ana"}, {type: "bug"}, {tag: "ux"}, {q: "#1"}]) {
  assert.deepEqual([lines("marcos", given), lines("epicos", given), lines("times", given)], [{m: "1"}, {7: "9"}, {core: "9"}], JSON.stringify(given));
}
assert.deepEqual(lines("marcos", {q: "alvo"}), {m: "2", n: "2"});
assert.deepEqual(lines("marcos", {q: "nada"}), {});
""")

    #: The feature 5 is of team Core, of epic 7, and has no owner; its story 6 is of team Web and of Ana, and 10 is
    #: concluded, of Core and of Bia.
    MIXED = """
items[5] = item("5", {level: "feature", epics: ["7"], in_epics: ["7"]});
items[6] = item("6", {features: ["5"], in_epics: ["7"], team: "Web", team_id: "web", person: "Ana", person_id: "ana", type_id: "spike", milestones: ["m"]});
items[10] = item("10", {features: ["5"], in_epics: ["7"], person: "Bia", person_id: "bia", type_id: "chore", state: "done", hidden: true, milestones: ["m"]});
data.milestones[0].stories.push("6", "10");
"""

    def test_times_drops_a_feature_whose_chosen_story_is_of_another_team(self):
        self.check(self.MIXED + """
assert.deepEqual(lines("times", {team: "core", type: "spike"}), {});
assert.deepEqual(lines("times", {team: "core", owner: "ana"}), {core: "9"});   // a 9 fica pela 1, que é da Core
""")

    def test_times_keeps_the_story_in_its_own_team(self):
        self.check(self.MIXED + """
assert.deepEqual(lines("times", {team: "web", type: "spike"}), {web: "6"});
assert.deepEqual(lines("times", {type: "spike"}), {core: "5", web: "6"});
""")

    def test_times_keeps_a_feature_by_itself(self):
        self.check(self.MIXED + """
assert.deepEqual(lines("times", {team: "core", q: "#5"}), {core: "5"});
assert.deepEqual(lines("times", {team: "core", type: "feat"}), {core: "5,9,3"});
""")

    def test_times_keeps_a_feature_by_a_concluded_story_of_the_team(self):
        self.check(self.MIXED + """
assert.deepEqual(lines("times", {team: "core", type: "chore"}), {core: "5"});
""")

    def test_marcos_and_epicos_prove_a_line_by_one_spec(self):
        self.check(self.MIXED + """
assert.deepEqual([lines("marcos", {team: "core", type: "spike"}), lines("epicos", {team: "core", type: "spike"})], [{}, {}]);
assert.deepEqual(lines("marcos", {milestone: "m", team: "web", type: "spike"}), {m: "6"});
assert.deepEqual(lines("epicos", {epic: "7", team: "web", type: "spike"}), {7: "5"});
assert.deepEqual([lines("marcos", {milestone: "n", type: "spike"}), lines("epicos", {epic: "8", type: "spike"})], [{}, {}]);
""")

    def test_a_milestone_with_no_story_stays_when_it_is_the_only_choice(self):
        self.check("""
data.milestones.push(stone("vazio", []));
assert.deepEqual(lines("marcos", {milestone: "vazio"}), {vazio: ""});
""")

    def test_a_group_stays_for_a_chosen_line_that_is_hidden(self):
        self.check("""
assert.deepEqual(lines("marcos", {tag: "api"}), {n: ""});
assert.deepEqual(lines("epicos", {tag: "api"}), {8: ""});
""")

    def test_the_bar_the_counts_and_the_date_of_a_group_are_of_the_whole(self):
        self.check("""
const own = (mode, filters) => Object.fromEntries(groupsOf(data, mode, filters).map((g) => [g.key, {bar: g.bar, sub: g.sub, due: g.due}]));
for (const mode of ["marcos", "epicos", "times"]) {
  const whole = own(mode, {});
  for (const given of [{q: "solta"}, {tag: "ux"}, {q: "alvo"}, {team: "web"}, {milestone: "n"}, {epic: "7"}]) {
    for (const [key, group] of Object.entries(own(mode, given))) assert.deepEqual(group, whole[key], mode + key + JSON.stringify(given));
  }
}
""")

    def test_the_load_picks_people_by_a_chosen_spec_and_cuts_none_of_their_hours(self):
        self.check("""
const spec = (id, person) => ({id, title: "", person, team_id: items[id].team_id, minutes: 60, origin: "recorded", waiting: false, start: "2026-01-05", end: "2026-01-09", chosen: true});
data.load = {teams: [{id: "core"}], specs: [spec("1", "ana"), spec("2", "ana"), spec("3", "bia"), spec("4", null)],
  people: [{id: "ana", name: "Ana", teams: ["core"], weekly_hours: 20}, {id: "bia", name: "Bia", teams: [], weekly_hours: 20}]};
const found = (filters) => { const l = loadRows(data, filters); return [l.rows.map((r) => r.name + r.own.length).join(), l.nobody.length]; };
assert.deepEqual(found({}), ["Ana2,Bia1", 1]);
assert.deepEqual(found({tag: "ux"}), ["Ana2", 0]);
assert.deepEqual(found({epic: "8"}), ["Ana2", 1]);
assert.deepEqual(found({team: "core"}), ["Ana2", 0]);
assert.deepEqual(found({team: "web"}), ["Ana2", 1]);   // o diretório não a declara: vale o time da spec
assert.deepEqual(found({owner: "bia", project: "p"}), ["Bia1", 0]);
""")


    CARGA = """
const spec = (id, person) => ({id, title: "", person, team_id: items[id].team_id, minutes: 60, origin: "recorded", waiting: false, start: "2026-01-05", end: "2026-01-09", chosen: true});
data.load = {teams: [{id: "core"}], specs: [spec("1", "ana"), spec("2", "ana")], people: [{id: "ana", name: "Ana", teams: ["core"], weekly_hours: 20}]};
const found = (filters) => loadRows(data, filters).rows.map((r) => r.name + r.own.length).join();
"""

    def test_carga_drops_a_person_whose_spec_of_the_team_is_not_the_chosen_one(self):
        self.check(self.CARGA + """
assert.equal(found({team: "web", tag: "ux"}), "");
""")

    def test_carga_keeps_a_person_by_one_spec_of_the_team_that_is_chosen(self):
        self.check(self.CARGA + """
assert.equal(found({team: "web", q: "alvo"}), "Ana2");
assert.equal(found({team: "core", tag: "ux"}), "Ana2");
""")


class Drawn(honest.Screens):
    def test_the_view_applies_the_address_and_says_what_its_mode_does_not(self):
        self.node(LIVE + DATA + """
const { GanttView } = await import(ROOT + "/screens/portfolio/gantt.mjs");
const none = { project: [], team: [], owner: [], type: [], epic: [], milestone: [], tag: [] };
const step = (id, specs) => ({ id, name: id, state: "open", day: null, owner: "", critical: false, specs });
const answer = { ...data, today: "2026-01-06", zoom: "week", checking: 0, done: { shown: false }, reason: null, load: { teams: [], people: [], specs: [] },
  steps: [step("a", ["2"]), step("b", ["3"])], offers: { ...none, tag: [{ id: "ux", name: "ux" }], team: [{ id: "web", name: "Web" }] },
  bars: ["1", "2", "3"].map((id) => ({ id, title: "", start: "2026-01-05", end: "2026-01-09", state: "design", depends_on: [], waits_for: [], critical: false, slip_days: 0 })) };
const base = "/api/panels/portfolio/gantt?zoom=week";
routes["/api/panels/portfolio/gantt"] = [answer];
location.hash = "#/portfolio/gantt?team=web&health=late&type=gone";
await show(html`<${GanttView} tick=${0} />`);
const found = (name) => page.all((n) => n.attrs[name]).map((n) => n.attrs[name]);
assert.deepEqual(found("data-bar"), ["2", "2"]);
assert.deepEqual([found("data-step"), found("data-step-row"), found("data-bar-row")], [["a"], ["a"], ["2"]]);
assert.deepEqual(chips(), { team: "Time: Web", type: "Tipo: gone não encontrado aqui", health: "Saúde: Atrasado não se aplica aqui" });
assert.deepEqual([Boolean(by("filter-done")[0].attrs.checked), drawn()], [false, ["text", "team", "owner", "tag", "done"]]);
await fire(by("filter-done")[0], "change", { checked: true });
assert.ok(calls.includes("GET " + base + "&done=1"));
assert.equal(chips().done, "Mostrar concluídas: sim");
await page.all((n) => n.attrs["data-value"] === "carga" || n.text === "Carga").filter((n) => n.on.click)[0].click();
await rest();
assert.equal(chips().done, "Mostrar concluídas: sim não se aplica aqui");
assert.match(page.text, /Nada para desenhar com estes filtros/);
""")


if __name__ == "__main__":
    unittest.main()
