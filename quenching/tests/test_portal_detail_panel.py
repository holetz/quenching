"""The detail panel the shell hosts beside the screen (spec 3261). The shipped modules run in node over the small DOM of
`test_portal_honest_read`, with the frame of `test_portal_narrow` and a history of hash addresses."""
import dataclasses
import json
import pathlib
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_marcos as marcos_tests
from quenching.portal.panels import tarefas
from quenching.specs import store_loan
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


DETAIL = """
const { Detail } = await import(ROOT + "/js/detail.mjs");
globalThis.location = { hash: "#/tarefas/board" };
routes["/api/panels/revisao/notes"] = [{ notes: [], reader: {} }];
for (const [name, body] of Object.entries(PAYLOADS)) routes["/api/panels/" + name] = [body];
const tab = async (name) => { await page.all((n) => n.attrs["data-tab"] === name)[0].click(); await rest(); return words(); };
const draw = async (kind, id) => { render(null, page); return show(html`<${Detail} target=${{ kind, id }} tick=${0} wrote=${() => {}} />`); };
const hrefs = () => page.all((n) => n.localName === "a").map((n) => n.attrs.href);
const frame = (level, tabs) => {
  assert.equal(by("detail")[0].attrs["data-level"], level);
  assert.equal(by("detail-chart").length, 1);
  assert.equal(by("detail-cards")[0].childNodes.filter((n) => n.nodeType === 1).length, 3);
  assert.deepEqual(page.all((n) => n.attrs.role === "tab").map((n) => n.attrs["data-tab"]), tabs);
};
"""


class Payloads(marcos_tests.MarcosCase, honest.Screens):
    """The store of `MarcosCase` with a project, and the panels drawn from what it answers."""

    def setUp(self):
        super().setUp()
        path = pathlib.Path(self.root, ".agents", "quenching.json")
        config = json.loads(path.read_text("utf-8"))
        config.setdefault("specs", {})["projects"] = [{"id": "p1", "name": "Projeto Um", "epics": [self.epic],
                                                       "milestones": ["primeiro"]}]
        path.write_text(json.dumps(config), "utf-8")
        self.tasks = tarefas.Tarefas(loan=store_loan)

    def draw(self, payloads, body):
        self.node(DETAIL + body, PAYLOADS=payloads)



class Levels(Payloads):
    """Each of the five levels drawn from what the panels answer."""

    def test_a_story_draws_its_tags_chart_cards_and_tabs(self):
        spec = self.tasks.spec(self.ctx, {"id": self.story})
        self.draw({"tarefas/spec": spec, "tarefas/effort": self.tasks.effort(self.ctx, {"id": self.story})}, f"""
await draw("spec", "{self.story}");
frame("story", ["overview", "tasks", "team", "notes", "impact", "document"]);
assert.match(words(), /STORY\\s*#\\s*{self.story}/);
assert.ok(hrefs().includes("#/tarefas/board?d=project:p1"));
assert.ok(hrefs().includes("#/tarefas/board?d=spec:{self.epic}"));
assert.ok(hrefs().includes("#/tarefas/board?d=milestone:primeiro"));
for (const name of ["tasks", "team", "notes", "impact", "document"]) await tab(name);
assert.equal(by("records").length + by("findings").length > 0, true);
""")

    def test_a_feature_and_an_epic_draw_their_stories(self):
        for ident, level in ((self.feature, "feature"), (self.epic, "epic")):
            with self.subTest(level=level):
                self.draw({"tarefas/spec": self.tasks.spec(self.ctx, {"id": ident}),
                           "tarefas/epic": self.tasks.epic(self.ctx, {"id": ident}),
                           "tarefas/effort-epic": self.tasks.effort_epic(self.ctx, {"id": ident})}, f"""
await draw("spec", "{ident}");
frame("{level}", ["overview", "stories", "tasks", "team", "notes", "impact", "document"]);
assert.match(words(), /{"FEATURE" if level == "feature" else "ÉPICO"}\\s*#\\s*{ident}/);
await tab("stories");
assert.equal(by("members").length, 1);
for (const name of ["tasks", "team", "notes", "impact", "document"]) await tab(name);
""")

    def test_a_milestone_and_a_project_draw_theirs(self):
        got = self.panel.reads()
        for kind, ident, name, effort in (("milestone", "primeiro", "marcos", "effort-milestone"),
                                          ("project", "p1", "projeto", "effort-project")):
            with self.subTest(kind=kind):
                page = got[name](self.ctx, {"id": ident})
                if kind == "milestone":
                    page["selected"]["forecast"] = {"date": "2099-01-15", "chance": 90, "risk": "on-track"}
                self.draw({f"portfolio/{name}": page,
                           f"portfolio/{effort}": got[effort](self.ctx, {"id": ident})}, f"""
await draw("{kind}", "{ident}");
frame("{kind}", ["overview", "stories", "team", "notes"]);
await tab("stories");
assert.ok(hrefs().includes("#/tarefas/board?d=spec:{self.story}"));
await tab("team");
await tab("notes");
if ("{kind}" === "milestone") {{
  await tab("overview");
  assert.equal(by("impediments").length + by("history").length + by("shared").length, 3);
  assert.match(words(), /Uma coisa/);
  assert.match(by("forecast")[0].text, /Previsão: .*Supõe que o time puxa as specs na ordem do ranking/);
  assert.doesNotMatch(words(), /object Object/);
}}
""")


