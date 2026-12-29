"""A screen that is open survives a read that fails (spec 3069): it stays with what was read and with the text being typed,
the shell says what failed and since when, and one retry reads it all again. The shipped shell runs in node over the DOM of
`test_portal_extension_shell`, each case with a panel of the core and with one of an extension."""
import json
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_other_screens as other
import test_portal_narrow as narrow
import test_portal_portfolio as portfolio_tests
from _portal_words import SHELL
from quenching.portal import words
from quenching.portal.panels import tarefas
from quenching.specs import store_loan
from test_portal_extension_shell import HOST

#: The core's board and an extension's screen with a field of its own, both open in the shipped shell. `BOTH` names, for
#: each, its address, the read it draws, a word that read shows and the field a person types in.
OPEN = """
window.dispatchEvent = (e) => { for (const run of [...(heard[e.type] || [])]) run(e); };
routes["/api/refresh"] = [{ ok: true }];
const board = { columns: [], lanes: [], done: [], epics: [], epics_unread: [], partial: false, total: 7, projects: [],
  offers: { project: [], team: [], owner: [], type: [], epic: [], milestone: [], tag: [] }, milestones: [], subjects: [], default_subject: "", version: "v", writable: true };
const DRAW = `const { html, useState, useResource, ResourceView } = kit;
export default ({ tick }) => { const [text, setText] = useState(""); const list = useResource("/api/panels/jobs/list", tick);
  return html\\`<label>Note<input data-test="job-note" value=\\${text} onInput=\\${(e) => setText(e.target.value)} /></label>
    <\\${ResourceView} resource=\\${list}>\\${(d) => html\\`<p>\\${d.total} jobs</p>\\`}<//>\\`; };`;
const BOTH = [
  { id: "tarefas", hash: "#/tarefas/board", path: "/api/panels/tarefas/board", body: board, word: /7 specs abertas/, field: "filter-text" },
  { id: "jobs", hash: "#/jobs", path: "/api/panels/jobs/list", body: { total: 7 }, word: /7\\s+jobs/, field: "job-note" },
];
const portal = (bad = "", summary = {}) => {
  const down = (id) => (id === bad ? { state: "unknown", reason: "o resumo falhou: OSError", ...summary } : {});
  const all = host(guest("jobs", "Jobs", { screen: code(DRAW) }, down("jobs")));
  return { ...all, panels: all.panels.map((p) => (p.id === "tarefas" ? { ...p, screen: ROOT + "/screens/tarefas.mjs", summary: { ...p.summary, ...down("tarefas") } } : p)) };
};
const uncounted = () => { const all = portal(); return { ...all, panels: all.panels.map((p) => ({ ...p, summary: { state: "unknown", waiting: 0, text: "", reason: "" } })) }; };
for (const p of BOTH) routes[p.path] = [p.body];
const type = async (node, text) => {
  node.value = text;
  const [name, run] = node.on.input;
  run.call(node, { type: name, target: node });
  node.focus();
  await rest();
};
// The same node, focused and with its text: what keeps the cursor where it was.
const typed = (node, test, text) => {
  assert.ok(one(test) === node, `${test} was drawn again`);      // never `equal`: node would print the whole page
  assert.equal(node.value, text);
  assert.ok(document.activeElement === node, `${test} lost the focus`);
};
const refresh = async () => { const [type, run] = one("refresh").on.click; await run.call(one("refresh"), { type }); await rest(400); };
const retries = () => root.all((n) => n.localName === "button" && n.text.trim() === "Tentar de novo");
"""


class Open(honest.Screens):
    def shell(self, body: str) -> None:
        self.node(narrow.FRAME + HOST + OPEN + body + "\nprocess.exit(0);")


