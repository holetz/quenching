"""The one answer to "where does this member stand?" that the Portfólio, the Gantt and the epic page give (spec 3152)."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal.panels.reading import state_of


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


if __name__ == "__main__":
    unittest.main()
