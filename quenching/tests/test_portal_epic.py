"""The epic screen of the project portal (spec 3031): a dependency graph that fits, what each member depends on and
frees, and a health that gives its reason. The screen runs in node over the small DOM of `test_portal_honest_read`."""
import json
import os
import re
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as store
from quenching.common import brand
from quenching.portal import panel as pm
from quenching.portal.panels import portfolio, reading, tarefas
from quenching.specs import store_loan
from test_portal_honest_read import Refusing, Screens
from test_portal_shell import SHELL

#: One epic of four waves whose edges skip waves, stay inside one and go back, drawn in a box of `room` pixels.
GRAPH = """
const { CompositeDetail: EpicView } = await import(ROOT + "/js/detail.mjs");
let room = 0;
Object.defineProperty(Object.getPrototypeOf(page), "clientWidth", { get: () => room });
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
const member = (label, group, extra) => ({ label, group, title: "Uma spec de título comprido " + label, spec: label.slice(1), after: [],
  waiting_on: [], lane: "design", done: false, dropped: false, level: "story", milestones: [], ...extra });
const wave = (n) => ({ wave: n, title: `Parte ${n}` });
const epicOf = (members, edges, extra) => ({ id: "99", title: "Programa", level: "epic", tags: [], teams: [], features: [], releases: [], waiting: [],
  projects: [], people: [], milestones: [], all_milestones: [], steps: [],
  groups: [...new Set(members.map((m) => m.group))].map(wave), members, loose_stories: members, edges: edges.map(([from, to]) => ({ from, to })),
  critical_path: [], criteria: [], malformedTasks: [], cli: "cq", health: { key: "undated", reason: "" }, ...extra });
const tab = async (key) => { page.all((n) => n.attrs["data-tab"] === key)[0].click(); await rest(); };
const draw = async (epic, width) => { room = width; render(null, page); routes["/api/panels/tarefas/epic"] = [epic];
  await show(html`<${EpicView} id="99" tick=${0} />`); await tab("stories"); return by("epic-graph")[0]; };
const nodes = (svg) => svg.all((n) => (n.attrs.class || "").split(" ")[0] === "node").map((n) => { const r = n.all((c) => c.localName === "rect")[0].attrs;
  return { label: n.attrs["data-member"], x: +r.x, y: +r.y, w: +r.width, h: +r.height }; });
const edges = (svg) => svg.all((n) => "data-edge" in n.attrs);
// Points along a path of M, L, Q and C commands.
const along = (d) => { const out = []; let at;
  for (const [, op, rest] of d.matchAll(/([MLQC])([^MLQC]*)/g)) {
    const n = rest.trim().split(/[\\s,]+/).map(Number), p = [];
    for (let i = 0; i < n.length; i += 2) p.push([n[i], n[i + 1]]);
    const all = op === "M" ? [p[0]] : [at, ...p];
    for (let t = 0; t <= 1; t += 0.02) { let q = all;
      while (q.length > 1) q = q.slice(1).map((b, i) => [q[i][0] + (b[0] - q[i][0]) * t, q[i][1] + (b[1] - q[i][1]) * t]);
      out.push(q[0]); }
    at = all[all.length - 1];
  }
  return out; };
const four = [["S1", 1], ["S2", 1], ["S3", 2], ["S4", 2], ["S5", 3], ["S6", 3], ["S7", 4], ["S8", 4]].map(([l, g]) => member(l, g));
const ties = [["S1", "S3"], ["S1", "S5"], ["S1", "S7"], ["S2", "S7"], ["S2", "S3"], ["S3", "S4"], ["S4", "S8"], ["S5", "S7"], ["S8", "S2"]];
"""


class FeatureStep(Screens):
    """The epic page takes a feature's step from its stories, as the Gantt does (spec 3232)."""

    def test_a_feature_stands_where_its_stories_do(self):
        self.node(GRAPH + """
const story = (label, lane, extra) => member(label, 1, { lane, ...extra });
for (const [stories, step] of [[[story("S2", "unmerged"), story("S3", "design")], "unmerged"],
                               [[story("S2", "blocked"), story("S3", "build")], "blocked"],
                               [[story("S2", "blocked", { dropped: true })], "triage"], [[], "triage"]]) {
  const own = member("F1", 1, { lane: "triage", level: "feature" });
  await draw(epicOf([own], [], { features: [{ ...own, stories, progress: { done: 0, total: 0 }, about: "", criteria: [], criteria_text: "", waiting: [], depends_on: [], frees: [] }], loose_stories: [] }), 900);
  const pills = page.all((n) => n.attrs["data-feature"] === "1")[0].all((n) => "data-step" in n.attrs);
  assert.equal(pills[0].attrs["data-step"], step);
}
""")


