"""A PR still being asked is not one that could not be read, and the page learns when the answer arrives."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import portfolio
from quenching.specs.commands.epic import DeferredLookups

ROW = {"error": None, "at_risk": [], "health": "unread", "members": [{"state": "unread"}],
       "segments": {"done": 1, "build": 0, "design": 0, "blocked": 0, "unread": 2}}


def loan(pending: int, failed: int = 0):
    return type("Loan", (), {"pending_lookups": staticmethod(lambda: pending),
                             "failed_lookups": staticmethod(lambda: failed)})()


class HomeSummary(unittest.TestCase):
    def summary(self, lent, row=ROW):
        with mock.patch.object(portfolio.Portfolio, "_rows", return_value=(None, [row], None, None)):
            said = portfolio.Portfolio(loan=lent).summary(pm.PortalContext("/nowhere", "p"))
        card, = (m for m in said.metrics if m.label == "Avanço dos épicos")
        return said.partial, card.text

    def test_waiting_is_not_a_read_that_failed(self):
        partial, text = self.summary(loan(8))
        self.assertFalse(partial)
        self.assertIn("2 aguardando o provedor", text)

    def test_a_failed_lookup_is_said_while_others_wait(self):
        partial, text = self.summary(loan(8, failed=1))
        self.assertTrue(partial)
        self.assertIn("2 não lidas", text)

    def test_what_is_still_unread_after_the_answers_is_said(self):
        self.assertTrue(self.summary(loan(0))[0])

    def test_an_epic_that_was_not_opened_is_said_while_prs_wait(self):
        self.assertTrue(self.summary(loan(8), {**ROW, "error": "x"})[0])


class Waiting(unittest.TestCase):
    def test_a_wait_ends_with_the_answers_and_counts_what_failed(self):
        lookups, release = DeferredLookups(), threading.Event()

        def ask():
            release.wait(10)

        self.assertIsNone(lookups.get("k", ask))
        self.assertEqual(1, lookups.wait(0.01))
        threading.Timer(0.05, release.set).start()
        self.assertEqual(0, lookups.wait(10))
        self.assertEqual((1, 1), (lookups.finished, lookups.failed()))


class KeptAnswers(unittest.TestCase):
    """The next run of the portal answers a closed PR at once and asks again; a reopened one is dropped."""

    def setUp(self):
        cache = tempfile.mkdtemp(prefix="quenching-pr-")
        self.addCleanup(shutil.rmtree, cache, True)
        env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache, "LOCALAPPDATA": cache})
        env.start()
        self.addCleanup(env.stop)

    def run_of_the_portal(self, answer):
        lookups, asked = DeferredLookups(), threading.Event()

        def ask():
            asked.wait(10)
            return answer

        first = lookups.get("k", ask, "repo", "7")
        unanswered = lookups.unanswered()
        asked.set()
        deadline = time.monotonic() + 10
        while not lookups.finished and time.monotonic() < deadline:
            time.sleep(0.01)
        return first, unanswered

    def test_a_closed_pr_answers_the_next_run_while_it_is_asked_again(self):
        closed, reopened = ("CLOSED", "feat", "abc"), ("OPEN", "feat", "abc")
        self.assertEqual((None, 1), self.run_of_the_portal(closed))
        self.assertEqual((closed, 0), self.run_of_the_portal(reopened))
        self.assertEqual((None, 1), self.run_of_the_portal(reopened))


class Routes(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="quenching-checking-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def get(self, lender, route):
        portal = srv.Portal(self.root, "t", port=4321, panels=[], lender=lender)
        answer = portal.handle("GET", route, {"Host": "127.0.0.1:4321", srv.TOKEN_HEADER: "t"})
        return json.loads(answer[2])

    def test_checked_answers_once_the_wait_ends(self):
        waits = []
        lender = type("Lender", (), {"await_lookups": staticmethod(lambda seconds: waits.append(seconds) or 0)})()
        self.assertEqual({"checking": 0}, self.get(lender, "/api/checked"))
        self.assertEqual([srv.CHECKED_WAIT], waits)

    def test_the_shell_says_prs_are_being_asked_also_when_they_answered_mid_read(self):
        ended = iter((0, 3))
        lender = type("Lender", (), {"pending_lookups": staticmethod(lambda: 0),
                                     "finished_lookups": staticmethod(lambda: next(ended)),
                                     "writes_blocked": staticmethod(lambda: "")})()
        self.assertEqual(3, self.get(lender, "/api/shell")["checking"])

    def test_a_shell_with_nothing_asked_says_nothing(self):
        self.assertNotIn("checking", self.get(None, "/api/shell"))


if __name__ == "__main__":
    unittest.main()
