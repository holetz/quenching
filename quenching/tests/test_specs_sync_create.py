"""`cq specs new --subject` on Azure Boards, with and without the sync cache: the item is born with
the parent its subject declares, and only that item."""
import contextlib
import io
import os
import unittest
from unittest import mock

from _azure_case import AzureCase
from quenching.specs import backends
from quenching.specs.commands import cli

PROBLEM = "## Problem\n\nUm texto.\n"


class SubjectParent(AzureCase):
    SPECS = {"subjects": {
        "x": {"name": "X", "description": "com pai", "parent": 77},
        "loose": {"name": "Loose", "description": "sem pai"}}}

    def parents(self) -> dict:
        return {number: (item["fields"].get("System.Parent"), len(item["relations"]))
                for number, item in self.read_board()["items"].items()}

    @contextlib.contextmanager
    def mode(self, sync):
        with self.subTest(sync=sync), mock.patch.dict(
                os.environ, {"QUENCHING_SPECS_SYNC": sync,
                             "XDG_CACHE_HOME": str(self.tmp / f"cache{sync}")}):
            self.board()
            yield

    def test_the_item_is_born_with_the_parent_of_its_subject(self):
        for sync in ("", "1"):
            with self.mode(sync):
                code, done = self.specs("new", "Alpha", "--subject", "x", stdin=PROBLEM)
                self.assertEqual(0, code, done)
                self.assertEqual({"101": (77, 1)}, self.parents())

    def test_the_parent_does_not_reach_the_next_write_of_the_same_process(self):
        """A server keeps the backend between commands, as one shared `_BACKEND_CACHE` does."""
        for sync in ("", "1"):
            with self.mode(sync), mock.patch.dict(backends._BACKEND_CACHE, clear=True):
                for argv in (("new", "Loose", "--subject", "loose"),
                             ("new", "Alpha", "--subject", "x"),
                             ("new", "Later", "--subject", "loose"),
                             ("tags", "101", "outra")):
                    backends.reset_listing_cache()
                    with mock.patch("sys.stdin", io.StringIO(PROBLEM)), \
                            contextlib.redirect_stdout(io.StringIO()) as out, \
                            contextlib.redirect_stderr(io.StringIO()):
                        code = cli.main(["--root", str(self.repo), *argv, "--json"])
                    self.assertEqual(0, code, out.getvalue())
                self.assertIn("outra", self.item(101)["fields"]["System.Tags"])
                self.assertEqual({"101": (None, 0), "102": (77, 1), "103": (None, 0)},
                                 self.parents())


if __name__ == "__main__":
    unittest.main()
