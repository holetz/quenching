"""What the portal says of a read that failed or came back incomplete (spec 3027). The shipped modules run in node over
a small DOM, so a screen is drawn, reread and clicked as in the page, and read as the words it shows."""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as store
from quenching.portal import panel as pm
from quenching.portal.panels import tarefas
from quenching.specs import store_loan
from test_portal_shell import _as_files

DOM = """
import assert from "node:assert/strict";
class Node {
  constructor(name) { this.localName = this.nodeName = name; this.childNodes = []; this.parentNode = null; this.attrs = {}; this.on = {};
    this.style = { setProperty() {} }; this.nodeType = name === "#text" ? 3 : 1; this.ownerDocument = globalThis.document; }
  get firstChild() { return this.childNodes[0] || null; }
  get nextSibling() { const all = this.parentNode ? this.parentNode.childNodes : []; return all[all.indexOf(this) + 1] || null; }
  get attributes() { return Object.entries(this.attrs).map(([name, value]) => ({ name, value })); }
  get isConnected() { return true; }
  get text() { return this.nodeType === 3 ? this.data : this.childNodes.map((c) => c.text).join(" "); }
  insertBefore(node, before) { node.remove(); const at = before ? this.childNodes.indexOf(before) : this.childNodes.length;
    this.childNodes.splice(at, 0, node); node.parentNode = this; return node; }
  appendChild(node) { return this.insertBefore(node, null); }
  removeChild(node) { this.childNodes = this.childNodes.filter((c) => c !== node); node.parentNode = null; return node; }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  removeAttribute(name) { delete this.attrs[name]; }
  addEventListener(type, run) { this.on[type.toLowerCase()] = [type, run]; }
  removeEventListener(type) { delete this.on[type.toLowerCase()]; }
  focus() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
  all(test) { return [...(this.nodeType === 1 && test(this) ? [this] : []), ...this.childNodes.flatMap((c) => c.all(test))]; }
  click() { const [type, run] = this.on.click; return run.call(this, { type, preventDefault() {}, target: this, currentTarget: this }); }
}
const make = (name) => new Node(name);
const stored = {}, events = [], calls = [];
globalThis.document = { createElement: make, createElementNS: (_, name) => make(name), activeElement: null,
  createTextNode: (data) => Object.assign(make("#text"), { data }) };
globalThis.requestAnimationFrame = (run) => setTimeout(run, 0);
globalThis.cancelAnimationFrame = clearTimeout;
globalThis.localStorage = { getItem: (key) => stored[key] || null, setItem() {} };
globalThis.location = { hash: "" };
globalThis.window = { dispatchEvent: (e) => events.push(e.type), addEventListener() {}, removeEventListener() {} };
// `routes`: path without the query -> what the next requests answer, the last one kept: a body, [status, body], "cut"
// (no answer) or "torn" (the answer ends in the middle of its body).
const routes = {};
globalThis.fetch = async (path, { method }) => {
  calls.push(method + " " + path);
  const queue = routes[path.split("?")[0]] || [[404, { message: "sem rota" }]];
  const next = queue.length > 1 ? queue.shift() : queue[0];
  if (next === "cut") throw new TypeError("network");
  const [status, body] = Array.isArray(next) ? next : [200, next];
  return { status, ok: status < 300, headers: { get: () => null },
    text: async () => { if (next === "torn") throw new TypeError("network"); return JSON.stringify(body); } };
};
// Counted turns of the event loop, never one long timer: a render chains timers, and on a loaded machine a
// single `ms` timer expires before the next link of the chain is even scheduled.
const rest = async (ms = 60) => {
  for (let turn = 0; turn * 10 < ms; turn++) await new Promise((done) => setTimeout(done, 10));
};
const { html, render, api, useResource, ResourceView } = await import(ROOT + "/js/kit.mjs");
const page = make("div");
const words = () => page.text.replace(/\\s+/g, " ");
const show = async (tree) => { render(tree, page); await rest(); return words(); };
const by = (test, at = page) => at.all((n) => n.attrs["data-test"] === test);
const button = (label, at = page) => at.all((n) => n.localName === "button" && n.text.trim() === label)[0];
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Screens(unittest.TestCase):
    def node(self, body: str, **given) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _as_files(tmp)
            head = "".join(f"const {name} = {json.dumps(value)};\n"
                           for name, value in {"ROOT": pathlib.Path(tmp).as_uri(), **given}.items())
            run = subprocess.run(["node", "--input-type=module"], input=head + DOM + body, capture_output=True,
                                 text=True, encoding="utf-8", timeout=60)
        self.assertEqual(0, run.returncode, run.stderr[-3000:])


class CutRead(Screens):
    def test_a_read_cut_by_the_network_is_asked_once_more(self):
        self.node("""
