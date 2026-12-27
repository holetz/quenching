"""What the shell draws of an extension (spec 3078): its sections, its screens and styles, what its counts do not know, and
a screen that fails. The shipped shell runs in node over the DOM of `test_portal_narrow`."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_narrow as narrow

HOST = """
document.head = make("head");
globalThis.html = html;
globalThis.kit = await import(ROOT + "/js/kit.mjs");
const code = (body) => "data:text/javascript," + encodeURIComponent(body);
const guest = (id, title, over = {}, summary = {}) => ({ ...panel(id, title, [["", title]], summary), section: "engineering", extension: "acme",
  screen: code(`export default () => html\\`<p>the ${id} screen</p>\\``), ...over });
const host = (...panels) => ({ ...shell(tarefas(), ...panels), sections: ["work", "engineering"], section_titles: { engineering: "Engineering" } });
const go = async (hash) => { location.hash = hash; for (const run of [...(heard.hashchange || [])]) run({}); await rest(120); };
const entry = (id) => tagged("a").find((n) => n.attrs["data-panel"] === id);
const styles = () => document.head.childNodes.map((n) => [n.attrs.href, n.attrs.media]);
"""


class Extension(honest.Screens):
    def shell(self, body: str) -> None:
        self.node(narrow.FRAME + HOST + body + "\nprocess.exit(0);")

    def test_its_section_has_the_title_it_declared_in_the_menu_and_in_the_search(self):
        self.shell("""
await open(host(guest("jobs", "Jobs")));
const group = root.all((n) => n.attrs["data-section"] === "engineering")[0];
assert.match(group.text, /Engineering[^]*Jobs/);
await search("jobs");
assert.match(tagged("li").filter((n) => n.attrs.role === "option")[0].text, /Jobs[^]*Engineering/);
""")

    def test_the_search_finds_what_a_panel_lists_and_says_what_it_did_not_search(self):
        self.shell("""
routes["/api/panels/tarefas/board"] = [{ columns: [], epics: [] }];
routes["/api/search"] = [{ items: [{ panel: "jobs", id: "7", title: "Nightly load", text: "02:00", kind: "Job", href: "#/jobs/7" }],
  unread: [{ panel: "jobs", what: "Datasets", why: "" }, { panel: "runs", what: "Runs", why: "não respondeu em 5 s" }] }];
await open(host(guest("jobs", "Jobs")));
await search("nightly");
assert.match(tagged("li").filter((n) => n.attrs.role === "option")[0].text, /Nightly load[^]*02:00[^]*Job/);
assert.match(one("palette-missed").text, /Não foi buscado: Datasets; Runs \\(não respondeu em 5 s\\)/);
const input = tagged("input")[0];
input.value = "zzz";
input.on.input[1].call(input, { type: input.on.input[0], target: input });
await rest();
assert.match(said(), /Nada no que foi buscado para “zzz”/);
assert.doesNotMatch(said(), /Nada encontrado/);
""")

    def test_a_search_that_did_not_answer_is_never_nothing_found(self):
        self.shell("""
routes["/api/panels/tarefas/board"] = [{ columns: [], epics: [] }];
routes["/api/search"] = [[500, { message: "o portal falhou" }]];
await open(host(guest("jobs", "Jobs")));
await search("zzz");
assert.match(said(), /Não foi buscado: o portal falhou/);
assert.doesNotMatch(said(), /Nada encontrado/);
""")

    def test_the_page_says_that_the_portal_changed_its_language_or_does_not_speak_the_declared_one(self):
        for language, said in (("{ code: 'pt-BR', refused: false }", "doesNotMatch(said(), /idioma|Recarregar/)"),
                               ("{ code: 'en', refused: false }", "match(said(), /O idioma do portal mudou para en\\.[^]*Recarregar a página/)"),
                               ("{ code: 'pt-BR', refused: true }", "match(said(), /não é um dos que o portal fala, e ele usa pt-BR/)")):
            with self.subTest(language=language):
                self.shell(f"await open({{ ...host(guest('jobs', 'Jobs')), language: {language} }});\nassert.{said};")

    def test_its_stylesheet_holds_only_while_its_screen_is_open_and_a_missing_one_stops_nothing(self):
        self.shell("""
await open(host(guest("jobs", "Jobs", { style: "/screens/jobs.css" }), guest("runs", "Runs")));
assert.deepEqual(styles(), []);
await go("#/jobs");
assert.deepEqual(styles(), [["/screens/jobs.css", "all"]]);
assert.doesNotMatch(said(), /the jobs screen/);   // it waits for its style
document.head.childNodes[0].on.error[1]();
await rest();
assert.match(said(), /the jobs screen/);
await go("#/runs");
assert.match(said(), /the runs screen/);
assert.deepEqual(styles(), [["/screens/jobs.css", "not all"]]);
await go("#/jobs");
assert.deepEqual(styles(), [["/screens/jobs.css", "all"]]);
""")

    def test_a_screen_that_fails_says_why_in_its_place_and_the_others_open(self):
        self.shell("""
await open(host(
  guest("drawn", "Drawn", { screen: code("export default () => { throw new Error('no cluster'); }") }),
  guest("late", "Late", { screen: code("const { useEffect } = kit; export default () => { useEffect(() => { throw new Error('too late'); }, []); return null; }") }),
  guest("gone", "Gone", { screen: code("throw new Error('not a module')") }),
  guest("jobs", "Jobs")));
for (const [id, why] of [["drawn", /A tela Drawn falhou: no cluster/], ["late", /A tela Late falhou: too late/], ["gone", /A tela não carregou: not a module/]]) {
  await go("#/" + id);
  assert.match(said(), why);
  assert.ok(entry("jobs"), "the menu stands");
}
await go("#/jobs");
assert.match(said(), /the jobs screen/);
assert.doesNotMatch(said(), /falhou|não carregou/);
""")

    def test_a_broken_panel_shows_its_reason_and_one_nobody_set_up_is_no_fault(self):
        self.shell("""
