"""The ready-made note call a write's answer carries (spec 2873): when it shows, when it stays
quiet, and that the call it writes is one the MCP takes."""

import ast
import datetime as dt
import json
import os
import pathlib
import re
import unittest
from unittest import mock

import _paths  # noqa: F401
import _ready
import test_specs_notes as notes_suite
from quenching.common.identity import SESSION_ENVS
from quenching.git import window
from quenching.mcp import catalog, grouped
from quenching.specs import store_loan

SOON = (dt.date.today() + dt.timedelta(days=5)).isoformat()
MILESTONES = [{"id": "beta-launch", "name": "Beta launch", "due": SOON},
              {"id": "undated", "name": "Someday"},
              {"id": "shipped", "name": "Old launch", "due": SOON, "delivered": SOON}]
MEMORY = "quenching-note-hints.json"
CALL = re.compile(r'specs_write\(verb="note", .*?\)(?=;| —|$)')


class Setups(unittest.TestCase):
    def test_a_suite_setup_that_writes_a_store_writes_as_a_person(self):
        """An agent's write by the setup would answer the hint the case is there to measure."""
        evals = pathlib.Path(__file__).resolve().parent.parent / "assets/evals"
        writers = [p for p in sorted(evals.rglob("setup.sh")) if "$CQ" in p.read_text()]
        self.assertTrue(writers)
        for path in writers:
            with self.subTest(str(path.relative_to(evals))):
                self.assertIn("\nexport QUENCHING_AGENT=0\n", path.read_text())


class StoppedRun(unittest.TestCase):
    def test_execute_records_the_block_before_answering_from_its_index(self):
        """A run that stops early has read the index and may never reach step 5."""
        index = (pathlib.Path(__file__).resolve().parent.parent
                 / "skills/quenching-specs/references/execute.md").read_text(encoding="utf-8")
        head = " ".join(index.split("### 1.")[0].split())
        self.assertIn('specs_write(verb="discover", spec=<id>, text="blocked: <why>")', head)
        self.assertIn("before the claim", head)


