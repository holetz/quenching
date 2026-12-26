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

    # -- a clone that already holds an unsent write (spec 3135) ------------------------ #
    MINE = "---\ntitle: Mine\ndate: 2026-01-02\n---\n\n# Mine\n\n## Problem\n\nWhy.\n"

    def pending_write(self, number=20, stop=None):
        """A repository where the branch has only spec `number`, this clone holds an unsent line
        over it, and `stop` says how a push of that line ended with no answer."""
        if self.commits():
            self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)
            self.git("update-ref", "-d", "refs/remotes/origin/quenching")
        tracker = json.dumps({"backend": self.BACKEND, "specs": self.SPECS}).encode()
        seed = self.base / f"seed-{len(list(self.base.iterdir()))}"
        (seed / "specs").mkdir(parents=True)
        self.git("init", "-q", "-b", "quenching", cwd=seed)
        (seed / "specs" / f"{number}.md").write_text(self.MINE, encoding="utf-8")
        self.git("add", "-A", cwd=seed)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-qm", "seed", cwd=seed)
        self.git("push", "-q", str(self.bare), "quenching", cwd=seed)
        self.configure({"backend": "git"})
        code, said = self.cq("specs", "discover", str(number), "decision: unsent")
        self.assertEqual(0, code, said)
        self.assertTrue(self.pending())
        if stop:
            self.assertLess(self.cq("specs", "push", LEGACY_STOP=stop)[0], 0)
            self.assertTrue(self.marks())
        self.config.write_bytes(tracker)
        return tracker

    def pending(self):
        return self.git("for-each-ref", "--format=%(objectname)", "refs/quenching").decode().split()

    def marks(self):
        return [path for commit in self.pending() for path in self.git(
            "ls-tree", "-r", "--name-only", commit, "specs/.sent/").decode().split()]

    def all_arrived(self):
        """Every spec of the tracker and the unsent write are on the remote, and no note of a push."""
        docs = self.branch_docs()
        self.assertIn("unsent", docs.pop(20)[1])
        self.assertEqual(DOCS, docs)
        listing = self.git("ls-tree", "-r", "--name-only", "quenching", cwd=self.bare).decode()
        self.assertNotIn(".sent", listing)
        record = self.stored(".migration.json").decode()
        self.assertEqual({str(i) for i in DOCS}, set(json.loads(record)["specs"]))
        rows = [json.loads(row)["id"] for path in listing.split() if path.startswith("specs/events/")
                for row in self.stored(path).decode().splitlines()]
        self.assertEqual(len(set(rows)), len(rows), "an event was sent twice")
        self.assertEqual([], self.pending())

    def test_a_write_waiting_in_the_clone_goes_with_the_move(self):
        for stop in (None, "before-push", "after-push"):
            with self.subTest(stop=stop):
                self.pending_write(stop=stop)
                held = self.pending()
                code, dry = self.migrate()
                self.assertEqual((0, held), (code, self.pending()), dry)
                self.assertNotIn(".sent", json.dumps(dry))
                self.assertNotIn(".sent", json.dumps(self.moved()))
                self.all_arrived()
                self.assertEqual(0, self.in_use())

    def test_a_move_with_no_answer_keeps_the_waiting_write_too(self):
        for stop in ("before-push", "after-push"):
            with self.subTest(stop=stop):
                tracker = self.pending_write()
                self.assertLess(self.migrate("--write", LEGACY_STOP=stop)[0], 0)
                self.assertTrue(self.marks())
                self.assertEqual(tracker, self.config.read_bytes())
                self.assertNotIn(".sent", json.dumps(self.moved()))
                self.all_arrived()

    def test_a_waiting_write_another_clone_disputes_stops_the_move_and_stays(self):
        tracker = self.pending_write()
        self.edit_on_the_branch(20, self.MINE + "\n## Discoveries\n\n- theirs\n")
        there = self.commits()
        code, refusal = self.migrate("--write")
        self.assertEqual((2, "sp-git-stale-write"), (code, refusal["code"]), refusal)
        self.assertEqual((there, tracker), (self.commits(), self.config.read_bytes()))
        self.assertIn(b"unsent", self.git("cat-file", "blob", f"{self.pending()[0]}:specs/20.md"))

    def test_a_waiting_write_under_the_id_of_an_old_spec_is_refused_and_stays(self):
        tracker = self.pending_write(12)
        there, held = self.commits(), self.pending()
        code, refusal = self.migrate("--write")
        self.assertEqual((2, "sp-git-id-taken"), (code, refusal["code"]), refusal)
        self.assertEqual((there, held, tracker),
                         (self.commits(), self.pending(), self.config.read_bytes()))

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
                self.assertEqual(["list_specs", "name", "read_spec", "unchecked"],
                                 [n for n in dir(reader) if not n.startswith("_")])


if __name__ == "__main__":
    unittest.main()