class MarcosScreen(marcos_tests.MarcosCase, honest.Screens):
    def test_the_table_hides_the_delivered_marks_the_undated_and_opens_the_address(self):
        def row(ident, due, key):
            return {"id": ident, "name": "Marco " + ident, "due": due, "situation": {"key": key, "word": key, "tone": "ok"},
                    "totals": {"total": 1, "done": 0, "remaining": 1, "blocked": 0}, "owner": None, "forecast": None,
                    "forecast_off": None, "impediments": 0, "projects": []}

        data = {"milestones": [row("feito", "2099-01-01", "delivered"), row("aberto", "2099-02-01", "on-time"),
                               row("solto", None, "risk")], "writable": False, "checking": 0}
        self.node("""
routes["/api/panels/portfolio/marcos"] = [DATA];
const replaced = [];
globalThis.history = { replaceState: (state, title, hash) => replaced.push(hash) };
globalThis.location = { hash: "#/portfolio/marcos/aberto" };
globalThis.window.dispatchEvent = () => {};
const { MarcosView } = await import(ROOT + "/screens/portfolio/marcos.mjs");
await show(html`<${MarcosView} tick=${0} item="aberto" />`);
const ids = () => page.all((n) => n.attrs["data-marco"]).map((n) => n.attrs["data-marco"]);
assert.deepEqual(ids(), ["aberto", "solto"]);
assert.match(words(), /sem data/);
assert.deepEqual(replaced, ["#/portfolio/marcos/aberto?d=milestone:aberto"]);
assert.equal(by("assumes").length, 0);
const box = by("hide-delivered")[0];
box.checked = false;
const [kind, run] = box.on.change;
run.call(box, { type: kind, target: box });
await rest();
assert.deepEqual(ids(), ["feito", "aberto", "solto"]);
""", DATA=data)

        data["milestones"][1]["forecast"] = {"date": "2099-01-15", "chance": 90, "risk": "on-track"}
        data["milestones"][2]["forecast"] = {"date": "2099-03-15", "chance": None, "risk": None}
        self.node("""
routes["/api/panels/portfolio/marcos"] = [DATA];
const { MarcosView } = await import(ROOT + "/screens/portfolio/marcos.mjs");
await show(html`<${MarcosView} tick=${0} />`);
assert.equal(by("assumes").length, 1);
assert.match(by("assumes")[0].text, /na ordem do ranking/);
""", DATA=data)


    def test_below_the_table_come_the_moved_dates_of_a_day_and_the_priority_simulation(self):
        card = {"id": "m1", "name": "Marco m1", "due": "2099-01-01", "situation": None, "owner": None,
                "forecast": None, "forecast_off": None, "impediments": 0, "projects": [], "open": True,
                "totals": {"total": 2, "done": 2, "remaining": 0, "blocked": 0}}
        data = {"milestones": [card], "writable": False, "checking": 0, "today": "2099-05-05"}
        moved = {"since": "2099-01-01", "moved": [{"id": "m1", "name": "Marco m1", "day": "2099-01-02",
                                                  "from": "2099-01-01", "to": "2099-02-01", "why": "motivo"}]}
        effect = {"ok": True, "milestone": "m1", "name": "Marco m1", "rows": [],
                  "command": "/quenching-specs po passe o marco m1 à frente na fila"}
        self.node("""
routes["/api/panels/portfolio/marcos"] = [DATA];
routes["/api/panels/portfolio/date-changes"] = [MOVED];
routes["/api/panels/portfolio/simulate"] = [EFFECT];
const { MarcosView } = await import(ROOT + "/screens/portfolio/marcos.mjs");
await show(html`<${MarcosView} tick=${0} />`);
assert.match(words(), /1 de 1 marco/);
assert.match(words(), /2 de 2 concluídas/);
assert.match(words(), /nada/);
assert.match(words(), /Escolha um dia/);
const send = async (node, name) => {
  const [type, run] = node.on[name];
  await run.call(node, { type, preventDefault() {}, target: node, currentTarget: node });
  await rest();
};
const day = by("since")[0];
day.value = "2099-01-01";
await send(day, "change");
assert.match(words(), /motivo/);
assert.equal(by("what-if-see")[0].attrs.disabled !== undefined, true);
const select = by("what-if-milestone")[0];
select.value = "m1";
await send(select, "change");
await send(page.all((n) => n.localName === "form")[0], "submit");
assert.equal(by("request-about").at(-1).text, "O pedido é sobre o marco: Marco m1");
assert.equal(by("next").at(-1).text, EFFECT.command);
const copied = [];
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { clipboard: { writeText: async (text) => { copied.push(text); } } } });
await by("copy").at(-1).click();
await rest();
assert.equal(copied.at(-1), EFFECT.command);
""", DATA=data, MOVED=moved, EFFECT=effect)