class Hints(notes_suite.Store):
    def setUp(self):
        super().setUp()
        self.session("s1")

    def session(self, ident):
        """The client's session id as the environment carries it; None: it gives none."""
        ids = dict.fromkeys(SESSION_ENVS, "")
        ids["OPENCODE_SESSION_ID"] = ident or ""
        patch = mock.patch.dict(os.environ, ids)
        patch.start()
        self.addCleanup(patch.stop)

    def configure(self, path, people):
        super().configure(path, people)
        with open(os.path.join(path, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git",
                       "specs": {"people": people, "milestones": MILESTONES}}, handle)

    def verb(self, *argv, agent=True, stdin=""):
        with mock.patch("sys.stdin", notes_suite.io.StringIO(stdin)):
            code, got = self.run_cli(self.a, *argv, "--json", agent=agent)
        self.assertEqual(0, code, got)
        return got

    def linked(self, spec="1"):
        """Spec `spec` serves the dated milestone, linked by a person: no hint is spent."""
        self.verb("milestone", spec, "beta-launch", agent=False)

    def capture(self, problem, title="Parse JSON", **kw):
        return self.verb("new", title, stdin=f"## Problem\n\n{problem}\n", **kw)

    def assert_hint(self, got, spec, subject="milestone"):
        hint = got["noteHint"]
        call = CALL.search(hint).group(0)
        self.assertIn(f'target="{spec}", subject="{subject}"', call)
        self.assertIn('refs=["beta-launch"]', call)
        self.assertIn(SOON, hint)
        node = ast.parse(call, mode="eval").body
        args = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords if kw.arg != "verb"}
        catalog.argv(catalog.CATALOG["specs_note"], grouped._typed("specs_note", args), self.a)

    def test_a_capture_that_names_the_milestone_carries_the_call(self):
        for number, problem in enumerate(("The Beta Launch milestone needs JSON.",
                                          "Needed by `beta-launch`.")):
            got = self.capture(problem, title=f"Parse JSON {number}")
            self.assert_hint(got, got["id"])

    def test_linking_the_spec_carries_the_call(self):
        self.assert_hint(self.verb("milestone", "1", "beta-launch"), 1)

    def test_a_discovery_on_a_spec_of_the_milestone_carries_the_call(self):
        self.linked()
        self.assert_hint(self.verb("discover", "1", "decision: the version needs its own module"), 1)

    def test_a_task_added_to_an_approved_spec_carries_the_call(self):
        first = "### 1. A\n\n- [ ] 1.1 One\n      files: a.py\n      verify: true\n"
        self.linked()
        written = self.verb("section", "1", "Tasks", "--write", stdin=first)
        self.assertNotIn("noteHint", written)
        self.verb("section", "1", ",".join(_ready.headings("Tasks")), "--write",
                  stdin=_ready.markdown("Tasks"))
        self.verb("record", "1", "approved", "--set", "by=human-in-context", agent=False)
        same = self.verb("section", "1", "Tasks", "--write",
                         stdin=first)
        self.assertNotIn("noteHint", same)
        grown = first + "- [ ] 1.2 Two\n      files: b.py\n      verify: true\n"
        self.assert_hint(self.verb("section", "1", "Tasks", "--write", stdin=grown), 1)

    def test_a_blocked_task_carries_the_call_as_a_risk(self):
        self.linked()
        self.verb("section", "1", "Tasks", "--write",
                  stdin="### 1. A\n\n- [ ] 1.1 One\n      files: a.py\n      verify: true\n")
        self.assert_hint(self.verb("task", "1", "--block", "1.1", "--reason", "no key"), 1,
                         "risk")

    def test_a_file_added_to_a_task_carries_the_call(self):
        self.linked()
        self.verb("section", "1", "Tasks", "--write",
                  stdin="### 1. A\n\n- [ ] 1.1 One\n      files: a.py\n      verify: true\n")
        self.assert_hint(self.verb("task", "1", "--add-files", "1.1", "--file", "b.py",
                                   "--reason", "the change needs it"), 1)

    def test_no_milestone_at_stake_means_no_hint(self):
        self.assertNotIn("noteHint", self.capture("The usage line has a typo."))
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: a finding"))
        for ident in ("undated", "shipped"):
            self.assertNotIn("noteHint", self.verb("milestone", "2", ident))

    def test_a_person_gets_no_hint(self):
        self.linked()
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: a finding", agent=False))

    def test_one_hint_per_spec_and_pass(self):
        self.linked()
        self.assertIn("noteHint", self.verb("discover", "1", "decision: first"))
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: second"))

    def test_another_session_gets_its_own_hint(self):
        self.linked()
        self.assertIn("noteHint", self.verb("discover", "1", "decision: first"))
        self.session("s2")
        self.assertIn("noteHint", self.verb("discover", "1", "decision: second"))

    def test_without_a_session_id_a_hint_holds_half_an_hour(self):
        self.session(None)
        self.linked()
        got = [self.verb("discover", "1", f"decision: finding {n}") for n in range(5)]
        self.assertEqual([True, False, False, False, False], ["noteHint" in g for g in got])
        later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=31)
        with mock.patch("quenching.specs.notehint.now_utc", return_value=later):
            self.assertIn("noteHint", self.verb("discover", "1", "decision: later"))

    def test_without_a_session_id_a_note_silences_it(self):
        self.session(None)
        self.linked()
        self.note(self.a, "1", "at risk", "milestone", agent=True)
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: a finding"))

    def test_a_followed_note_carries_none(self):
        self.linked()
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: followed the note"))

    def test_a_note_already_left_silences_it(self):
        self.linked()
        self.note(self.a, "beta-launch", "at risk", "milestone", "--refs", "1", agent=True)
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: a finding"))

    def test_the_cap_of_the_spec_silences_it_however_old_the_notes(self):
        self.linked()
        for day, text in enumerate(("a", "b", "c"), 1):
            old = dt.datetime(2020, 1, day, tzinfo=dt.timezone.utc)
            with mock.patch("quenching.specs.commands.notes.now_utc", return_value=old):
                self.note(self.a, "1", text, agent=True)
        self.assertNotIn("noteHint", self.verb("discover", "1", "decision: a finding"))

    def test_the_hint_s_placeholder_is_no_note(self):
        code, got = self.run_cli(self.a, "note", "1", "--subject", "milestone", "--json", "--",
                                 "<fact, effect, suggestion>", agent=True)
        self.assertEqual((2, "sp-note-invalid"), (code, got["code"]), got)
        self.assertEqual([], self.texts(self.a))

    def test_a_text_that_is_only_a_placeholder_is_no_note(self):
        for text in ("<text>", "<fact, effect, suggestion>.", '"<fact, effect, suggestion>"',
                     "`<text>`", "<FACT, EFFECT, SUGGESTION>", "<fact,effect,suggestion>",
                     "'<text>'."):
            with self.subTest(text):
                code, got = self.run_cli(self.a, "note", "1", "--subject", "risk", "--json",
                                         "--", text, agent=True)
                self.assertEqual((2, "sp-note-invalid"), (code, got["code"]), got)
        for text in ("Replace <x> with the id.", "<a> and <b> disagree"):
            self.note(self.a, "1", text, agent=True)

    def test_a_refused_finding_spends_none(self):
        self.linked()
        code, got = self.run_cli(self.a, "discover", "1", "BASE-RED: x fails on develop", "--json", agent=True)
        self.assertEqual((2, "sp-discover-finding"), (code, got.get("code")), got)
        self.assertIn("noteHint", self.verb("discover", "1", "decision: the scope grew"))

    def test_a_hint_nobody_reads_is_not_spent(self):
        self.linked()
        env = {"QUENCHING_AGENT": "1"}
        window_of = {"spec": "1", "openedAt": "2026-01-01T00:00:00Z"}
        for unread in (lambda: window._record_abandon(self.a, window_of, "why"),
                       lambda: store_loan.verb(self.a, ["discover", "1", "--", "decision: a finding"])):
            with mock.patch.dict(os.environ, env):
                unread()
        self.assertIn("noteHint", self.verb("discover", "1", "decision: a finding"))

    def test_a_broken_memory_is_no_memory(self):
        self.linked()
        path = os.path.join(self.a, ".git", MEMORY)
        for held in ("[" * 100_000, "[1]", "junk", '{"s1 1": "zzz"}', '{"s1 1": 5}',
                     '{"s1 1": "2999-01-01T00:00:00Z"}'):
            with self.subTest(held[:40]):
                with open(path, "w") as handle:
                    handle.write(held)
                self.assertIn("noteHint", self.verb("discover", "1", "decision: a finding"))
                self.assertNotIn("noteHint", self.verb("discover", "1", "decision: another"))

    def archived(self, outcome):
        self.linked()
        for heading in ("Problem", "Outcome"):
            self.verb("section", "1", heading, "--write", stdin="Closed.\n", agent=False)
        self.verb("promote", "1", "--to", "archive", "--outcome", outcome, "--force", agent=False)
        return self.verb("discover", "1", "decision: a finding")

    def test_an_abandoned_spec_serves_no_milestone(self):
        self.assertNotIn("noteHint", self.archived("abandoned"))
        self.assertNotIn("noteHint", self.verb("milestone", "1", "--remove", "beta-launch"))
        self.assertNotIn("noteHint", self.verb("milestone", "1", "beta-launch"))

    def test_a_done_spec_still_serves_it(self):
        self.assert_hint(self.archived("done"), 1)

    def test_the_hint_writes_no_note(self):
        self.linked()
        self.verb("discover", "1", "decision: a finding")
        self.assertEqual([], self.texts(self.a))


if __name__ == "__main__":
    unittest.main()
