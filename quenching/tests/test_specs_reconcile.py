"""Post-merge close reuses promote's gates and is idempotent across backend moves."""
import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from unittest.mock import patch

import _paths  # noqa: F401
from quenching.common.frontmatter import parse_frontmatter
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic, promote, reconcile
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.output import Emitter
from test_specs_git_backend import GitStoreFixture, _sh
from test_specs_promote_gate import _document


class Reconcile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.git("init", "--initial-branch=main")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "--allow-empty", "-m", "Base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-b", "plan/1-x")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "--allow-empty", "-m", "Work")
        self.work_tip = self.git("rev-parse", "HEAD")
        self.backend = MemoryBackend()
        for module in (reconcile, promote):
            p = patch.object(module, "open_backend", return_value=(self.backend, {}))
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(epic, "_pr_view", return_value=None)
        self.pr_view = p.start()
        self.addCleanup(p.stop)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True,
                              text=True, check=True, timeout=30).stdout.strip()

    def spec(self, *, merged=True, work="plan/1-x", outcome="Delivered the work.",
             tasks="- [x] 1.1 Done\n", discovery="none — fixture"):
        text = _document(tasks, outcome).replace(
            "date: 2026-08-11\n",
            f"date: 2026-08-11\nbranch:\n  base: main\n  work: {work}\n", 1).replace(
                "## Discoveries\n\n- none — fixture", f"## Discoveries\n\n- {discovery}", 1)
        self.backend.create_spec("plans", text)
        if merged:
            self.git("update-ref", "refs/remotes/origin/main", self.work_tip)
        return max(self.backend.docs)

    def run_reconcile(self, *, write=False, as_json=True, remote="origin"):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = reconcile.cmd_reconcile(
                argparse.Namespace(json=as_json, write=write, remote=remote),
                self.root, Emitter())
        self.assertEqual(code, 0, buf.getvalue())
        return json.loads(buf.getvalue()) if as_json else buf.getvalue()

    def test_dry_run_leaves_the_merged_spec_in_plans(self):
        spec_id = self.spec()
        payload = self.run_reconcile()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["specs"][0]["id"], spec_id)
        self.assertEqual(payload["specs"][0]["action"], "would-archive")
        self.assertEqual(self.backend.docs[spec_id][0], "plans")
        self.pr_view.assert_not_called()

    def test_write_archives_as_done_and_a_second_run_is_empty(self):
        spec_id = self.spec()
        self.assertEqual(self.run_reconcile(write=True)["specs"][0]["action"], "archived")
        phase, text = self.backend.docs[spec_id]
        self.assertEqual(phase, "archive")
        self.assertEqual(parse_frontmatter(text)["outcome"], "done")
        self.assertEqual(self.run_reconcile(write=True)["specs"], [])

    def test_missing_outcome_needs_a_human_even_with_write(self):
        for outcome in ("", "<!-- fill this in -->"):
            with self.subTest(outcome=outcome):
                spec_id = self.spec(outcome=outcome)
                row = next(r for r in self.run_reconcile(write=True)["specs"]
                           if r["id"] == spec_id)
                self.assertEqual(row["action"], "needs-human")
                self.assertEqual(row["why"], "merged but ## Outcome is not written")
                self.assertEqual(self.backend.docs[spec_id][0], "plans")

    def test_a_merged_spec_with_an_open_block_needs_a_human(self):
        spec_id = self.spec(discovery="blocked: a person decides")
        for write in (False, True):
            row, = self.run_reconcile(write=write)["specs"]
            self.assertEqual("needs-human", row["action"], row)
            self.assertIn("a person decides", row["why"])
            self.assertIn("unblocked:", row["why"])
        self.assertEqual("plans", self.backend.read_specs([spec_id])[str(spec_id)]["phase"])

    def test_unmerged_and_non_isolated_specs_are_not_listed(self):
        self.spec(merged=False)
        self.spec(merged=False, work="main")
        self.assertEqual(self.run_reconcile(write=True)["specs"], [])

    def test_open_tasks_use_the_promote_refusal(self):
        spec_id = self.spec(tasks="- [ ] 1.1 Still open\n")
        row = self.run_reconcile(write=True)["specs"][0]
        self.assertEqual(row["action"], "needs-human")
        self.assertIn("1 of 1 tasks still open", row["why"])
        self.assertEqual(self.backend.docs[spec_id][0], "plans")

    def test_a_malformed_task_needs_a_human_and_is_not_archived(self):
        for line in ("* [ ] 1.2 Pending", "- [] 1.2 Pending", "-[ ] 1.2 Pending"):
            with self.subTest(line):
                spec_id = self.spec(tasks=f"- [x] 1.1 Done\n{line}\n")
                row = next(r for r in self.run_reconcile(write=True)["specs"]
                           if r["id"] == spec_id)
                self.assertEqual(row["action"], "needs-human")
                self.assertIn(line, row["why"])
                self.assertIn("replace the list marker", row["why"])
                self.assertEqual(self.backend.docs[spec_id][0], "plans")

    def test_fetch_happens_once_and_evidence_reuses_it(self):
        self.spec()
        self.spec()
        with patch.object(reconcile.subprocess, "run", side_effect=OSError) as fetch, \
                patch.object(promote, "merge_evidence", return_value=(True, "fixture")) as evidence:
            payload = self.run_reconcile(remote="upstream")
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["remote"], "upstream")
        # The claim read goes through git too; only the fetch is counted here.
        fetches = [c for c in fetch.call_args_list if c.args[0][:2] == ["git", "fetch"]]
        self.assertEqual(1, len(fetches))
        self.assertEqual(unittest.mock.call(["git", "fetch", "--quiet", "upstream"],
                                            cwd=self.root, capture_output=True, text=True,
                                            encoding="utf-8", errors="replace", timeout=30),
                         fetches[0])
        # Each spec twice: the merged ones are told apart, then `promote`'s gate judges each.
        self.assertEqual(evidence.call_count, 4)
        for call in evidence.call_args_list:
            self.assertEqual(call.args[2], "upstream")
            self.assertEqual(call.kwargs, {"fetch": False})

    def test_human_output_explains_a_missing_outcome(self):
        self.spec(outcome="")
        human = self.run_reconcile(as_json=False)
        self.assertIn("reconcile — 1 merged spec(s) not archived", human)
        self.assertIn("needs-human", human)
        self.assertIn("merged but ## Outcome is not written", human)