class Changes(Payloads):
    """"Trocar" and "Definir": each write carries what the dialog showed, and only for whom may write."""

    BUTTONS = ("change-milestone", "change-project", "change-owner", "change-due")

    def payloads(self):
        return {"tarefas/spec": self.tasks.spec(self.ctx, {"id": self.story}),
                "tarefas/effort": self.tasks.effort(self.ctx, {"id": self.story})}

    def test_each_fact_offers_its_change_and_the_write_says_what_was_shown(self):
        given = self.payloads()
        given["tarefas/spec"].update(people=[{"id": "ana", "name": "Ana"}], owner_id=None, due_declared="2027-01-05", denied={})
        self.draw(given, f"""
routes["/api/panels/tarefas/due"] = [{{ spec: "{self.story}" }}];
await draw("spec", "{self.story}");
for (const name of {list(self.BUTTONS)}) assert.equal(by(name).length, 1, name);
await by("change-due")[0].click();
await rest();
const sent = [];
const real = globalThis.fetch;
globalThis.fetch = (path, init) => {{ if (init.method === "POST") sent.push([path, JSON.parse(init.body)]); return real(path, init); }};
const form = page.all((n) => n.localName === "form")[0];
const [type, submit] = form.on.submit;
await submit.call(form, {{ type, preventDefault() {{}} }});
await rest();
assert.deepEqual(sent, [["/api/panels/tarefas/due", {{ spec: "{self.story}", due: "2027-01-05", was: "2027-01-05" }}]]);
""")

    def test_read_only_and_a_refused_role_offer_no_change(self):
        for extra in ({"writable": False}, {"denied": {f"tarefas/{n}": "x" for n in
                                                       ("milestone-link", "milestone-unlink", "project-link", "owner", "due")}}):
            with self.subTest(extra=list(extra)):
                given = self.payloads()
                given["tarefas/spec"].update(people=[{"id": "ana", "name": "Ana"}], **extra)
                self.draw(given, f"""
await draw("spec", "{self.story}");
for (const name of {list(self.BUTTONS)}) assert.equal(by(name).length, 0, name);
""")


