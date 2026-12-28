"""The detail panel the shell hosts beside the screen (spec 3261). The shipped modules run in node over the small DOM of
`test_portal_honest_read`, with the frame of `test_portal_narrow` and a history of hash addresses."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
from test_portal_narrow import FRAME
from test_portal_shell import SHELL

HISTORY = """
const entries = [{ hash: "", state: null }];
let at = 0;
const fire = () => { for (const run of [...(heard.hashchange || [])]) run(); };
globalThis.Event = class { constructor(type) { this.type = type; } };
window.dispatchEvent = (event) => { for (const run of [...(heard[event.type] || [])]) run(event); };
globalThis.history = {
  get state() { return entries[at].state; },
  replaceState(state, _, url) { entries[at] = { state, hash: url }; location.hash = url; },
  go(n) { at += n; location.hash = entries[at].hash; fire(); },
};
const goTo = async (hash) => { entries.splice(at + 1); entries.push({ hash, state: null }); at += 1; location.hash = hash; fire(); await rest(); };
const arrive = (hash) => { entries[0].hash = hash; location.hash = hash; };
const panels = () => by("detail-panel", root);
const data = () => shell(tarefas(), panel("portfolio", "Portfólio", [["", "Portfólio"], ["marcos", "Marcos"]]));
"""


class Frame(honest.Screens):
    def shell(self, body: str) -> None:
        self.node(FRAME + HISTORY + body + "\nprocess.exit(0);")


class Address(Frame):
    def test_the_address_opens_the_panel_beside_the_screen_and_the_button_closes_it(self):
        self.shell("""
await open(data());
await goTo("#/tarefas/board");
const screen = one("screen");
const opener = make("a");
document.activeElement = opener;
await goTo("#/tarefas/board?d=spec:12");
assert.equal(panels().length, 1);
assert.equal(panels()[0].attrs["data-kind"], "spec");
assert.equal(panels()[0].attrs["data-item"], "12");
assert.equal(document.activeElement, panels()[0]);
assert.equal(one("screen"), screen);   // the screen behind stays mounted
await click(one("detail-close"));
assert.equal(panels().length, 0);
assert.equal(location.hash, "#/tarefas/board");
assert.equal(at, 1);                    // Back, not a new entry
assert.equal(document.activeElement, opener);
""")

    def test_escape_and_back_close_it_and_another_item_is_closed_in_one_step(self):
        self.shell("""
await open(data());
await goTo("#/tarefas/board");
await goTo("#/tarefas/board?d=spec:1");
await goTo("#/tarefas/board?d=milestone:m1");
assert.equal(panels()[0].attrs["data-item"], "m1");
await press("Escape");
assert.equal(panels().length, 0);
assert.equal(at, 1);
await goTo("#/tarefas/board?d=project:p1");
history.go(-1);
await rest();
assert.equal(panels().length, 0);
""")

    def test_escape_in_a_dialog_or_a_field_with_text_leaves_it_open(self):
        self.shell("""
await open(data());
await goTo("#/tarefas/board?d=spec:1");
await press("Escape", { value: "rascunho" });
assert.equal(panels().length, 1);
document.querySelector = () => make("div");
await press("Escape");
assert.equal(panels().length, 1);
""")

    def test_a_shared_link_closes_by_dropping_the_item(self):
        self.shell("""
arrive("#/tarefas/board?d=spec:7");
await open(data());
assert.equal(panels()[0].attrs["data-item"], "7");
await click(one("detail-close"));
assert.equal(panels().length, 0);
assert.equal(location.hash, "#/tarefas/board");
""")

    def test_the_old_addresses_open_the_item(self):
        for old, now, kind, item in (("#/tarefas/spec:12", "#/tarefas/board?d=spec:12", "spec", "12"),
                                     ("#/tarefas/epic%3A4", "#/portfolio?d=spec:4", "spec", "4"),
                                     ("#/portfolio/marcos/m1", "#/portfolio/marcos/m1?d=milestone:m1", "milestone", "m1")):
            with self.subTest(old=old):
                self.shell(f"""
arrive("{old}");
await open(data());
assert.equal(location.hash, "{now}");
assert.equal(panels()[0].attrs["data-kind"], "{kind}");
assert.equal(panels()[0].attrs["data-item"], "{item}");
""")

    def test_a_project_address_still_only_selects_it(self):
        self.shell("""
arrive("#/portfolio/projeto/p1");
await open(data());
assert.equal(panels().length, 0);
assert.equal(location.hash, "#/portfolio/projeto/p1");
""")


class Layout(unittest.TestCase):
    def test_up_to_1100_px_the_panel_covers_the_content(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        self.assertRegex(sheet, r"@media \(max-width: 1100px\) \{\s*\.detail \{ position: fixed")


if __name__ == "__main__":
    unittest.main()
