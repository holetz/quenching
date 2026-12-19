"""An explicit empty clears the native field on Azure Boards; silence leaves it where it is."""
import os
import unittest
from unittest import mock

from _azure_case import TAG, AzureCase
from quenching.specs import sync

WHO = "dev@example.test"


class Clearing(AzureCase):
    # A leftover `specs.iterations` (spec 2613): ignored, so no item ever takes its path.
    SPECS = {"iterations": [{"id": "s1", "start": "2026-11-16", "end": "2026-11-29",
                             "handles": {"azure": "Proj\\Sprint 1"}}]}

    def setUp(self):
        super().setUp()
        self.specs("new", "Alpha", "--tags", "um", stdin="## Problem\n\nx\n")
        self.assertEqual(0, self.specs("assignee", "101", WHO)[0])
        self.assertEqual(WHO, self.assigned())

    def assigned(self):
        held = self.item(101)["fields"].get("System.AssignedTo")
        return held and held["uniqueName"]

    def read(self):
        return self.specs("assignee", "101")[1]["assignee"]

    def test_clearing_removes_the_assignee_and_the_read_returns_nobody(self):
        self.assertEqual(0, self.specs("assignee", "101", "")[0])
        self.assertIsNone(self.assigned())
        self.assertFalse(self.read())

    def test_clearing_twice_is_not_an_error(self):
        for _ in range(2):
            self.assertEqual(0, self.specs("assignee", "101", "")[0])
        self.assertIsNone(self.assigned())

    def test_writing_anything_else_keeps_the_assignee(self):
        for argv, stdin in ((("section", "101", "Problem", "--write"), "outro texto\n"),
                            (("tags", "101", "dois"), ""), (("tags", "101", ""), ""),
                            (("start", "101", "2026-01-02"), ""),
                            (("title", "101", "Beta"), ""),
                            (("record", "101", "priority", "--set", "complexity=low"), "")):
            with self.subTest(argv=argv):
                code, payload = self.specs(*argv, stdin=stdin)
                self.assertEqual(0, code, payload)
                self.assertEqual(WHO, self.assigned())
                self.assertEqual(WHO, self.read())

    def test_clearing_works_behind_the_sync_cache(self):
        with mock.patch.dict(os.environ, {sync.ENV_ENABLE: "1"}):
            self.assertEqual(WHO, self.read())
            self.assertEqual(0, self.specs("assignee", "101", "")[0])
            self.assertIsNone(self.assigned())
            self.assertFalse(self.read())

    def test_empty_tags_leave_only_the_discovery_tag(self):
        self.assertEqual(0, self.specs("tags", "101", "")[0])
        self.assertEqual(TAG, self.item(101)["fields"]["System.Tags"])

    def test_empty_dates_refuse_and_write_nothing(self):
        before = self.item(101)
        for field in ("start", "target", "end"):
            self.assertEqual(2, self.specs(field, "101", "")[0])
        self.assertEqual(before, self.item(101))

    def test_a_leftover_iteration_never_moves_the_item_off_the_placement_path(self):
        for placement, want in (({}, "Proj"), ({"iterationPath": "Proj\\Base"}, "Proj\\Base")):
            with self.subTest(placement=placement):
                self.configure(**placement)
                with self.assertRaises(SystemExit) as gone:   # the verb left with spec 2613
                    self.specs("iteration", "101", "s1")
                self.assertEqual(3, gone.exception.code)
                code, payload = self.specs("section", "101", "Problem", "--write", stdin="y\n")
                self.assertEqual(0, code, payload)
                self.assertEqual(want, self.item(101)["fields"]["System.IterationPath"])

if __name__ == "__main__":
    unittest.main()
