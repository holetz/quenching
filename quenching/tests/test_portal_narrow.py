"""The side menu of a narrow screen and what the search says (spec 3032). The shipped shell runs in node over the DOM
of `test_portal_honest_read`, with the frame's events added."""
import json
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
from test_portal_shell import SHELL

FRAME = """
const heard = {};
window.addEventListener = (type, run) => (heard[type] ||= new Set()).add(run);
window.removeEventListener = (type, run) => heard[type] && heard[type].delete(run);
window.scrollTo = () => {};
globalThis.history = { state: null, replaceState(state, _, hash) { this.state = state; location.hash = hash; } };
const root = make("div");
const proto = Object.getPrototypeOf(root);
proto.focus = function () { document.activeElement = this; };
document.getElementById = () => root;
document.documentElement = make("html");
document.body = make("body");
document.querySelector = () => root.all((n) => n.attrs["aria-modal"] === "true")[0] || null;
globalThis.Element = class {};
globalThis.matchMedia = () => ({ matches: false });
Object.defineProperty(globalThis, "navigator", { value: { onLine: true } });
const panel = (id, title, links, summary = {}) => ({ id, title, section: "work", screen: "", writes: [],
  links: links.map(([view, title]) => ({ view, title, icon: "board" })), summary: { waiting: 0, state: "ok", text: "", ...summary } });
const shell = (...panels) => ({ project: "loja", root: "/loja", sections: ["work"], panels, inbox: [], read_only: true,
  brand: { name: "loja", logo: "" }, store: "git", refreshedAt: 1, refreshing: false, unsent: null });
const tarefas = (summary) => panel("tarefas", "Specs", [["board", "Board"], ["decide", "Esperando"]], summary);
const open = async (data = shell(tarefas())) => {
  routes["/api/shell"] = [data]; routes["/api/frame"] = [data];
  await import(ROOT + "/js/shell.mjs");
  await rest();
};
const one = (name) => by(name, root)[0];
const tagged = (name) => root.all((n) => n.localName === name);
const menu = () => root.all((n) => (n.attrs.class || "").split(" ").includes("side"))[0];
const press = async (key, target = root) => {
  const event = { key, target, preventDefault() { this.defaultPrevented = true; } };
  for (const run of [...(heard.keydown || [])]) run(event);
  await rest();
};
const click = async (node) => { await node.click(); await rest(); };
const search = async (query) => {
  await click(one("open-palette"));
  const input = tagged("input")[0];
  input.value = query;
  const [type, run] = input.on.input;
  run.call(input, { type, target: input });
  await rest();
};
const said = () => root.text.replace(/\\s+/g, " ");
"""


class Narrow(honest.Screens):
    def shell(self, body: str) -> None:
        self.node(FRAME + body + "\nprocess.exit(0);")

    def test_the_menu_opens_by_its_button_and_escape_gives_the_focus_back(self):
        self.shell("""
await open();
const opener = one("menu");
assert.equal(opener.attrs["aria-expanded"], "false");
assert.equal(opener.attrs["aria-controls"], menu().attrs.id);
assert.doesNotMatch(menu().attrs.class, /open/);
await click(opener);
assert.equal(opener.attrs["aria-expanded"], "true");
assert.match(menu().attrs.class, /open/);
await press("Escape");
assert.equal(opener.attrs["aria-expanded"], "false");
assert.equal(document.activeElement, opener);
""")

    def test_choosing_a_screen_closes_the_menu_and_moves_to_the_content(self):
        self.shell("""
await open();
const link = () => tagged("a").find((n) => n.attrs["data-view"] === "board");
await click(one("menu"));
await click(link());   // the screen already shown: no hash change
assert.equal(one("menu").attrs["aria-expanded"], "false");
assert.equal(document.activeElement.attrs.id, "main-content");
""")

    def test_escape_in_the_search_leaves_the_menu_as_it_was(self):
        self.shell("""
await open();
await click(one("menu"));
await click(one("open-palette"));
await press("Escape", tagged("input")[0]);
assert.equal(one("menu").attrs["aria-expanded"], "true");
""")

    def test_only_a_narrow_screen_hides_the_menu_and_shows_its_button(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        narrow = re.search(r"@media \(max-width: 720px\) \{(.*?)\n\}", sheet, re.S).group(1)
        self.assertRegex(narrow, r"\.side \{[^}]*display: none")
        self.assertRegex(narrow, r"\.side\.open \{ display: flex")
        self.assertRegex(narrow, r"\.top \.menu-btn \{ display: flex")
        self.assertRegex(sheet, r"(?m)^\.top \.menu-btn \{ display: none")


class BesideThePanel(unittest.TestCase):
    """The detail panel narrows the content of a wide window: what a table needs follows its container."""

    def test_every_table_is_inside_a_container_that_scrolls_it(self):
        for source in sorted([*(SHELL / "screens").rglob("*.js"), SHELL / "js" / "parts.js", SHELL / "js" / "markdown.js"]):
            text = source.read_text("utf-8")
            for found in re.finditer(r"<table\b", text):
                with self.subTest(source=source.name, at=found.start()):
                    self.assertRegex(text[:found.start()][-260:], r"(scroll-x|help-scroll|cfg-scroll)[^\n]*>(<[^<]*)?$")

    def test_the_gantt_narrows_its_names_by_its_own_width(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        self.assertRegex(sheet, r"(?m)^\.gantt \{ container-type: inline-size;")
        self.assertRegex(sheet, r"@container \(max-width: \d+px\) \{ \.gantt-left \{")
        self.assertNotRegex(sheet, r"@media \(max-width: \d+px\) \{ \.gantt-left \{")


class Search(honest.Screens):
    shell = Narrow.shell
    BOARD = {"columns": [{"cards": [{"id": str(n), "title": f"extrato {n}"} for n in range(1, 21)]}], "epics": []}

    def test_a_cut_list_says_how_many_it_shows_of_how_many(self):
        self.shell(f"""
routes["/api/panels/tarefas/board"] = [{json.dumps(self.BOARD)}];
await open();
await search("extrato");
assert.equal(tagged("li").filter((n) => n.attrs.role === "option").length, 12);
assert.match(said(), /Mostrando 12 de 20/);
""")

    def test_a_whole_list_says_nothing_more(self):
        self.shell(f"""
routes["/api/panels/tarefas/board"] = [{json.dumps(self.BOARD)}];
await open();
await search("extrato 7");
assert.doesNotMatch(said(), /Mostrando|não foram buscadas/);
""")

    def test_a_board_that_was_not_read_is_never_nothing_found(self):
        self.shell("""
routes["/api/panels/tarefas/board"] = [[500, { message: "o store não abriu" }]];
await open();
await search("extrato");
assert.match(said(), /As specs não foram buscadas: o store não abriu/);
assert.doesNotMatch(said(), /Nada encontrado/);
""")

    def test_an_unavailable_panel_says_the_specs_were_not_searched(self):
        self.shell("""
await open(shell(tarefas({ state: "unknown", reason: "sem store" })));
await search("extrato");
assert.match(said(), /As specs não foram buscadas: sem store/);
assert.doesNotMatch(said(), /Nada encontrado/);
""")


if __name__ == "__main__":
    unittest.main()
