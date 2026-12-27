"""The one answer to "where does this member stand?" that the Portfólio, the Gantt and the epic page give (spec 3152)."""
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_portfolio as store
from quenching.portal.panels import tarefas
from quenching.portal.panels.reading import state_of
from quenching.specs import store_loan
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands import read as read_cmd
from quenching.specs.parse.fields import set_frontmatter_key
from test_portal_honest_read import Screens
from test_specs_epics import archive


def answer(verdict=None, has_spec=True, stage="approved", records=(), blocked=False, abandoned=False):
    return state_of(verdict, has_spec, stage, set(records), blocked, abandoned)


class StateFromPlainValues(unittest.TestCase):
    def test_every_verdict_wins_over_the_archived_stage(self):
        for verdict, state in (("done", "done"), ("unmerged", "unmerged"), ("unverified", "unread"),
                               ("unreadable", "unread"), ("missing", "blocked"), ("blocked", "blocked"),
                               ("dropped", "done")):
            with self.subTest(verdict=verdict):
                self.assertEqual(state, answer(verdict, stage="archive"))

    def test_an_abandoned_spec_is_dropped_whatever_the_verdict(self):
        for verdict in ("done", "dropped", "unmerged", None):
            self.assertEqual("dropped", answer(verdict, abandoned=True))

    def test_an_open_member_answers_the_step_of_its_spec(self):
        for stage, records, step in (("captured", (), "triage"), ("ready", (), "design"), ("approved", (), "build"),
                                     ("executing", ("pr",), "review"), ("blocked", (), "blocked")):
            for verdict in ("open", "waiting", "ready", None):
                with self.subTest(stage=stage, verdict=verdict):
                    self.assertEqual(step, answer(verdict, stage=stage, records=records))

    def test_a_block_holds_an_open_member(self):
        self.assertEqual("blocked", answer("open", blocked=True))

    def test_a_member_with_no_spec_yet_is_not_blocked(self):
        self.assertEqual("triage", answer("missing", has_spec=False, stage=None))
        self.assertEqual("dropped", answer("dropped", has_spec=False, stage=None))

#: What a screen folds the step of an open spec into.
FOLD = {"triage": "design", "design": "design", "build": "build", "review": "build"}


class TheSameStateOnEveryScreen(store.StoreCase):
    """A direct member and a story inside a feature, on the Portfólio, the Gantt and the epic page."""

    def add(self, text):
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def member(self, kind):
        """`(spec, pull request states)` of one member of the given kind."""
        if kind == "missing":
            return "999", {}
        text = store.BLOCKED if kind == "blocked" else store.CAPTURED
        spec = self.add(text.format(title="Membro"))
        self.cli("start", spec, "2026-01-05")
        if kind in ("open", "blocked"):
            return spec, {}
        info, _ = self.backend.read_spec(int(spec))
        self.backend.write_spec(info, set_frontmatter_key(info["text"], "pr", "{number: 7, url: u, date: 2026-01-01}"))
        archive(self.backend, int(spec), "abandoned" if kind == "dropped" else "done")
        return spec, {spec: {"done": "MERGED", "unmerged": "OPEN"}[kind]} if kind in ("done", "unmerged") else {}

    def seen(self, spec, states, nested):
        holder = spec
        if nested:
            holder = self.add("---\ntitle: F\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                              f"- [ ] S1 Membro — spec: #{spec}\n")
        epic = self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] S1 Parte — spec: #{holder}\n")
        with mock.patch.object(read_cmd, "pr_states", return_value=states), \
                mock.patch.object(epic_cmd, "pr_states", return_value=states):
            row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == epic)
            items = self.panel.gantt(self.ctx, {})["items"]
            page = tarefas.Tarefas(loan=store_loan).epic(self.ctx, {"id": epic})
        story = page["features"][0]["stories"][0] if nested else page["loose_stories"][0]
        portfolio_says = next(iter(k for k, n in row["segments"].items() if n), "dropped")
        return portfolio_says, items.get(spec, {}).get("state"), FOLD.get(story["lane"], story["lane"])

    def test_every_state_reads_the_same_for_a_member_and_for_a_story_of_a_feature(self):
        for kind, state in (("done", "done"), ("unmerged", "unmerged"), ("unverified", "unread"),
                            ("missing", "blocked"), ("dropped", "dropped"), ("blocked", "blocked"),
                            ("open", "design")):
            for nested in (False, True):
                with self.subTest(kind=kind, story_of_a_feature=nested):
                    spec, states = self.member(kind)
                    portfolio_says, bar, page = self.seen(spec, states, nested)
                    self.assertEqual((state, state), (portfolio_says, page))
                    # A spec that does not exist has no row of the schedule, so no bar.
                    self.assertEqual(None if kind == "missing" else state, bar)


