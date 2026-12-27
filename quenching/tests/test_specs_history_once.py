"""The activity feed is read once per content of the store, however many milestones an answer has
(spec 3233): over the portal's loan, as its screens ask, and over a git store."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching.specs import forecast, store_loan
from quenching.specs.backends.git import GitBackend

MILESTONES = [f"m{n}" for n in range(5)]
CONFIG = {"backend": "git", "specs": {"milestones": [
    {"id": m, "name": m.upper(), "due": "2027-03-15"} for m in MILESTONES]}}


def spec(title: str, extra: str, tasks: str = "- [ ] 1.1 x\n") -> str:
    return (f"---\ntitle: {title}\ndate: 2026-11-01\nverification: per-section\n"
            f"priority: {{complexity: medium}}\n{extra}---\n\n# {title}\n\n## Problem\n\np\n\n"
            f"## Tasks\n\n### 1. s\n\n{tasks}")


def done(minutes: int, milestone: str = "m0") -> str:
    return spec("Done", f"milestones: [{milestone}]\noutcome: done\n"
                        f"agentTime: {{total: {minutes}}}\nreviewed: {{date: 2026-12-02}}\n",
                "- [x] 1.1 x\n")


class TheFeedIsReadOnce(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.root = self.clone("store")
        agents = pathlib.Path(self.root) / ".agents"
        agents.mkdir(exist_ok=True)
        (agents / "quenching.json").write_text(json.dumps(CONFIG))
        writer = GitBackend(self.root)
        for n, milestone in enumerate(MILESTONES):
            writer.create_spec("plans", spec(f"Open {n}", f"milestones: [{milestone}]\n"))
            for minutes in (20, 30):
                writer.create_spec("archive", done(minutes + n, milestone))
        os.environ.setdefault("QUENCHING_SPECS_NO_FETCH", "1")
        self.addCleanup(store_loan._ANSWERS.clear)
        store_loan._ANSWERS.clear()
        read = GitBackend.list_events
        self.reads = 0

        def counted(backend, since=None, until=None):
            if since is None and until is None:
                self.reads += 1
            return read(backend, since, until)

        patched = mock.patch.object(GitBackend, "list_events", counted)
        patched.start()
        self.addCleanup(patched.stop)

    def verb(self, *argv) -> dict:
        code, payload = store_loan.verb(self.root, list(argv))
        self.assertEqual(0, code, payload)
        return payload

    def answer(self) -> dict:
        """What one page asks: every milestone and its forecast."""
        with store_loan.one_read(self.root):
            return {m: (self.verb("milestones", m),
                        self.verb("forecast", "--milestone", m, "--seed", "1"))
                    for m in MILESTONES}

    def test_an_answer_about_five_milestones_reads_the_feed_once(self):
        self.answer()
        self.assertEqual(1, self.reads)

    def test_each_milestone_answers_what_it_answers_alone(self):
        together = self.answer()
        for milestone, (view, block) in together.items():
            store_loan._ANSWERS.clear()
            self.forget()
            self.assertEqual(view, self.verb("milestones", milestone))
            self.forget()
            self.assertEqual(block, self.verb("forecast", "--milestone", milestone, "--seed", "1"))

    def forget(self):
        store_loan.open_store(self.root)[0]._kept.clear()

    def estimates(self, answer: dict) -> list:
        return [view["effort"]["agent"]["minutes"] for view, _ in answer.values()]

    def test_a_measured_spec_written_between_two_answers_is_seen(self):
        before = self.answer()
        writer = GitBackend(self.root)
        for _ in range(8):
            writer.create_spec("archive", done(600))
        after = self.answer()
        self.assertNotEqual(self.estimates(before), self.estimates(after))
        self.forget()
        store_loan._ANSWERS.clear()
        self.assertEqual(self.answer(), after)

    def test_an_event_written_between_two_reads_of_the_feed_is_seen(self):
        backend = GitBackend(self.root)
        backend.create_spec("plans", spec("Leaves", ""))
        number = str(max(int(s["id"]) for s in backend.list_specs("plans")))

        def kinds():
            return [e["kind"] for e in forecast.feed_events(backend).get(number, [])]

        self.assertNotIn("archive", kinds())
        backend.move_spec(backend.read_specs([number])[number], "archive")
        self.assertIn("archive", kinds())

    def test_a_feed_that_changed_while_it_was_read_is_not_kept(self):
        backend = GitBackend(self.root)
        read = GitBackend.list_events
        with mock.patch.object(GitBackend, "events_key", side_effect=[("old",), ("new",), ("old",), ("old",)]):
            with mock.patch.object(GitBackend, "list_events", autospec=True, side_effect=read) as reads:
                forecast.feed_events(backend)
                forecast.feed_events(backend)
                self.assertEqual(2, reads.call_count)

if __name__ == "__main__":
    unittest.main()