class FailedSummary(Open):
    def test_a_summary_that_fails_leaves_the_open_screen_and_what_is_typed(self):
        self.shell("""
await open(portal());
for (const p of BOTH) {
  routes["/api/shell"] = [portal()];
  await refresh();
  await go(p.hash);
  const field = one(p.field);
  await type(field, "meio escrito");
  routes["/api/shell"] = [portal(p.id)];
  await refresh();
  assert.ok(!one("unavailable"), "unavailable" + " is on the page");
  assert.match(said(), p.word);
  typed(field, p.field, "meio escrito");
  const notice = one("summary-failed").text.replace(/\\s+/g, " ");
  assert.match(notice, /não pôde ser lido desde as \\d\\d:\\d\\d.*Motivo: o resumo falhou: OSError/);
  routes["/api/shell"] = [portal()];
  await refresh();
  assert.ok(!one("summary-failed"), "summary-failed" + " is on the page");
  typed(field, p.field, "meio escrito");
}
""")

    def test_the_time_it_says_is_the_one_of_the_first_failure(self):
        self.shell("""
await open(portal());
await go("#/jobs");
const now = Date.now;
Date.now = () => new Date(2026, 0, 5, 14, 2).getTime();
routes["/api/shell"] = [portal("jobs")];
await refresh();
Date.now = () => new Date(2026, 0, 5, 15, 30).getTime();
await refresh();
Date.now = now;
assert.match(one("summary-failed").text, /14:02/);
""")

    def test_a_first_read_of_the_shell_that_fails_leaves_the_screen_opened_over_the_frame(self):
        for down, wanted in (('[500, { message: "o store quebrou" }]', r"/não puderam ser lidas desde as \d\d:\d\d.*o store quebrou/"),
                             ('"cut"', r"/Sem resposta desde as \d\d:\d\d/")):
            for at in (0, 1):
                with self.subTest(down=down, panel=at):
                    self.shell(f"""
const p = BOTH[{at}];
let fail;
routes["/api/frame"] = [uncounted()];
location.hash = p.hash;
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => {{ if (path === "/api/shell" && !fail) await new Promise((done) => {{ fail = done; }}); return answer(path, init); }};
routes["/api/shell"] = [{down}];
await import(ROOT + "/js/shell.mjs");
await rest(200);
const field = one(p.field);
await type(field, "meio escrito");
fail();
await rest(500);
assert.match(said(), p.word);
typed(field, p.field, "meio escrito");
assert.match(said(), {wanted});
assert.doesNotMatch(one("notices").attrs["aria-label"], /nada espera|lendo/);
""")

    def test_a_panel_that_was_never_open_still_says_that_it_is_unavailable(self):
        self.shell("""
await open(portal("jobs"));
await go("#/jobs");
assert.match(one("unavailable").text, /Jobs[^]*está indisponível/);
assert.ok(!one("job-note"), "job-note" + " is on the page");
await click(retries()[0]);
routes["/api/shell"] = [portal()];
await click(retries()[0]);
assert.match(said(), /7\\s+jobs/);
""")

    def test_a_panel_nobody_set_up_takes_the_place_of_a_screen_that_was_never_counted(self):
        self.shell("""
routes["/api/frame"] = [uncounted()];
location.hash = "#/jobs";
routes["/api/shell"] = [portal("jobs", { unset: true, reason: "no profile" })];
await import(ROOT + "/js/shell.mjs");
await rest(200);
assert.match(said(), /Jobs\\s+não está configurado neste projeto\\s*:\\s+no profile/);
""")

    def test_a_panel_that_is_no_longer_set_up_keeps_what_is_typed(self):
        self.shell("""
await open(portal());
await go("#/jobs");
const field = one("job-note");
await type(field, "meio escrito");
routes["/api/shell"] = [portal("jobs", { unset: true, reason: "no profile" })];
await refresh();
typed(field, "job-note", "meio escrito");
assert.match(one("summary-failed").text, /Jobs não está mais configurado desde as \\d\\d:\\d\\d/);
""")


class SummaryNotRead(Open):
    def test_the_bell_names_the_panel_whose_summary_failed_or_came_partial(self):
        self.shell("""
await open(portal());
const bell = () => one("notices").attrs["aria-label"];
assert.equal(bell(), "Avisos: nada espera por você");
assert.doesNotMatch(one("notices").text, /[?]/);
for (const summary of [{}, { state: "ok", reason: "", partial: true }]) {
  routes["/api/shell"] = [portal("jobs", summary)];
  await refresh();
  assert.equal(bell(), "Avisos: Não foi lido: Jobs.");
  assert.match(one("notices").text, /[?]/);
}
await click(one("notices"));
assert.match(one("notices-menu").text, /Não foi lido: Jobs\\./);
assert.doesNotMatch(one("notices-menu").text, /Nada espera/);
routes["/api/shell"] = [portal("jobs", { unset: true, reason: "no profile", partial: true })];
await refresh();
assert.equal(bell(), "Avisos: nada espera por você");
assert.match(one("notices-menu").text, /Nada espera por você/);
""")

    def test_the_home_names_it_in_the_lead_the_queue_and_over_the_cards(self):
        self.node("""
const { default: Inicio } = await import(ROOT + "/screens/inicio.mjs");
const draw = async (summary) => {
  render(null, page);
  routes["/api/shell"] = [{ inbox: [], today: [], read_only: true, panels: [{ id: "portfolio", title: "Portfólio", order: 1,
    summary: { state: "ok", reason: "", metrics: [{ label: "Avanço dos épicos", value: "0%", bar: [["done", 1], ["todo", 2]] }], ...summary } }] }];
  await show(html`<${Inicio} tick=${0} />`);
};
for (const summary of [{ partial: true }, { state: "unknown", reason: "OSError", metrics: [] }]) {
  await draw(summary);
  assert.match(words(), /não foi lido: Portfólio/);
  assert.match(by("queue")[0].text, /Não foi lido: Portfólio\\./);
  assert.match(by("numbers-missing")[0].text, /Faltam números de: Portfólio\\./);
  assert.doesNotMatch(words(), /nada espera/i);
}
for (const summary of [{}, { state: "unknown", reason: "no profile", unset: true, partial: true }]) {
  await draw(summary);
  assert.match(words(), /nada espera por você/);
  assert.match(by("queue")[0].text, /Nada espera por você\\./);
  assert.equal(by("numbers-missing").length, 0);
}
await draw({});
const bar = page.all((n) => (n.attrs.class || "").startsWith("segbar"))[0].attrs;
assert.equal(bar["aria-label"], "1 concluída, 2 por concluir");
""")


