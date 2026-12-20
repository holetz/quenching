"""The automatic refresh never redraws over an unsaved edit (spec 2546).

The real `ui.js`, `write.js` and `detail.js` run in node over a small DOM, with the clock, the
network and the event stream in the test's hands. No socket opens.
"""

import pathlib
import shutil
import subprocess
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import portal as portal_mod

UI = pathlib.Path(portal_mod.static_dir()) / "ui"
NODE = shutil.which("node")

HARNESS = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert");
const [dir, body, hash, stream, before] = process.argv.slice(1);

class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.attrs = {}; this.kids = []; this.parent = null;
    this.on = {}; this.style = {}; this.dataset = {}; this.classList = { toggle() {}, add() {} }; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith("data-")) this.dataset[k.slice(5)] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  toggleAttribute(k, on) { if (on) this.attrs[k] = ""; else delete this.attrs[k]; }
  set className(v) { this.attrs.class = v; }
  get className() { return this.attrs.class || ""; }
  closest(sel) { for (let e = this; e; e = e.parent) if (sel.slice(1, -1) in e.attrs) return e; return null; }
  set disabled(v) { this.toggleAttribute("disabled", v); }
  get disabled() { return "disabled" in this.attrs; }
  get type() { return this.attrs.type || ""; }
  set textContent(v) { this.kids = [String(v)]; }
  get textContent() { return this.kids.map((k) => (k instanceof El ? k.textContent : k)).join(""); }
  append(...ks) { for (const k of ks) { if (k instanceof El) k.parent = this; this.kids.push(k); } }
  prepend(k) { k.parent = this; this.kids.unshift(k); }
  replaceChildren(...ks) { for (const k of this.kids) if (k instanceof El) k.parent = null; this.kids = []; this.append(...ks); }
  remove() { this.parent.kids = this.parent.kids.filter((k) => k !== this); this.parent = null; }
  get isConnected() { return this === page || !!this.parent && this.parent.isConnected; }
  get children() { return this.kids.filter((k) => k instanceof El); }
  all() { return this.children.flatMap((k) => [k, ...k.all()]); }
  querySelectorAll(sel) {
    const parts = sel.split(",").map((s) => s.trim());
    return this.all().filter((e) => parts.some((p) => p === "button:not(:disabled)" ? e.tagName === "BUTTON" && !e.disabled
      : p[0] === "." ? e.className.split(" ").includes(p.slice(1))
      : p[0] === "[" ? p.slice(1, -1) in e.attrs : e.tagName === p.toUpperCase()));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  get options() { return this.all().filter((e) => e.tagName === "OPTION"); }
  get defaultSelected() { return "selected" in this.attrs; }
  get defaultValue() { return this.tagName === "TEXTAREA" ? this.textContent : this.attrs.value || ""; }
  get value() {
    if (this.typed !== undefined) return this.typed;
    if (this.tagName === "OPTION") return this.attrs.value;
    if (this.tagName !== "SELECT") return this.defaultValue;
    const o = this.options.find((x) => x.defaultSelected) || this.options[0];
    return o ? o.value : "";
  }
  set value(v) { this.typed = String(v); }
  addEventListener(ev, fn) { (this.on[ev] = this.on[ev] || []).push(fn); }
  fire(ev) { return Promise.all((this.on[ev] || []).map((fn) => fn({ preventDefault() {}, target: this }))); }
  focus() { document.activeElement = this; }
}

const page = new El("body");
const shell = {};
for (const id of ["main", "conn", "conn-text", "human-count", "project-name", "help"]) {
  shell[id] = new El("div"); shell[id].setAttribute("id", id); page.append(shell[id]);
}
const main = shell.main;
const document = { activeElement: page, hidden: false, on: {}, createElement: (t) => new El(t),
  addEventListener(ev, fn) { this.on[ev] = fn; },
  getElementById: (id) => page.all().find((e) => e.attrs.id === id) || null, querySelectorAll: () => [] };

/* The server: `replies[route]` is what it answers, `hold(route)` keeps the answer until released. */
const calls = [], held = {}, headers = {};
const spec = { id: "7", title: "Sete", stage: "captured", progress: { checked: 0, total: 0 }, rank: 1 };
const replies = { specs: { specs: [spec, { ...spec, id: "8", title: "Oito", rank: 2 }], stages: [] }, human: { count: 0 },
  config: { ok: true, writable: true, headings: ["Problem", "Proposal"] },
  "specs/7": { spec, sections: [], tasks: [] },
  capture: { ok: true, id: 9 }, section: { ok: true }, discovery: { ok: true }, reorder: { ok: true, written: 2 } };
