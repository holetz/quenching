"""The epic screen of the project portal (spec 3031): a dependency graph that fits, what each member depends on and
frees, and a health that gives its reason. The screen runs in node over the small DOM of `test_portal_honest_read`."""
import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_honest_read import Screens

#: One epic of four waves whose edges skip waves, stay inside one and go back, drawn in a box of `room` pixels.
GRAPH = """
const { EpicView } = await import(ROOT + "/screens/tarefas/epic.mjs");
let room = 0;
Object.defineProperty(Object.getPrototypeOf(page), "clientWidth", { get: () => room });
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
const member = (label, group, extra) => ({ label, group, title: "Uma spec de título comprido " + label, spec: label.slice(1), after: [],
  waiting_on: [], lane: "design", done: false, dropped: false, level: "story", milestones: [], ...extra });
const wave = (n) => ({ wave: n, title: `Parte ${n}` });
const epicOf = (members, edges, extra) => ({ id: "99", title: "Programa", level: "epic", tags: [], teams: [], features: [], releases: [], waiting: [],
  groups: [...new Set(members.map((m) => m.group))].map(wave), members, loose_stories: members, edges: edges.map(([from, to]) => ({ from, to })),
  critical_path: [], criteria: [], malformedTasks: [], cli: "cq", ...extra });
const draw = async (epic, width) => { room = width; render(null, page); routes["/api/panels/tarefas/epic"] = [epic];
  await show(html`<${EpicView} id="99" tick=${0} />`); return by("epic-graph")[0]; };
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

    def test_every_node_with_a_spec_is_a_named_link_a_screen_reader_reaches(self):
        self.graph("""
const alone = member("S9", 4, { spec: null, lane: "" });
const svg = await draw(epicOf([...four.slice(0, 2), member("S3", 2, { waiting_on: ["S1"] }), alone], [["S1", "S3"]]), 290);
assert.equal(svg.attrs.role, "group");          // an image would hide its links
const links = svg.all((n) => n.localName === "a");
assert.deepEqual(links.map((a) => a.attrs.href), ["#/tarefas/spec%3A1", "#/tarefas/spec%3A2", "#/tarefas/spec%3A3"]);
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