class Graph(Screens):
    def graph(self, body: str) -> None:
        self.node(GRAPH + body)

    def test_the_nodes_narrow_with_the_room_down_to_a_readable_width(self):
        self.graph("""
const three = four.slice(0, 6), ends = [["S1", "S3"], ["S3", "S5"]];
for (const width of [572, 640, 900]) {
  const svg = await draw(epicOf(three, ends), width);
  assert.ok(+svg.attrs.width <= width, `${svg.attrs.width} > ${width}`);
  assert.equal(by("graph-cue").length, 0);
}
const svg = await draw(epicOf(three, ends), 290);
assert.ok(nodes(svg).every((n) => n.w >= 150));
""")

    def test_a_graph_wider_than_its_room_says_that_it_scrolls(self):
        self.graph("""
await draw(epicOf(four, ties), 290);
assert.match(by("graph-cue")[0].text, /Role para o lado para ver as 4 ondas/);
""")

    def test_no_edge_passes_over_a_node_it_does_not_join(self):
        self.graph("""
for (const width of [290, 572, 1200]) {
  const svg = await draw(epicOf(four, ties), width);
  assert.equal(edges(svg).length, ties.length);
  for (const edge of edges(svg)) {
    const ends = edge.attrs["data-edge"].split("->");
    for (const n of nodes(svg)) for (const [x, y] of along(edge.attrs.d)) {
      const inside = x > n.x + 1 && x < n.x + n.w - 1 && y > n.y + 1 && y < n.y + n.h - 1;
      assert.ok(!inside, `${ends} over ${n.label} at ${width}`);
    }
  }
}
""")

    def test_the_critical_path_is_drawn_and_only_between_its_neighbours(self):
        self.graph("""
const svg = await draw(epicOf(four, ties, { critical_path: ["S1", "S3", "S4", "S8"] }), 1200);
const hot = edges(svg).filter((e) => e.attrs.class.includes("critical")).map((e) => e.attrs["data-edge"]);
assert.deepEqual(hot.sort(), ["S1->S3", "S3->S4", "S4->S8"]);
const skips = await draw(epicOf(four, [["S1", "S3"], ["S3", "S5"], ["S1", "S5"]], { critical_path: ["S1", "S3", "S5"] }), 1200);
assert.ok(!edges(skips).find((e) => e.attrs["data-edge"] === "S1->S5").attrs.class.includes("critical"));
""")

    def test_the_critical_path_reads_in_both_themes_and_over_any_accent(self):
        """3:1 over the card, the least a line that means something needs, never fainter than an ordinary edge and thicker."""
        sheet = (SHELL / "portal.css").read_text("utf-8")
        rule = {name: dict(re.findall(r"([a-z-]+): ([^;]+);", re.search(rf"^{re.escape(name)} \{{([^}}]*)\}}", sheet, re.M)[1]))
                for name in (".epic-graph .edge", ".epic-graph .edge.critical", ".epic-graph .node.critical rect")}
        edge, critical, node = rule.values()
        cut = sheet.index(':root[data-theme="dark"]')
        tokens = lambda text: dict(re.findall(r"(--[a-z0-9-]+): (#[0-9a-fA-F]{6});", text))     # noqa: E731
        for accent in ("", "#2456d6", "#ffffff", "#000000", "#3d3d3d", "#f2c230", "#7a1f2b"):
            own = brand.css(accent).partition(':root[data-theme="dark"]') if accent else ("", "", "")
            light = {**tokens(sheet[:cut]), **tokens(own[0])}
            dark = {**light, **tokens(sheet[cut:sheet.index("* {")]), **tokens(own[2])}
            for theme, found in (("light", light), ("dark", dark)):
                over = lambda name: brand.contrast(found[name["stroke"][4:-1]], found["--surface"])      # noqa: E731, B023
                with self.subTest(theme=theme, accent=accent or "default"):
                    self.assertGreaterEqual(over(critical), 3)
                    self.assertGreaterEqual(over(node), 3)
                    self.assertGreaterEqual(over(critical), over(edge))
        self.assertGreaterEqual(float(critical["stroke-width"]), 2 * float(edge["stroke-width"]))

    def test_the_critical_path_is_said_in_words_to_a_screen_reader(self):
        self.graph("""
const svg = await draw(epicOf(four, ties, { critical_path: ["S1", "S3"] }), 1200);
const said = svg.all((n) => n.localName === "a").map((a) => a.attrs["aria-label"]);
assert.deepEqual(said.map((s) => /, no caminho crítico$/.test(s)), [true, false, true, false, false, false, false, false]);
""")

    def test_every_node_with_a_spec_is_a_named_link_a_screen_reader_reaches(self):
        self.graph("""
const alone = member("S9", 4, { spec: null, lane: "" });
const svg = await draw(epicOf([...four.slice(0, 2), member("S3", 2, { waiting_on: ["S1"] }), alone], [["S1", "S3"]]), 290);
assert.equal(svg.attrs.role, "group");          // an image would hide its links
const links = svg.all((n) => n.localName === "a");
assert.deepEqual(links.map((a) => a.attrs.href), ["#/?d=spec:1", "#/?d=spec:2", "#/?d=spec:3"]);
assert.equal(links[2].attrs["aria-label"], "S3 · #3 Uma spec de título comprido S3, espera S1");
assert.equal(svg.all((n) => n.attrs.role === "img")[0].attrs["aria-label"], "S9 Uma spec de título comprido S9, Sem spec");
""")

    def test_the_keyboard_scrolls_the_graph_and_brings_a_node_into_view(self):
        self.graph("""
const wide = await draw(epicOf(four, ties), 290);
const at = by("graph-scroll")[0].attrs;
assert.deepEqual([at.tabindex, at.role], ["0", "region"]);
assert.ok(at["aria-label"]);
const link = wide.all((n) => n.localName === "a")[5], [type, focused] = Object.values(link.on)[0];
const moved = [];
for (const keyboard of [true, false]) focused.call(link, { type,
  currentTarget: { matches: () => keyboard, scrollIntoView: () => moved.push(keyboard) } });
assert.deepEqual(moved, [true]);
await draw(epicOf(four.slice(0, 2), [["S1", "S2"]]), 900);
assert.equal(by("graph-scroll")[0].attrs.tabindex, undefined);
""")


