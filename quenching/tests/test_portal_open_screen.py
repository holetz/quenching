"""A screen that is open survives a read that fails (spec 3069): it stays with what was read and with the text being typed,
the shell says what failed and since when, and one retry reads it all again. The shipped shell runs in node over the DOM of
`test_portal_extension_shell`, each case with a panel of the core and with one of an extension."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_narrow as narrow
from test_portal_extension_shell import HOST

#: The core's board and an extension's screen with a field of its own, both open in the shipped shell. `BOTH` names, for
#: each, its address, the read it draws, a word that read shows and the field a person types in.
OPEN = """
window.dispatchEvent = (e) => { for (const run of [...(heard[e.type] || [])]) run(e); };
routes["/api/refresh"] = [{ ok: true }];
const board = { columns: [], lanes: [], done: [], epics: [], epics_unread: [], partial: false, total: 7, projects: [], types: [], tags: [],
  milestones: [], teams: [], team_names: {}, people: [], person_names: {}, subjects: [], default_subject: "", version: "v", writable: true };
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
        for down in ('[500, { message: "o store quebrou" }]', '"cut"'):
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
assert.match(said(), {'/não puderam ser lidas desde as \\d\\d:\\d\\d.*o store quebrou/' if down.startswith("[") else '/Sem resposta desde as \\d\\d:\\d\\d/'});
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


if __name__ == "__main__":
    unittest.main()