class TodayNotRead(Open):
    def test_the_home_never_says_there_is_no_record_when_the_feed_was_refused_or_cut(self):
        self.node("""
const { default: Inicio } = await import(ROOT + "/screens/inicio.mjs");
const draw = async (more) => {
  render(null, page);
  routes["/api/shell"] = [{ inbox: [], today: [], read_only: true, panels: [], ...more }];
  await show(html`<${Inicio} tick=${0} />`);
  return by("today")[0].text;
};
let card = await draw({ today_unread: [{ panel: "Specs", reason: "fetch refused" }] });
assert.match(card, /Não foi lido\\..*fetch refused.*Ler de novo/s);
assert.doesNotMatch(card, /Nenhum registro/);
card = await draw({ today_since: "2026-01-01T08:00:00Z" });
assert.match(card, /Cobre os registros desde as \\d\\d:\\d\\d\\./);
assert.doesNotMatch(card, /Nenhum registro/);
assert.match(await draw({}), /Nenhum registro do store hoje\\./);
""")


class FeatureLineNotRead(portfolio_tests.FeatureLineStore, Open):
    """What the Portfólio answers over a feature with an unread task line, on the bell, the home and the epic's row."""

    def test_the_bell_names_the_portfolio_and_does_not_say_that_nothing_waits(self):
        self.node(narrow.FRAME + HOST + OPEN + """
await open(portal());
const all = portal();
routes["/api/shell"] = [{ ...all, panels: all.panels.map((p) => (p.id === "tarefas" ? { ...p, title: "Portfólio", summary: SUMMARY } : p)) }];
await refresh();
assert.equal(one("notices").attrs["aria-label"], "Avisos: Não foi lido: Portfólio.");
process.exit(0);
""", SUMMARY=self.panel.summary(self.ctx).payload())

    def test_the_home_names_the_portfolio_and_does_not_say_that_nothing_waits(self):
        self.node("""
const { default: Inicio } = await import(ROOT + "/screens/inicio.mjs");
routes["/api/shell"] = [{ inbox: [], today: [], read_only: true,
  panels: [{ id: "portfolio", title: "Portfólio", order: 1, summary: SUMMARY }] }];
await show(html`<${Inicio} tick=${0} />`);
assert.match(words(), /não foi lido: Portfólio/);
assert.doesNotMatch(words(), /nada espera/i);
""", SUMMARY=self.panel.summary(self.ctx).payload())

    def test_the_row_of_the_epic_says_at_least_in_both_languages(self):
        read = self.panel.portfolio(self.ctx, {})
        catalogue = json.loads((SHELL / "lang" / "en.json").read_text("utf-8"))
        for language, floored, whole in (("pt-BR", r"\? de ao menos 2 concluídas", r"de \d concluídas"),
                                         ("en", r"\? of at least 2 done", r"of \d done")):
            english = f"""document.documentElement = {{ lang: "{language}" }};
const asked = globalThis.fetch;
globalThis.fetch = async (path, more = {{}}) => (path === "/static/lang/en.json"
  ? {{ ok: true, json: async () => ({json.dumps(catalogue)}) }} : asked(path, more));
const {{ html, render"""
            with self.subTest(language=language), mock.patch.object(
                    honest, "DOM", honest.DOM.replace("const { html, render", english, 1)):
                self.node("""
const { default: Portfolio } = await import(ROOT + "/screens/portfolio.mjs");
routes["/api/panels/portfolio/portfolio"] = [DATA];
await show(html`<${Portfolio} view="" tick=${0} />`);
const said = (id) => by("epic-progress", page.all((n) => n.attrs["data-epic"] === id)[0])[0].text.replace(/\\s+/g, " ");
assert.match(said(FLOORED), new RegExp(FLOOR));
assert.match(said(WHOLE), new RegExp(PLAIN));
assert.doesNotMatch(said(WHOLE), /ao menos|at least/);
process.exit(0);
""", DATA=read, FLOORED=self.of_feature, WHOLE=self.epic, FLOOR=floored, PLAIN=whole)