FEATURE = """---
title: {title}
date: 2026-01-01
level: feature
---

## Tasks

- [ ] S1 Primeira — spec: #{a}
- [ ] S2 Segunda — spec: #{b} — after: S1
"""


class Ties(store.StoreCase, Screens):
    """What a member depends on and what it frees, for any member of the epic."""

    def add(self, text: str) -> str:
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def ties(self, m: dict) -> tuple[list[str], list[str]]:
        return [t["id"] or t["title"] for t in m["depends_on"]], [t["id"] or t["title"] for t in m["frees"]]

    def test_a_story_names_both_from_the_epic_and_from_the_schedule(self):
        outside = self.add(store.CAPTURED.format(title="De fora"))
        self.cli("depends", "--spec", outside, "--add", self.alfa)
        found = {s["spec"]: self.ties(s) for s in self.panel.epic(self.ctx, {"id": self.epic})["loose_stories"]}
        self.assertEqual({self.alfa: ([], sorted([self.beta, outside])), self.beta: ([self.alfa], [self.gama]),
                          self.gama: ([self.beta], [])}, found)

    def test_a_story_of_a_feature_and_the_feature_name_them_too(self):
        one, two, three = (self.add(store.CAPTURED.format(title=t)) for t in ("Um A", "Dois A", "Solta"))
        feature = self.add(FEATURE.format(title="Feature A", a=one, b=two))
        epic = self.add("---\ntitle: Outro\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] F1 Feature A — spec: #{feature}\n- [ ] F2 Solta — spec: #{three} — after: F1\n")
        data = self.panel.epic(self.ctx, {"id": epic})
        (shown,), (loose,) = data["features"], data["loose_stories"]
        inside = {s["spec"]: s for s in shown["stories"]}
        self.assertEqual((([], [two]), ([one], [])), (self.ties(inside[one]), self.ties(inside[two])))
        self.assertEqual(([], [three]), self.ties(shown))
        self.assertEqual(([feature], []), self.ties(loose))

    def test_a_member_with_no_spec_is_named_by_its_title_and_has_no_link(self):
        bare, after = ({"label": f"S{n}", "title": t, "spec": spec, "after": a}
                       for n, t, spec, a in ((1, "Ainda sem spec", None, []), (2, "Dois", "7", ["S1"])))
        tarefas.Tarefas._ties([bare, after], [], [bare, after], {})
        self.assertEqual([[], [{"id": "7", "title": "Dois"}]], [bare["depends_on"], bare["frees"]])
        self.assertEqual([{"id": "", "title": "Ainda sem spec"}], after["depends_on"])

    def test_any_row_opens_what_it_depends_on_and_what_it_frees(self):
        self.node(GRAPH + """
await draw(EPIC, 900);
const row = (label) => page.all((n) => n.attrs["data-member"] === label && n.localName === "div")[0];
const fold = row("S2").all((n) => n.localName === "button")[0];
assert.equal(fold.attrs["aria-label"], "Dependências de Dois");
assert.equal(page.all((n) => "data-ties" in n.attrs).length, 0);
fold.click(); await rest();
const [open] = page.all((n) => "data-ties" in n.attrs);
assert.match(open.text.replace(/\\s+/g, " "), /Depende de Alfa Capturada Libera Gama Bloqueada/);
""", EPIC=self.panel.epic(self.ctx, {"id": self.epic}))