for (const how of ["cut", "torn"]) {
  calls.length = 0;
  routes["/r"] = [how, { n: 1 }];
  assert.deepEqual(await api("/r"), { n: 1 }, how);
  assert.equal(calls.length, 2, how);
  calls.length = 0;
  routes["/r"] = [how];
  await assert.rejects(api("/r"), (e) => e.offline === true, how);
  assert.equal(calls.length, 2, how);
}
""")

    def test_an_answer_is_never_asked_again_and_neither_is_a_write(self):
        self.node("""
routes["/r"] = [[500, { message: "quebrou" }]];
await assert.rejects(api("/r"), /quebrou/);
assert.equal(calls.length, 1);
for (const how of ["cut", "torn"]) {
  calls.length = 0;
  routes["/w"] = [how, { ok: true }];
  await assert.rejects(api("/w", { method: "POST", body: {} }), (e) => e.offline === true, how);
  await rest(400);
  assert.deepEqual(calls, ["POST /w"], how);
}
""")


class StaleScreen(Screens):
    """A reread that failed keeps what was read, and says so with the time of the last good read and a way back."""

    def test_a_failed_reread_says_the_screen_may_be_old_and_a_good_one_clears_it(self):
        self.node("""
const Screen = ({ tick }) => html`<${ResourceView} resource=${useResource("/r", tick)}>${(d) => html`<p>valor ${d.n}</p>`}<//>`;
routes["/r"] = [{ n: 1 }, [500, { message: "o store quebrou" }], [500, { message: "de novo" }], { n: 2 }];
assert.doesNotMatch(await show(html`<${Screen} tick=${0} />`), /desatualizado/);
await show(html`<${Screen} tick=${1} />`);
assert.match(words(), /valor 1/);
assert.match(words(), /Pode estar desatualizado.*última leitura boa foi às \\d\\d:\\d\\d.*o store quebrou/);
await button("Tentar de novo", by("stale")[0]).click();
await rest();
assert.match(words(), /valor 1/);
assert.match(words(), /de novo/);
await button("Tentar de novo", by("stale")[0]).click();
await rest();
assert.match(words(), /valor 2/);
assert.equal(by("stale").length, 0);
""")

    def test_a_first_read_that_fails_is_an_error_not_an_old_screen(self):
        self.node("""
const Screen = () => html`<${ResourceView} resource=${useResource("/r", 0)}>${() => html`<p>valor</p>`}<//>`;
routes["/r"] = [[500, { message: "o store quebrou" }]];
assert.match(await show(html`<${Screen} />`), /o store quebrou/);
assert.equal(by("stale").length, 0);
assert.equal(by("error").length, 1);
""")

    def test_an_empty_answer_kept_after_a_failure_is_said_too(self):
        self.node("""
const Screen = ({ tick }) => html`<${ResourceView} resource=${useResource("/r", tick)} isEmpty=${() => true} empty="Nada espera." />`;
routes["/r"] = [{}, "cut"];
await show(html`<${Screen} tick=${0} />`);
await show(html`<${Screen} tick=${1} />`);
await rest(300);
assert.match(words(), /Pode estar desatualizado.*Nada espera/);
""")

    def test_the_epic_screen_and_the_notes_card_say_it(self):
        self.node("""
const { CompositeDetail: EpicView } = await import(ROOT + "/js/detail.mjs");
const { NotesCard } = await import(ROOT + "/js/kit.mjs");
const epic = { id: "4", title: "Programa", level: "epic", tags: [], teams: [], groups: [], members: [], features: [], loose_stories: [],
  releases: [], waiting: [], edges: [], critical_path: [], criteria: [], malformedTasks: [], cli: "cq", projects: [], people: [], milestones: [], all_milestones: [], steps: [],
  health: { key: "undated", reason: "" } };
