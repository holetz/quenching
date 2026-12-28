"""The Gantt's planned, recorded and waiting bars as the screen draws and says them (spec 3252)."""
import json
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal.panels import portfolio
from test_portal_screens import OWN, STUBS, run

#: The hooks the frame measures its column with: a first draw, with nothing on screen to measure.
HOOKS = "const useState = (v) => [v, () => {}];\nconst useRef = (v) => ({current: v});\nconst useLayoutEffect = () => {};\n"
DATES = STUBS + HOOKS + "const shortDate = (d) => d || '';\n"
ITEMS = """
const item = (id, extra) => ({id, title: "T" + id, level: "story", state: "design", features: [], epics: ["7"],
                              team: null, person: "Ana", start: null, end: null, recorded: null, tasks: null, ...extra});
const planned = item("1", {start: "2026-01-05", end: "2026-01-09", recorded: {start: "2025-12-01", end: "2026-02-01", kind: "recorded", open: true}});
const recorded = item("2", {recorded: {start: "2026-01-10", end: "2026-02-01", kind: "recorded", open: true}});
const waiting = item("3", {recorded: {start: "2026-01-12", end: "2026-02-01", kind: "waiting", open: true}});
const none = item("4");
const unended = item("5", {recorded: {start: "2025-01-02", end: "2025-01-02", kind: "recorded", unended: true}});
const axis = scale([], "2026-02-01", "week", ["2025-01-02"]);
const said = (i) => SpecRow({row: {item: i, sub: "Story", say: true}, axis, zoom: "week"});
"""