class ReconcileReleasesTheSlot(Reconcile):
    def test_an_archived_spec_gives_its_slot_back(self):
        from quenching.git import slots

        self.git("checkout", "-q", "main")
        slot = os.path.join(os.path.dirname(self.root),
                            os.path.basename(self.root) + "-slot-1")
        self.addCleanup(shutil.rmtree, slot, True)
        self.git("worktree", "add", "-q", "--lock", "--reason", "quenching: 1 · s · h · d",
                 slot, "plan/1-x")
        self.spec()
        row = self.run_reconcile(write=True)["specs"][0]
        self.assertEqual(row["action"], "archived")
        self.assertTrue(row["slot"]["released"], row)
        state = slots.survey(self.root)["slots"][0]
        self.assertEqual(state["state"], "free")
        self.assertIsNone(state["branch"])

    def test_a_slot_the_archive_loop_released_is_not_released_twice(self):
        slot = self.slot()
        self.spec()
        payload = self.run_reconcile(write=True)
        self.assertTrue(payload["specs"][0]["slot"]["released"], payload)
        self.assertEqual([], payload["slots"]["released"], slot)

    def test_a_slot_that_stays_held_says_why(self):
        slot = self.slot()
        self.spec()
        with open(os.path.join(slot, "half-written.txt"), "w") as fh:
            fh.write("x")
        row = self.run_reconcile(write=True)["specs"][0]
        self.assertFalse(row["slot"]["released"], row)
        self.assertIn("uncommitted changes", row["slot"]["message"])

    def test_a_slot_another_spec_holds_is_left_and_named_in_the_human_report(self):
        slot = self.slot()
        self.git("worktree", "unlock", slot)
        self.git("worktree", "lock", "--reason", "quenching: 99 · s · h · d", slot)
        self.spec()
        human = self.run_reconcile(write=True, as_json=False)
        self.assertIn("slot not released:", human)
        self.assertIn("spec 99", human)

    def slot(self):
        self.git("checkout", "-q", "main")
        slot = os.path.join(os.path.dirname(self.root),
                            os.path.basename(self.root) + "-slot-1")
        self.addCleanup(shutil.rmtree, slot, True)
        self.git("worktree", "add", "-q", "--lock", "--reason", "quenching: 1 · s · h · d",
                 slot, "plan/1-x")
        return slot

    def archived(self, *, merged=True):
        spec_id = self.spec(merged=merged)
        self.backend.move_spec({"id": spec_id}, "archive")
        return spec_id

    def test_a_spec_archived_before_the_run_gives_its_slot_back(self):
        from quenching.git import slots

        slot = self.slot()
        spec_id = self.archived()
        payload = self.run_reconcile(write=True)
        self.assertEqual([], payload["specs"])
        row = payload["slots"]["released"][0]
        self.assertEqual(("released", str(spec_id), []),
                         (row["action"], row["spec"], row["blockers"]), row)
        self.assertEqual(os.path.realpath(slot), os.path.realpath(row["path"]))
        self.assertEqual("free", slots.survey(self.root)["slots"][0]["state"])

    def test_without_write_the_archived_holder_slot_stays_held(self):
        from quenching.git import slots

        self.slot()
        self.archived()
        row = self.run_reconcile()["slots"]["released"][0]
        self.assertEqual("would-release", row["action"])
        self.assertEqual("held", slots.survey(self.root)["slots"][0]["state"])

    def test_an_unmerged_archived_holder_keeps_its_slot(self):
        from quenching.git import slots

        self.slot()
        self.archived(merged=False)
        slots_out = self.run_reconcile(write=True)["slots"]
        self.assertEqual([], slots_out["released"])
        row = slots_out["kept"][0]
        self.assertEqual("kept", row["action"])
        self.assertIn("unmerged-head", row["blockers"])
        self.assertEqual("held", slots.survey(self.root)["slots"][0]["state"])

    def test_a_spec_built_outside_a_slot_releases_nothing(self):
        self.spec()
        self.assertIsNone(self.run_reconcile(write=True)["specs"][0]["slot"])