const down = [500, { message: "o store quebrou" }];
routes["/api/panels/tarefas/epic"] = [epic, down];
await show(html`<${EpicView} id="4" tick=${0} />`);
await show(html`<${EpicView} id="4" tick=${1} />`);
assert.match(words(), /Programa/);
assert.equal(by("stale").length, 1);
render(null, page);
const note = { id: "n", refs: [], text: "olá", at: "2026-01-01T10:00:00", subject_word: "Risco", target: {} };
routes["/api/panels/revisao/notes"] = [{ notes: [note], reader: {} }, down];
await show(html`<${NotesCard} kind="spec" id="1" tick=${0} />`);
await show(html`<${NotesCard} kind="spec" id="1" tick=${1} />`);
assert.match(words(), /olá/);
assert.equal(by("stale").length, 1);
render(null, page);
routes["/api/panels/revisao/notes"] = [down];
assert.match(await show(html`<${NotesCard} kind="spec" id="2" tick=${0} />`), /Notas.*o store quebrou/);
render(null, page);
routes["/api/panels/revisao/notes"] = [[404, { message: "sem painel" }]];
assert.equal((await show(html`<${NotesCard} kind="spec" id="3" tick=${0} />`)).trim(), "");
""")


class Refusing:
    """The store loan, refusing each read `refuse(argv)` names."""

    def __init__(self, refuse):
        self.refuse = refuse

    def __getattr__(self, name):
        return getattr(store_loan, name)

    def verb(self, root, argv, stdin=None):
        if self.refuse(argv):
            return 2, {"ok": False, "code": "sp-git-read", "message": "o blob não abre"}
        return store_loan.verb(root, argv, stdin)


class UnreadSection(store.StoreCase, Screens):
    """One section that cannot be read is named in its place, and the rest of the spec opens."""

    def read(self, *headings, tasks=False):
        def refuse(argv):
            return argv[0] == "section" and set(argv[2].split(",")) & set(headings) or tasks and argv[0] == "show"
        self.panel = tarefas.Tarefas(loan=Refusing(refuse))
        return self.panel.spec(self.ctx, {"id": self.beta})

    def test_the_rest_of_the_spec_is_answered(self):
        whole = self.panel.spec(self.ctx, {"id": self.beta})
        self.assertNotIn("unread", whole)
        data = self.read("Design", "Discoveries")
        self.assertEqual({"Design": "o store recusou o pedido; o detalhe está no terminal do portal", "Discoveries": "o store recusou o pedido; o detalhe está no terminal do portal"}, data["unread"])
        self.assertEqual([{**s, "state": "unread", "body": ""} if s["heading"] == "Design" else s
                          for s in whole["sections"]], data["sections"])
        self.assertEqual(whole["tasks"], data["tasks"])

    def test_a_spec_not_read_whole_is_not_approved_from_the_screen(self):
        self.assertTrue(self.panel.spec(self.ctx, {"id": self.beta})["can_approve"])
        data = self.read("Design")
        self.assertEqual((False, None), (data["can_approve"], data["version"]))
        self.assertIn("não foi lida", data["approve_how"])
        with self.assertRaises(pm.Refused) as caught:
            self.panel.approve(self.ctx, {"spec": self.beta, "version": data["version"]})
        self.assertEqual("sp-approve-version-missing", caught.exception.code)

    def test_a_spec_that_does_not_exist_is_still_refused(self):
        with self.assertRaises(pm.Refused) as caught:
            tarefas.Tarefas(loan=store_loan).spec(self.ctx, {"id": "999"})
        self.assertEqual(404, caught.exception.status)

    def test_the_screen_names_each_one_and_calls_none_empty(self):
        self.node("""