function hold(route) { let free; held[route] = new Promise((r) => { free = r; }); return () => { delete held[route]; free(); }; }
async function fetch(url, opts) {
  const route = url.replace(/^.*?\/api\//, "");
  calls.push({ route, body: opts && opts.body ? JSON.parse(opts.body) : null });
  if (held[route]) await held[route];
  const data = replies[route];
  return { ok: !!data && data.ok !== false, status: data ? 200 : 404, headers: { get: (name) => headers[name] || null }, json: async () => data || { ok: false } };
}

const clock = { now: 0, next: 1, jobs: new Map() };
const later = (every) => (fn, ms) => { const id = clock.next++; clock.jobs.set(id, { fn, at: clock.now + ms, every: every ? ms : 0 }); return id; };
const clear = (id) => clock.jobs.delete(id);
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setImmediate(r)); };
async function pass(ms) {
  const end = clock.now + ms;
  for (;;) {
    const due = [...clock.jobs].filter(([, j]) => j.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
    if (!due) break;
    const [id, job] = due;
    clock.now = job.at;
    if (job.every) job.at += job.every; else clock.jobs.delete(id);
    job.fn();
    await settle();
  }
  clock.now = end;
}

let es = null;
const streams = []; /* every stream the page opened; `live()` are the ones it did not close */
const live = () => streams.filter((s) => !s.closed).length;
class EventSource {
  constructor() { this.on = {}; es = this; streams.push(this); }
  close() { this.closed = true; }
  addEventListener(ev, fn) { this.on[ev] = fn; }
  emit(ev, data) { this.on[ev]({ data: JSON.stringify(data || {}) }); return settle(); }
}
const location = { hash, search: "", get href() { return "http://127.0.0.1/" + this.hash; } };
const history = { replaceState: (data, title, url) => { location.hash = new URL(url).hash; } };
/* The human at the confirmation: `asked` keeps each question, `stay` is the answer "do not leave". */
const asked = []; let stay = false;
class CustomEvent {}
const win = { on: {}, confirm: (text) => { asked.push(text); return !stay; }, addEventListener(ev, fn) { this.on[ev] = fn; }, dispatchEvent() {},
  QMarkdown: { render: () => new El("div") }, QVList: { mount() {} } };
const ctx = vm.createContext({ window: win, document, location, history, CustomEvent, fetch, URLSearchParams, URL, console,
  setTimeout: later(false), setInterval: later(true), clearTimeout: clear, clearInterval: clear,
  ...(stream === "sse" ? { EventSource } : {}) });
eval(before);
for (const f of ["write.js", "detail.js", "sessions.js", "settings.js", "ui.js"]) vm.runInContext(fs.readFileSync(dir + "/" + f, "utf8"), ctx);

const $ = (id) => document.getElementById(id);
const button = (text) => main.all().find((e) => e.tagName === "BUTTON" && e.textContent === text);
const reads = () => calls.filter((c) => c.route === "specs").length;
const change = () => es.emit("change", {});
const tab = (hidden) => { document.hidden = hidden; document.on.visibilitychange(); return settle(); };
const hide = () => tab(true), show = () => tab(false);
const go = (to) => { location.hash = to; win.on.hashchange(); return settle(); };
const unload = () => { const ev = { asks: false, preventDefault() { this.asks = true; } }; win.on.beforeunload(ev); return ev.asks; };
const submit = () => main.all().find((e) => e.tagName === "FORM").fire("submit");
(async () => { await settle(); await eval("(async () => {" + body + "})()"); })()
  .then(() => process.exit(0), (e) => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "node is not installed")
class AutomaticRefresh(unittest.TestCase):
    def run_page(self, body, page="#/capture", stream="sse", before=""):
        done = subprocess.run([NODE, "-e", HARNESS, str(UI), body, page, stream, before],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_without_an_edit_the_page_is_redrawn(self):
        self.run_page("""
            const before = $("cap-title"), n = reads();
            await change();
            assert.equal(reads(), n + 1);
            assert.ok($("cap-title") && $("cap-title") !== before);
            assert.equal($("held"), null);
        """)

    def test_a_change_event_keeps_the_typed_text_reads_the_data_and_says_so(self):
        self.run_page("""
            $("cap-title").value = "T"; $("cap-problem").value = "P";
            const n = reads();
            await change(); await change();
            assert.equal(reads(), n + 2);
            assert.equal($("cap-title").value, "T"); assert.equal($("cap-problem").value, "P");
            assert.equal(main.all().filter((e) => e.attrs.id === "held").length, 1);
            await pass(60000);
            assert.equal($("cap-problem").value, "P");
        """)

    def test_an_update_on_disk_is_said_on_every_page_and_keeps_the_typed_text(self):
        told = """
            const told = () => main.all().filter((e) => e.attrs.id === "restart");
            assert.equal(told().length, 0);
            $("cap-problem").value = "P";
            %s
            assert.equal(told().length, 1);
            assert.ok(told()[0].textContent.includes("cq portal serve"));
            assert.equal($("cap-problem").value, "P");
            await go("#/push");
            assert.equal(told().length, 1);
        """
        for how in ('await es.emit("restart", { command: "cq portal serve" });',
                    'headers["X-Quenching-Restart"] = "cq portal serve"; await change(); await change();'):
            with self.subTest(how=how):
                self.run_page(told % how)

    def test_the_timer_of_a_server_without_events_keeps_the_typed_text(self):
        self.run_page("""
            $("cap-problem").value = "P";
            const n = reads();
            await pass(95000);
            assert.equal(reads(), n + 3);
            assert.equal($("cap-problem").value, "P");
        """, stream="none")

    def test_a_focused_empty_field_keeps_its_focus_until_it_is_left(self):
        self.run_page("""
            const field = $("cap-title");
            field.focus();
            await change();
            assert.equal($("cap-title"), field);
            document.activeElement = page;
            await pass(5000);
            assert.ok($("cap-title") !== field);
            assert.equal($("held"), null);
        """)

    def test_an_erased_text_and_a_saved_one_let_the_page_redraw(self):
        for name, act in (("erased", '$("cap-title").value = "";'),
                          ("saved", '$("cap-problem").value = "P"; $("cap-size").value = "low"; await submit();')):
            with self.subTest(name):
                self.run_page("""
                    const field = $("cap-title");
                    field.value = "T";
                    await change();
                    %s
                    await pass(5000);
                    assert.ok($("cap-title") !== field);
                    assert.equal($("cap-title").value, "");
                """ % act)

    def test_a_refused_capture_keeps_the_text(self):
        self.run_page("""
            replies.capture = { ok: false, code: "x", message: "não" };
            $("cap-title").value = "T"; $("cap-problem").value = "P";
            await submit(); await change(); await pass(60000);
            assert.equal($("cap-title").value, "T"); assert.equal($("cap-problem").value, "P");
        """)

    def test_text_typed_while_the_capture_runs_is_a_new_draft(self):
        self.run_page("""
            $("cap-title").value = "T"; $("cap-problem").value = "P";
            const free = hold("capture"), sent = submit();
            $("cap-problem").value = "P e o próximo";
            free(); await sent; await change(); await pass(60000);
            assert.equal($("cap-title").value, ""); assert.equal($("cap-problem").value, "P e o próximo");
        """)

    def test_the_detail_keeps_the_section_the_heading_and_the_discovery(self):
        for field, text in (("act-body", "texto"), ("act-heading", "Proposal"), ("act-note", "achado")):
            with self.subTest(field):
                self.run_page("""
                    $("%s").value = "%s";
                    await change(); await pass(60000);
                    assert.equal($("%s").value, "%s");
                """ % (field, text, field, text), page="#/spec/7")

    def test_a_saved_section_redraws_and_a_pending_discovery_still_holds(self):
        self.run_page("""
            const body = $("act-body");
            body.value = "texto"; $("act-heading").value = "Proposal"; $("act-note").value = "achado";
            await button("Gravar seção").fire("click");
            await change(); await pass(5000);
            assert.equal($("act-note").value, "achado");
            await button("Registrar descoberta").fire("click");
            await pass(5000);
            assert.ok($("act-body") !== body);
            assert.equal($("act-body").value, "");
        """, page="#/spec/7")

    def test_text_typed_while_the_detail_saves_is_a_new_draft(self):
        self.run_page("""
            $("act-body").value = "um"; $("act-note").value = "a";
            const a = hold("section"), b = hold("discovery");
            const sent = [button("Gravar seção").fire("click"), button("Registrar descoberta").fire("click")];
            $("act-body").value = "um dois"; $("act-note").value = "a b";
            a(); b(); await Promise.all(sent); await change(); await pass(60000);
            assert.equal($("act-body").value, "um dois"); assert.equal($("act-note").value, "a b");
        """, page="#/spec/7")

    READ = """
        const sent = () => calls.filter((c) => c.route === "section").pop().body;
        const save = () => button("Gravar seção").fire("click");
        const answer = (section, previous, version) => ({ ok: true, section, previous, version });
        replies["specs/7"] = { spec, tasks: [], sections: [
          { heading: "Problem", state: "filled", body: "lido", version: "p1" },
          { heading: "Discoveries", state: "absent", body: "", version: "absent" }] };
        replies.config.headings = ["Problem", "Discoveries"];
        await go("#/spec/7");
    """

    def test_a_refused_section_keeps_the_text_and_only_its_own_button_writes_over(self):
        self.run_page(self.READ + """
            const changed = (version, current) => ({ ok: false, code: "sp-section-changed", section: "Problem", version, current });
            replies.section = changed("p2", "da outra pessoa");
            $("act-body").value = "meu";
            await save(); await save();
            assert.deepEqual(sent(), { spec: "7", heading: "Problem", body: "meu", version: "p1" });
            await change(); await pass(60000);
            assert.equal($("act-body").value, "meu");
            assert.match(main.textContent, /da outra pessoa/); assert.match(main.textContent, /nada foi gravado/);
            assert.equal($("act-heading").disabled, false);
            replies.section = changed("p3", "mais uma");
            await button("Gravar no lugar do atual").fire("click");
            assert.equal(sent().version, "p2"); assert.match(main.textContent, /mais uma/);
            assert.equal($("act-body").value, "meu");
            replies.section = answer("Problem", "p3", "p4");
            await button("Gravar no lugar do atual").fire("click");
            assert.equal(sent().version, "p3"); assert.equal(button("Gravar no lugar do atual"), undefined);
            await save();
            assert.equal(sent().version, "p4");
        """)

    def test_a_text_saved_once_and_refused_later_is_unsaved_again(self):
        self.run_page(self.READ + """
            replies.section = answer("Problem", "p1", "p2");
            $("act-body").value = "meu"; $("act-note").value = "achado";
            await save();
            replies.section = { ok: false, code: "sp-section-changed", section: "Problem", version: "p3", current: "x" };
            await save();
            $("act-note").value = "";
            await change(); await pass(60000);
            assert.equal($("act-body").value, "meu"); assert.ok(button("Gravar no lugar do atual"));
        """)

    def test_choosing_another_section_drops_the_refused_one_from_the_screen(self):
        self.run_page(self.READ + """
            replies.section = { ok: false, code: "sp-section-changed", section: "Problem", version: "p2", current: "" };
            $("act-body").value = "meu";
            await save();
            assert.ok(button("Gravar no lugar do atual"));
            $("act-heading").value = "Discoveries"; await $("act-heading").fire("change");
            assert.equal(button("Gravar no lugar do atual"), undefined);
            assert.equal($("act-body").value, "");
            $("act-heading").value = "Problem"; await $("act-heading").fire("change");
            assert.equal($("act-body").value, "meu");
        """)

    PICK = """
        const pick = (name) => { $("act-heading").value = name; return $("act-heading").fire("change"); };
        const sections = replies["specs/7"].sections;
    """

    def test_the_field_opens_with_the_stored_text_and_follows_the_section(self):
        self.run_page(self.READ + self.PICK + """
            assert.equal($("act-body").value, "lido");
            await pick("Discoveries");
            assert.equal($("act-body").value, "");
            await pick("Problem");
            $("act-body").value += "\\n\\nmais";
            replies.section = answer("Problem", "p1", "p2");
            await save();
            assert.deepEqual(sent(), { spec: "7", heading: "Problem", body: "lido\\n\\nmais", version: "p1" });
            await pick("Discoveries"); await pick("Problem");
            assert.equal($("act-body").value, "lido\\n\\nmais");
        """)

    def test_each_section_keeps_its_own_draft_and_a_hidden_one_holds_the_refresh(self):
        self.run_page(self.READ + self.PICK + """
            const label = () => $("act-heading").options[0].textContent;
            $("act-body").value = "lido e meu";
            await pick("Discoveries");
            assert.equal(label(), "Problem (não gravado)");
            $("act-body").value = "- achado";
            replies.section = answer("Discoveries", "absent", "d1");
            await save();
            assert.equal(sent().body, "- achado");
            await change(); await pass(60000);
            await pick("Problem");
            assert.equal($("act-body").value, "lido e meu"); assert.equal(label(), "Problem");
            await change(); await pass(60000);
            assert.equal($("act-body").value, "lido e meu");
            replies.section = answer("Problem", "p1", "p2");
            await save();
            assert.equal(sent().version, "p1");
            sections[0].body = "da releitura";
            await change(); await pass(5000);
            assert.equal($("act-body").value, "da releitura");
        """)

    def test_an_unchanged_text_goes_back_as_it_was_read(self):
        self.run_page(self.READ + self.PICK + """
            sections[0].body = "\\r\\n    um\\r\\ndois\\r\\n\\r\\n";
            await go("#/spec/7");
            const field = $("act-body");
            assert.equal(field.value, "    um\\ndois");
            replies.section = { ...answer("Problem", "p1", "p1"), action: "unchanged" };
            await save();
            assert.equal(sent().body, "    um\\r\\ndois");
            assert.match(main.textContent, /nada foi gravado/);
            await change();
            assert.ok($("act-body") !== field); /* CRLF alone is not an edit */
        """)

    def test_a_discovery_enters_the_text_that_will_be_saved(self):
        self.run_page(self.READ + self.PICK + """
            const note = (previous, version, body) => {
              replies.discovery = { ...answer("Discoveries", previous, version), body };
              $("act-note").value = "x";
              return button("Registrar descoberta").fire("click");
            };
            await note("absent", "d1", "\\n- um\\n");
            await pick("Discoveries");
            assert.equal($("act-body").value, "- um");
            await note("d1", "d2", "\\n- um\\n- dois\\n".trim());
            assert.equal($("act-body").value, "- um\\n- dois");
            $("act-body").value = "- um, revisto\\n- dois";
            await note("d2", "d3", "- um\\n- dois\\n- três");
            assert.equal($("act-body").value, "- um, revisto\\n- dois\\n- três");
            await pick("Problem");
            await note("d3", "d4", "- um\\n- dois\\n- três\\n- quatro");
            await pick("Discoveries");
            assert.equal($("act-body").value, "- um, revisto\\n- dois\\n- três\\n- quatro");
            await note("d4", "d5", "- outro texto");
            await save();
            assert.equal(sent().version, "d4"); /* a rewritten section is refused, not overwritten */
        """)

    def test_the_same_person_s_writes_follow_the_version_of_each_answer(self):
        self.run_page(self.READ + """
            $("act-note").value = "achado"; $("act-body").value = "meu"; $("act-heading").value = "Discoveries";
            replies.discovery = answer("Discoveries", "absent", "d1");
            await button("Registrar descoberta").fire("click");
            replies.section = answer("Discoveries", "d1", "d2");
            await save();
            assert.equal(sent().version, "d1");
            await save();
            assert.equal(sent().version, "d2");
            replies.discovery = answer("Discoveries", "outra", "d4");
            await button("Registrar descoberta").fire("click"); await save();
            assert.equal(sent().version, "d2");
        """)

    APPROVE = READ + """
        const asks = () => calls.filter((c) => c.route === "approve").map((c) => c.body);
        const approve = () => button("Aprovar").fire("click");
        const AGREE = "Aprovar o texto atual";
        const changed = (title, ...rows) => ({ ok: false, code: "sp-approve-changed", title,
          changed: rows.map(([section, version, current]) => ({ section, version, current })) });
    """

    def test_an_approval_sends_what_the_page_showed(self):
        self.run_page(self.APPROVE + """
            replies.approve = { ok: true };
            await approve();
            assert.deepEqual(asks(), [{ spec: "7", title: "Sete", versions: { Problem: "p1" } }]);
            assert.match(main.textContent, /Aprovada por você/); assert.equal(button(AGREE), undefined);
        """)

    def test_a_refused_approval_shows_the_text_and_keeps_the_draft(self):
        self.run_page(self.APPROVE + """
            $("act-body").value = "meu";
            replies.approve = changed("Sete, novo", ["Problem", "p2", "da outra pessoa"], ["Discoveries", "d1", "- achado"]);
            await approve();
            for (const text of [/nada foi aprovado/, /Sete, novo/, /da outra pessoa/, /- achado/]) assert.match(main.textContent, text);
            assert.equal($("act-body").value, "meu");
            await change(); await pass(60000);
            assert.ok(button(AGREE), "the refresh keeps it while there is a draft");
            await approve();
            assert.deepEqual(asks()[1], asks()[0], "the same button is refused again");
            replies.approve = changed("Sete, novo", ["Problem", "p3", "mais uma"]);
            await button(AGREE).fire("click");
            assert.deepEqual(asks()[2], { spec: "7", title: "Sete, novo", versions: { Problem: "p2", Discoveries: "d1" } });
            assert.match(main.textContent, /mais uma/);
            replies.approve = { ok: true };
            await button(AGREE).fire("click");
            assert.equal(asks()[3].versions.Problem, "p3"); assert.equal(button(AGREE), undefined);
            assert.equal($("act-body").value, "meu");
            replies.section = { ok: false, code: "sp-section-changed", section: "Problem", version: "p3", current: "mais uma" };
            await save();
            assert.equal(sent().version, "p1", "the draft still does not write over the text approved");
        """)

    def test_the_person_s_own_writes_count_as_shown(self):
        self.run_page(self.APPROVE + """
            replies.approve = { ok: true };
            replies.section = answer("Problem", "p1", "p2");
            $("act-body").value = "meu"; await save();
            const note = (previous, version) => {
              replies.discovery = { ...answer("Discoveries", previous, version), body: "- x" };
              $("act-note").value = "x";
              return button("Registrar descoberta").fire("click");
            };
            await note("absent", "d1"); await approve();
            assert.deepEqual(asks()[0].versions, { Problem: "p2", Discoveries: "d1" });
            await note("da outra pessoa", "d3"); await approve();
            assert.equal(asks()[1].versions.Discoveries, "d1", "another person's line was never shown");
        """)

    def test_the_moved_order_stays_until_it_is_saved(self):
        self.run_page("""
            const first = () => main.all().find((e) => e.tagName === "LI").textContent;
            const list = main.all().find((e) => e.tagName === "OL");
            await main.all().find((e) => e.attrs["aria-label"] === "Descer #7").fire("click");
            await change(); await pass(60000);
            assert.match(first(), /#8/);
            replies.reorder = { ok: false, code: "x", message: "não" };
            await button("Salvar ordem").fire("click"); await change(); await pass(5000);
            assert.match(first(), /#8/);
            assert.equal(button("Salvar ordem").disabled, false);
            replies.reorder = { ok: true, written: 2 };
            await button("Salvar ordem").fire("click"); await pass(5000);
            assert.deepEqual(calls.filter((c) => c.route === "reorder").pop().body, { order: ["8", "7"], levels: { 7: "", 8: "" } });
            assert.ok(main.all().find((e) => e.tagName === "OL") !== list);
        """, page="#/reorder")

    REFUSED = """
        replies.specs.specs = [["7", { level: "1" }], ["8", { criticality: "high" }], ["9", null]]
          .map(([id, priority], i) => ({ ...spec, id, title: "T" + id, rank: i + 1, priority }));
        await go("#/board"); await go("#/reorder");
        const order = () => main.all().find((e) => e.attrs.class === "wr-rank").children
          .map((li) => li.textContent.slice(0, 2)).join(" ");
        const sent = () => calls.filter((c) => c.route === "reorder").pop().body;
        const press = (text) => button(text).fire("click");
        const OVER = "Gravar a minha ordem no lugar da atual", DROP = "Descartar a minha e usar a gravada";
        await main.all().find((e) => e.attrs["aria-label"] === "Descer #7").fire("click");
        replies.reorder = { ok: false, code: "sp-reorder-changed",
          changed: [{ id: "7", read: "1", current: "4", archived: false }, { id: "9", read: "", current: "", archived: true }],
          current: [{ id: "8", title: "T8", level: "high" }, { id: "5", title: "Nova", level: "3" }, { id: "7", title: "T7", level: "4" }] };
        await press("Salvar ordem");
    """

    def test_a_refused_order_stays_and_the_stored_one_is_shown_beside_it(self):
        self.run_page(self.REFUSED + """
            assert.deepEqual(sent(), { order: ["8", "7", "9"], levels: { 7: "1", 8: "high", 9: "" } });
            assert.equal(order(), "#8 #7 #9");
            for (const text of [/nada foi gravado/, /#7: era 1, agora é 4/, /#9: foi arquivada/, /#5: entrou depois/, /#5 Nova/]) {
              assert.match(main.textContent, text);
            }
            await change(); await pass(60000);
            assert.equal(order(), "#8 #7 #9"); assert.ok(button("Gravar a minha ordem no lugar da atual")); assert.ok(unload());
            await press("Salvar ordem");
            assert.equal(sent().levels[7], "1", "the same button is refused again");
        """, page="#/board")

    def test_an_order_written_in_part_says_how_much_and_can_be_saved_again(self):
        self.run_page(self.REFUSED + """
            replies.reorder = { ok: false, code: "sp-gh-stale-write", message: "issue #9 changed",
              written: 2, pending: 1, levels: { 8: "1", 7: "2" } };
            await press("Salvar ordem");
            for (const text of [/2 de 3 níveis gravados, falta 1/, /salve de novo/, /issue #9 changed/]) {
              assert.match(main.textContent, text);
            }
            assert.equal(order(), "#8 #7 #9"); assert.ok(unload());
            assert.equal(button("Salvar ordem").disabled, false);
            await press("Salvar ordem");
            assert.deepEqual(sent().levels, { 7: "2", 8: "1", 9: "" });
        """, page="#/board")

    def test_writing_over_the_stored_order_sends_what_was_shown(self):
        self.run_page(self.REFUSED + """
            replies.reorder = { ok: true, written: 2, levels: { 8: "1", 7: "2" } };
            await press(OVER);
            assert.deepEqual(sent(), { order: ["8", "7"], levels: { 8: "high", 5: "3", 7: "4" } });
            assert.ok(!button(OVER)); assert.ok(!unload());
            await main.all().find((e) => e.attrs["aria-label"] === "Descer #8").fire("click");
            await press("Salvar ordem");
            assert.deepEqual(sent(), { order: ["7", "8"], levels: { 8: "1", 5: "3", 7: "2" } });
        """, page="#/board")

    def test_taking_the_stored_order_writes_nothing(self):
        self.run_page(self.REFUSED + """
            const n = calls.filter((c) => c.route === "reorder").length;
            await press(DROP);
            assert.equal(order(), "#8 #5 #7"); assert.ok(!unload()); assert.ok(!button(DROP));
            assert.equal(button("Salvar ordem").disabled, true);
            assert.equal(calls.filter((c) => c.route === "reorder").length, n);
        """, page="#/board")

    CARDS = """
        const told = () => main.all().find((e) => e.attrs.class === "wr-cards").textContent;
        const failure = (id, message) => ({ code: "sp-card-failed", id, message });
        const press = (text) => button(text).fire("click");
    """

    def test_a_push_whose_card_failed_says_so_until_it_is_closed(self):
        self.run_page(self.CARDS + """
            replies.push = { ok: true, cardFailures: [failure(7, "two Boards <b id='x'>fit</b>")] };
            const free = hold("push"), sent = press("Enviar");
            await change(); /* the page is redrawn before the answer arrives */
            free(); await sent;
            replies.specs.pending = { count: 0, specs: [] };
            await change(); await pass(120000);
            assert.match(told(), /A spec foi enviada, mas o card dela não foi atualizado/);
            assert.ok(told().includes("two Boards <b id='x'>fit</b>"), "the message is text");
            assert.ok(!main.all().some((e) => e.tagName === "B"));
            assert.ok(!/Enviado\\./.test(main.textContent)); assert.ok(!unload());
            await go("#/board"); await go("#/push");
            assert.match(told(), /two Boards/);
            await press("Fechar");
            assert.equal(told(), "");
            await change();
            assert.equal(told(), "");
        """, page="#/push", before=self.PENDING)

    PENDING = 'replies.specs.pending = { count: 1, specs: ["7"] };'

    def test_the_next_push_replaces_the_warning_and_a_clean_one_is_only_sent(self):
        self.run_page(self.CARDS + """
            replies.push = { ok: true, cardFailures: [failure(7, "um"), failure(8, "dois")] };
            await press("Enviar");
            assert.match(told(), /2 cards não foram atualizados:umdois/);
            await change();
            replies.push = { ok: true };
            await press("Enviar");
            assert.equal(told(), ""); assert.match(main.textContent, /Enviado\\./);
        """, page="#/push", before=self.PENDING)

    def test_a_capture_that_carries_card_failures_says_so(self):
        self.run_page(self.CARDS + """
            replies.capture = { ok: true, id: 9, cardFailures: [failure(7, "um")] };
            $("cap-title").value = "T"; $("cap-problem").value = "P";
            await submit(); await change();
            assert.match(told(), /A spec foi capturada.*card não foi atualizado:um/);
            await press("Fechar");
            assert.equal(told(), "");
        """)

    SIGNED = """
        replies.projects = { projects: [{ name: "one", prefix: "/p/one" }], recent: [] };
        replies.specs.signature = ["a", null];
    """
    BACK = """
        const hello = () => es.emit("hello", { projects: { one: replies.specs.signature } });
        const moved = () => { replies.specs.signature = [replies.specs.signature[0] + "x", null]; };
        await hello();
    """

    BOARD = """
        const card = (id, column, extra) => ({ ...spec, id, title: "S" + id, column, needsYou: false, ...extra });
        replies.specs = { stages: [], columns: ["backlog", "andamento", "concluido"],
          board: { concludedSince: "2026-06-01", concludedRecent: 2, recentDays: 7, leadTimeP85: "insufficient-history" },
          specs: [card("1", "backlog", { needsYou: true, rank: 2 }), card("2", "backlog", { rank: 1 }),
            card("3", "andamento", { needsYou: true }), card("4", "concluido", { concludedOn: "2026-06-20" }),
            card("5", "concluido", { concludedOn: "2026-05-01" }), card("6", null)] };
        globalThis.counts = () => main.all().filter((e) => e.tagName === "SECTION" && e.attrs.class === "col")
          .map((c) => c.attrs["aria-label"] + ":" + c.children[0].children.find((k) => k.className === "count").textContent);
    """

    def test_the_board_draws_three_columns_and_its_head(self):
        self.run_page("""
            assert.deepEqual(counts(), ["Backlog:2", "Em andamento:1", "Concluído:1"]);
            const head = main.all().find((e) => e.className === "board-head").textContent;
            assert.match(head, /precisa de você 2/);
            assert.match(head, /2 concluídas em 7 dias/);
            assert.match(head, /histórico insuficiente/);
            await button("ver todas (+1)").fire("click"); await settle();
            assert.deepEqual(counts(), ["Backlog:2", "Em andamento:1", "Concluído:2"]);
        """, page="#/board", before=self.BOARD)

    def test_the_filter_shows_only_what_needs_the_human_and_turns_off(self):
        self.run_page("""
            const toggle = () => main.all().find((e) => e.tagName === "BUTTON" && "aria-pressed" in e.attrs);
            await toggle().fire("click"); await settle();
            assert.equal(toggle().attrs["aria-pressed"], "true");
            assert.deepEqual(counts(), ["Backlog:1", "Em andamento:1", "Concluído:0"]);
            await toggle().fire("click"); await settle();
            assert.deepEqual(counts(), ["Backlog:2", "Em andamento:1", "Concluído:1"]);
        """, page="#/board", before=self.BOARD)

    def test_a_hidden_tab_holds_no_stream_and_no_timer(self):
        self.run_page(self.BACK + """
            assert.equal(live(), 1);
            es.onerror();
            const n = reads();
            await hide(); await pass(120000);
            assert.equal(live(), 0); assert.equal(reads(), n);
            for (let i = 0; i < 20; i++) { await show(); await hide(); }
            await show(); await show();
            assert.equal(live(), 1); assert.equal(reads(), n);
            await hello();
            assert.equal(reads(), n + 1); await pass(120000);
            assert.equal(reads(), n + 1, "one read for the whole trip");
        """, before=self.SIGNED)

    def test_a_tab_opened_in_the_background_connects_when_it_is_seen(self):
        self.run_page("""
            assert.equal(streams.length, 0); assert.ok($("cap-title"));
            const n = reads();
            await show();
            assert.equal(live(), 1);
            await es.emit("hello", { projects: { one: ["a", null] } });
            assert.equal(reads(), n + 1);
        """, before=self.SIGNED + "document.hidden = true;")

    def test_coming_back_redraws_only_what_moved(self):
        self.run_page(self.BACK + """
            const drawn = $("cap-title");
            await hide(); await show(); await hello();
            assert.equal($("cap-title"), drawn);
            await hide(); moved(); await show(); await hello();
            assert.ok($("cap-title") !== drawn);
        """, before=self.SIGNED)

    def test_coming_back_redraws_when_nothing_can_be_compared(self):
        for name, act in (("no signature", "replies.specs.signature = null; await change();"),
                          ("sessions", 'await go("#/sessions");'),
                          ("an error", 'replies.config = null; replies.human = null; await go("#/human");')):
            with self.subTest(name):
                self.run_page(self.BACK + act + """
                    const drawn = main.children[0];
                    await hide(); await show(); await es.emit("hello", { projects: { one: null } });
                    assert.ok(main.children[0] !== drawn);
                """, before=self.SIGNED)

    def test_a_server_without_events_is_read_at_once_on_the_way_back(self):
        self.run_page("""
            es.onerror();
            await hide();
            const n = reads();
            await show(); es.onerror(); await settle();
            assert.equal(reads(), n + 1); assert.equal($("conn-text").textContent, "ao vivo");
            await pass(30000);
            assert.equal(reads(), n + 2, "and the slow timer goes on, once");
        """)

    def test_a_draft_a_moved_order_and_the_warnings_survive_the_trip(self):
        self.run_page(self.BACK + """
            await es.emit("restart", { command: "cq portal serve" });
            $("cap-problem").value = "P"; $("cap-title").focus();
            const field = $("cap-title");
            await hide(); moved(); await show(); await hello(); await pass(60000);
            assert.equal($("cap-problem").value, "P"); assert.equal(document.activeElement, field);
            assert.equal($("cap-title"), field); assert.ok($("restart"));
            document.activeElement = page;
            await go("#/reorder");
            await main.all().find((e) => e.attrs["aria-label"] === "Descer #7").fire("click");
            await hide(); moved(); await show(); await hello(); await pass(60000);
            assert.match(main.all().find((e) => e.tagName === "LI").textContent, /#8/); assert.ok($("restart"));
        """, before=self.SIGNED)

    def test_the_redraw_gives_each_list_its_scroll_back(self):
        self.run_page(self.BACK + """
            const column = () => main.all().find((e) => e.className === "col-list");
            column().scrollTop = 320;
            const free = hold("specs"), old = column();
            await hide(); moved(); await show(); await hello();
            await change();
            free(); await settle();
            assert.ok(column() !== old); assert.equal(column().scrollTop, 320);
            await go("#/reorder"); await go("#/board");
            assert.ok(!column().scrollTop, "the human's own move starts at the top");
        """, page="#/board", before=self.SIGNED)

    def test_a_refused_approval_survives_the_trip_without_a_draft(self):
        self.run_page(self.APPROVE + """
            replies.approve = changed("Sete", ["Problem", "p2", "da outra pessoa"]);
            await approve();
            await hide(); await show(); await es.emit("hello"); await pass(60000);
            assert.ok(button(AGREE)); assert.match(main.textContent, /da outra pessoa/); assert.ok(!unload());
            replies.approve = { ok: true };
            await button(AGREE).fire("click"); await pass(5000);
            assert.equal(button(AGREE), undefined); assert.equal($("held"), null);
        """)

    def test_a_request_with_no_answer_yet_is_not_offered_again(self):
        self.run_page(self.READ + """
            for (const [route, text, page] of [["approve", "Aprovar", "#/spec/7"], ["push", "Enviar", "#/push"]]) {
              await go(page);
              replies[route] = { ok: true };
              const free = hold(route), sent = button(text).fire("click");
              await hide(); await show(); await es.emit("hello"); await pass(60000);
              assert.ok(button(text).disabled, text);
              free(); await sent; await pass(5000);
              assert.equal(calls.filter((c) => c.route === route).length, 1);
              assert.equal($("held"), null);
            }
        """, before=self.PENDING)

    def test_a_conversation_goes_on_while_the_tab_is_hidden(self):
        self.run_page("""
            replies.config.chat = true;
            replies.chat = { ok: true, job: "j" };
            replies["chat/j?after=0"] = { ok: true, status: "running", next: 1, events: [{ kind: "text", text: "um" }] };
            replies["chat/j?after=1"] = { ok: true, status: "done", next: 2, events: [{ kind: "result", text: "dois" }] };
            await go("#/chat");
            $("chat-question").value = "?"; await submit();
            $("chat-question").value = "";
            await pass(1500);
            await hide(); await pass(1500); await show(); await es.emit("hello"); await pass(60000);
            assert.match($("chat-log").textContent, /um.*dois/); assert.ok(!unload());
        """)

    def test_a_late_draw_never_replaces_the_form_in_use(self):
        self.run_page("""
            const free = hold("config");
            await change();
            delete held.config;
            await change();
            $("cap-title").value = "T";
            free(); await settle();
            assert.equal($("cap-title").value, "T");
        """)

    def test_leaving_the_page_draws_the_new_one_at_once(self):
        self.run_page("""
            $("cap-title").value = "T";
            await change(); await go("#/reorder");
            assert.equal($("cap-title"), null); assert.equal($("held"), null);
            assert.ok(button("Salvar ordem"));
            assert.equal(asked.length, 1);
        """)

    def test_the_timer_stops_when_the_stream_returns_after_one_read(self):
        self.run_page("""
            let n = reads();
            es.onerror(); await pass(30000);
            assert.equal(reads(), n + 1);
            n = reads();
            await es.emit("hello");
            assert.equal(reads(), n + 1);
            await pass(120000);
            assert.equal(reads(), n + 1);
            es.onerror(); await pass(30000);
            assert.equal(reads(), n + 2);
        """)

    def test_the_first_hello_reads_nothing_again(self):
        self.run_page("""
            const n = reads();
            await es.emit("hello"); await pass(120000);
            assert.equal(reads(), n);
        """)

    def test_a_change_made_before_the_stream_started_is_read_once(self):
        self.run_page("""
            const n = reads();
            await es.emit("hello", { projects: { one: ["a", null], other: ["z", null] } });
            assert.equal(reads(), n, "the same signature");
            replies.specs.signature = ["b", null];
            await es.emit("hello", { projects: { one: ["b", null] } });
            assert.equal(reads(), n + 1, "the signature moved");
            await es.emit("hello", { projects: { one: ["b", null] } });
            await es.emit("hello", { projects: { one: null } });
            assert.equal(reads(), n + 1);
        """, before="""
            replies.projects = { projects: [{ name: "one", prefix: "/p/one" }], recent: [] };
            replies.specs.signature = ["a", null];
        """)

    def test_staying_keeps_the_screen_the_text_and_the_address(self):
        self.run_page("""
            const field = $("cap-problem");
            field.value = "P"; stay = true;
            await go("#/reorder");
            assert.equal($("cap-problem"), field); assert.equal(field.value, "P");
            assert.equal(location.hash, "#/capture");
            assert.equal(win.QUI.switchProject("two"), false);
            assert.equal($("cap-problem"), field); assert.equal(win.QUI.current(), "one");
            assert.equal(asked.length, 2); assert.ok(unload());
            stay = false;
            assert.equal(win.QUI.switchProject("two"), true); await settle();
            assert.equal($("cap-problem"), null); assert.equal(location.hash, "#/board");
            assert.equal(asked.length, 3); assert.ok(!unload());
            await go("#/capture"); await go("#/reorder");
            assert.equal(asked.length, 3);
        """, before="""
            replies.projects = { projects: ["one", "two"].map((name) => ({ name, prefix: "/p/" + name })), recent: [] };
        """)

    def test_leaving_without_a_draft_asks_nothing(self):
        for name, act in (
                ("untouched", ""), ("focused", '$("cap-title").focus();'),
                ("a choice", '$("cap-size").value = "low";'),
                ("erased", '$("cap-title").value = "T"; $("cap-title").value = "";'),
                ("saved", '$("cap-title").value = "T"; $("cap-problem").value = "P"; await submit();')):
            with self.subTest(name):
                self.run_page("%s assert.ok(!unload()); await go('#/reorder'); "
                              "assert.equal(asked.length, 0); assert.ok(button('Salvar ordem'));" % act)

    def test_a_refused_text_still_asks(self):
        self.run_page("""
            replies.capture = { ok: false, code: "x", message: "m" };
            $("cap-title").value = "T"; $("cap-problem").value = "P"; await submit();
            assert.ok(unload());
        """)

    def test_the_detail_asks_for_the_field_the_hidden_draft_and_the_discovery(self):
        self.run_page("""
            assert.ok(!unload());
            $("act-heading").value = "Proposal"; await $("act-heading").fire("change");
            assert.ok(!unload(), "only another section chosen");
            $("act-body").value = "B"; assert.ok(unload());
            $("act-heading").value = "Problem"; await $("act-heading").fire("change");
            assert.ok(unload(), "the draft out of sight");
            $("act-heading").value = "Proposal"; await $("act-heading").fire("change");
            await button("Gravar seção").fire("click");
            assert.ok(!unload(), "saved");
            $("act-note").value = "N"; assert.ok(unload());
            await button("Registrar descoberta").fire("click");
            assert.ok(!unload());
            await go("#/board"); assert.equal(asked.length, 0);
        """, page="#/spec/7")

    def test_a_moved_order_asks_until_it_is_saved(self):
        self.run_page("""
            assert.ok(!unload());
            await main.all().find((e) => e.attrs["aria-label"] === "Descer #7").fire("click");
            assert.ok(unload());
            await button("Salvar ordem").fire("click");
            assert.ok(!unload());
        """, page="#/reorder")

    def test_a_sent_question_and_a_written_setting_do_not_ask(self):
        self.run_page("""
            $("chat-question").value = " Q "; assert.ok(unload());
            await submit();
            assert.ok(!unload());
            $("chat-question").value = "Another"; assert.ok(unload());
        """, page="#/chat", before="""
            replies.config.chat = true; replies.chat = { ok: true, job: "j" };
            replies["chat/j?after=0"] = { ok: true, events: [], next: 0, status: "done" };
        """)
        self.run_page("""
            const field = main.all().find((e) => e.attrs["aria-label"] === "Valor");
            main.all().find((e) => e.attrs.type === "search").value = "k"; assert.ok(!unload());
            field.value = "new"; assert.ok(unload());
            await button("Ver prévia").fire("click"); assert.ok(unload(), "only previewed");
            await button("Confirmar e gravar").fire("click");
            assert.ok(!unload());
        """, page="#/settings", before="""
            const copy = { en: { title: "K", summary: "S" } };
            replies.settings = { ok: true, changed: true, key: "k", path: "p", previous: "", value: "new",
              categories: [{ id: "c", title: { en: "C" } }], values: {},
              keys: [{ key: "k", category: "c", type: "string", scope: "project", editable: true, copy }] };
        """)


if __name__ == "__main__":
    unittest.main()