class OtherScreensSayTheSame(other.Archived, honest.Screens):
    """The pending notice on the five screens, and why a milestone shows no forecast, as drawn in both languages."""

    def test_the_notice_and_the_reason_in_both_languages(self):
        catalogue = json.loads((SHELL / "lang" / "en.json").read_text("utf-8"))
        for language, notice, reason, word in (
                ("pt-BR", "Consultando 2 PRs no provedor: as specs sem resposta aparecem como não lidas",
                 "Sem previsão: há story com pull request sem merge.", "Sem merge"),
                ("en", "Checking 2 PRs with the provider: specs with no answer show as not read",
                 "No forecast: a story's pull request is not merged.", "Not merged")):
            with self.subTest(language=language):
                with words.speaking(language), mock.patch.object(store_loan, "pending_lookups", return_value=2):
                    tasks = tarefas.Tarefas(loan=store_loan)
                    routes = {
                        "/api/panels/portfolio/gantt": self.panel.gantt(self.ctx, {}),
                        "/api/panels/portfolio/marcos": self.panel.marcos(self.ctx, {"id": "unmerged"}),
                        "/api/panels/portfolio/projeto": self.panel.projeto(self.ctx, {"id": "p"}),
                        "/api/panels/tarefas/board": tasks.board(self.ctx, {}),
                        "/api/panels/tarefas/spec": tasks.spec(self.ctx, {"id": self.spec["unmerged"]}),
                    }
                english = f"""document.documentElement = {{ lang: "{language}" }};
const asked = globalThis.fetch;
globalThis.fetch = async (path, more = {{}}) => (path === "/static/lang/en.json"
  ? {{ ok: true, json: async () => ({json.dumps(catalogue)}) }} : asked(path, more));
const {{ html, render"""
                with mock.patch.object(honest, "DOM", honest.DOM.replace("const { html, render", english, 1)):
                    self.node("""
for (const [path, body] of Object.entries(ROUTES)) routes[path] = [body];
const { GanttView } = await import(ROOT + "/screens/portfolio/gantt.mjs");
const { MarcosView } = await import(ROOT + "/screens/portfolio/marcos.mjs");
const { ProjetoView } = await import(ROOT + "/screens/portfolio/projeto.mjs");
const { default: Tarefas } = await import(ROOT + "/screens/tarefas.mjs");
const { SpecDetail } = await import(ROOT + "/js/detail.mjs");
const screens = { gantt: html`<${GanttView} tick=${0} />`, marcos: html`<${MarcosView} tick=${0} />`,
  projeto: html`<${ProjetoView} tick=${0} item="p" />`, board: html`<${Tarefas} view="board" tick=${0} />`,
  spec: html`<${SpecDetail} id=${SPEC} tick=${0} />` };
for (const [name, tree] of Object.entries(screens)) {
  render(null, page);
  const said = await show(tree);
  assert.ok(by("checking").length === 1 && said.includes(NOTICE), name + ": " + said.slice(0, 600));
  if (name === "marcos" || name === "spec") assert.ok(by("forecast-off").some((n) => n.text.includes(REASON)), name);
  if (name === "marcos") assert.equal(by("forecast").length, 0);
  if (name === "spec") assert.ok(said.includes(WORD), said.slice(0, 600));
}
process.exit(0);
""", ROUTES=routes, SPEC=self.spec["unmerged"], NOTICE=notice, REASON=reason, WORD=word)


