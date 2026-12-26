"""`cq specs migrate --to git` over each old store: nothing is lost, and the old items stay as they
were. The real `cq` runs with a fake `gh` and a fake `az` on PATH."""
import unittest

from _legacy_store import DOCS, AzureStore, GitHubStore


class Move:
    """The move of `DOCS`, the same for both old stores."""

    def setUp(self):
        super().setUp()
        self.change(self.others)
        self.hold(DOCS)
        self.before = self.tracker()

    def tearDown(self):
        self.assertEqual([], self.writes(), "the old store was written to")

    def test_every_document_arrives_byte_for_byte(self):
        code, report = self.migrate("--write")
        self.assertEqual((0, True), (code, report["ok"]), report)
        self.assertEqual((4, 3, 1), (report["count"], report["open"], report["closed"]))
        self.assertEqual(DOCS, self.branch_docs())
        self.assertEqual(self.before, self.tracker())

    def test_the_dry_run_writes_nothing_on_either_side(self):
        code, report = self.migrate()
        self.assertEqual((0, True, sorted(DOCS)), (code, report["dryRun"], sorted(report["ids"])), report)
        self.assertEqual([], self.commits())
        self.assertEqual(self.before, self.tracker())


class FromGitHub(Move, GitHubStore):
    def test_a_lost_continuation_comment_stops_the_move(self):
        self.change(lambda state: state["comments"]["13"].pop())
        code, refusal = self.migrate("--write")
        self.assertEqual((2, "sp-gh-parts-missing"), (code, refusal["code"]), refusal)
        self.assertEqual([], self.commits())


class FromAzure(Move, AzureStore):
    def test_a_description_that_lost_its_last_newline_gets_it_back(self):
        def strip(state):
            fields = state["items"]["12"]["fields"]
            fields["System.Description"] = fields["System.Description"].rstrip("\n")
        self.change(strip)
        code, report = self.migrate("--write")
        self.assertEqual(0, code, report)
        self.assertEqual(DOCS, self.branch_docs())


if __name__ == "__main__":
    unittest.main()