class Delivery(Screens):
    def test_an_unmerged_story_and_an_unread_one_have_their_own_words_and_the_done_count_is_a_floor(self):
        self.node(GRAPH + """
const stories = [member("S1", 1, { lane: "unmerged" }), member("S2", 1, { lane: "unread" }), member("S3", 1, { lane: "done", done: true })];
await draw(epicOf(stories, []), 900);
const said = words().replace(/\\s+/g, " ");
assert.match(said, /Sem merge/);
assert.match(said, /Não lida/);
assert.match(said, /ao menos 1 de 3/);
""")


class Health(unittest.TestCase):
    """The rule itself: what weighs more, the reason in words and what could not be judged."""

    def judge(self, items, nodes=None, due=None, missed=()):
        with mock.patch.object(reading, "today", lambda: "2026-06-15"):
            found = reading.health(items, nodes or {}, due, list(missed))
        return found["key"], found["reason"]

    def test_each_reason_is_said_with_the_specs_it_comes_from(self):
        nodes = {"1": {"target": "2026-06-10"}, "2": {"target": "2026-07-01", "end": "2026-07-09", "slipDays": 8},
                 "3": {"target": "2026-07-01"}, "4": {"target": "2026-07-02", "end": "2026-07-03", "slipDays": 1}}
        for items, due, wanted in (
                (["1", "3"], None, ("late", "1 spec com a data vencida (#1)")),
                (["2"], None, ("late", "1 spec escorregando 8 dias (#2)")),
                (["2", "4"], None, ("late", "2 specs escorregando até 8 dias (#2, #4)")),
                (["3"], "2026-06-01", ("late", "o épico venceu em 01.06.2026; "
                                        "1 spec termina depois do prazo do épico, 01.06.2026 (#3, em 01.07.2026)")),
                (["3", "5"], None, ("on-time", "nada atrasado nem bloqueado; 1 sem data")),
                (["5"], None, ("undated", "nenhuma spec em aberto tem data")),
                ([], "2026-06-01", ("on-time", "nenhuma spec em aberto"))):
            with self.subTest(items=items, due=due):
                self.assertEqual(wanted, self.judge([(i, "design") for i in items], nodes, due))
        self.assertEqual(("late", "1 spec com a data vencida (#1); 1 spec bloqueada (#5)"),
                         self.judge([("1", "build"), ("5", "blocked")], nodes))
        self.assertEqual(("risk", "4 specs bloqueadas (#5, #6, #7 e mais 1)"),
                         self.judge([(i, "blocked") for i in "5678"]))

    def test_a_member_planned_past_a_due_date_ahead_is_a_risk_with_both_dates(self):
        nodes = {"1": {"target": "2026-07-09", "end": "2026-08-02"}, "2": {"target": "2026-08-05"},
                 "3": {"target": "2026-07-10"}, "4": {"target": "2026-09-01"}, "5": {"target": "2026-09-01", "phase": "archive"}}
        self.assertEqual(("risk", "1 spec termina depois do prazo do épico, 10.07.2026 (#1, em 02.08.2026)"),
                         self.judge([("1", "design"), ("3", "design")], nodes, "2026-07-10"))
        self.assertEqual(("risk", "2 specs terminam depois do prazo do épico, 10.07.2026 (#1, #2, até 05.08.2026); "
                          "1 spec bloqueada (#3)"),
                         self.judge([("1", "design"), ("2", "design"), ("3", "blocked")], nodes, "2026-07-10"))
        self.assertEqual("on-time", self.judge([("3", "design")], nodes, "2026-07-10")[0])
        self.assertEqual("on-time", self.judge([("3", "design"), ("4", "done"), ("4", "dropped"), ("5", "design")],
                                               nodes, "2026-07-10")[0])
        self.assertEqual(("on-time", "nada atrasado nem bloqueado"), self.judge([("1", "design")], nodes))

    def test_a_due_date_passed_is_late_and_still_says_what_was_planned_past_it(self):
        self.assertEqual(("late", "o épico venceu em 01.06.2026; "
                          "1 spec termina depois do prazo do épico, 01.06.2026 (#1, em 01.07.2026)"),
                         self.judge([("1", "design")], {"1": {"target": "2026-07-01"}}, "2026-06-01"))

    def test_what_is_done_dropped_or_archived_is_never_late(self):
        nodes = {i: {"target": "2026-06-10", "slipDays": 3} for i in "123"}
        nodes["3"]["phase"] = "archive"
        self.assertEqual(("undated", "nenhuma spec em aberto"),
                         self.judge([("1", "done"), ("2", "dropped"), ("3", "design")], nodes))

    def test_an_incomplete_read_could_not_be_judged_and_is_said_under_any_word(self):
        self.assertEqual(("unread", "1 spec não lida (owner/other#5)"),
                         self.judge([("owner/other#5", "unread"), ("1", "design")], {"1": {"target": "2026-07-01"}}))
        self.assertEqual(("unread", "datas não lidas: x"), self.judge([("1", "design")], missed=["datas não lidas: x"]))
        self.assertEqual(("risk", "1 spec bloqueada (#1); 1 linha do épico não lida"),
                         self.judge([("1", "blocked")], missed=[reading.lines_unread(1)]))