class Requests(Changes):
    """Over Revisão a change is a line of one request to copy, and nothing is written."""

    def test_three_changes_picked_over_revisao_make_one_request_and_write_nothing(self):
        given = self.payloads()
        given["tarefas/spec"].update(people=[{"id": "ana", "name": "Ana"}], owner_id="ana", due_declared="2027-01-05",
                                     milestones=[{"id": "primeiro", "name": "Primeiro"}], writable=False, denied={})
        self.draw(given, f"""
location.hash = "#/revisao?d=spec:{self.story}";
const sent = [];
const real = globalThis.fetch;
globalThis.fetch = (path, init) => {{ if (init && init.method === "POST") sent.push(path); return real(path, init); }};
await draw("spec", "{self.story}");
assert.equal(by("request").length, 0);
const send = async () => {{
  const form = page.all((n) => n.localName === "form")[0];
  const [type, submit] = form.on.submit;
  await submit.call(form, {{ type, preventDefault() {{}} }});
  await rest();
}};
for (const name of ["change-due", "change-owner"]) {{ await by(name)[0].click(); await rest(); await send(); }}
await by("change-milestone")[0].click();
await rest();
await page.all((n) => n.attrs["data-unlink"] === "primeiro")[0].click();
await rest();
assert.deepEqual(sent, []);
assert.equal(by("request").length, 1);
assert.equal(by("next", by("request")[0])[0].text,
  "/quenching-specs po\\n#{self.story} due: 2027-01-05\\n#{self.story} owner: ana\\n#{self.story} milestones: -");
""")


    def test_an_inherited_milestone_and_project_stay_out_of_the_request(self):
        direct = self.tasks.spec(self.ctx, {"id": self.both})
        self.assertEqual({"primeiro": True, "segundo": True}, {m["id"]: m["direct"] for m in direct["milestones"]})
        self.assertEqual([False], [p["direct"] for p in self.tasks.spec(self.ctx, {"id": self.story})["projects"]])
        self.assertEqual([("primeiro", False)],
                         [(m["id"], m["direct"]) for m in self.tasks.spec(self.ctx, {"id": self.story})["milestones"]])

        path = pathlib.Path(self.root, ".agents", "quenching.json")
        config = json.loads(path.read_text("utf-8"))
        config["specs"]["projects"].append({"id": "p2", "name": "Projeto Dois"})
        path.write_text(json.dumps(config), "utf-8")
        given = self.payloads()
        given["tarefas/spec"].update(writable=False, denied={})
        holding = self.tasks.reads()["project-holding"](self.ctx, {"specs": self.story})
        self.draw({**given, "tarefas/project-holding": holding}, f"""
location.hash = "#/revisao?d=spec:{self.story}";
routes["/api/panels/tarefas/project-holding?specs={self.story}"] = [PAYLOADS["tarefas/project-holding"]];
await draw("spec", "{self.story}");
const request = () => by("next", by("request")[0])[0].text;
await by("change-milestone")[0].click();
await rest();
assert.equal(by("inherited-milestones").length, 1);
assert.equal(page.all((n) => n.attrs["data-unlink"] !== undefined).length, 0);
const select = by("add-milestone")[0];
assert.deepEqual(select.all((n) => n.localName === "option").map((n) => n.value).filter(Boolean), ["segundo", "vazio"]);
select.value = "segundo";
let [type, run] = select.on.change;
await run.call(select, {{ type, target: select, currentTarget: select }});
await rest();
const form = (node) => (node.localName === "form" ? node : form(node.parentNode));
[type, run] = form(select).on.submit;
await run.call(form(select), {{ type, preventDefault() {{}}, target: form(select), currentTarget: form(select) }});
await rest();
assert.equal(request(), "/quenching-specs po\\n#{self.story} milestones: segundo");

await by("change-project")[0].click();
await rest();
assert.equal(by("inherited-projects").length, 1);
assert.equal(by("linked-projects").length, 0);
const projects = page.all((n) => n.localName === "select" && n.attrs.name === "project")[0];
const pick = async (value) => {{
  projects.value = value;
  const [kind, changed] = projects.on.change;
  await changed.call(projects, {{ type: kind, target: projects, currentTarget: projects }});
  await rest();
}};
assert.deepEqual(projects.all((n) => n.localName === "option").map((n) => n.value).filter(Boolean), ["p2"]);
await pick("p2");
assert.equal(Boolean(by("project-take")[0].attrs.disabled), false);
const put = by("project-put")[0];
[type, run] = form(put).on.submit;
await run.call(form(put), {{ type, preventDefault() {{}}, submitter: put }});
await rest();
assert.equal(request(), "/quenching-specs po\\n#{self.story} milestones: segundo\\n#{self.story} projects: p2");
""")

    def test_the_dialog_of_several_specs_marks_what_all_of_them_inherit(self):
        def held(direct):
            return {"direct": direct, **({} if direct else {"via": "epic", "because": "9"})}
        project = {"state": "active"}
        holding = {"projects": [
            {**project, "id": "all", "name": "Herdado", "holds": {"1": held(False), "2": held(False)}},
            {**project, "id": "one", "name": "Herdado em uma", "holds": {"1": held(False)}},
            {**project, "id": "mix", "name": "Misto", "holds": {"1": held(False), "2": held(True)}}]}
        given = self.payloads()
        given["tarefas/project-holding"] = holding
        self.draw(given, """
routes["/api/panels/tarefas/project-holding?specs=1%2C2"] = [PAYLOADS["tarefas/project-holding"]];
const { SpecProjects } = await import(ROOT + "/js/kit.mjs");
await show(html`<${SpecProjects} specs=${["1", "2"]} onClose=${() => {}} onDone=${() => {}} />`);
await rest();
const names = (node) => node.all((n) => n.localName === "a").map((n) => n.text);
assert.deepEqual(names(by("inherited-projects")[0]), ["Herdado"]);
assert.deepEqual(names(by("linked-projects")[0]), ["Herdado em uma", "Misto"]);
const select = page.all((n) => n.localName === "select" && n.attrs.name === "project")[0];
assert.deepEqual(select.all((n) => n.localName === "option").map((n) => n.value).filter(Boolean), ["one", "mix"]);
""")

    def test_over_revisao_a_milestone_and_a_project_offer_no_change(self):
        got = self.panel.reads()
        for kind, ident, name in (("milestone", "primeiro", "marcos"), ("project", "p1", "projeto")):
            with self.subTest(kind=kind):
                read = {**got[name](self.ctx, {"id": ident}), "writable": True, "denied": {}}
                self.draw({f"portfolio/{name}": read}, f"""
const offered = () => ["change-due", "change-owner", "change-milestone", "milestone-new", "project-story", "project-milestone"]
  .flatMap((test) => by(test)).length + page.all((n) => n.localName === "button"
    && ["Ligar uma spec", "Ligar", "Editar", "Pausar", "Concluir", "Remover"].includes(n.text.trim())).length;
location.hash = "#/portfolio?d={kind}:{ident}";
await draw("{kind}", "{ident}");
assert.ok(offered() > 0, "elsewhere the panel changes it");
render(null, page);
location.hash = "#/revisao?d={kind}:{ident}";
await draw("{kind}", "{ident}");
assert.equal(offered(), 0);
""")


