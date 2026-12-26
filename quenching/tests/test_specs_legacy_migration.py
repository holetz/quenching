"""`cq specs migrate --to git` over each old store: nothing is lost, and the old items stay as they
were. The real `cq` runs with a fake `gh` and a fake `az` on PATH."""
import json
import os
import unittest

from _legacy_store import DOCS, AzureStore, GitHubStore
from quenching.specs.legacy.azure import AzureReader
from quenching.specs.legacy.github import GitHubReader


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


    # -- a run that stops, and the run after it --------------------------------------- #
    def moved(self, *flags):
        code, report = self.migrate("--write", *flags)
        self.assertEqual((0, True), (code, report["ok"]), report)
        return report

    def in_use(self):
        return self.cq("specs", "tracker-store")[0]

    def on_the_branch(self, edit):
        """Rewrite the store branch as another clone would: `edit(folder)` over a checkout."""
        folder = self.base / f"other-{len(list(self.base.iterdir()))}"
        self.git("clone", "-q", "-b", "quenching", str(self.bare), str(folder), cwd=self.base)
        edit(folder)
        self.git("add", "-A", cwd=folder)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-qm", "edit",
                 cwd=folder)
        self.git("push", "-q", "origin", "quenching", cwd=folder)

    def edit_on_the_branch(self, number, text):
        self.on_the_branch(lambda folder: (folder / "specs" / f"{number}.md").write_text(
            text, encoding="utf-8"))

    def test_the_file_names_the_git_store_last_and_nothing_else_in_it_changes(self):
        text = json.dumps({"specs": {**self.SPECS, "note": "\"backend\": \"x\""}, "hooks": {},
                           "backend": self.BACKEND}, indent=4)
        self.config.write_bytes(text.replace("\n", "\r\n").encode())
        self.assertEqual(1, self.in_use())
        report = self.moved()
        self.assertTrue(report["configChange"]["applied"])
        self.assertEqual(text.replace(f'"backend": "{self.BACKEND}"', '"backend": "git"')
                         .replace("\n", "\r\n").encode(), self.config.read_bytes())
        self.assertEqual(0, self.in_use())
        code, refusal = self.migrate("--write")
        self.assertEqual((2, "sp-migrate-already-git"), (code, refusal["code"]))
        self.assertIn("--from", refusal["message"])

    def test_a_key_nobody_declared_stays_so_and_the_record_answers(self):
        self.configure({"specs": self.SPECS})
        before = self.config.read_bytes()
        self.assertFalse(self.moved()["configChange"]["applied"])
        self.assertEqual((before, 0), (self.config.read_bytes(), self.in_use()))

    def test_a_stop_before_the_push_leaves_nothing_and_the_rerun_moves_all(self):
        self.assertLess(self.migrate("--write", LEGACY_STOP="before-push")[0], 0)
        self.assertEqual(([], 1), (self.commits(), self.in_use()))
        self.moved()
        self.assertEqual((DOCS, 0), (self.branch_docs(), self.in_use()))

    def test_a_stop_after_the_push_leaves_only_the_key_to_the_rerun(self):
        self.assertLess(self.migrate("--write", LEGACY_STOP="after-push")[0], 0)
        landed = self.commits()
        self.assertEqual((1, 1, DOCS), (len(landed), self.in_use(), self.branch_docs()))
        self.assertEqual([], self.moved()["written"])
        self.assertEqual((landed, 0), (self.commits(), self.in_use()))

    def test_a_refused_push_leaves_both_stores_and_the_key_as_they_were(self):
        hook = self.bare / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        key = self.config.read_bytes()
        code, refusal = self.migrate("--write")
        self.assertEqual((2, "sp-git-push-failed"), (code, refusal["code"]), refusal)
        self.assertEqual(([], key, 1), (self.commits(), self.config.read_bytes(), self.in_use()))
        self.assertEqual(b"", self.git("for-each-ref", "refs/quenching"))
        hook.unlink()
        self.moved()
        self.assertEqual(DOCS, self.branch_docs())

    @unittest.skipIf(getattr(os, "geteuid", lambda: 1)() == 0, "root writes anywhere")
    def test_a_file_that_cannot_be_written_is_said_and_the_rerun_finishes(self):
        self.config.parent.chmod(0o555)
        self.addCleanup(self.config.parent.chmod, 0o755)
        code, report = self.migrate("--write")
        self.assertEqual((1, "sp-migrate-config-not-set", False),
                         (code, report["code"], report["ok"]), report)
        self.assertIn('"backend": "git"', report["message"])
        self.assertEqual((DOCS, 1), (self.branch_docs(), self.in_use()))
        self.config.parent.chmod(0o755)
        self.moved()
        self.assertEqual(0, self.in_use())

    def test_a_spec_edited_on_the_branch_after_the_move_keeps_that_text(self):
        self.moved()
        edited = DOCS[12][1] + "\n## Notes\n\nmore\n"
        self.edit_on_the_branch(12, edited)
        report = self.moved("--from", self.BACKEND)
        self.assertEqual(([12], []), (report["keptOnBranch"], report["written"]))
        self.assertEqual({**DOCS, 12: ("plans", edited)}, self.branch_docs())

    def test_a_spec_edited_in_the_tracker_after_the_move_is_refused_by_name(self):
        self.moved()
        later = {11: (DOCS[11][0], DOCS[11][1] + "\nlater\n")}
        self.hold(later)
        code, refusal = self.migrate("--write", "--from", self.BACKEND)
        self.assertEqual((2, "sp-git-id-taken", [11]), (
            code, refusal["code"], [p["id"] for p in refusal["problems"]]), refusal)
        self.assertEqual(DOCS, self.branch_docs())

    def test_a_document_the_record_does_not_know_is_refused(self):
        self.moved()
        self.on_the_branch(lambda folder: (folder / ".migration.json").unlink())
        self.edit_on_the_branch(12, DOCS[12][1] + "\nedited\n")
        code, refusal = self.migrate("--write", "--from", self.BACKEND)
        self.assertEqual((2, "sp-git-id-taken"), (code, refusal["code"]), refusal)

    def test_a_spec_captured_late_by_an_older_version_is_brought_too(self):
        self.moved()
        late = {15: ("plans", DOCS[12][1].replace("Two", "Late"))}
        self.hold(late)
        only = DOCS[12][1].replace("Two", "Only here")
        self.edit_on_the_branch(40, only)
        report = self.moved("--from", self.BACKEND)
        self.assertEqual((["specs/15.md"], [40]), (report["written"], report["onlyOnBranch"]))
        self.assertEqual({**DOCS, **late, 40: ("plans", only)}, self.branch_docs())
        self.assertEqual({str(n) for n in (*DOCS, 15)},
                         set(json.loads(self.stored(".migration.json"))["specs"]))

    def test_the_record_names_the_tracker_and_the_card_is_off(self):
        report = self.moved()
        record = json.loads(self.stored(".migration.json"))
        self.assertEqual((self.BACKEND, self.PLACE), (record["provider"], record["source"]))
        self.assertEqual({"provider": "none"},
                         json.loads(self.stored("quenching.json"))["specs"]["card"])
        self.assertIn(f'"provider": "{self.BACKEND}"', report["configChange"]["cards"])