await open(host(guest("bad", "Bad", { screen: "" }, { state: "unknown", reason: "não foi montado: ImportError" }),
  guest("off", "Off", {}, { state: "unknown", reason: "no profile", unset: true })));
assert.match(entry("bad").text, /!/);
assert.equal(entry("bad").attrs.title, "Indisponível: não foi montado: ImportError");
assert.doesNotMatch(entry("off").text, /!/);
await go("#/bad");
assert.match(said(), /Bad\\s+está indisponível\\s*:\\s+não foi montado: ImportError/);
await go("#/off");
assert.match(said(), /Off\\s+não está configurado neste projeto\\s*:\\s+no profile/);
""")

    def test_a_count_that_may_miss_something_is_a_floor_and_never_silence(self):
        self.shell("""
await open(host(guest("some", "Some", {}, { waiting: 3, partial: true }), guest("none", "None", {}, { partial: true })));
assert.match(entry("some").text, /3 ?\\+/);
assert.match(entry("none").text, /\\?/);
await go("#/none");
assert.match(said(), /the none screen/);   // a summary that did not answer hides no screen
""")

    def test_an_extensions_action_works_where_the_store_only_reads(self):
        self.shell("""
const { default: Inicio } = await import(ROOT + "/screens/inicio.mjs");
const item = (panel) => ({ panel, id: "1", title: "x", text: "", state: "attention", href: "", since: "", kind: "", action: { label: "Fazer", write: "go" } });
routes["/api/shell"] = [{ ...host(guest("jobs", "Jobs")), inbox: [item("tarefas"), item("jobs")], today: [] }];
render(html`<${Inicio} tick=${0} />`, page);
await rest();
const held = Object.fromEntries(page.all((n) => n.localName === "li" && n.attrs["data-panel-of"])
  .map((n) => [n.attrs["data-panel-of"], by("item-action", n)[0].attrs.disabled === "true"]));
assert.deepEqual(held, { tarefas: true, jobs: false });
""")

    def test_an_unread_item_is_listed_last_on_home_and_counted_nowhere(self):
        self.shell("""
const { default: Inicio } = await import(ROOT + "/screens/inicio.mjs");
const item = (id, unread) => ({ panel: "jobs", id, title: "item " + id, text: "", state: "attention", href: "", since: "", kind: "", action: {}, unread });
const data = { ...host(guest("jobs", "Jobs", {}, { waiting: 1, partial: true })), inbox: [item("1", false), item("2", true)], today: [], cards: [] };
routes["/api/shell"] = [data];
render(html`<${Inicio} tick=${0} />`, page);
await rest();
assert.match(words(), /1 item espera por você · não foi lido: Jobs/);
const rows = page.all((n) => n.localName === "li" && n.attrs["data-panel-of"]);
assert.deepEqual(rows.map((n) => /Não lido/.test(n.text)), [false, true]);
assert.equal(by("item-action", rows[1]).length, 0);
""")

    def test_the_bell_and_the_menu_count_no_unread_item(self):
        self.shell("""
const item = { panel: "jobs", id: "2", title: "the lost read", text: "", state: "attention", href: "", since: "", kind: "", action: {}, unread: true };
await open({ ...host(guest("jobs", "Jobs", {}, { partial: true })), inbox: [item] });
assert.match(one("notices").text, /^\\s*\\?\\s*$/);
assert.equal(one("notices").attrs["aria-label"], "Avisos: Não foi lido: Jobs.");
assert.doesNotMatch(entry("jobs").text, /1/);
await click(one("notices"));
assert.doesNotMatch(one("notices-menu").text, /the lost read|Ver tudo o que espera/);
assert.match(one("notices-menu").text, /Não foi lido: Jobs\\./);
""")

    def test_home_draws_the_card_of_a_panel_and_says_what_it_did_not_read(self):
        self.shell("""
const { default: Inicio } = await import(ROOT + "/screens/inicio.mjs");
const cards = [{ panel: "jobs", title: "Next runs", unread: "", note: "o cartão foi cortado em 8 linhas",
  rows: [{ text: "<b>Nightly</b>", state: "attention", href: "#/jobs/7", detail: "02:00" }, { text: "Hourly", state: "ok", href: "", detail: "" }] },
  { panel: "runs", title: "Runs", rows: [], unread: "não respondeu em 5 s", note: "" }];
routes["/api/shell"] = [{ ...host(guest("jobs", "Jobs")), inbox: [], today: [], cards }];
render(html`<${Inicio} tick=${0} />`, page);
await rest();
const [first, second] = by("panel-card");
assert.match(first.text, /Next runs[^]*<b>Nightly<\\/b>[^]*02:00[^]*atenção[^]*Hourly[^]*cortado em 8 linhas/);
assert.equal(first.all((n) => n.localName === "a")[0].attrs.href, "#/jobs/7");
assert.equal(first.all((n) => n.localName === "b").length, 0);
assert.match(second.text, /Não foi lido: não respondeu em 5 s\\./);
""")

    def test_a_session_the_host_ended_does_not_send_the_person_to_the_terminal(self):
        self.shell("""
routes["/x"] = [[401, { code: "sp-portal-no-caller", message: "m" }]];
await assert.rejects(api("/x"), (e) => /sessão terminou/.test(e.message) && !/cq portal serve/.test(e.message));
routes["/y"] = [[401, { code: "sp-portal-token", message: "m" }]];
await assert.rejects(api("/y"), /cq portal serve/);
""")


if __name__ == "__main__":
    unittest.main()