class ReconcileDeletesTerminalClaims(Reconcile):
    """A lease of a terminal spec is deleted by compare-and-swap; an open spec keeps its lease."""

    def lease(self, spec_id):
        from quenching.specs import claims
        store = claims.Store(self.root)
        lease = claims.new_lease(str(spec_id), "m:s", None, 45, claims.now())
        self.assertTrue(store.swap(str(spec_id), store.make(lease), None))
        return store

    def test_a_terminal_lease_is_released_with_write_and_listed_without(self):
        spec_id = self.spec()
        store = self.lease(spec_id)
        self.backend.move_spec({"id": spec_id}, "archive")
        dry = self.run_reconcile()["claims"]
        self.assertEqual([{"spec": str(spec_id), "action": "would-release", "why": ""}],
                         dry["released"])
        self.assertIn(str(spec_id), store.heads())
        got = self.run_reconcile(write=True)["claims"]
        self.assertEqual("released", got["released"][0]["action"])
        self.assertEqual({}, store.heads())

    def test_the_spec_archived_in_the_same_run_has_its_lease_released(self):
        spec_id = self.spec()
        store = self.lease(spec_id)
        payload = self.run_reconcile(write=True)
        self.assertEqual("archived", payload["specs"][0]["action"])
        self.assertEqual("released", payload["claims"]["released"][0]["action"])
        self.assertEqual({}, store.heads())

    def test_an_open_spec_keeps_its_lease(self):
        spec_id = self.spec(merged=False)
        store = self.lease(spec_id)
        self.assertEqual([], self.run_reconcile(write=True)["claims"]["released"])
        self.assertIn(str(spec_id), store.heads())

    def test_a_lease_that_moved_since_the_read_is_kept(self):
        from quenching.specs import claims
        spec_id = self.spec()
        self.lease(spec_id)
        self.backend.move_spec({"id": spec_id}, "archive")
        with patch.object(claims.Store, "swap", return_value=False):
            row = self.run_reconcile(write=True)["claims"]["released"][0]
        self.assertEqual(("kept", "the lease moved since it was read"), (row["action"], row["why"]))

    def test_git_that_cannot_answer_never_fails_the_reconcile(self):
        from quenching.specs import claims
        self.spec()
        with patch.object(claims.Store, "heads", side_effect=claims.ClaimError("no git")):
            payload = self.run_reconcile(write=True)
        self.assertEqual({"available": False, "released": []}, payload["claims"])
        self.assertEqual("archived", payload["specs"][0]["action"])

    def test_write_never_moves_the_checkout_it_runs_from(self):
        """Spec 2623: `reconcile --write` from the base checkout archives and releases the slot,
        and leaves that checkout's HEAD, branch and reflog exactly as they were — no switch,
        reset, checkout or fast-forward ever lands on the base."""
        self.git("checkout", "-q", "main")
        slot = os.path.join(os.path.dirname(self.root),
                            os.path.basename(self.root) + "-slot-1")
        self.addCleanup(shutil.rmtree, slot, True)
        self.git("worktree", "add", "-q", "--lock", "--reason", "quenching: 1 · s · h · d",
                 slot, "plan/1-x")
        self.spec()

        def snapshot():
            return (self.git("rev-parse", "HEAD"), self.git("symbolic-ref", "HEAD"),
                    self.git("reflog", "show", "--format=%H %gs", "HEAD"),
                    self.git("status", "--porcelain"))

        before = snapshot()
        for write in (False, True, True):
            self.run_reconcile(write=write)
            self.assertEqual(before, snapshot())