const { SpecDetail: SpecView } = await import(ROOT + "/js/detail.mjs");
routes["/api/panels/tarefas/spec"] = [data];
await show(html`<${SpecView} id=${data.id} tick=${0} />`);
assert.equal(by("spec-title")[0].text, "Beta");
assert.match(words(), /Problem text\\./);
assert.match(words(), /Resultado esperado Não foi lido\\. Motivo: o store recusou o pedido; o detalhe está no terminal do portal/);
assert.match(words(), /Tasks \\(\\?\\)/);
assert.match(words(), /Decisões —/);
assert.doesNotMatch(words(), /Nenhuma task ainda|Nenhuma registrada|0\\/0/);
const tab = async (key) => { page.all((n) => n.attrs["data-tab"] === key)[0].click(); await rest(); return words(); };
assert.match(await tab("document"), /Desenho Não foi lido/);
assert.equal(by("approve").length, 0);
assert.match(await tab("impact"), /Impact text\\./);
assert.doesNotMatch(await tab("tasks"), /Nenhuma task ainda/);
assert.doesNotMatch(await tab("document"), /Nenhuma registrada/);
calls.length = 0;
button("Ler de novo").click();
await rest();
assert.ok(calls.some((c) => c.startsWith("GET /api/panels/tarefas/spec")));
""", data=self.read("Proposal", "Design", "Discoveries", tasks=True))


class UnreadEpic(store.StoreCase, Screens):
    """An epic that cannot be read is named on the board, and what is counted without it is a floor."""

    def unread(self, **query):
        self.panel = tarefas.Tarefas(loan=Refusing(lambda argv: argv[0] == "status" and self.epic in argv))
        return self.board(**query)

    def test_the_board_names_it_and_its_cards_keep_its_name(self):
        whole = self.board()
        self.assertEqual(([], False), (whole["epics_unread"], whole["partial"]))
        data = self.unread()
        self.assertEqual([{"id": self.epic, "title": "Programa", "reason": "o store recusou o pedido; o detalhe está no terminal do portal"}], data["epics_unread"])
        self.assertFalse(data["partial"], "without the filter every open spec is counted")
        self.assertEqual({"id": self.epic, "title": "Programa", "wave": 0}, self.cards(data)[self.alfa]["epic"])
        spec = self.panel.spec(self.ctx, {"id": self.alfa})
        self.assertEqual({"id": self.epic, "title": "Programa", "wave": 0}, spec["epic"])

    def test_the_filter_by_it_opens_the_board_with_a_floor(self):
        data = self.unread(epic=self.epic)
        self.assertEqual({self.alfa, self.beta, self.gama}, set(self.cards(data)))
        self.assertTrue(data["partial"])
        found = self.unread(epic=self.alfa)       # not an epic: no filter offers it, so it narrows nothing
        self.assertEqual((set(self.cards(self.unread())), False), (set(self.cards(found)), found["partial"]))

    def test_a_member_line_the_grammar_does_not_read_makes_a_floor_too(self):
        text = store.EPIC.format(a=self.alfa, b=self.beta, c=self.gama) + "* [ ] S4 Quatro — spec: #9\n"
        self.backend.create_spec("plans", text)
        odd = str(self.backend.list_specs("plans")[-1]["id"])
        self.assertTrue(self.board(epic=odd)["partial"])
        self.assertFalse(self.board(epic=self.epic)["partial"])

    def test_the_screen_says_at_least_and_links_the_epic(self):
        self.node("""
const { default: Tarefas } = await import(ROOT + "/screens/tarefas.mjs");
routes["/api/panels/tarefas/board"] = [data];
const draw = () => show(html`<${Tarefas} view="board" tick=${0} project="p" />`);
assert.match(await draw(), /1 épico não pôde ser lido/);
const notice = by("epics-unread")[0];
assert.match(notice.text, /Programa.*o store recusou o pedido; o detalhe está no terminal do portal/);
assert.equal(notice.all((n) => n.localName === "a")[0].attrs.href || notice.all((n) => n.localName === "a")[0].href, "#/?d=spec:" + data.epics[0].id);
assert.match(words(), /ao menos 3 de 3 specs abertas/);
assert.match(words(), /ao menos 1 spec bloqueada/);
assert.match(words(), /reservas de agente ativas: não se sabe/);
assert.doesNotMatch(words(), /ao menos 0/);
render(null, page);
routes["/api/panels/tarefas/board"] = [whole];
assert.doesNotMatch(await draw(), /ao menos|não pôde ser lido/);
""", whole=self.board(), data=self.unread(epic=self.epic))

    def test_the_label_of_a_column_says_the_count_the_screen_shows(self):
        whole, short = self.board(), self.unread(epic=self.epic)
        done = {"lane": "done", "title": "Concluída", "cards": [], "count": 40, "days": 14}
        whole["lanes"] = [*(lane for lane in whole["lanes"] if lane["lane"] != "done"), done]
        self.node("""
const { default: Tarefas } = await import(ROOT + "/screens/tarefas.mjs");
const labels = async (data, group) => {
  render(null, page);
  routes["/api/panels/tarefas/board"] = [data];
  await show(html`<${Tarefas} view="board" tick=${0} project="p" />`);
  await page.all((n) => n.attrs["data-value"] === group)[0].click(); await rest();
  return by("column").map((c) => { const seen = c.all((n) => (n.attrs.class || "") === "note num")[0].text.trim();
    const [title, count] = [c.all((n) => n.localName === "h2")[0].text.trim(), c.attrs["aria-label"]];
    const wanted = seen === "?" ? "não se sabe quantas specs" : `${seen} ${/^(ao menos )?1$/.test(seen) ? "spec" : "specs"}`;
    assert.equal(count, `${title}: ${wanted}`);
    return seen; });
};
for (const group of ["step", "feature", "complexity"]) {
  assert.ok((await labels(short, group)).every((seen) => /^(ao menos \\d+|\\?)$/.test(seen)), group);
  assert.ok((await labels(whole, group)).every((seen) => /^\\d+$/.test(seen)), group);
}
assert.ok((await labels(whole, "step")).includes("40"), "the concluded of the period, not only the newest ones drawn");
""", whole=whole, short=short)


if __name__ == "__main__":
    unittest.main()
