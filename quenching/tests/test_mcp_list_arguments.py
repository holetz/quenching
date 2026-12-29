"""A list argument of the MCP catalog reaches its verb whole (spec 3319): the server repeats the flag
for each value, so an option that keeps only the last one drops the others and still answers `ok`."""

import argparse
import unittest

import _paths  # noqa: F401
import test_specs_findings as findings_test
from quenching.mcp import catalog


class EveryListOption(unittest.TestCase):
    def test_no_catalogued_list_option_keeps_only_its_last_value(self):
        lost = [(name, action.dest) for name, row in catalog.CATALOG.items()
                for action in catalog._arguments(catalog.resolve(row))
                if action.option_strings and catalog._many(action)
                and not isinstance(action, argparse._AppendAction)]
        self.assertEqual([], lost)


class RepairOpen(findings_test.Verbs):
    """`specs_repair_set` over a store with findings of no review and of two reviews."""

    def named(self, title, stage="build", spec="1"):
        return self.new(title, "high", stage, spec, "--repro-command", "run it",
                        "--repro-output", "it broke")

    def call(self, **args):
        said, _error = catalog.call("specs_repair_set", {"spec": "2", **args}, self.path)
        return said

    def test_two_ids_of_no_review_are_both_taken(self):
        first, second = self.named("a defect"), self.named("another fault elsewhere")
        said = self.call(open=[first, second])
        self.assertEqual((True, sorted([first, second])), (said.get("ok"), sorted(said["repair"]["findings"])),
                         said)

    def test_the_ids_of_two_reviews_are_refused_as_mixed(self):
        first = self.named("a defect", "review", "1")
        second = self.named("another fault elsewhere", "review", "2")
        self.assertEqual("sp-repair-mixed", self.call(open=[first, second]).get("code"))

    def test_one_id_is_taken(self):
        only = self.named("a defect")
        self.assertEqual([only], self.call(open=[only])["repair"]["findings"])

    def test_an_empty_list_writes_the_list_again(self):
        only = self.named("a defect")
        self.call(open=[only])
        said = self.call(open=[])
        self.assertEqual((True, [only]), (said.get("ok"), said["repair"]["findings"]), said)

    def test_the_cli_list_after_one_flag_takes_both(self):
        first, second = self.named("a defect"), self.named("another fault elsewhere")
        said = self.ok("repair-set", "2", "--open", first, second)
        self.assertEqual(sorted([first, second]), sorted(said["repair"]["findings"]))


if __name__ == "__main__":
    unittest.main()