class HealthOnTheScreens(store.StoreCase, Screens):
    """The epic and the Portfólio say the same word and the same reason."""

    def both(self, epic: str) -> tuple[str, str]:
        shown = self.panel.epic(self.ctx, {"id": epic})["health"]
        rows = portfolio.Portfolio(loan=store_loan).portfolio(pm.PortalContext(self.root, "p"), {})["rows"]
        row = next(r for r in rows if r["id"] == epic)
        self.assertEqual((shown["key"], shown["reason"]), (row["health"], row["health_reason"]))
        return shown["key"], shown["reason"]

    def test_a_blocked_member_then_a_past_date_then_a_slip(self):
        self.assertEqual(("risk", f"1 spec bloqueada (#{self.gama})"), self.both(self.epic))
        self.cli("target", self.alfa, "2999-01-01")
        self.cli("end", self.alfa, "2999-01-03")
        self.assertEqual(("late", f"1 spec escorregando 2 dias (#{self.alfa}); 1 spec bloqueada (#{self.gama})"),
                         self.both(self.epic))
        self.cli("target", self.beta, "2020-01-01")
        key, reason = self.both(self.epic)
        self.assertEqual("late", key)
        self.assertTrue(reason.startswith(f"1 spec com a data vencida (#{self.beta})"), reason)

    def test_a_member_planned_past_the_epics_own_date_is_a_risk_then_late(self):
        self.cli("target", self.alfa, "2999-02-01")
        planned = "1 spec termina depois do prazo do épico, {} (#%s, em 01.02.2999)" % self.alfa
        self.cli("due", self.epic, "2999-01-01")
        key, reason = self.both(self.epic)
        self.assertEqual("risk", key)
        self.assertIn(planned.format("01.01.2999"), reason)
        self.cli("due", self.epic, "2020-01-01")
        key, reason = self.both(self.epic)
        self.assertEqual("late", key)
        self.assertTrue(reason.startswith("o épico venceu em 01.01.2020; " + planned.format("01.01.2020")), reason)

    def test_a_date_that_comes_from_a_milestone_is_judged_and_named(self):
        def declare(due):
            with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
                json.dump({"specs": {"milestones": [{"id": "primeiro", "name": "Primeira data", "due": due}]}}, handle)

        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        declare("2999-01-01")
        self.cli("target", self.alfa, "2999-02-01")
        self.assertTrue(self.cli("milestone", self.epic, "--add", "primeiro")["ok"])
        for due, key, opening in (
                ("2999-01-01", "risk", "1 spec termina depois do prazo do marco Primeira data, 01.01.2999"),
                ("2020-01-01", "late", "o prazo do marco Primeira data venceu em 01.01.2020; 1 spec termina depois "
                 "do prazo do marco Primeira data, 01.01.2020")):
            declare(due)
            found, reason = self.both(self.epic)
            self.assertEqual(key, found, reason)
            self.assertTrue(reason.startswith(opening), reason)

    def test_the_milestones_are_read_once_however_many_epics_take_a_date_from_one(self):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"milestones": [{"id": "primeiro", "name": "Primeira data", "due": "2999-01-01"}]}}, handle)
        self.cli("target", self.alfa, "2999-02-01")
        epics = [self.epic]
        for title in ("Segundo", "Terceiro"):
            self.backend.create_spec("plans", f"---\ntitle: {title}\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                     f"- [ ] S1 Alfa — spec: #{self.alfa}\n")
            epics.append(str(self.backend.list_specs("plans")[-1]["id"]))
        for epic in epics:
            self.assertTrue(self.cli("milestone", epic, "--add", "primeiro")["ok"])
        asked, refuse = [], []

        class Counting:
            def __getattr__(self, name):
                return getattr(store_loan, name)

            @staticmethod
            def verb(root, argv, stdin=None):
                if list(argv) == ["milestones"]:
                    asked.append(argv)
                    if refuse:
                        return 1, {"ok": False, "code": "sp-x", "message": "x"}
                return store_loan.verb(root, argv, stdin)

        ctx = pm.PortalContext(self.root, "p")
        rows = portfolio.Portfolio(loan=Counting()).portfolio(ctx, {})["rows"]
        self.assertEqual(3, sum("do marco Primeira data" in r.get("health_reason", "") for r in rows))     # epics have one
        self.assertEqual(1, len(asked))
        for read in (lambda: portfolio.Portfolio(loan=Counting()).summary(ctx),
                     lambda: tarefas.Tarefas(loan=Counting()).epic(ctx, {"id": self.epic})):
            asked.clear()
            read()
            self.assertEqual(1, len(asked))
        asked.clear()
        refuse.append(True)
        portfolio.Portfolio(loan=Counting()).summary(ctx)
        self.assertEqual(1, len(asked))

    def test_a_blocked_story_of_a_feature_is_seen_on_both(self):
        self.backend.create_spec("plans", FEATURE.format(title="Feature A", a=self.alfa, b=self.gama))
        feature = str(self.backend.list_specs("plans")[-1]["id"])
        self.backend.create_spec("plans", "---\ntitle: Outro\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                 f"- [ ] F1 Feature A — spec: #{feature}\n")
        self.assertEqual(("risk", f"1 spec bloqueada (#{self.gama})"), self.both(str(self.backend.list_specs("plans")[-1]["id"])))

    def test_a_member_of_a_store_that_does_not_answer_leaves_it_unjudged(self):
        self.backend.create_spec("plans", "---\ntitle: Longe\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                 "- [ ] S1 Fora — spec: owner/other#5\n")
        self.assertEqual(("unread", "1 spec não lida (owner/other#5)"),
                         self.both(str(self.backend.list_specs("plans")[-1]["id"])))

    def test_dates_that_could_not_be_read_are_said_on_the_epic(self):
        class Cycle:
            def __getattr__(self, name):
                return getattr(store_loan, name)

            @staticmethod
            def verb(root, argv, stdin=None):
                code, payload = store_loan.verb(root, argv, stdin)
                return (1, {**payload, "ok": False, "nodes": [], "cycle": ["1", "2", "1"]}) if argv[0] == "schedule" else (code, payload)

        found = tarefas.Tarefas(loan=Cycle()).epic(self.ctx, {"id": self.epic})["health"]
        self.assertEqual({"key": "risk", "reason": f"1 spec bloqueada (#{self.gama}); "
                          "datas não lidas: dependências em ciclo, #1 → #2 → #1"}, found)

    def test_the_epic_screen_writes_the_word_and_the_reason(self):
        self.node(GRAPH + """
for (const [key, reason, wanted] of [["late", "1 spec com a data vencida (#1)", "Atrasado · 1 spec com a data vencida (#1)"],
  ["unread", "1 spec não lida (S1)", "Não julgada · 1 spec não lida (S1)"]]) {
  await draw(epicOf(four, [], { health: { key, reason } }), 900);
  assert.equal(by("epic-health")[0].text.replace(/\\s+/g, " ").trim(), wanted);
}
""")


class UnreadPart(store.StoreCase, Screens):
    """One section or one feature that cannot be read costs its own place, and the rest of the epic is answered."""

    def setUp(self):
        super().setUp()
        self.whole = self.add(FEATURE.format(title="Feature A", a=self.add(store.CAPTURED.format(title="Um A")),
                                             b=self.add(store.CAPTURED.format(title="Dois A"))))
        self.broken = self.add(FEATURE.format(title="Feature B", a=self.alfa, b=self.beta)
                               .replace("## Tasks", "## Problem\n\nO problema dela.\n\n## Validation\n\n- [x] um critério\n\n## Tasks"))
        self.epic = self.add("---\ntitle: Outro\ndate: 2026-01-01\nlevel: epic\n---\n\n## Problem\n\nO problema.\n\n"
                             "## Proposal\n\nA proposta.\n\n## Validation\n\n- [x] pronto\n\n## Tasks\n\n"
                             f"- [ ] F1 Feature A — spec: #{self.whole}\n- [ ] F2 Feature B — spec: #{self.broken} — after: F1\n")

    add = Ties.add

    def read(self, refuse):
        return tarefas.Tarefas(loan=Refusing(refuse)).epic(self.ctx, {"id": self.epic})

    def test_nothing_is_named_when_everything_was_read(self):
        data = self.read(lambda argv: False)
        self.assertNotIn("unread", data)
        self.assertEqual([(False, False)] * 2, [("unread" in f, "unread_sections" in f) for f in data["features"]])

    def test_a_section_of_the_epic_is_named_and_the_others_are_answered(self):
        whole = self.read(lambda argv: False)
        for heading, lost in (("Proposal", {"objective": ""}), ("Problem", {}), ("Validation", {"done_when": "", "criteria": []})):
            with self.subTest(heading=heading):
                data = self.read(lambda argv: argv[0] == "section" and argv[1] == self.epic and heading in argv[2].split(","))
                self.assertEqual({heading: "o store recusou o pedido; o detalhe está no terminal do portal"}, data["unread"])
                self.assertEqual({**whole, **lost, "unread": data["unread"]}, data)

    def test_a_section_of_a_feature_is_named_on_the_feature(self):
        data = self.read(lambda argv: argv[0] == "section" and argv[1] == self.broken and "Problem" in argv[2].split(","))
        self.assertNotIn("unread", data)
        first, second = data["features"]
        self.assertNotIn("unread_sections", first)
        self.assertEqual({"Problem": "o store recusou o pedido; o detalhe está no terminal do portal"}, second["unread_sections"])
        self.assertEqual([{"done": True, "text": "um critério"}], second["criteria"])
        self.assertEqual(2, len(second["stories"]))

    def test_a_feature_that_does_not_open_has_no_stories_and_the_health_says_it(self):
        whole = self.read(lambda argv: False)
        data = self.read(lambda argv: argv[:2] == ["status", self.broken])
        first, second = data["features"]
        self.assertEqual(whole["features"][0], first)
        self.assertEqual(("o store recusou o pedido; o detalhe está no terminal do portal", [], "Feature B"), (second["unread"], second["stories"], second["title"]))
        self.assertEqual([self.whole], [t["id"] for t in second["depends_on"]])
        self.assertEqual({"key": "unread", "reason": f"stories da feature #{self.broken} não lidas"}, data["health"])
        self.assertEqual((whole["edges"], whole["critical_path"]), (data["edges"], data["critical_path"]))

    def draw(self, body: str, refuse) -> None:
        self.node(GRAPH + "const said = () => words().trim();\nawait draw(EPIC, 900);\n" + body, EPIC=self.read(refuse))

    def test_the_screen_names_the_section_that_was_not_read_in_its_place(self):
        for heading, near in (("Proposal", "Objetivo Não foi lido"), ("Validation", "Pronto quando Não foi lido")):
            with self.subTest(heading=heading):
                self.draw(f"""
assert.equal(by("epic-graph").length, 1);
await tab("overview");
assert.match(said(), /{near}. Motivo: o store recusou o pedido; o detalhe está no terminal do portal/);
assert.equal(by("not-read").length, 1);
assert.match(said(), /2 features · 4 stories/);
assert.doesNotMatch(said(), /ao menos/);
routes["/api/panels/tarefas/epic"] = [{{ ...EPIC, unread: undefined, objective: "A proposta." }}];
await button("Ler de novo").click(); await rest();
assert.equal(by("not-read").length, 0);
""", lambda argv: argv[0] == "section" and argv[1] == self.epic and heading in argv[2].split(","))
        self.draw("""await tab("overview");
assert.equal(by("not-read").length, 0);      // the proposal is what it quotes, and it was read""",
                  lambda argv: argv[0] == "section" and argv[1] == self.epic and "Problem" in argv[2].split(","))

    def test_the_screen_counts_a_floor_around_a_feature_that_was_not_read(self):
        self.draw("""
assert.match(said(), /2 features · ao menos 2 stories/);
assert.match(by("progress")[0].text.replace(/\\s+/g, " "), /Stories concluídas \\? de ao menos 2 .*fora as de 1 feature não lida/);
const row = page.all((n) => n.attrs["data-feature"] === BROKEN)[0];
assert.match(row.text, /stories não lidas/);
assert.doesNotMatch(row.text, /0 de 0|0%/);
assert.match(by("members")[0].text.replace(/\\s+/g, " "), /Não foi lido. Motivo: o store recusou o pedido; o detalhe está no terminal do portal/);
assert.equal(by("epic-graph").length, 1);
await row.all((n) => (n.attrs.class || "") === "wave-pick")[0].click(); await rest();
const side = by("feature-detail")[0].text.replace(/\\s+/g, " ");
assert.match(side, /Feature B.*Não foi lido. Motivo: o store recusou o pedido; o detalhe está no terminal do portal.*Depende de Feature A.*Libera Não se sabe o que espera pelas stories dela/);
assert.doesNotMatch(side, /Nada espera por ela/);
""".replace("BROKEN", f'"{self.broken}"'), lambda argv: argv[:2] == ["status", self.broken])

    def test_the_bar_under_the_count_is_announced_with_the_floor_the_screen_shows(self):
        look = """
const kpi = by("progress")[0].all((n) => n.attrs["data-test"] === "kpi")[0];
const shown = kpi.all((n) => (n.attrs.class || "") === "kpi-value")[0].text.trim();
const bar = kpi.all((n) => (n.attrs.class || "").startsWith("segbar"))[0].attrs;
assert.equal(bar.title, bar["aria-label"]);
"""
        self.draw(look + """
assert.equal(shown, "? de ao menos 2");
assert.equal(bar["aria-label"], shown + " concluídas, ao menos 2 capturadas e em desenho · fora as de 1 feature não lida");
""", lambda argv: argv[:2] == ["status", self.broken])
        self.draw(look + """
assert.equal(shown, "0 de 4");
assert.equal(bar["aria-label"], "4 capturadas e em desenho");
""", lambda argv: False)

    def test_with_no_story_read_the_count_is_not_known(self):
        self.draw("""
assert.match(said(), /2 features · stories: não se sabe/);
assert.match(by("progress")[0].text.replace(/\\s+/g, " "), /Stories concluídas \\? fora as de 2 features não lidas/);
""", lambda argv: argv[0] == "status" and argv[1] in (self.whole, self.broken))

    def test_the_teams_count_a_floor_too(self):
        self.node(GRAPH + """
const team = { name: "Dados", lead: true, total: 3, done: 0, releases: 1, people: [], busy: [] };
const feature = { spec: "7", label: "F1", title: "F", lane: "build", stories: [], criteria: [], criteria_text: "", about: "", waiting: [], milestones: [], depends_on: [], frees: [] };
await draw(epicOf(four, [], { teams: [team], features: [feature] }), 900);
await tab("team");
assert.match(by("epic-teams")[0].text.replace(/\\s+/g, " "), /3 stories · 0 concluídas · 1 release/);
await draw(epicOf(four, [], { teams: [team], features: [{ ...feature, unread: "x" }] }), 900);
await tab("team");
assert.match(by("epic-teams")[0].text.replace(/\\s+/g, " "), /ao menos 3 stories · concluídas: não se sabe · ao menos 1 release/);
""")

    def test_a_person_over_their_week_is_said_in_hours_with_the_link_to_the_load(self):
        self.node(GRAPH + """
const busy = [{ name: "Ana", minutes: 150, limit: 2, estimated: 1 }];
const team = { name: "Dados", lead: true, total: 3, done: 0, releases: 0, people: ["Ana"], busy };
await draw(epicOf(four, [], { teams: [team], features: [] }), 900);
await tab("team");
assert.match(by("epic-teams")[0].text.replace(/\\s+/g, " "), /Ana tem 2,5 h nesta semana \(carga 2 h\) · estimado: 1 spec · ver carga/);
""")

    def test_the_section_of_a_feature_that_was_not_read_is_named_beside_it(self):
        self.draw("""
await page.all((n) => n.attrs["data-feature"] === BROKEN)[0].all((n) => (n.attrs.class || "") === "wave-pick")[0].click(); await rest();
assert.match(by("feature-detail")[0].text.replace(/\\s+/g, " "), /Critérios de aceite Não foi lido. Motivo: o store recusou o pedido; o detalhe está no terminal do portal/);
assert.doesNotMatch(said(), /ao menos/);
""".replace("BROKEN", f'"{self.broken}"'), lambda argv: argv[0] == "section" and argv[1] == self.broken and "Validation" in argv[2].split(","))

    def with_a_wait(self, extra: str = "") -> str:
        """A third feature whose one story waits for a person (`gama`, a blocked task)."""
        feature = self.add(f"---\ntitle: Feature C\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                           f"- [ ] C1 Gama — spec: #{self.gama}\n{extra}")
        self.epic = self.add("---\ntitle: Com espera\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                             f"- [ ] F1 Feature C — spec: #{feature}\n")
        return feature

    def test_a_wait_on_a_story_inside_a_feature_is_the_epics_and_the_features(self):
        self.with_a_wait()
        data = self.read(lambda argv: False)
        self.assertEqual([self.gama], [w["spec"] for w in data["waiting"]])
        self.assertEqual([self.gama], [w["spec"] for w in data["features"][0]["waiting"]])
        self.assertNotIn("malformedTasks", data["features"][0])
        self.draw("""
assert.match(by("progress")[0].text.replace(/\\s+/g, " "), /Esperando você 1 decisão /);
assert.doesNotMatch(said(), /ao menos|nada espera|linha não lida/);
await tab("overview");
assert.equal(by("feature-lines").length, 0);
""", lambda argv: False)

    def test_a_line_not_read_inside_a_feature_is_named_and_the_stories_are_a_floor(self):
        feature = self.with_a_wait("- [] sem caixa\n")
        data = self.read(lambda argv: False)
        self.assertEqual(1, len(data["features"][0]["malformedTasks"]))
        self.assertIn("1 linha do épico não lida", data["health"]["reason"])
        self.draw(f"""
await tab("overview");
assert.match(by("feature-lines")[0].text.replace(/\\s+/g, " "), /Na feature #{feature}:.*sem caixa/);
assert.match(said(), /ao menos 1 story/);
assert.match(by("progress")[0].text.replace(/\\s+/g, " "), /de ao menos 1 .*1 linha não lida.*Esperando você ao menos 2 decisões/);
""", lambda argv: False)

    def test_with_a_feature_not_read_no_wait_found_is_not_nothing_waiting(self):
        self.draw("""
assert.match(by("progress")[0].text.replace(/\\s+/g, " "), /Esperando você \\? não se sabe se algo espera/);
assert.doesNotMatch(said(), /nada espera por você|0 decisões/);
""", lambda argv: argv[:2] == ["status", self.broken])
        self.node(GRAPH + """
await draw(epicOf(four, []), 900);
assert.match(by("progress")[0].text.replace(/\\s+/g, " "), /Esperando você 0 decisões nada espera por você/);
""")

    def test_an_epic_that_does_not_open_is_still_an_error(self):
        with self.assertRaises(pm.Refused):
            self.read(lambda argv: argv[:2] == ["status", self.epic])


if __name__ == "__main__":
    unittest.main()
