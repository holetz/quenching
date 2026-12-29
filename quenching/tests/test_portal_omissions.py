"""What a screen of the portal left out without saying so (spec 3340)."""
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_gantt_bars import check
from test_portal_gantt_done import ITEMS


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Gantt(unittest.TestCase):
    def test_an_open_spec_of_a_concluded_epic_is_outside_every_epic(self):
        check(ITEMS + """
const story = {...open, epics: ["99"]};
const feature = spec("9", {level: "feature", epics: ["99"]});
const groups = groupsOf(data({2: story, 9: feature, 3: spec("3", {features: ["9"], epics: []})}), "epicos", {});
assert.deepEqual(groups.map((g) => [g.key, g.rows.map((r) => r.item.id)]), [["none", ["9", "2"]]]);
assert.deepEqual(groupsOf(data({1: {...done, epics: ["99"]}}), "epicos", {}), []);
""")

    def test_times_and_outside_epics_say_how_many_concluded_lines_they_hide(self):
        check(ITEMS + """
const [team] = groupsOf(data({1: done, 2: open}), "times", {});
assert.equal(team.sub, "1 linha · 1 concluída oculta");
const [only] = groupsOf(data({1: done}), "times", {});
assert.deepEqual([only.key, only.rows.length, only.sub], ["t", 0, "0 linhas · 1 concluída oculta"]);
const [outside] = groupsOf({...data({1: {...done, epics: []}, 2: {...open, epics: []}}), epics: []}, "epicos", {});
assert.equal(outside.sub, "1 linha · 1 concluída oculta");
const [lit] = groupsOf(data({1: {...done, hidden: false}}), "times", {});
assert.equal(lit.sub, "1 linha");
""")


if __name__ == "__main__":
    unittest.main()