def check(body: str) -> None:
    run("portfolio/gantt.js", ITEMS + body, stubs=DATES, own=OWN + ("shortDate", "useState", "useRef", "useLayoutEffect"))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Bars(unittest.TestCase):
    def test_a_line_says_and_draws_each_kind_of_date(self):
        check("""
assert.match(said(planned), /Planejado: 2026-01-05 a 2026-01-09/);
assert.doesNotMatch(said(planned), / rec| wait/);
assert.match(said(recorded), /Registrado: desde 2026-01-10/);
assert.match(said(recorded), /gantt-bar bar-design rec/);
assert.match(said(waiting), /Esperando desde 2026-01-12/);
assert.match(said(waiting), /gantt-bar bar-design wait/);
assert.match(said(none), /sem data/);
assert.doesNotMatch(said(none), /gantt-bar/);
""")

    def framed(self, held, archived, body: str) -> None:
        """Draw the span the panel reads from `held` in the frame of the screen, today being 2026-02-01."""
        span = portfolio._recorded(held, archived, None, "2026-02-01")
        check(f"""
const i = item("8", {{recorded: {json.dumps(span)}}});
const span = i.recorded;
const drawn = scale([], "2026-02-01", "week", span ? [span.start, span.end] : []);
const frame = Frame({{data: {{today: "2026-02-01", zoom: "week"}}, axis: drawn}});
const line = SpecRow({{row: {{item: i, sub: "Story", say: true}}, axis: drawn, zoom: "week"}});
""" + body)

    def test_a_date_written_as_a_week_still_draws_the_scale(self):
        self.framed({"records": {"approved": {"date": "2025-W50-1"}}}, False, """
assert.equal(span.start, "2025-12-08");
assert.match(frame, /data-tick=/);
assert.doesNotMatch(frame + line, /NaN|"left":(null|"NaN)/);
assert.match(line, /Registrado: desde 2025-12-08/);
""")

    def test_a_date_in_the_future_neither_stretches_the_axis_nor_reads_as_today(self):
        self.framed({"date": "2026-01-05", "records": {"reviewed": {"date": "9999-12-20"}}}, True, """
assert.ok(drawn.width < 1000);
assert.match(line, /Registrado: início 2026-01-05, fim sem registro/);
assert.doesNotMatch(line, /2026-02-01|9999/);
""")
        self.framed({"date": "9999-12-20"}, False, """
assert.equal(span, null);
assert.match(line, /sem data/);
""")

    def test_the_human_steps_row_says_why_it_has_no_bar(self):
        check("""
const row = StepGroup({steps: [{id: "s", name: "S", state: "open", day: null}], axis, open: false});
assert.match(row, /sem barra: uma etapa marca um dia/);
""")

    def test_the_axis_is_clipped_and_an_earlier_bar_is_marked_with_its_real_start(self):
        check("""
assert.ok(axis.x(Date.parse("2025-11-01T00:00:00Z")) > -46);
assert.ok(axis.x(Date.parse("2025-01-02T00:00:00Z")) < 0);
assert.match(said(unended), /Registrado: início 2025-01-02, fim sem registro/);
assert.match(said(unended), / rec cut unended/);
assert.match(said(unended), /"left":"0px","width":"14px"/);
const far = scale(["2025-01-02"], "2026-02-01", "week");
assert.ok(far.x(Date.parse("2025-01-02T00:00:00Z")) >= 0);
""")

    def test_an_epic_covers_its_lines_and_names_every_kind(self):
        check("""
const items = {1: planned, 2: recorded, 3: waiting};
const [epic] = groupsOf({items, epics: [{id: "7", title: "E"}], milestones: []}, "epicos", {});
assert.deepEqual(epic.bar, {start: "2026-01-05", end: "2026-02-01", kinds: ["planned", "recorded", "waiting"], share: 0});
assert.match(GroupRow({group: epic, axis}), /Planejado \\+ Registrado \\+ Esperando/);
const [team] = groupsOf({items: {3: waiting}, epics: [], milestones: []}, "times", {});
assert.match(GroupRow({group: team, axis}), /gantt-epic wait/);
""")

    def test_a_feature_covers_its_stories_and_not_its_own_wait(self):
        check("""
const feature = item("9", {level: "feature", recorded: {start: "2025-10-01", end: "2026-02-01", kind: "waiting", open: true}});
const story = {...recorded, features: ["9"]};
const [epic] = groupsOf({items: {9: feature, 2: story}, epics: [{id: "7", title: "E"}], milestones: []}, "epicos", {});
assert.equal(epic.rows[0].item.span.start, "2026-01-10");
assert.deepEqual(epic.rows[0].item.span.kinds, ["recorded"]);
""")

    def test_a_day_ahead_is_drawn_as_today_and_said_as_recorded(self):
        for records in ({"date": "2026-02-02"}, {"date": "2026-02-02", "records": {"approved": {"date": "2026-02-02"}}}):
            self.framed(records, False, """
assert.equal(span.start, "2026-02-01");
assert.match(line, /gantt-bar/);
assert.match(line, /(Registrado: desde|Esperando desde) 2026-02-02/);
assert.match(BarTable({bars: [], lines: [i], steps: []}), /2026-02-02/);
const [team] = groupsOf({items: {8: {...i, state: "build"}, 9: item("9", {recorded: span})}}, "times", {});
assert.equal(team.bar.end, "2026-02-01");
assert.match(datingText(team.bar), /2026-02-02/);
""")

    def test_a_milestone_bar_reaches_its_lines_and_its_date(self):
        check("""
const bar = (due) => groupsOf({items: {2: recorded}, milestones: [{id: "m", name: "M", due, stories: ["2"], done: false,
  totals: {total: 1, remaining: 1, done: 0}}]}, "marcos", {})[0].bar;
assert.equal(bar("2026-01-20").end, "2026-02-01");
assert.equal(bar("2026-03-01").end, "2026-03-01");
assert.deepEqual(bar("2026-03-01").kinds, ["planned", "recorded"]);
""")

    def test_the_load_counts_started_work_only(self):
        check("""
const [team] = loadRows({items: {1: planned, 2: recorded, 3: waiting, 4: none}}, "epicos", {});
assert.deepEqual(team.people[0].own.map((i) => i.id), ["1", "2"]);
""")

    def test_the_table_writes_each_kind(self):
        check("""
const table = BarTable({bars: [], lines: [recorded, waiting, unended, none], steps: []});
for (const word of [/Registrado/, /Esperando/, /em aberto/, /sem registro/, /sem data/]) assert.match(table, word);
""")


if __name__ == "__main__":
    unittest.main()
