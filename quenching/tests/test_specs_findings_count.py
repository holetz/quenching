"""The open findings of a spec are counted by `show` of that spec, and no other read pays for them."""

import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_findings as findings_test
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.granular import _open_findings


class Count(findings_test.Verbs):
    def shown(self, *argv) -> dict:
        return self.ok("show", "1", *argv)

    def test_show_counts_the_open_ones_of_the_spec_with_the_command_that_lists_them(self):
        self.assertEqual({"open": 0, "list": "cq specs findings --spec 1"}, self.shown()["findings"])
        self.new("first", "low")
        gone = self.new("second", "low")
        self.new("of the other spec", "low", spec="2")
        self.assertEqual(2, self.shown()["findings"]["open"])
        self.assertEqual(2, self.shown("--full")["findings"]["open"])
        row = self.ok("findings", gone)["findings"][0]
        self.ok("finding-set", gone, "--dismiss", "not a defect", "--from", row["from"])
        self.assertEqual(1, self.shown()["findings"]["open"])

    def test_show_names_the_ones_the_spec_took(self):
        ident = self.new("a defect", "low", "review", "2")
        self.new("another", "low")
        self.ok("finding-set", ident, "--spec", "1")
        held = self.shown()["findings"]
        self.assertEqual((1, [{"id": ident, "state": "spec", "severity": "low", "title": "a defect"}]),
                         (held["open"], held["taken"]))
        self.assertNotIn("taken", self.ok("show", "2")["findings"])

    def test_no_other_read_opens_a_finding(self):
        self.new("first", "low")
        with mock.patch.object(GitBackend, "list_findings") as read, \
                mock.patch.object(GitBackend, "list_elements", autospec=True,
                                  side_effect=GitBackend.list_elements) as elements:
            for argv in (["status", "--spec", "1"], ["list"], ["next", "--spec", "1"],
                         ["show", "--spec", "1", "--task", "1.1"], ["section", "1", "Problem"]):
                self.fresh(*argv)
        read.assert_not_called()
        self.assertEqual([], [c for c in elements.call_args_list if "finding" in str(c.args[1:])])

    def test_a_store_with_no_registry_has_no_count(self):
        self.assertEqual({}, _open_findings(MemoryBackend.__new__(MemoryBackend), 1))


if __name__ == "__main__":
    unittest.main()