class OneRetry(Open):
    """Every part that failed is read again by one press, whichever part holds the button."""

    def test_from_the_frame_or_from_the_screen_it_brings_both_back(self):
        for pick in (0, 1):
            for at in (0, 1):
                with self.subTest(button=("frame", "screen")[pick], panel=at):
                    self.shell(f"""
const p = BOTH[{at}];
location.hash = BOTH[{1 - at}].hash;      // the screen of `p` was never read
await open(portal());
routes["/api/shell"] = ["cut"];
routes[p.path] = ["cut"];
await refresh();
await go(p.hash);
await rest(500);
assert.equal(by("offline", root).length, 2);
assert.equal(retries().length, 2);
routes["/api/shell"] = [portal()];
routes[p.path] = [p.body];
calls.length = 0;
await click(retries()[{pick}]);
await rest(200);
assert.equal(by("offline", root).length, 0);
assert.match(said(), p.word);
assert.equal(retries().length, 0);
assert.ok(calls.every((c) => c.startsWith("GET ")), String(calls));
""")

    def test_a_failed_summary_and_a_failed_screen_come_back_together(self):
        for pick in (0, 1):
            for at in (0, 1):
                with self.subTest(button=("frame", "screen")[pick], panel=at):
                    self.shell(f"""
const p = BOTH[{at}];
await open(portal());
await go(p.hash);
routes["/api/shell"] = [portal(p.id)];
routes[p.path] = [[500, {{ message: "o store quebrou" }}]];
await refresh();
assert.ok(one("summary-failed") && one("stale"));
routes["/api/shell"] = [portal()];
routes[p.path] = [p.body];
await click(retries()[{pick}]);
await rest(200);
assert.ok(!one("summary-failed"), "summary-failed" + " is on the page");
assert.ok(!one("stale"), "stale" + " is on the page");
""")

    def test_two_parts_of_one_screen_that_failed_come_back_together(self):
        self.node("""
const Part = ({ path }) => html`<${ResourceView} resource=${useResource(path, 0)}>${(d) => html`<p>valor ${d.n}</p>`}<//>`;
const down = [500, { message: "o store quebrou" }];
routes["/a"] = [down, { n: 1 }];
routes["/b"] = [down, { n: 2 }];
routes["/c"] = [{ n: 3 }];
await show(html`<div><${Part} path="/a" /><${Part} path="/b" /><${Part} path="/c" /></div>`);
assert.equal(by("error").length, 2);
calls.length = 0;
await button("Tentar de novo", by("error")[1]).click();
await rest();
assert.match(words(), /valor 1.*valor 2.*valor 3/);
assert.deepEqual(calls.sort(), ["GET /a", "GET /b"]);
assert.ok(events.includes("portal:changed"));      // the frame reads its own again
""")

    def test_a_screen_that_reads_by_itself_is_told_by_the_tick(self):
        self.shell("""
const own = code(`const { html, useState, useEffect, api } = kit;
export default ({ tick }) => { const [said, say] = useState("");
  useEffect(() => { api("/api/panels/jobs/own").then((d) => say("own " + d.n), () => say("own failed")); }, [tick]);
  return html\\`<p>\\${said}</p>\\`; };`);
const mine = (bad) => { const all = portal(bad); return { ...all, panels: all.panels.map((p) => (p.id === "jobs" ? { ...p, screen: own } : p)) }; };
routes["/api/panels/jobs/own"] = [{ n: 1 }];
await open(mine());
await go("#/jobs");
routes["/api/panels/jobs/own"] = [[500, { message: "x" }]];
routes["/api/shell"] = ["cut"];
await refresh();
assert.match(said(), /own failed/);
routes["/api/panels/jobs/own"] = [{ n: 2 }];
routes["/api/shell"] = [mine()];
await click(retries()[0]);
await rest(200);
assert.match(said(), /own 2/);
assert.ok(!one("offline"), "offline" + " is on the page");
""")


#: The shipped screens over invented reads, each with a field a person types in. `ask(tick)` draws the screen again as
#: "Atualizar" does.
TYPING = """
const day = { version: "v", writable: true, can_approve: true, approve_how: "", cli: "cq", agent_run: false };
const draw = async (Screen, props, tick) => { render(html`<${Screen} ...${props} tick=${tick} />`, root); await rest(); };
const hit = async (test, at = 0) => { await click(by(test, root)[at]); };
proto.setSelectionRange = function (from, to) { this.selectionStart = from; this.selectionEnd = to; };
const write = async (node, text, at = 3) => { await type(node, text); node.setSelectionRange(at, at); };
const kept = (node, text, at = 3) => {
  assert.ok(root.all((n) => n === node).length === 1, "the field was drawn again");
  assert.equal(node.value, text);
  assert.ok(document.activeElement === node, "the focus left the field");
  assert.equal(node.selectionStart, at);
};
// A send first awaits a digest made off the event loop, so on a loaded machine no fixed wait covers it.
let digesting = 0;
const digest = crypto.subtle.digest.bind(crypto.subtle);
crypto.subtle.digest = async (...args) => { digesting++; try { return await digest(...args); } finally { digesting--; } };
const submit = async (form) => {
  const [type, run] = form.on.submit;
  await run.call(form, { type, preventDefault() {} });
  while (digesting) await rest(10);
  await rest();
};
const DOWN = [500, { message: "o store quebrou" }];
"""


