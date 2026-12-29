"""`status` answers the day a spec was first developed, for the recap `execute` shows before the
approval (spec 3311). A refinement re-stamps `refined.date`, so that date hides every change made
between the development and the refinement; the activity feed keeps the first stamp."""
from __future__ import annotations

import io
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import _ready
import test_specs_steps as steps_test
from quenching.specs import activity, contract
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend


class DevelopedDay(steps_test.VerbFixture):
    """Over a temporary git store, so the feed exists."""

    def setUp(self):
        super().setUp()
        self.one = self.spec("um")
        with mock.patch("sys.stdin", io.StringIO(_ready.markdown(Design="The design."))):
            self.assertEqual(0, self.cli("section", self.one, ",".join(_ready.headings()),
                                         "--write")[0])
        self.born = self.status()["date"]

    def day(self, after: int) -> str:
        return (datetime.fromisoformat(self.born) + timedelta(days=after)).date().isoformat()

    def refine(self, after: int, mode: str) -> None:
        moment = datetime.fromisoformat(self.day(after)).replace(hour=12, tzinfo=timezone.utc)
        with mock.patch.object(activity, "now_utc", return_value=moment):
            code, said = self.cli("record", self.one, "refined", "--set", f"mode={mode}",
                                  "--set", f"date={self.day(after)}")
        self.assertEqual(0, code, said)

    def status(self) -> dict:
        code, said = self.fresh("status", self.one, "--contract", "management/v1")
        self.assertEqual((0, []), (code, contract.validate(said, "specStatus")), said)
        return said

    def test_a_refinement_does_not_move_the_day(self):
        self.refine(3, "compose")
        self.assertEqual(self.day(3), self.status()["developed"])
        self.refine(10, "refine")
        said = self.status()
        self.assertEqual(self.day(10), said["records"]["refined"]["date"])
        self.assertEqual(self.day(3), said["developed"])

    def test_only_a_developed_spec_with_no_approval_has_the_key(self):
        self.assertNotIn("developed", self.status())
        self.refine(3, "compose")
        self.assertEqual(0, self.cli("record", self.one, "approved", "--by", "human-in-context")[0])
        self.assertNotIn("developed", self.status())

    def test_without_the_whole_feed_the_day_is_the_capture(self):
        self.refine(10, "refine")
        read = GitBackend.list_events

        def cut(backend, since=None, until=None):
            events, skipped = read(backend, since, until)
            return [e for e in events if e["kind"] != "create"], skipped

        refused = BackendRefusal({"code": "sp-git-failed", "message": "no feed", "exit": 2})
        for how in ({"new": cut}, {"side_effect": refused}):
            with self.subTest(how), mock.patch.object(GitBackend, "list_events", **how):
                self.assertEqual(self.born, self.status()["developed"])


if __name__ == "__main__":
    unittest.main()
