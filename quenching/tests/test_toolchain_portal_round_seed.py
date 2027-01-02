"""`scripts/portal_round.py` `seed`: the throwaway store holds what the portal's screens of
milestones, epics, steps and forecasts read."""
from __future__ import annotations

import _paths  # noqa: F401
import datetime
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from scripts import portal_round  # noqa: E402


class PortalRoundSeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="portal-seed-", ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.project, cls.env = portal_round.seed(pathlib.Path(cls.tmp.name))

    def read(self, *argv: str) -> dict:
        said = portal_round._run(self.project, self.env, sys.executable, str(portal_round.CQ), "specs",
                                 *argv, "--json")
        return json.loads(said)

    def test_the_milestone_is_dated_ahead_and_has_a_forecast(self):
        said = self.read("forecast", "--milestone", portal_round.MILESTONE)
        self.assertEqual("ok", said["forecast"]["status"], said)
        self.assertEqual(len(portal_round.DELIVERED), said["history"]["departures"])
        self.assertGreater(said["target"]["due"], datetime.date.today().isoformat())

    def test_the_epic_holds_the_open_stories_and_the_step_holds_one(self):
        status = self.read("status", "3")
        self.assertEqual("epic", status["level"], status)
        self.assertEqual(list(portal_round.SPECS), [i["title"] for i in status["composition"]["items"]])
        step, = self.read("steps")["steps"]
        self.assertEqual(portal_round.STEP, step["id"])
        self.assertIn(step["state"], ("proposed", "open"))
        self.assertEqual("the infrastructure area", step["dependsOn"])
        self.assertGreater(step["due"], datetime.date.today().isoformat())

    def test_each_delivery_was_archived_on_its_own_past_day(self):
        events = self.read("activity", "--since", "30d")["events"]
        days = {e["at"][:10] for e in events if e["kind"] == "archive"}
        self.assertEqual(len(portal_round.DELIVERED), len(days), events)
        self.assertLess(max(days), datetime.datetime.now(datetime.timezone.utc).date().isoformat())

    def test_a_request_is_seeded_in_each_situation(self):
        listed = self.read("list", "--full", "--phase", "all")
        rows = [*listed["requests"], *(r["request"] | r for r in listed["specs"] if r.get("request"))]
        self.assertEqual({"accepted", "abandoned", "waiting-information", "requested"},
                         {r["situation"] for r in rows})
        self.assertEqual({title for title, _ in portal_round.REQUESTS}, {r["title"] for r in rows})


if __name__ == "__main__":
    unittest.main()
