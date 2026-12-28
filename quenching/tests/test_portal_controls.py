"""The portal controls lead where they say, and the words beside them read right (spec 3288)."""
import shutil
import unittest
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_screens import OWN, SCREENS, STUBS, run

SHELL = SCREENS.parent
HREFS = STUBS + "const detailHref = (kind, id) => `#/here?d=${kind}:${id}`;\nconst specHref = (id) => detailHref('spec', id);\n"


class Gantt(unittest.TestCase):
    def test_the_button_names_the_screen_it_opens(self):
        text = (SCREENS / "portfolio" / "gantt.js").read_text("utf-8")
        self.assertIn('href="#/portfolio">${tr("Ver no Portfólio")}', text)
        self.assertNotIn("Priorizar", text)


class Chip(unittest.TestCase):
    def test_the_milestone_chip_of_a_card_sits_above_the_link_that_covers_the_card(self):
        css = (SHELL / "portal.css").read_text("utf-8")
        self.assertIn(".card-marcos a.chip-marco { position: relative; z-index: 1; }", css)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Links(unittest.TestCase):
    def test_a_linked_milestone_opens_over_the_project(self):
        run("portfolio/projeto.js", """
const out = Links({p: {linked: {epics: [], milestones: [{id: "m1", title: "M"}], specs: []}}, writable: false});
assert.match(out, /href=#\\/here\\?d=milestone:m1/);
""", stubs=HREFS, own=OWN + ("detailHref", "specHref"))


if __name__ == "__main__":
    unittest.main()