#: Every section a spec may hold, and the tab of an epic or a feature that shows each one.
SECTIONS = {"document": ["Out of Scope", "Design", "Alternatives Considered", "Open Decisions", "Risks", "Validation",
                         "Handoff", "Execution", "Outcome"], "impact": ["Impact"]}


class SpecPage(Payloads):
    """An epic and a feature keep everything the page of their spec had: the document, the approval and the writes."""

    def payloads(self, ident, ctx=None, **spec):
        ctx = ctx or self.ctx
        read = self.tasks.spec(ctx, {"id": ident})
        read.update(spec)
        return {"tarefas/spec": read, "tarefas/epic": self.tasks.epic(ctx, {"id": ident}),
                "tarefas/effort": self.tasks.effort(ctx, {"id": ident}),
                "tarefas/effort-epic": self.tasks.effort_epic(ctx, {"id": ident})}

    def written(self):
        headings = [h for held in SECTIONS.values() for h in held] + ["Problem", "Proposal"]
        return {"sections": [{"heading": h, "body": f"texto de {h}", "state": "filled"} for h in headings], "unread": {},
                "waiting": {"kind": "approval", "reason": "pronta", "note": None}, "version": "v1", "can_approve": True,
                "writable": True, "denied": {}, "phase": "plans", "decisions": ["uma decisão"], "discoveries": ["um achado"],
                "after_approval": {}, "revoke_command": "cq specs record revoga", "records": {"approved": {"date": "2027-01-02"}},
                "okrs": [{"objective": "o1", "objectiveName": "Objetivo um", "kr": "k1", "resultName": "Resultado",
                          "status": "linked"}]}

    def levels(self):
        return ((self.feature, "feature"), (self.epic, "epic"))

    def test_both_are_approved_from_the_panel_over_the_version_shown(self):
        for ident, level in self.levels():
            with self.subTest(level=level):
                self.draw(self.payloads(ident, **self.written()), f"""
routes["/api/panels/tarefas/approve"] = [{{ spec: "{ident}" }}];
const sent = [];
const real = globalThis.fetch;
globalThis.fetch = (path, init) => {{ if (init.method === "POST") sent.push([path, JSON.parse(init.body)]); return real(path, init); }};
await draw("spec", "{ident}");
assert.equal(by("detail")[0].attrs["data-level"], "{level}");
assert.match(by("detail-main")[0].text, /Ler e aprovar/);
assert.equal(by("approve").length, 0);              // only with the document open
await by("detail-main")[0].click();
await rest();
assert.equal(by("ask-change").length, 1);
await by("approve")[0].click();
await rest();
const confirm = page.all((n) => n.localName === "button" && n.text.trim() === "Aprovar" && n.attrs["data-test"] !== "approve");
assert.equal(confirm.length, 1);
await confirm[0].click();
await rest();
assert.deepEqual(sent, [["/api/panels/tarefas/approve", {{ spec: "{ident}", version: "v1" }}]]);
""")

    def test_every_section_and_write_of_the_spec_is_reachable(self):
        for ident, level in self.levels():
            with self.subTest(level=level):
                self.draw(self.payloads(ident, **self.written()), f"""
await draw("spec", "{ident}");
assert.equal(by("spec-okrs").length, 1);
for (const test of ["spec-marcos", "detail-ties", "spec-effort", "spec-cli"]) assert.equal(by(test).length, 1, test);
for (const [name, headings] of Object.entries({json.dumps(SECTIONS)})) {{
  await tab(name);
  for (const heading of headings) assert.ok(words().includes("texto de " + heading), name + ": " + heading);
}}
await tab("document");
for (const heading of ["Problem", "Proposal", "Validation"]) assert.ok(by("spec-problem")[0].text.includes("texto de " + heading), heading);
assert.equal(by("ask-change").length, 1);           // the decision, once, in the document
for (const test of ["findings", "records", "revoke-how"]) assert.equal(by(test).length, 1, test);
assert.match(words(), /uma decisão/);
assert.match(words(), /um achado/);
await tab("notes");
assert.equal(by("note-text").length, 1);
""")

    def test_the_document_names_the_findings_the_spec_took(self):
        ident, _ = self.levels()[0]
        held = {"open": 0, "list": "cq specs findings --spec 1", "taken": [
            {"id": "20261226-0000000a", "state": "resolved", "severity": "low", "title": '"<b>one</b>"'},
            {"id": "20261226-0000000b", "state": "spec", "severity": "high", "title": '"two"'},
            {"id": "20261226-0000000c", "state": "dismissed", "severity": "low", "title": '"three"'}], "takenMore": 7}
        self.draw(self.payloads(ident, **{**self.written(), "findings": held}), f"""
await draw("spec", "{ident}");
await tab("document");
const taken = by("taken-findings")[0];
assert.match(taken.text, /resolvido.*"<b>one<\\/b>".*nesta spec.*"two".*descartado.*"three"/s);
assert.match(by("taken-more")[0].text, /e mais 7.*cq specs findings --spec 1/);
assert.deepEqual(taken.all((n) => n.localName === "a").map((n) => n.attrs.href),
  ["#/tarefas/finding%3A20261226-0000000a", "#/tarefas/finding%3A20261226-0000000b",
   "#/tarefas/finding%3A20261226-0000000c"]);
""")

    def test_a_decision_it_waits_for_is_registered_above_the_tabs(self):
        for ident, level in self.levels():
            with self.subTest(level=level):
                waiting = {**self.written(), "waiting": {"kind": "decision", "reason": "bloqueada", "note": None}}
                self.draw(self.payloads(ident, **waiting), f"""
await draw("spec", "{ident}");
assert.equal(by("ask-change").length, 1);
await by("ask-change")[0].click();
await rest();
assert.equal(by("ask-note").length, 1);
""")

    def test_a_finished_epic_offers_no_change_of_owner_due_or_milestone(self):
        for ident, level in self.levels():
            with self.subTest(level=level):
                done = self.payloads(ident, **{**self.written(), "phase": "archive", "waiting": None})
                done["tarefas/epic"].update(people=[{"id": "ana", "name": "Ana"}])
                self.draw(done, f"""
await draw("spec", "{ident}");
for (const name of ["change-milestone", "change-owner", "change-due", "note-text"]) assert.equal(by(name).length, 0, name);
""")

    def test_read_only_and_a_hosted_portal_offer_no_action(self):
        read_only = dataclasses.replace(self.ctx, read_only=True)
        refused = {f"tarefas/{n}": "o portal hospedado não grava" for n in (
            "approve", "note", "effort", "owner", "due", "milestone-link", "milestone-unlink", "project-link", "child-new")}
        for name, over in (("read-only", {}), ("hosted", {"denied": refused, "hosted": True})):
            for ident, level in ((self.story, "story"), *self.levels()):
                with self.subTest(portal=name, level=level):
                    given = self.payloads(ident, read_only) if level != "story" else {
                        "tarefas/spec": self.tasks.spec(read_only, {"id": ident}),
                        "tarefas/effort": self.tasks.effort(read_only, {"id": ident})}
                    for key, payload in given.items():
                        given[key] = {**payload, **over}
                    given["tarefas/spec"].update(waiting={"kind": "approval", "reason": "pronta", "note": None},
                                                 version="v1", people=[{"id": "ana", "name": "Ana"}])
                    if "tarefas/epic" in given:
                        given["tarefas/epic"].update(command="/quenching-specs orchestrate 1", people=[{"id": "ana", "name": "Ana"}])
                    self.draw(given, f"""
await draw("spec", "{ident}");
const offered = () => page.all((n) => n.localName === "button" && n.attrs.role !== "tab"
  && !/(^| )(fold|wave-pick)( |$)/.test(n.attrs.class || "") && !["Expandir tudo", "Recolher tudo"].includes(n.text.trim()))
  .map((n) => n.text.trim());
for (const name of page.all((n) => n.attrs.role === "tab").map((n) => n.attrs["data-tab"])) {{
  await tab(name);
  assert.deepEqual(offered(), [], name);
  assert.equal(page.all((n) => ["form", "select", "textarea"].includes(n.localName)).length, 0, name);
}}
""")