#: The Gantt drawn from the payload of the panel.
GANTT = """
const { GanttView } = await import(ROOT + "/screens/portfolio/gantt.mjs");
routes["/api/panels/portfolio/gantt"] = [DATA];
await show(html`<${GanttView} tick=${0} />`);
"""


class AFeatureUnderABlockedEpic(store.StoreCase):
    """The portal's own reading of it says what `status` says (spec 3232)."""

    add = TheSameStateOnEveryScreen.add

    def test_the_composition_holds_what_the_inherited_block_holds(self):
        story = self.add(store.CAPTURED.format(title="Dentro"))
        feature = self.add("---\ntitle: F\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                           f"- [ ] S1 Dentro — spec: #{story}\n")
        epic = self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] S1 F — spec: #{feature}\n")
        self.cli("discover", epic, "blocked: a person decides")
        code, found = store_loan.verb(self.root, ["compositions", feature], None)
        self.assertEqual(0, code, found)
        said = [i["status"] for i in self.cli("status", feature)["composition"]["items"]]
        self.assertEqual(["blocked"], said)
        self.assertEqual(said, [i["status"] for i in found["compositions"][feature]["items"]])


class AStoryOfAnotherRepositoryThatIsNotRead(store.StoreCase, Screens):
    """The store's index does not list it: the composition of its feature does, and it counts on every screen."""

    add = TheSameStateOnEveryScreen.add

    def seen(self, with_a_merged_one):
        lines, states = ["- [ ] S2 Fora — spec: acme/other#5"], {}
        if with_a_merged_one:
            story = self.add(store.CAPTURED.format(title="Entregue"))
            self.cli("start", story, "2026-01-05")
            info, _ = self.backend.read_spec(int(story))
            self.backend.write_spec(info, set_frontmatter_key(info["text"], "pr",
                                                              "{number: 7, url: u, date: 2026-01-01}"))
            archive(self.backend, int(story))
            lines.insert(0, f"- [ ] S1 Entregue — spec: #{story}")
            states = {story: "MERGED"}
        feature = self.add("---\ntitle: M1\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                           + "\n".join(lines) + "\n")
        self.cli("start", feature, "2026-01-05")
        epic = self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] M1 M1 — spec: #{feature}\n")
        with mock.patch.object(read_cmd, "pr_states", return_value=states), \
                mock.patch.object(epic_cmd, "pr_states", return_value=states):
            row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == epic)
            summary = self.panel.summary(self.ctx)
            data = self.panel.gantt(self.ctx, {})
            page = tarefas.Tarefas(loan=store_loan).epic(self.ctx, {"id": epic})
        card = next(m for m in summary.metrics if m.label == "Avanço dos épicos")
        lanes = [s["lane"] for s in page["features"][0]["stories"]]
        return row, summary.partial, card.text, data, data["items"][feature], lanes

    def test_with_a_merged_story_the_count_is_a_floor_on_every_screen(self):
        row, partial, text, data, feature, lanes = self.seen(True)
        self.assertEqual((1, 0, 1), (row["segments"]["done"], row["segments"]["design"], row["segments"]["unread"]))
        self.assertEqual(({"text": "Sem leitura: Fora", "spec": ""}, "unread"), (row["next"], row["health"]))
        self.assertTrue(partial)
        self.assertIn("ao menos 1 de ", text)
        self.assertEqual(["done", "unread"], lanes)
        self.assertEqual(["unread"], feature["unlisted"])
        self.node(GANTT + """
const said = words().replace(/\\s+/g, " ");
assert.match(said, /Feature · Não lida/);
""", DATA=data)

    def test_with_only_that_story_nothing_is_said_to_be_done_or_to_define(self):
        row, partial, text, data, feature, lanes = self.seen(False)
        self.assertEqual((0, 0, 1), (row["segments"]["done"], row["segments"]["design"], row["segments"]["unread"]))
        self.assertEqual({"text": "Sem leitura: Fora", "spec": ""}, row["next"])
        self.assertTrue(partial)
        self.assertTrue(text.startswith("? de "), text)
        self.assertEqual((["unread"], ["unread"]), (lanes, feature["unlisted"]))
        self.node(GANTT + """
assert.match(words().replace(/\\s+/g, " "), /Feature · Não lida/);
""", DATA=data)


if __name__ == "__main__":
    unittest.main()