class Typing(Open):
    """What a refresh, good or failed, could take away together with the item it was about."""

    def typing(self, body: str) -> None:
        self.shell(TYPING + body)

    QUEUE = """
const { DecideView } = await import(ROOT + "/screens/tarefas/detail.mjs");
const wait = (n) => ({ id: "approval-" + n, spec: String(n), title: "Spec " + n, kind: "approval", version: "v", where: "#" + n, reason: "pronta",
  href: "#", since: "2026-01-01", minutes: 5, actions: ["note"] });
const group = (person, ...ids) => ({ person, name: person || "Qualquer pessoa", specs: ids.length, minutes: 5, noBasis: 0, ids: ids.map((n) => "approval-" + n) });
const queue = (people, items, groups) => ({ ...day, people, items: items.map(wait), groups });
const P = "/api/panels/tarefas/decide";
const field = () => one("note-text");
"""

    def test_a_note_in_the_queue_outlives_the_item_it_is_about(self):
        for people, left in ((False, "queue(false, [2], [group('', 2)])"), (False, "queue(false, [], [])"),
                             (True, "queue(true, [2], [group('ana', 2)])"), (True, "queue(true, [], [])"),
                             (True, "queue(true, [2, 1], [group('bia', 2, 1)])")):
            with self.subTest(people=people, left=left):
                self.typing(self.QUEUE + f"""
const people = {str(people).lower()};
routes[P] = [queue(people, [1, 2], people ? [group('ana', 1, 2)] : [group('', 1, 2)])];
await draw(DecideView, {{}}, 0);
await hit("decide-note");
const box = field();
await write(box, "meio escrito");
routes[P] = [DOWN];
await draw(DecideView, {{}}, 1);
kept(box, "meio escrito");
routes[P] = [{left}];
await draw(DecideView, {{}}, 2);
kept(box, "meio escrito");
const row = root.all((n) => n.attrs["data-spec"] === "1" && n.all((x) => x === box).length)[0];
assert.equal(by("decide-gone", row).length, {0 if '1]' in left else 1});
assert.equal(by("decide-read", row).length, {1 if '1]' in left else 0});
await hit("decide-note", by("decide-note", root).findIndex((n) => row.all((x) => x === n).length));
assert.ok(!field(), "closing it lets the row go");
assert.equal(by("decide-gone", root).length, 0);
""")

    def test_a_row_that_changes_place_keeps_the_focus_and_the_cursor(self):
        self.typing(self.QUEUE + """
// a node that is moved loses the focus, as in a browser
const insert = proto.insertBefore;
proto.insertBefore = function (node, before) {
  if (node.parentNode && document.activeElement && node.all((n) => n === document.activeElement).length) document.activeElement = null;
  return insert.call(this, node, before);
};
routes[P] = [queue(false, [1, 2, 3], [group("", 1, 2, 3)])];
await draw(DecideView, {}, 0);
for (const [tick, order] of [[1, [2, 3, 1]], [2, [1, 3, 2]], [3, [3, 2, 1]]]) {
  if (tick === 1) await hit("decide-note");
  const box = field();
  await write(box, "meio escrito", 5);
  routes[P] = [queue(false, order, [group("", ...order)])];
  await draw(DecideView, {}, tick);
  kept(box, "meio escrito", 5);
}
""")

    NOTES = """
const { NotesCard } = await import(ROOT + "/js/kit.mjs");
const { default: Revisao } = await import(ROOT + "/screens/revisao.mjs");
const note = (n, over = {}) => ({ id: "n" + n, target: { kind: "spec", id: "1", word: "Spec", label: "#1" }, refs: [], subject: "question", subject_word: "Pergunta",
  text: "nota " + n, author: "Ana", at: "2026-01-01T10:00:00Z", unread: true, open: true, ...over });
const notes = (...list) => ({ ...day, notes: list, reader: { known: true, name: "Ana" }, subjects: [], milestones: [], projects: [], authors: [], skipped: 0, agent: false });
const P = "/api/panels/revisao/notes";
const C = "/api/panels/revisao/cards";
const cards = (...list) => ({ ...day, cards: list.length ? [{ id: "1", title: "Uma spec", notes: list, missing: [], milestones: [], projects: [] }] : [], heads: [],
  milestones: [], projects: [], kept: true, reader: { known: true, name: "Ana" }, skipped: 0, agent: false });
const reply = () => root.all((n) => n.localName === "textarea")[0];
"""

    def test_a_reply_outlives_the_note_that_left_the_list(self):
        for screen, gone in (("[NotesCard, { kind: 'spec', id: '1' }, P, notes]", "notes()"),
                             ("[NotesCard, { kind: 'spec', id: '1' }, P, notes]", "notes(...Array.from({ length: 12 }, (_, n) => note(n + 2)), note(1))")):
            with self.subTest(screen=screen, gone=gone):
                self.typing(self.NOTES + f"""
const [Screen, props, read, answered] = {screen};
routes[read] = [answered(note(1), note(2))];
await draw(Screen, props, 0);
await hit("note-reply");
const box = reply();
await write(box, "meio escrito");
routes[read] = [DOWN];
await draw(Screen, props, 1);
kept(box, "meio escrito");
assert.doesNotMatch(said(), /saiu da lista/);
routes[read] = [{gone}];
await draw(Screen, props, 2);
kept(box, "meio escrito");
assert.equal(/saiu da lista/.test(said()), {'false' if 'length: 12' in gone else 'true'});
let sent;
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => {{ if (init.method === "POST") sent = JSON.parse(init.body); return answer(path, init); }};
routes["/api/panels/revisao/message"] = [{{ ok: true }}];
await submit(root.all((n) => n.localName === "form")[0]);
await rest();
assert.equal(sent.reply, "n1");
assert.equal(sent.text, "meio escrito");
assert.ok(!reply(), "the dialog closes once it was sent");
""")

    def test_an_answer_in_the_queue_outlives_the_question_that_left_it(self):
        for left in ("queue(false, [2], [group('', 2)])", "queue(false, [], [])"):
            with self.subTest(left=left):
                self.typing(self.QUEUE + f"""
const asked = (n) => ({{ ...wait(n), kind: "question", note: "n" + n, subject: "question" }});
const named = (q) => ({{ ...q, items: q.items.map((i) => asked(Number(i.spec))) }});
routes[P] = [named(queue(false, [1, 2], [group("", 1, 2)]))];
await draw(DecideView, {{}}, 0);
await hit("decide-note");
const box = field();
await write(box, "meio escrito");
routes[P] = [DOWN];
await draw(DecideView, {{}}, 1);
kept(box, "meio escrito");
assert.equal(by("decide-gone", root).length, 0);
routes[P] = [named({left})];
await draw(DecideView, {{}}, 2);
kept(box, "meio escrito");
assert.equal(by("decide-gone", root).length, 1);
let sent;
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => {{ if (init.method === "POST") sent = [path, JSON.parse(init.body)]; return answer(path, init); }};
routes["/api/panels/revisao/message"] = [{{ ok: true }}];
await submit(root.all((n) => n.localName === "form")[0]);
await rest();
assert.equal(sent[0], "/api/panels/revisao/message");
assert.equal(sent[1].reply, "n1");
assert.equal(sent[1].text, "meio escrito");
assert.ok(!field() || field().value === "", "the text leaves once it was sent");
""")

    def test_revisao_offers_no_reply_and_sends_nothing(self):
        self.typing(self.NOTES + """
const posted = [];
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => { if (init && init.method === "POST") posted.push(path); return answer(path, init); };
const about = note(3, { target: { kind: "milestone", id: "m1", word: "Marco", label: "Marco Um" } });
routes[C] = [{ ...cards(note(1)), heads: [{ kind: "milestone", id: "m1", label: "Marco Um", notes: [about] }],
  milestones: [["m1", "Marco Um"]], writable: true }];
await draw(Revisao, { view: "" }, 0);
assert.equal(by("note-reply", root).length, 0);
assert.match(said(), /nota 1/);
assert.match(said(), /nota 3/);
assert.ok(by("about", root)[0].all((n) => n.localName === "a" && /d=milestone:m1/.test(n.attrs.href || "")).length, "the milestone opens");
for (const button of root.all((n) => n.localName === "button")) { button.click(); await rest(); }
assert.equal(root.all((n) => ["form", "textarea"].includes(n.localName)).length, 0);
assert.deepEqual(posted, []);
""")

    SPEC = """
const { SpecDetail: SpecView } = await import(ROOT + "/js/detail.mjs");
const spec = (over = {}) => ({ ...day, id: "1", title: "Uma spec", level: "story", type_id: "", type: "", tags: [], lane: "design", phase: "plans", links: {}, trail: [],
  sections: [], missing: [], tasks: [], decisions: [], discoveries: [], malformedTasks: [], records: {}, okrs: [], milestones: [], all_milestones: [], steps: [], depends_on: [],
  dependents: [], projects: [], people: [], waiting: { kind: "approval", reason: "pronta" }, age_days: 1, unread: {}, ...over });
const P = "/api/panels/tarefas/spec";
const goto = async (key) => { root.all((n) => n.attrs["data-tab"] === key)[0].click(); await rest(); };
"""

    def test_a_change_asked_of_a_spec_stays_one_when_the_spec_stops_waiting(self):
        for now in ("{ waiting: null }", "{ waiting: { kind: 'decision', reason: 'bloqueada' } }"):
            with self.subTest(now=now):
                self.typing(self.SPEC + f"""
routes[P] = [spec()];
await draw(SpecView, {{ id: "1" }}, 0);
await goto("document");
await hit("ask-change");
const box = by("note-text", one("ask-note"))[0];
await write(box, "falta o prazo");
assert.ok(!one("note-moved"));
routes[P] = [spec({now})];
await draw(SpecView, {{ id: "1" }}, 1);
kept(box, "falta o prazo");
assert.ok(one("note-moved"));
let sent;
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => {{ if (init.method === "POST") sent = JSON.parse(init.body); return answer(path, init); }};
routes["/api/panels/tarefas/note"] = [{{ ok: true }}];
await submit(by("note-form", one("ask-note"))[0]);
assert.equal(sent.text, "mudança pedida: falta o prazo");
""")

    def test_a_discovery_half_written_outlives_the_conclusion_of_the_spec(self):
        self.typing(self.SPEC + """
routes[P] = [spec({ waiting: null })];
await draw(SpecView, { id: "1" }, 0);
await goto("notes");
const box = one("note-text");
await write(box, "meio escrito");
routes[P] = [spec({ waiting: null, phase: "archive", lane: "done" })];
await draw(SpecView, { id: "1" }, 1);
kept(box, "meio escrito");
assert.ok(one("note-closed"));
await type(box, "");
assert.ok(!one("note-text"), "an empty field has nothing to keep");
""")

    def test_the_form_and_its_notice_name_what_is_written(self):
        self.typing(self.SPEC + """
routes[P] = [spec({ waiting: null })];
await draw(SpecView, { id: "1" }, 0);
await goto("notes");
assert.match(said(), /Nota sobre a #1/);
assert.match(said(), /começa com .*decision:.* é registrado como decisão/);
assert.equal(one("note-save").text.trim(), "Registrar nota");
for (const [text, notice] of [["o prazo é curto", /Nota registrada na #1/], ["decision: fica sexta", /Decisão registrada na #1/]]) {
  routes["/api/panels/tarefas/note"] = [{ ok: true }];
  await type(one("note-text"), text);
  await submit(by("note-form", root)[0]);
  await rest();
  assert.match(said(), notice);
}
""")

    def test_a_reason_typed_for_a_milestone_is_not_sent_for_another(self):
        self.typing("""
const { Detail } = await import(ROOT + "/js/detail.mjs");
const marco = (id, over = {}) => ({ id, name: "Marco " + id, due: "2026-03-01", rows: [], totals: { remaining: 0, total: 0 }, command: "cq", situation: { word: "Em dia", tone: "ok" },
  forecast: null, waiting: 0, epics: 0, done_when: [], shared: [], history: [], impediments: 0, share: 0, stories: 0, ...over });
const P = "/api/panels/portfolio/marcos";
const marcos = (id) => ({ ...day, selected: marco(id, { impediments: [], projects: [] }), specs: [] });
routes[P] = [marcos("a")];
const target = { kind: "milestone", id: "a" };
await draw(Detail, { target }, 0);
await click(root.all((n) => n.attrs["data-test"] === "change-due")[0]);
const box = root.all((n) => n.attrs.name === "why")[0];
await write(box, "o fornecedor atrasou");
let sent;
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => { if (init.method === "POST") sent = JSON.parse(init.body); return answer(path, init); };
for (const now of [marcos("b"), marcos("c")]) {
  routes[P] = [now];
  await draw(Detail, { target }, (globalThis.turn = (globalThis.turn || 0) + 1));
  kept(box, "o fornecedor atrasou");
  assert.match(said(), /Mudar a data de Marco a/);
}
routes["/api/panels/portfolio/milestone-date"] = [{ ok: true }];
await submit(root.all((n) => n.localName === "form")[0]);
assert.equal(sent.milestone, "a");
""")

    def test_a_new_story_whose_first_answer_was_lost_says_what_the_server_says(self):
        self.typing("""
const { default: Tarefas } = await import(ROOT + "/screens/tarefas.mjs");
routes["/api/panels/tarefas/board"] = [{ ...board, can_approve: true }];
await draw(Tarefas, { view: "board", project: "loja" }, 0);
for (const [answer, words] of [[{ ok: true, code: "sp-portal-answer-dropped", message: "este formulário já foi gravado" }, /este formulário já foi gravado/],
  [{ ok: true, spec: "9", code: "sp-portal-answer-dropped", message: "m" }, /Criada a #9/]]) {
  await hit("capture-open");
  await write(one("capture-title"), "Uma story");
  await write(one("capture-problem"), "um problema");
  routes["/api/panels/tarefas/board"] = [DOWN];
  await draw(Tarefas, { view: "board", project: "loja" }, (globalThis.turn = (globalThis.turn || 0) + 1));
  kept(one("capture-problem"), "um problema");
  routes["/api/panels/tarefas/capture"] = [answer];
  await submit(one("capture").all((n) => n.localName === "form")[0]);
  await rest();
  assert.match(said(), words);
  assert.doesNotMatch(said(), /undefined/);
}
""")


if __name__ == "__main__":
    unittest.main()
