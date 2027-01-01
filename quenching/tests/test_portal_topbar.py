"""The top right of the frame (spec 3256): the refresh and its state, whom the portal is open as and the read-only mark;
no screen ends in a footer and the menu ends with its screens. The shipped shell runs in node, as in
`test_portal_narrow`."""
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_narrow as narrow
from test_portal_shell import OWN_JS, SHELL

SETUP = """
const data = (more) => ({ ...shell(tarefas()), read_only: false, refreshedAt: Date.now(), ...more });
const state = () => one("freshness").text.trim();
const label = () => one("refresh").attrs["aria-label"];
const fire = async (name, target) => { for (const run of [...(heard[name] || [])]) run({ type: name, target }); await rest(); };
proto.contains = function (node) { return node === this || this.childNodes.some((c) => c.contains(node)); };
"""


class TopBar(honest.Screens):
    def shell(self, body: str) -> None:
        self.node(narrow.FRAME + SETUP + body + "\nprocess.exit(0);")

    def test_the_refresh_says_its_age_in_the_top_bar(self):
        for at, said in (("null", "Ainda não atualizado"), ("Date.now()", "Atualizado agora"),
                         ("Date.now() - 5 * 60000", "Atualizado há 5 min"), ("Date.now() - 3 * 3600000", "Atualizado há 3 h")):
            with self.subTest(at=at):
                self.shell(f"""
await open(data({{ refreshedAt: {at} }}));
assert.equal(state(), "{said}");
assert.equal(label(), "Atualizar. {said}");
assert.ok(tagged("header")[0].all((n) => n.attrs["data-test"] === "refresh").length);
assert.equal(menu().all((n) => n.attrs["data-test"] === "refresh").length, 0);
""")

    def test_a_refresh_that_runs_then_fails_is_said_and_keeps_its_reason_under_the_bar(self):
        self.shell("""
await open(data());
let done;
const held = new Promise((answer) => { done = answer; });
const fetched = globalThis.fetch;
globalThis.fetch = async (url, options) => { if (String(url).includes("/api/refresh")) await held; return fetched(url, options); };
routes["/api/refresh"] = [[500, { message: "o remoto não respondeu" }]];
await click(one("refresh"));
assert.equal(state(), "Atualizando…");
assert.equal(String(one("refresh").attrs["aria-busy"]), "true");
done();
await rest(400);
assert.equal(state(), "A atualização falhou");
assert.equal(label(), "Atualizar. A atualização falhou. Atualizado agora");
assert.equal(one("refresh-error").attrs.role, "alert");
assert.match(one("refresh-error").text, /o remoto não respondeu/);
assert.equal(tagged("main")[0].all((n) => n.attrs["data-test"] === "refresh-error").length, 1);
assert.equal(one("menu").attrs["aria-label"], "Menu");
""")

    def test_offline_is_said(self):
        self.shell("""
await open(data());
await fire("offline");
assert.equal(state(), "Sem conexão");
""")

    def test_counts_that_could_not_be_read_again_are_said_on_the_page(self):
        self.shell("""
await open(data());
routes["/api/shell"] = [[500, { message: "o store quebrou" }]];
await click(one("refresh"));
await rest(400);
assert.match(one("shell-failed").text, /contagens do portal não puderam ser lidas.*o store quebrou/);
assert.match(one("refresh").all((n) => (n.attrs.class || "").includes("fresh-dot"))[0].attrs.class, /dot-critical/);
""")

    def test_the_user_is_one_letter_and_the_menu_lists_the_name_and_the_person(self):
        self.shell("""
await open(data({ user: { name: "anaf", person: "érica Ficticia" } }));
const user = one("user");
assert.equal(user.attrs["aria-label"], "Usuário: anaf (érica Ficticia)");
assert.equal(user.text.trim(), "É");
await click(user);
assert.match(one("user-menu").text.replace(/\\s+/g, " "), /Nome anaf Pessoa no diretório érica Ficticia/);
await click(user);
assert.equal(by("user-menu", root).length, 0);
""")

    def test_the_letter_is_a_whole_code_point_of_the_git_name_without_a_person(self):
        for name, letter in (("ana", "A"), ("e\\u0301ric", "É"), ("\\u{1F980} caranguejo", "\\u{1F980}")):
            with self.subTest(name=name):
                self.shell(f"""
await open(data({{ user: {{ name: "{name}", person: "" }} }}));
assert.equal(one("user").text.trim(), "{letter}");
""")

    def test_the_letter_skips_the_characters_that_draw_nothing(self):
        for name, letter in (("\\u202Eana", "A"), ("\\u200Bbia", "B"), ("\\u200B \\u202E\\u00e9rico", "\\u00c9")):
            with self.subTest(name=name):
                self.shell(f"""
await open(data({{ user: {{ name: "{name}", person: "" }} }}));
assert.equal(one("user").text.trim(), "{letter}");
""")
        self.shell("""
await open(data({ user: { name: "\\u200B\\u202E", person: "" } }));
assert.equal(one("user").text.trim(), "");
assert.equal(one("user").all((n) => n.localName === "svg").length, 1);
""")

    def test_one_top_bar_menu_at_a_time_and_tab_out_closes_it(self):
        # `click` is what Enter and Space send; `focusin` is where Tab arrives; `pointerdown` is the mouse.
        self.shell("""
await open(data({ user: { name: "ana", person: "" } }));
const shown = () => [by("user-menu", root).length, by("notices-menu", root).length];
for (const type of ["click", "focusin", "pointerdown"]) {
  for (const [first, second, left] of [["user", "notices", [0, 1]], ["notices", "user", [1, 0]]]) {
    await click(one(first));
    await click(one(second));
    await fire(type, one(second));
    assert.deepEqual(shown(), left, type);
    await fire("focusin", one(second + "-menu"));
    assert.deepEqual(shown(), left, "the focus inside the menu keeps it");
    await fire("focusin", tagged("main")[0]);
    assert.deepEqual(shown(), [0, 0], "Tab out closes it");
  }
}
""")

    def test_a_git_with_no_name_says_how_to_set_it(self):
        self.shell("""
await open(data({ user: { name: "", person: "" } }));
assert.equal(one("user").attrs["aria-label"], "Usuário: Sem identidade no git");
assert.equal(one("user").text.trim(), "");
assert.equal(one("user").all((n) => n.localName === "svg").length, 1);
await click(one("user"));
assert.match(one("user-menu").text, /git config user\\.name "Seu Nome"/);
""")

    def test_a_name_with_markup_is_text(self):
        self.shell("""
await open(data({ user: { name: "<img src=x onerror=alert(1)>", person: "" } }));
assert.equal(tagged("img").length, 0);
assert.match(one("user").attrs["aria-label"], /<img src=x onerror=alert\\(1\\)>/);
await click(one("user"));
assert.match(one("user-menu").text, /<img src=x onerror=alert\\(1\\)>/);
assert.equal(tagged("img").length, 0);
""")

    def test_a_portal_that_names_nobody_shows_no_user(self):
        self.shell("""
await open(data());
assert.equal(by("user", root).length, 0);
""")

    def test_only_a_read_only_portal_says_it(self):
        self.shell("""
await open(data());
assert.equal(by("read-only", root).length, 0);
""")
        self.shell("""
await open(data({ read_only: true }));
assert.equal(one("read-only").text, "só leitura");
""")

    def test_new_story_is_in_the_menu_on_requests_too_unless_the_role_or_the_portal_forbids(self):
        for route, more, links in (("#/solicitacoes", "{}", 1), ("#/solicitacoes/1", "{}", 1),
                                   ("#/solicitacoes", "{ denied: { 'tarefas/capture': 'dev' } }", 0),
                                   ("#/solicitacoes", "{ read_only: true }", 0)):
            with self.subTest(route=route, more=more):
                self.shell(f"""
location.hash = "{route}";
await open(data({{ panels: [{{ ...tarefas(), writes: ["capture"] }}], ...{more} }}));
assert.equal(by("nav-new", root).length, {links});
""")

    def test_no_footer_and_nothing_about_the_project_at_the_foot_of_the_menu(self):
        self.shell("""
await open(data({ panels: [{ ...tarefas(), source: "o store", cli: "cq specs board" }] }));
assert.equal(tagged("footer").length, 0);
assert.doesNotMatch(said(), /Fonte|CLI:|cq specs board|Escritas|Store|loja\\b.*git/);
""")
        for source in [*OWN_JS, SHELL / "portal.css"]:
            self.assertIsNone(re.search(r"ScreenFooter|screen-footer|nav-foot", source.read_text("utf-8")), source.name)

    def test_a_card_names_no_source_and_draws_a_floor_small_beside_its_number(self):
        self.shell("""
const { Kpi } = await import(ROOT + "/js/kit.mjs");
await open();
const draw = async (props) => { const box = make("div"); render(html`<${Kpi} ...${props} />`, box); await rest(); return box; };
for (const more of [{}, { unread: "o store quebrou", retry: () => {} }]) {
  const card = await draw({ label: "Concluídas", value: "ao menos 57", source: "cq specs activity", ...more });
  assert.doesNotMatch(card.text, /fonte|cq specs activity/);
  const kpi = (cls) => card.all((n) => n.attrs.class === cls)[0];
  assert.equal(kpi("kpi-floor").text.trim(), "ao menos");
  assert.equal(kpi("num").text.trim(), "57");
  if (more.unread) assert.match(card.text, /o store quebrou/);
}
const plain = await draw({ label: "Specs", value: 23 });
assert.equal(plain.all((n) => n.attrs.class === "kpi-floor").length, 0);
""")
        sheet = (SHELL / "portal.css").read_text("utf-8")
        self.assertNotRegex(sheet, r"\.kpi-value[^{]*\{[^}]*white-space: nowrap")

    def test_the_narrow_bar_keeps_the_state_for_the_reader_and_the_user_is_round_at_every_width(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        small = re.search(r"@media \(max-width: 720px\) \{(.*?)\n\}", sheet, re.S).group(1)
        self.assertRegex(small, r"\.fresh-state, \.fresh-word \{\s*position: absolute")
        self.assertRegex(small, r"\.fresh-dot \{ display: block")
        self.assertNotRegex(small, r"\.who")
        self.assertRegex(sheet, r"\.who-mark \{[^}]*border-radius: 50%")
        self.assertNotRegex(sheet, r"who-text|who-name|who-initials")
        self.assertRegex(sheet, r"(?m)^\.top \{[^}]*height: 48px")


if __name__ == "__main__":
    unittest.main()
