"""The load view of the Gantt: per person, in human hours, against their weekly load (spec 3267)."""
import json
import os
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_portfolio import StoreCase

SPEC = """---
title: {title}
date: 2026-01-01
{extra}---

## Problem

x

## Tasks

### 1. Um
- [ ] 1.1 Fazer
"""
HOUR = "humanEffort: {decide: 30, review: 30, act: 0, via: human}\n"


class Read(StoreCase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"specs": {
                "weeklyHours": 36,
                "people": [{"id": "ana", "name": "Ana", "weeklyHours": 20}, {"id": "bia", "name": "Bia"}],
                "teams": [{"id": "core", "name": "Core", "members": ["ana"]},
                          {"id": "web", "name": "Web", "members": ["ana", "bia"]}]}}, fh)

    def story(self, title, extra, start="2026-01-05", end="2026-01-16"):
        self.backend.create_spec("plans", SPEC.format(title=title, extra=extra))
        spec = str(self.backend.list_specs("plans")[-1]["id"])
        if start:
            self.cli("start", spec, start)
            self.cli("end", spec, end)
        return spec

    def load(self, **query):
        found = self.panel.gantt(self.ctx, query)["load"]
        return found, {s["id"]: s for s in found["specs"]}

    def test_each_person_comes_once_with_their_teams_and_weekly_load(self):
        self.story("Um", "owner: ana\nteam: core\n")
        self.story("Dois", "owner: ana\nteam: web\n")
        load, _ = self.load()
        self.assertEqual([("ana", "Ana", ["core", "web"], 20), ("bia", "Bia", ["web"], 36)],
                         [(p["id"], p["name"], p["teams"], p["weekly_hours"]) for p in load["people"]])
        self.assertEqual([("core", "Core"), ("web", "Web")], [(t["id"], t["name"]) for t in load["teams"]])

    def test_a_story_brings_its_minutes_origin_and_period_by_the_id_of_its_person(self):
        recorded = self.story("Um", "owner: ana\n" + HOUR)
        automatic = self.story("Dois", "assignees: zed\n")
        _, specs = self.load()
        self.assertEqual(("ana", 60, "recorded", "2026-01-05", "2026-01-16", False),
                         tuple(specs[recorded][k] for k in ("person", "minutes", "origin", "start", "end", "waiting")))
        self.assertEqual(("zed", 30, "default"), tuple(specs[automatic][k] for k in ("person", "minutes", "origin")))
        self.assertIn("zed", [p["id"] for p in self.load()[0]["people"]])

    def test_only_stories_count_and_one_with_no_date_waits(self):
        undated = self.story("Um", "owner: ana\n", start=None)
        _, specs = self.load()
        self.assertNotIn(self.epic, specs)
        self.assertEqual((True, None, None), tuple(specs[undated][k] for k in ("waiting", "start", "end")))

    def test_a_filter_of_the_read_marks_specs_and_cuts_none(self):
        other = self.story("Um", "owner: ana\n")
        _, specs = self.load(epic=self.epic)
        self.assertFalse(specs[other]["chosen"])
        self.assertTrue(specs[self.alfa]["chosen"])


if __name__ == "__main__":
    unittest.main()
