"""The portal controls lead where they say, and the words beside them read right (spec 3288)."""
import shutil
import subprocess
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_screens import OWN, SCREENS, STUBS, run

SHELL = SCREENS.parent
HREFS = STUBS + "const detailHref = (kind, id) => `#/here?d=${kind}:${id}`;\nconst specHref = (id) => detailHref('spec', id);\n"


class Gantt(unittest.TestCase):
    def test_the_button_names_the_screen_it_opens(self):
        text = (SCREENS / "portfolio" / "gantt.js").read_text("utf-8")
        self.assertIn('href=${carried("#/portfolio")}>${tr("Ver no Portfólio")}', text)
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


class Entregas(unittest.TestCase):
    def test_the_simulation_lays_out_its_label_and_its_result_apart_from_the_button(self):
        css = (SHELL / "portal.css").read_text("utf-8")
        self.assertIn(".form label.field { align-items: stretch; }", css)
        self.assertIn(".after-form { margin-top: 12px; }", css)
        self.assertIn('class="after-form"', (SCREENS / "entregas.js").read_text("utf-8"))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Singular(unittest.TestCase):
    def test_one_part_of_a_progress_chart_is_said_in_the_singular(self):
        kit = (SHELL / "js" / "kit.js").read_text("utf-8")
        words = kit[kit.index("export const SEGMENT_WORD"):kit.index("// Os painéis cujo resumo")]
        source = ("const tr = (s) => s;\n" + words.split("// O endereço")[0].replace("export ", "")
                  + "console.log([segmentWord('blocked', 1), segmentWord('done', 1), segmentWord('blocked', 2)].join('|'))")
        done = subprocess.run(["node", "--input-type=module"], input=source, capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        self.assertEqual("bloqueada|concluída|bloqueadas", done.stdout.strip(), done.stderr)


if __name__ == "__main__":
    unittest.main()
