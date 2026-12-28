"""What the portal's screens count, run in node over the shipped modules: the imports give way to stubs where `html`
answers plain text, so a component is read as the words it would show."""
import _paths  # noqa: F401
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from _portal_words import WORDS
from quenching.portal.panels import all_panels

SCREENS = Path(__file__).resolve().parent.parent / "assets" / "portal" / "shell" / "screens"

STUBS = """
const flat = (v) => Array.isArray(v) ? v.map(flat).join("") : v === null || v === undefined || v === false ? ""
  : typeof v === "object" ? JSON.stringify(v) : typeof v === "function" ? v.name : String(v);
const html = (parts, ...values) => parts.reduce((out, part, i) => out + part + (i < values.length ? flat(values[i]) : ""), "");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const dayMonth = (d) => d || "";
"""
#: Names the screens import that the stubs above already define.
OWN = ("html", "plural", "dayMonth")
COUNTS = re.findall(r"^export (const (floor|told) = .*)$", (SCREENS / "tarefas" / "detail.js").read_text("utf-8"), re.M)


def run(module: str, body: str, stubs: str = STUBS, own: tuple = OWN) -> None:
    """Evaluate `body` (assertions) after the source of `module`, in one module."""
    source, names = [], []
    text = (SCREENS / module).read_text("utf-8")
    while (at := text.find("\nimport ")) >= 0:
        end = text.index(";\n", at)
        statement, text = text[at:end + 2], text[:at] + text[end + 1:]
        names += statement[statement.index("{") + 1:statement.index("}")].split(",")
    names = {n.strip() for n in names} - {"", "LANGUAGE", "tr", "trn", *own}
    # how a count is said is what these tests read: it comes from the module that ships it
    counts = {name: line for line, name in COUNTS} if names & {name for _, name in COUNTS} else {}
    silent = "".join(f"const {n} = () => '';\n" for n in sorted(names - set(counts)))
    source = WORDS + stubs + "".join(f"{line}\n" for line in counts.values()) + silent + text + "\nimport assert from 'node:assert/strict';\n" + body
    done = subprocess.run(["node", "--input-type=module"], input=source, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Releases(unittest.TestCase):
    """A release leaves the story and feature counts, never a screen that shows a block or a load (spec 2814)."""

    def test_the_load_view_still_counts_what_a_release_puts_on_a_person(self):
        run("portfolio/gantt.js", """
const release = {id: "9", level: "release", start: "2026-01-05", end: "2026-01-09", state: "build", person: "Ana",
                 features: [], epics: ["1"], team: "T"};
const [team] = loadRows({items: {9: release}}, "epicos", {});
assert.equal(team.people[0].own.length, 1);
""")

    def test_a_feature_row_of_the_gantt_does_not_count_its_release_as_a_story(self):
        run("portfolio/gantt.js", """
const item = (id, extra) => ({id, state: "done", features: ["1"], epics: [], ...extra});
const items = {1: {id: "1", level: "feature", state: "design", features: [], epics: ["7"]},
               2: item("2", {level: "story"}), 3: item("3", {level: "release", state: "blocked"})};
const [group] = groupsOf({items, epics: [{id: "7", title: "E"}], milestones: []}, "epicos", {});
assert.deepEqual(group.rows[0].item.tasks, {done: 1, total: 1});
assert.equal(group.rows[0].item.state, "blocked");
""")

    def test_the_epic_bar_of_the_gantt_counts_the_stories_of_a_feature(self):
        run("portfolio/gantt.js", """
const item = (id, state) => ({id, level: "story", state, features: ["1"], epics: [], start: "2026-01-05", end: "2026-01-09"});
const items = {1: {id: "1", level: "feature", state: "build", features: [], epics: ["7"]},
               2: item("2", "done"), 3: item("3", "build")};
const [group] = groupsOf({items, epics: [{id: "7", title: "E"}], milestones: []}, "epicos", {});
assert.equal(group.bar.share, 0.5);
""")

    def test_the_blocked_chip_of_the_board_keeps_a_blocked_release(self):
        run("tarefas.js", """
const [, say, test] = COUNTS.find(([id]) => id === "blocked");
assert.equal(test({level: "release", blocked: true}), true);
assert.equal(say(2), "2 specs bloqueadas");
""")

    def test_an_epic_with_an_open_release_is_not_hidden_as_concluded(self):
        run("portfolio.js", """
const row = {segments: {done: 2, build: 0, design: 0, blocked: 0}};
assert.equal(isDone({...row, open_releases: 0}), true);
assert.equal(isDone({...row, open_releases: 1}), false);
""")

    def test_a_feature_of_the_epic_screen_labels_its_release_and_counts_it_apart(self):
        run("tarefas/epic.js", """
const stories = [{label: "S1", level: "story", done: true, lane: "done"},
                 {label: "S2", level: "release", done: false, lane: "blocked"}];
assert.match(Feature({id: "1", stories, open: false}), /1 de 1 story · 100%/);
assert.match(Member({m: stories[1]}), /LevelTag level="release"/);
""")

    def test_days_left_counts_from_the_local_date(self):
        run("tarefas/epic.js", """
process.env.TZ = "America/Sao_Paulo";
const Real = Date;
globalThis.Date = class extends Real { constructor(...a) { super(...(a.length ? a : ["2026-01-09T23:30:00-03:00"])); } };
assert.equal(daysLeft("2026-01-10"), " · faltam 1 dia");
""")

    def test_a_team_with_only_a_release_stays_in_the_epic_screen(self):
        run("tarefas/epic.js", """
const shown = Teams({teams: [{name: "T", total: 0, done: 0, releases: 1, people: ["Ana"], busy: []}]});
assert.match(shown, /0 stories · 0 concluídas · 1 release/);
assert.doesNotMatch(shown, /NaN/);
""")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Unread(unittest.TestCase):
    """A member whose store did not answer is counted apart and named as not read."""

    def test_the_portfolio_says_how_many_were_not_read(self):
        run("portfolio.js", """
const row = {segments: {done: 0, build: 0, design: 0, blocked: 0, unread: 2}};
assert.match(unreadText(row), /2 não lidas/);
assert.deepEqual(segments(row).at(-1), ["unknown", 2]);
assert.equal(total(row), 2);
""")

    def test_the_epic_screen_counts_an_unread_story_apart_from_design(self):
        run("tarefas/epic.js", """
const stories = [{label: "S1", done: false, lane: "unread"}];
assert.match(Feature({id: "1", stories, open: false}), /1 não lida/);
assert.deepEqual(parts(stories).filter(([, n]) => n), [["unknown", 1]]);
assert.doesNotMatch(Member({m: stories[0]}), /Sem responsável/);
""")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Abandoned(unittest.TestCase):
    """An abandoned spec is named as such and leaves the totals of the screens (spec 2840)."""

    def test_the_gantt_counts_neither_its_done_nor_its_total(self):
        run("portfolio/gantt.js", """
const item = (id, state) => ({id, level: "story", state, features: ["1"], epics: []});
const items = {1: {id: "1", level: "feature", state: "design", features: [], epics: ["7"]},
               2: item("2", "done"), 3: item("3", "dropped")};
const [group] = groupsOf({items, epics: [{id: "7", title: "E"}], milestones: []}, "epicos", {});
assert.deepEqual(group.rows[0].item.tasks, {done: 1, total: 1});
assert.equal(group.rows[0].item.state, "done");
const alone = {4: {id: "4", level: "story", state: "dropped", hidden: true, features: [], epics: []}};
assert.deepEqual(groupsOf({items: alone, epics: [], milestones: []}, "times", {}), []);
assert.deepEqual(groupsOf({items: alone, epics: [], milestones: []}, "epicos", {}), []);
""")

    def test_the_gantt_counts_the_stories_of_an_abandoned_feature(self):
        run("portfolio/gantt.js", """
const item = (id, state, extra) => ({id, level: "story", state, features: [], epics: [], start: "2026-01-05", end: "2026-01-09", ...extra});
const items = {1: item("1", "dropped", {level: "feature", epics: ["7"]}), 2: item("2", "done", {features: ["1"]}),
               3: item("3", "design", {features: ["1"]}), 4: item("4", "design", {epics: ["7"]})};
const groups = groupsOf({items, epics: [{id: "7", title: "E"}], milestones: []}, "epicos", {});
assert.deepEqual(groups.map((g) => g.key), ["7"]);
assert.deepEqual(groups[0].rows.map((r) => r.item.id).sort(), ["1", "2", "3", "4"]);
assert.equal(groups[0].sub, "3 stories · 33%");
assert.equal(groups[0].rows.find((r) => r.item.id === "1").item.state, "dropped");
""")

    def test_the_gantt_says_a_milestone_without_specs_has_none(self):
        run("portfolio/gantt.js", """
const empty = {id: "m", name: "M", due: "", stories: [], totals: {total: 0, done: 0, remaining: 0}};
const [group] = groupsOf({items: {}, epics: [], milestones: [empty]}, "marcos", {});
assert.equal(group.sub, "sem specs");
""")

    def test_a_feature_of_the_epic_screen_reaches_the_whole(self):
        run("tarefas/epic.js", """
const stories = [{label: "S1", done: true, lane: "done"}, {label: "S2", done: false, dropped: true, lane: "dropped"}];
assert.match(Feature({id: "1", stories, open: false}), /1 de 1 story · 100%/);
assert.match(Member({m: stories[1]}), /Abandonada/);
""")


#: A component that keeps its state between renders: `render()` draws it again, `handler` reads what one tag listens to
#: and `answers` holds the requests still waiting for the server.
HOOKS = """
const slots = [];
let at = 0;
const useState = (first) => { const i = at++; if (!(i in slots)) slots[i] = first; return [slots[i], (v) => { slots[i] = v; }]; };
const useRef = (first) => { const i = at++; if (!(i in slots)) slots[i] = {current: first}; return slots[i]; };
const html = (parts, ...values) => ({parts, values});
const answers = [];
const api = () => new Promise((resolve, reject) => answers.push({resolve, reject}));
"""
EDITOR = """
const found = (node, marker, name) => {
  if (Array.isArray(node)) return node.reduce((hit, part) => hit || found(part, marker, name), null);
  if (!node || !node.parts) return null;
  const i = node.parts.findIndex((p, n) => p.endsWith(name) && node.parts.slice(0, n + 1).join("").split("<").at(-1).includes(marker));
  return i >= 0 ? {value: node.values[i]} : found(node.values, marker, name);
};
let tree;
const render = () => { at = 0; tree = Editor({panel: {id: "configuracao"}, row: {key: "k", type: "string"}, got: {value: "a"},
                                              onWritten() {}, onStale() {}}); };
const read = (marker, name) => found(tree, marker, name).value;
const act = (marker, name, value) => { const done = read(marker, name)({target: {value}}); render(); return done; };
const preview = () => act('class="btn" onClick', "onClick=");
const type = (value) => act('type="text"', "onInput=", value);
const settle = async (done, answer) => { answer(answers.shift()); await done; render(); };
const changed = (p) => p.resolve({changed: true, action: "set", key: "k", path: "f", previous: null, value: "b"});
const locked = () => read("btn primary", "disabled=");
render();
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Preview(unittest.TestCase):
    """The confirmation writes only what the field still shows (spec 2970)."""

    def editor(self, body: str) -> None:
        run("configuracao.js", EDITOR + body, HOOKS, ("html", "api", "useState", "useRef"))

    def test_editing_the_field_after_the_preview_drops_it(self):
        self.editor("""
await settle(preview(), changed);
assert.equal(locked(), false);
type("c");
assert.equal(locked(), true);
""")

    def test_changing_the_layer_after_the_preview_drops_it(self):
        self.editor("""
await settle(preview(), changed);
act("select aria-label=", "onChange=", "local");
assert.equal(locked(), true);
""")

    def test_an_answer_that_arrives_after_an_edit_does_not_restore_the_preview(self):
        self.editor("""
for (const late of [changed, (p) => p.reject({message: "não"})]) {
  const done = preview();
  type("c");
  await settle(done, late);
  assert.equal(locked(), true);
  assert.equal(read("cfg-preview", 'data-test="preview">'), "");
}
""")


NOTE = """
let tree, stale = 0;
const dones = [];
const useSendKey = () => (send, body) => send(body);      // the key itself is `test_portal_resend`'s
const render = () => { at = 0; tree = NoteForm({spec: "7", onDone: (n) => dones.push(n), onStale: () => stale++}); };
const found = (node, name) => {
  if (Array.isArray(node)) return node.reduce((hit, part) => hit || found(part, name), null);
  if (!node || !node.parts) return null;
  const i = node.parts.findIndex((p, n) => n < node.values.length && p.endsWith(name));
  return i >= 0 ? {value: node.values[i]} : found(node.values, name);
};
const text = () => found(tree, "value=").value;
const alert = () => found(tree, 'role="alert" data-test=');
const save = async (answer) => {
  const done = found(tree, "onSubmit=").value({preventDefault() {}});
  answer(answers.shift());
  await done;
  render();
};
const refuse = (status) => (p) => p.reject({status, message: "o store recusou"});
render();
found(tree, "onInput=").value({target: {value: "digitado"}});
render();
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class RefusedNote(unittest.TestCase):
    """A refused note keeps what was typed and says why inside the form (spec 2973)."""

    def form(self, body: str) -> None:
        run("tarefas/detail.js", NOTE + body, HOOKS, ("html", "api", "useState", "useRef", "useSendKey"))

    def test_a_refusal_keeps_the_text_and_does_not_close_the_form(self):
        self.form("""
await save(refuse(403));
assert.equal(text(), "digitado");
assert.equal(alert().value, "notice");
assert.match(JSON.stringify(tree), /o store recusou/);
assert.deepEqual(dones, []);
assert.equal(stale, 0);
await save((p) => p.resolve({}));
assert.equal(alert(), null);
assert.equal(text(), "");
assert.equal(dones.length, 1);
""")

    def test_a_stale_answer_also_reloads_the_screen(self):
        self.form("""
await save(refuse(409));
assert.equal(stale, 1);
assert.equal(alert().value, "conflict");
assert.equal(text(), "digitado");
assert.deepEqual(dones, []);
""")


TASKS = """
const spec = (checked, total, blocked = []) => ({lane: "build", tasks: Array.from({length: total}, (_, i) =>
  ({id: `1.${i + 1}`, text: `passo-${i + 1};`, checked: i < checked, ...(blocked.includes(i) ? {blocked: true} : {})}))});
const shown = (s, limit = 8) => [...Tasks({spec: s, limit}).matchAll(/passo-(\\d+);/g)].map((m) => Number(m[1]));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SpecTasks(unittest.TestCase):
    """The summary of a spec shows the tasks around the next open one (spec 3030)."""

    def tasks(self, body: str) -> None:
        run("tarefas/detail.js", TASKS + body, STUBS + "const inline = (t) => t;\n", (*OWN, "inline"))

    def test_the_summary_shows_the_next_open_task_and_says_how_many_are_left_out(self):
        self.tasks("""
assert.deepEqual(shown(spec(11, 20)), [10, 11, 12, 13, 14, 15, 16, 17]);
assert.match(Tasks({spec: spec(11, 20), limit: 8}), /9 tasks antes · 3 tasks depois/);
""")

    def test_the_window_stays_inside_the_list(self):
        self.tasks("""
assert.deepEqual(shown(spec(0, 10)), [1, 2, 3, 4, 5, 6, 7, 8]);
assert.match(Tasks({spec: spec(0, 10), limit: 8}), />2 tasks depois ·/);
assert.deepEqual(shown(spec(13, 14)), [7, 8, 9, 10, 11, 12, 13, 14]);
assert.deepEqual(shown(spec(10, 10)), [3, 4, 5, 6, 7, 8, 9, 10]);
assert.doesNotMatch(Tasks({spec: spec(2, 3), limit: 8}), /antes|depois/);
assert.equal(shown(spec(11, 20), null).length, 20);
""")

    def test_a_done_task_shows_the_short_sha_of_its_commit_as_text(self):
        self.tasks("""
const s = spec(1, 2);
s.tasks[0].commit = "abcdef0123456789";
s.tasks[1].commit = "9999999999999999";
const text = Tasks({spec: s});
assert.match(text, /<code[^>]*data-test="task-commit"[^>]*>abcdef0</);
assert.doesNotMatch(text, /abcdef01|9999999/);
assert.doesNotMatch(text, /<a /);
""")

    def test_a_blocked_task_is_not_the_next_one(self):
        self.tasks("""
assert.deepEqual(shown(spec(3, 20, [3, 4, 5, 6, 7, 8])), [8, 9, 10, 11, 12, 13, 14, 15]);
""")


TABS = """
const picked = [], focused = [];
const bar = TabBar({tabs: [["a", "A"], ["b", "B"], ["c", "C"]], current: "a", onPick: (key) => picked.push(key)});
const value = (node, name) => {
  if (Array.isArray(node)) return node.reduce((hit, part) => hit || value(part, name), null);
  if (!node || !node.parts) return null;
  const i = node.parts.findIndex((p, n) => n < node.values.length && p.endsWith(name));
  return i >= 0 ? {value: node.values[i]} : value(node.values, name);
};
const press = (key, at) => {
  let stopped = false;
  const children = [0, 1, 2].map((i) => ({focus: () => focused.push(i)}));
  value(bar, "onKeyDown=").value({key, preventDefault() { stopped = true; }, target: children[at], currentTarget: {children}});
  return stopped;
};
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SpecTabs(unittest.TestCase):
    """The tabs of a spec follow the WAI-ARIA tabs pattern (spec 3030)."""

    def tabs(self, body: str) -> None:
        run("tarefas/detail.js", TABS + body, HOOKS, ("html", "api", "useState", "useRef"))

    def test_the_arrows_home_and_end_pick_the_tab_and_move_the_focus(self):
        self.tabs("""
for (const [key, at, to] of [["ArrowRight", 0, 1], ["ArrowRight", 2, 0], ["ArrowLeft", 0, 2], ["Home", 2, 0], ["End", 0, 2]]) {
  assert.equal(press(key, at), true, key);
  assert.equal(picked.pop(), "abc"[to], key);
  assert.equal(focused.pop(), to, key);
}
assert.equal(press("ArrowDown", 0), false);
assert.equal(press("Tab", 0), false);
assert.deepEqual(picked, []);
""")

    def test_only_the_picked_tab_is_in_the_tab_order(self):
        self.tabs("""
const order = bar.values.filter(Array.isArray).flat().map((button) => value(button, "tabindex=").value);
assert.deepEqual(order, [0, -1, -1]);
""")


MISSING = """
const s = {phase: "plans", missing: ["Out of Scope", "Risks"], sections: [
  {heading: "Problem", state: "filled"}, {heading: "Out of Scope", state: "absent"}, {heading: "Design", state: "unread"},
  {heading: "Risks", state: "empty"}, {heading: "Handoff", state: "absent"}, {heading: "Outcome", state: "absent"}]};
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SpecMissing(unittest.TestCase):
    """The header of a spec names every section still to write, the required ones first (spec 3030)."""

    def missing(self, body: str) -> None:
        run("tarefas/detail.js", MISSING + body)

    def test_the_required_ones_come_first_and_the_others_follow(self):
        self.missing("""
assert.equal(unwrittenLine(s), "Faltam Fora do escopo, Riscos. Também por escrever: Passagem, Resultado");
""")

    def test_a_ready_spec_names_only_what_is_left_and_a_concluded_one_nothing(self):
        self.missing("""
assert.equal(unwrittenLine({...s, missing: []}), "Por escrever: Fora do escopo, Riscos, Passagem, Resultado");
assert.equal(unwrittenLine({...s, phase: "archive"}), "Faltam Fora do escopo, Riscos");
assert.equal(unwrittenLine({...s, phase: "archive", missing: []}), "");
""")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Roles(unittest.TestCase):
    """A screen offers no button the read says the person's role is refused (spec 3028)."""

    def test_every_write_under_the_role_policy_is_asked_about_by_a_screen(self):
        shell = "".join(p.read_text("utf-8") for p in sorted(SCREENS.parent.rglob("*.js")))
        for panel in all_panels():
            for name, write in panel.writes().items():
                if write.action:
                    with self.subTest(write=f"{panel.id}/{name}"):
                        self.assertIn(f'"{panel.id}/{name}"', shell)

    def test_the_decision_of_a_spec_offers_only_what_the_role_allows(self):
        run("tarefas/detail.js", """
const spec = (denied) => ({waiting: {kind: "approval"}, writable: true, can_approve: true, tasks: [], denied});
const buttons = (denied) => ["approve", "ask-change"].filter((n) => Decision({spec: spec(denied)}).includes(`data-test="${n}"`));
assert.deepEqual(buttons(undefined), ["approve", "ask-change"]);
assert.deepEqual(buttons({"tarefas/approve": "po"}), ["ask-change"]);
assert.deepEqual(buttons({"tarefas/note": "po"}), ["approve"]);
""", stubs=STUBS + "const may = (data, write) => !((data && data.denied) || {})[write];\n", own=(*OWN, "may"))


if __name__ == "__main__":
    unittest.main()