class FromGitHub(Move, GitHubStore):
    PLACE = "org/repo"

    def test_a_lost_continuation_comment_stops_the_move(self):
        self.change(lambda state: state["comments"]["13"].pop())
        code, refusal = self.migrate("--write")
        self.assertEqual((2, "sp-gh-parts-missing"), (code, refusal["code"]), refusal)
        self.assertEqual([], self.commits())


class FromAzure(Move, AzureStore):
    PLACE = "https://dev.azure.com/example/Proj"

    def test_a_description_that_lost_its_last_newline_gets_it_back(self):
        def strip(state):
            fields = state["items"]["12"]["fields"]
            fields["System.Description"] = fields["System.Description"].rstrip("\n")
        self.change(strip)
        code, report = self.migrate("--write")
        self.assertEqual(0, code, report)
        self.assertEqual(DOCS, self.branch_docs())


class Readers(unittest.TestCase):
    def test_a_reader_offers_reads_and_nothing_else(self):
        for reader in (GitHubReader, AzureReader):
            with self.subTest(reader.__name__):
                self.assertEqual((object,), reader.__bases__)
                self.assertEqual(["list_specs", "marked_ids", "name", "read_spec"],
                                 [n for n in dir(reader) if not n.startswith("_")])


if __name__ == "__main__":
    unittest.main()