class Links(Frame):
    """Every screen names an item through the one helper of the kit."""

    def test_an_address_from_the_server_opens_over_the_screen_now_shown(self):
        self.shell("""
const { detailHref, itemHref } = await import(ROOT + "/js/kit.mjs");
location.hash = "#/portfolio/marcos/m1?d=spec:2";
assert.equal(detailHref("spec", "7"), "#/portfolio/marcos/m1?d=spec:7");
assert.equal(itemHref("#/tarefas?d=spec:9"), "#/portfolio/marcos/m1?d=spec:9");
assert.equal(itemHref("#/tarefas/finding:3"), "#/tarefas/finding:3");
""")

    def test_no_screen_builds_the_address_of_a_spec_by_hand(self):
        for source in sorted((SHELL / "screens").rglob("*.js")):
            with self.subTest(source=source.name):
                self.assertNotRegex(source.read_text("utf-8"), r'viewHref\("(spec|epic):|"(spec|epic):" \+')


class Divider(Frame):
    """The width moves by keys and by a pointer, within limits, and the cookie brings it back."""

    SHELL_JS = """
globalThis.innerWidth = 1440;
document.cookie = "";
const bar = () => one("detail-divider");
const fireOn = async (name, event) => { const [type, run] = bar().on[name]; run.call(bar(), { type, preventDefault() {}, currentTarget: bar(), ...event }); await rest(); };
const width = () => Number(bar().attrs["aria-valuenow"]);
"""

    def test_the_arrows_and_the_ends_move_it_within_limits(self):
        self.shell(self.SHELL_JS + """
await open(data());
await goTo("#/tarefas/board?d=spec:1");
assert.equal(bar().attrs.role, "separator");
assert.equal(width(), 480);
await fireOn("keydown", { key: "ArrowLeft" });
assert.equal(width(), 504);
assert.match(document.cookie, /^portal-detail-width=504; Path=\\/; Max-Age=\\d+; SameSite=Strict$/);
await fireOn("keydown", { key: "ArrowRight" });
assert.equal(width(), 480);
await fireOn("keydown", { key: "Home" });
await fireOn("keydown", { key: "ArrowRight" });
assert.equal(width(), 360);
await fireOn("keydown", { key: "End" });
assert.equal(width(), 840);
""")

    def test_a_drag_moves_it_and_the_width_survives_a_reload(self):
        self.shell(self.SHELL_JS + """
await open(data());
await goTo("#/tarefas/board?d=spec:1");
await fireOn("pointerdown", { clientX: 900, pointerId: 1 });
await fireOn("pointermove", { clientX: 800 });
await fireOn("pointerup", {});
assert.equal(width(), 580);
assert.match(document.cookie, /portal-detail-width=580;/);
await fireOn("pointermove", { clientX: 700 });        // released: nothing follows the pointer
assert.equal(width(), 580);
await click(one("detail-close"));
await goTo("#/tarefas/board?d=spec:2");
assert.equal(width(), 580);
""")


class ScrollBehind(Frame):
    """The screen behind the panel keeps its scroll: no scroll anchoring while the panel is open (a browser round found it)."""

    def test_anchoring_is_off_while_the_panel_is_open_and_back_after_it(self):
        self.shell("""
document.documentElement.style = {};
await open(data());
await goTo("#/tarefas/board?d=spec:1");
assert.equal(document.documentElement.style.overflowAnchor, "none");
await click(one("detail-close"));
await rest(100);
assert.equal(document.documentElement.style.overflowAnchor, "");
""")


class Layout(unittest.TestCase):
    def test_up_to_1100_px_the_panel_covers_the_content(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        self.assertRegex(sheet, r"@media \(max-width: 1100px\) \{\s*\.detail \{ position: fixed")


if __name__ == "__main__":
    unittest.main()