class DryRunAnswersAsWrite(Reconcile):
    """The dry run's rows are `--write`'s, apart from the action's name (spec 2933)."""

    OPEN = "- [ ] 1.1 Still open\n"

    def both(self):
        docs = dict(self.backend.docs)
        dry = self.run_reconcile()
        self.assertEqual(docs, self.backend.docs)
        wet = self.run_reconcile(write=True)
        names = {"would-archive": "archived", "would-release": "released"}

        def rows(payload, key):
            got = payload["specs"] if key == "specs" else payload["claims"]["released"]
            return [{**{k: v for k, v in row.items() if k != "slot"},
                     "action": names.get(row["action"], row["action"])} for row in got]

        for key in ("specs", "claims"):
            self.assertEqual(rows(wet, key), rows(dry, key))
        self.assertNotIn("archived", {row["action"] for row in dry["specs"]})
        return [row["action"] for row in dry["specs"]]

    def lease(self, spec_id):
        from quenching.specs import claims
        store = claims.Store(self.root)
        lease = claims.new_lease(str(spec_id), "other:session", None, 45, claims.now())
        self.assertTrue(store.swap(str(spec_id), store.make(lease), None))

    def test_every_single_spec_case(self):
        cases = (
            ("all met", {}, "would-archive"),
            ("open task", {"tasks": self.OPEN}, "needs-human"),
            ("blocked task", {"tasks": "- [!] 1.1 Stopped — blocked: upstream\n"}, "needs-human"),
            ("no Outcome", {"outcome": ""}, "needs-human"),
            ("open block", {"discovery": "blocked: a person decides"}, "needs-human"),
            ("descoped and dropped", {"tasks": "- [x] 1.1 Gone — descoped: not needed\n"
                                               "- [x] 1.2 Root (dropped → 1.3)\n"
                                               "- [x] 1.3 Done\n"}, "would-archive"),
            ("malformed task", {"tasks": "- [x] 1.1 Done\n* [ ] 1.2 Pending\n"}, "needs-human"),
            ("contradicted merge record", {"merged": False, "record": "merge:\n  strategy: squash\n"
                                           "  subject: Never landed\n"}, "needs-human"),
        )
        for label, spec, expected in cases:
            with self.subTest(label):
                self.backend.docs.clear()
                self.git("update-ref", "refs/remotes/origin/main", "main")
                record = spec.pop("record", None)
                spec_id = self.spec(**spec)
                if record:
                    self.record(spec_id, record)
                self.lease(spec_id)
                self.assertEqual([expected], self.both())

    def record(self, spec_id, lines):
        phase, text = self.backend.docs[spec_id]
        self.backend.docs[spec_id] = (phase, text.replace("date: 2026-08-11\n",
                                                          "date: 2026-08-11\n" + lines, 1))

    def test_a_merged_pr_lacking_commits_of_the_work(self):
        head = self.work_tip
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                 "commit", "--allow-empty", "-m", "After the PR")
        for tasks in ("- [x] 1.1 Done\n", self.OPEN):
            with self.subTest(tasks):
                self.backend.docs.clear()
                spec_id = self.spec(merged=False, tasks=tasks)
                self.record(spec_id, "pr:\n  number: 7\n")
                self.pr_view.return_value = ("MERGED", "plan/1-x", head)
                self.lease(spec_id)
                self.assertEqual(["needs-human"], self.both())

    def composite(self, *members):
        lines = "".join(f"- [ ] 2.{n} Member — spec: {sid}\n" for n, sid in enumerate(members, 1))
        return self.spec(tasks=lines)

    def test_an_epic_with_an_open_member(self):
        member = self.spec(tasks=self.OPEN)
        self.composite(member)
        self.assertEqual(["needs-human", "needs-human"], self.both())

    def test_an_epic_whose_member_the_same_run_archives(self):
        member = self.spec()
        epic_id = self.composite(member)
        self.lease(epic_id)
        self.assertEqual(["would-archive", "would-archive"], self.both())

    def test_an_epic_listed_before_its_member_waits_in_both(self):
        epic_id = self.composite(2)     # the member is created after it, so it is judged later
        self.assertEqual(epic_id + 1, self.spec())
        self.assertEqual(["needs-human", "would-archive"], self.both())


