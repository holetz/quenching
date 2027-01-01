"""Small faults of the portal's screens (spec 3315): each rule is read from the shipped module, run in node."""
import _paths  # noqa: F401
import shutil
import unittest
from pathlib import Path

from test_portal_screens import OWN, STUBS, run

SHELL = Path(__file__).resolve().parent.parent / "assets" / "portal" / "shell"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BulkProjects(unittest.TestCase):
    def test_a_project_every_chosen_spec_only_inherits_is_not_offered(self):
        line = next(row for row in (SHELL / "js" / "projects.js").read_text("utf-8").splitlines()
                    if row.startswith("export const heldThrough"))
        run("portfolio.js", """
const inherited = {direct: false}, direct = {direct: true};
const holding = {projects: [{id: "all", holds: {1: inherited, 2: inherited}}, {id: "one", holds: {1: inherited}},
                            {id: "own", holds: {1: direct, 2: inherited}}, {id: "none", holds: {}}]};
const all = holding.projects.map((p) => ({id: p.id}));
assert.deepEqual(bulkProjects(all, holding, ["1", "2"]).map((p) => p.id), ["one", "own", "none"]);
assert.deepEqual(bulkProjects(all, null, ["1"]), []);
""" , stubs=STUBS + line.removeprefix("export ") + "\n", own=OWN + ("heldThrough",))

@unittest.skipUnless(shutil.which("node"), "node is not installed")
class EpicOutlookRequest(unittest.TestCase):
    def test_the_epic_row_draws_the_request_to_copy_only_when_there_is_one(self):
        run("portfolio.js", r"""
const drawn = (command) => JSON.stringify(Outlook({outlook: {forecast_off: "Sem previsão", command}}));
assert.match(drawn("/quenching-specs po x"), /\/quenching-specs po x/);
assert.doesNotMatch(drawn(null), /quenching-specs/);
""")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BulkAddWithoutTheRead(unittest.TestCase):
    """A project is picked and `project-holding` is missing: "Adicionar" waits, so the choice is not sent away."""

    def bar(self, read: str, body: str) -> None:
        # `useState` hands `Table` its first two states, the picked rows and what the bar is going to add
        run("portfolio.js", """
let seed = [];
const useState = (init) => [seed.length ? seed.shift() : init, () => {}];
const useResource = () => (""" + read + """);
const bar = (projects) => {
  seed = [["1"], {milestones: ["m1"], projects}];
  const out = Table({rows: [{id: "1", title: "a", segments: {done: 0, build: 1, design: 0, blocked: 0}}],
    filters: {}, offers: {}, milestones: [{id: "m1", name: "M"}], projects: [{id: "p1"}], allPeople: [], allTeams: [], can: {place: true}});
  return out.slice(out.indexOf('data-test="bulk-place"')).split(">")[0];
};
""" + body, own=OWN + ("useState", "useResource", "heldThrough"))

    def check(self, read: str) -> None:
        self.bar(read, """
assert.match(bar(["p1"]), /disabled=true/);
assert.match(bar([]), /^data-test="bulk-place"/);      // a milestone alone is still added
assert.doesNotMatch(bar([]), /disabled=true/);
""")

    def test_a_failed_read_holds_the_add_of_a_picked_project(self):
        self.check('{data: null, error: {message: "falhou"}}')

    def test_a_pending_read_holds_the_add_of_a_picked_project(self):
        self.check('{data: null, error: null}')


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class StateFocus(unittest.TestCase):
    def test_a_lost_focus_goes_to_a_state_button_and_a_held_one_stays(self):
        run("portfolio/projeto.js", """
let taken = 0, asked = "";
const body = {}, button = {focus: () => { taken += 1; }};
const page = (held) => ({body, activeElement: held, querySelector: (q) => { asked = q; return button; }});
refocusState(page(body));
refocusState(page(null));
refocusState(page({isConnected: false}));
assert.equal(taken, 3);
refocusState(page({isConnected: true}));
assert.equal(taken, 3);
assert.match(asked, /project-reactivate/);
""")

@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TodayLabel(unittest.TestCase):
    def test_the_timeline_opens_with_the_whole_label_of_today_in_sight(self):
        run("portfolio/gantt.js", """
assert.equal(todayScroll(1000, 800, 90), 400);      // sobra lugar: hoje a três quartos
assert.equal(todayScroll(1000, 160, 90), 930);      // estreito: o rótulo de 90 cabe à direita de hoje
assert.equal(todayScroll(1000, 60, 90), 1000);      // menor que o rótulo: hoje na borda esquerda
assert.equal(todayScroll(20, 800, 90), 0);
""")


class LoadRows(unittest.TestCase):
    def test_the_load_subtitle_wraps_and_the_label_of_today_has_room_above_the_first_row(self):
        css = (SHELL / "portal.css").read_text("utf-8")
        self.assertIn(".gantt-row[data-load] .gantt-name .sub { white-space: normal; }", css)
        self.assertIn(".gantt-head + [data-load] .load { top: 20px; }", css)

class Words(unittest.TestCase):
    def test_a_label_of_a_field_never_breaks_inside_a_word(self):
        css = (SHELL / "portal.css").read_text("utf-8")
        rule = next(row for row in css.splitlines() if row.startswith(".field {"))
        self.assertIn("overflow-wrap: normal", rule)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_count_of_one_is_said_in_the_singular(self):
        run("portfolio.js", """
const counts = (done, open) => ({done, build: open, design: 0, blocked: 0});
assert.equal(doneText({segments: counts(1, 0)}), "1 de 1 concluída");
assert.equal(doneText({segments: counts(1, 1)}), "1 de 2 concluídas");
""")


if __name__ == "__main__":
    unittest.main()
