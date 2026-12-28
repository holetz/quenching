"""The legend of the Gantt and of Projeto names what the rows drawn hold, and nothing else (spec 3267)."""
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_screens import OWN, STUBS, run

PROJECT_STUBS = STUBS + "const useState = (v) => [v, () => {}];\nconst scale = () => ({});\n"

ROWS = """
const item = (id, state, extra) => ({id, state, start: null, end: null, recorded: null, ...extra});
const planned = item("1", "done", {start: "2026-01-05", end: "2026-01-09"});
const waiting = item("2", "blocked", {recorded: {start: "2026-01-12", end: "2026-02-01", kind: "waiting"}});
const group = (key, rows, extra) => ({key, rows: rows.map((i) => ({item: i})), bar: null, due: null, ...extra});
const axis = scale(["2026-01-05"], "2026-02-01", "week");
const all = () => true;
const marks = (groups, opts = {}) => [...drawnIn(groups, axis, {open: all, ...opts})].sort();
const said = (groups, opts) => Legend({group: "Marco", marks: drawnIn(groups, axis, {open: all, ...opts})}) || "";
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FromWhatIsDrawn(unittest.TestCase):
    def check(self, body):
        run("portfolio/gantt.js", ROWS + body)

    def test_it_names_the_states_and_kinds_of_the_rows_and_no_other(self):
        self.check("""
assert.deepEqual(marks([group("a", [planned])]), ["done", "planned"]);
const words = said([group("a", [planned, waiting])]);
for (const word of ["Concluída", "Bloqueada", "Planejado", "Esperando"]) assert.match(words, new RegExp(word));
for (const word of ["Sem merge", "Não lida", "Registrado", "Marco", "Etapa humana", "destaque"]) assert.doesNotMatch(words, new RegExp(word));
""")

    def test_a_collapsed_group_shows_only_its_own_bar_and_goal(self):
        self.check("""
const held = group("a", [waiting], {bar: {start: "2026-01-05", end: "2026-01-09", share: 0}, due: "2026-01-09"});
assert.deepEqual(marks([held], {open: () => false}), ["goal", "group", "planned"]);
""")

    def test_a_human_step_and_a_cut_bar_are_named_only_when_drawn(self):
        self.check("""
const steps = [{id: "s", state: "done", day: null}];
assert.deepEqual(marks([], {steps}), ["step"]);
assert.deepEqual(marks([], {steps, missing: true}), []);
assert.deepEqual(marks([], {steps, open: () => false}), []);
assert.equal(said([]), "");
const old = item("3", "build", {recorded: {start: "2020-01-01", end: "2026-01-09", kind: "recorded"}});
assert.match(said([group("a", [old])]), /começa antes/);
""")

    def test_the_load_names_only_the_tones_of_its_cells(self):
        self.check("""
const axis2 = scale(["2026-01-05"], "2026-01-05", "week");
const first = Date.parse("2026-01-05T00:00:00Z");
const row = {id: "a", name: "Ana", hours: 20, own: [], estimated: 0, weeks: new Map([[first, 1500]])};
const drawn = Load({data: {today: "2026-01-05", zoom: "week"}, axis: axis2, load: {rows: [row], waiting: [], nobody: []}});
const legend = drawn.slice(drawn.indexOf('data-test="load-legend"'), drawn.indexOf('data-test="load-notes"'));
assert.match(legend, /acima do limite/);
for (const word of ["até metade", "perto do limite", "no limite", "destaque"]) assert.doesNotMatch(legend, new RegExp(word));
""")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Projeto(unittest.TestCase):
    def test_the_screen_draws_the_same_legend_function_over_its_own_groups(self):
        run("portfolio/projeto.js", """
const drawn = Timeline({today: "2026-02-01", project: {milestones: [], loose: [], composites: [], steps: [{id: "s"}]}});
assert.match(drawn, /Legend/);
""", stubs=PROJECT_STUBS, own=OWN + ("useState", "scale"))


if __name__ == "__main__":
    unittest.main()