class DryRunWritesNothing(GitStoreFixture):
    """On the git store: same store branch, pending refs and slots before and after."""

    def test_refs_and_slots_are_untouched(self):
        root = self.clone("work")
        _sh(root, "symbolic-ref", "HEAD", "refs/heads/main")
        _sh(root, "commit", "--quiet", "--allow-empty", "-m", "Base")
        _sh(root, "push", "--quiet", "origin", "HEAD:main")
        _sh(root, "checkout", "--quiet", "-b", "plan/1-x")
        _sh(root, "commit", "--quiet", "--allow-empty", "-m", "Work")
        _sh(root, "push", "--quiet", "origin", "plan/1-x:main")
        _sh(root, "checkout", "--quiet", "main")
        slot = os.path.join(self.tmp, "work-slot-1")
        _sh(root, "worktree", "add", "--quiet", "--lock", "--reason", "quenching: 1 · s · h · d",
            slot, "plan/1-x")
        backend = GitBackend(root)
        backend.create_spec("plans", _document("- [x] 1.1 Done\n", "Delivered.").replace(
            "date: 2026-08-11\n", "date: 2026-08-11\nbranch:\n  base: main\n  work: plan/1-x\n"))
        patcher = patch.object(reconcile, "open_backend", return_value=(backend, {}))
        patcher.start()
        self.addCleanup(patcher.stop)

        def snapshot():
            refs = [_sh(at, "for-each-ref", "--format=%(refname) %(objectname)",
                        "refs/heads", "refs/quenching") for at in (root, self.remote)]
            return refs, _sh(root, "worktree", "list", "--porcelain")

        def run(write):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                reconcile.cmd_reconcile(
                    argparse.Namespace(json=True, write=write, remote="origin"), root, Emitter())
            return json.loads(buf.getvalue())["specs"]

        before = snapshot()
        dry = run(False)
        self.assertEqual(before, snapshot())
        self.assertEqual(["would-archive"], [row["action"] for row in dry])
        self.assertEqual(["archived"], [row["action"] for row in run(True)])
        self.assertNotEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
