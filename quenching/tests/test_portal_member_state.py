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


if __name__ == "__main__":
    unittest.main()
