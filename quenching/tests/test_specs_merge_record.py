"""A `merge` record proves the merge only while the git does not contradict it (spec 2535).

Real repositories with a bare origin on disk: the four strategies, merged and not merged, with and
without the work ref, through `promote` and `reconcile`."""
import argparse
import contextlib
import io
import itertools
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401
from quenching.common.frontmatter import parse_frontmatter
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs import claims
from quenching.specs.commands import claim, epic, promote, read, reconcile
from quenching.specs.commands import next as next_module
from quenching.specs.commands.output import Emitter
from test_specs_promote_gate import _document

WORK = "plan/1-x"
SUBJECT = "plan/1-x: merge (squash)"
NONE = "none — no merge commit"
RECORDS = {"merge-commit": "plan/1-x: merge (merge-commit)", "squash": SUBJECT,
           "rebase": NONE, "fast-forward": NONE}


class MergeRecord(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.addCleanup(patch.stopall)
        self.pr_view = patch.object(epic, "_pr_view", return_value=None).start()
        self.repo()

    def repo(self, name="one"):
        """`main` at origin, `plan/1-x` with two commits of its own, and an advanced base."""
        self.root = os.path.join(self.tmp, name)
        self.origin = self.root + "-origin.git"
        subprocess.run(["git", "init", "-q", "--bare", self.origin], check=True, timeout=30)
        subprocess.run(["git", "init", "-q", "--initial-branch=main", self.root], check=True,
                       timeout=30)
        for key, value in (("user.name", "Fixture"), ("user.email", "fixture@example.test"),
                           ("commit.gpgsign", "false")):
            self.git("config", key, value)
        self.git("remote", "add", "origin", self.origin)
        self.commit("base", "Base")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-c", WORK)
        self.commit("a", "1.1 A")
        self.commit("b", "1.2 B")
        self.git("switch", "-q", "main")
        self.backend = MemoryBackend()
        for module in (reconcile, promote):
            patch.object(module, "open_backend", return_value=(self.backend, {})).start()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True,
                              encoding="utf-8", check=True, timeout=30).stdout.strip()

    def commit(self, name, subject):
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as fh:
            fh.write(f"{name}\n")
        self.git("add", name)
        self.git("commit", "-q", "-m", subject)

    def merge(self, strategy, *, subject=None, push=True):
        """Merge `plan/1-x` the way the provider does: the work ref is never rewritten."""
        if strategy != "fast-forward":
            self.commit("other", "Another spec")
        if strategy == "merge-commit":
            self.git("merge", "-q", "--no-ff", WORK, "-m", subject or RECORDS[strategy])
        elif strategy == "squash":
            self.git("merge", "-q", "--squash", WORK)
            self.git("commit", "-q", "-m", subject or SUBJECT)
        elif strategy == "rebase":
            self.git("cherry-pick", f"main..{WORK}")
        else:
            self.git("merge", "-q", "--ff-only", WORK)
        if push:
            self.git("push", "-q", "origin", "main")

    def spec(self, strategy, subject=None, *, pr=False):
        record = f"merge:\n  strategy: {strategy}\n"
        if subject:
            record += f"  subject: {json.dumps(subject, ensure_ascii=False)}\n"
        if pr:
            record += "pr:\n  number: 42\n"
        self.backend.create_spec("plans", _document("- [x] 1.1 Done\n").replace(
            "date: 2026-08-11\n",
            f"date: 2026-08-11\nbranch:\n  base: main\n  work: {WORK}\n{record}", 1))
        return max(self.backend.docs)

    def run_verb(self, verb, **args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verb(argparse.Namespace(**args), self.root, Emitter())
        return code, buf.getvalue()

    def promote(self, spec_id, force=False):
        code, out = self.run_verb(promote.cmd_promote, json=True, spec=spec_id, to="archive",
                                  outcome="done", force=force, dry_run=False)
        return code, json.loads(out)

    def reconcile(self, remote="origin"):
        code, out = self.run_verb(reconcile.cmd_reconcile, json=True, write=True, remote=remote)
        self.assertEqual(0, code, out)
        return json.loads(out)["specs"]

    def phase(self, spec_id):
        return self.backend.docs[spec_id][0]

    def assert_refused(self, spec_id):
        rows = self.reconcile()
        self.assertEqual([(spec_id, "needs-human")], [(r["id"], r["action"]) for r in rows])
        self.assertEqual("plans", self.phase(spec_id))
        code, payload = self.promote(spec_id)
        self.assertEqual((2, "sp-not-merged"), (code, payload["code"]), payload)
        self.assertEqual("plans", self.phase(spec_id))
        for text in (rows[0]["why"], payload["message"]):
            for step in ("cq specs reconcile --write", "git fetch origin main",
                         f"cq specs promote {spec_id} --to archive --outcome done --force"):
                self.assertIn(step, text)

    def assert_archives(self, spec_id):
        self.assertEqual(["archived"], [r["action"] for r in self.reconcile()])
        self.assertEqual("archive", self.phase(spec_id))

    def test_an_unmerged_branch_is_refused_under_every_strategy(self):
        for strategy, subject in RECORDS.items():
            with self.subTest(strategy=strategy):
                self.repo(f"unmerged-{strategy}")
                self.commit("other", "Another spec")
                self.git("push", "-q", "origin", "main")
                self.assert_refused(self.spec(strategy, subject))

    def test_a_merged_branch_archives_under_every_strategy(self):
        for strategy, subject in RECORDS.items():
            with self.subTest(strategy=strategy):
                self.repo(f"merged-{strategy}")
                self.merge(strategy)
                self.assert_archives(self.spec(strategy, subject))

    def test_a_local_merge_not_pushed_archives_under_every_strategy(self):
        for strategy, subject in RECORDS.items():
            with self.subTest(strategy=strategy):
                self.repo(f"local-{strategy}")
                self.merge(strategy, push=False)
                self.assert_archives(self.spec(strategy, subject))

    def test_a_deleted_work_ref_leaves_the_record_standing(self):
        for strategy, subject in RECORDS.items():
            for merged in (True, False):
                with self.subTest(strategy=strategy, merged=merged):
                    self.repo(f"deleted-{strategy}-{merged}")
                    if merged:
                        self.merge(strategy)
                    self.git("branch", "-D", WORK)
                    self.assert_archives(self.spec(strategy, subject))

    def test_the_merge_the_message_asks_for_closes_the_spec(self):
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.assert_refused(spec_id)
        self.merge("merge-commit")
        self.assert_archives(spec_id)

    def test_an_offline_clone_closes_after_the_fetch_the_message_asks_for(self):
        self.merge("merge-commit")
        self.git("reset", "-q", "--hard", "HEAD~2")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("remote", "set-url", "origin", self.origin + ".gone")
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.assert_refused(spec_id)
        self.git("remote", "set-url", "origin", self.origin)
        self.git("fetch", "-q", "origin", "main")
        self.assert_archives(spec_id)

    def test_a_squash_under_another_subject_closes_on_a_persons_word(self):
        self.merge("squash", subject="Retitled in the provider")
        spec_id = self.spec("squash", SUBJECT)
        self.assert_refused(spec_id)
        code, payload = self.promote(spec_id, force=True)
        self.assertEqual(0, code, payload)
        self.assertEqual("archive", self.phase(spec_id))

    def test_a_squash_the_provider_numbered_archives(self):
        self.merge("squash", subject=f"{SUBJECT} (#42)")
        self.assert_archives(self.spec("squash", SUBJECT))

    def test_a_squash_subject_is_compared_whole_and_outside_the_work(self):
        self.commit("other", f"Revert {SUBJECT}")
        self.git("push", "-q", "origin", "main")
        for subject in (SUBJECT, "1.1 A"):
            with self.subTest(subject=subject):
                spec_id = self.spec("squash", subject)
                self.assertEqual((2, "sp-not-merged"),
                                 (lambda c, p: (c, p["code"]))(*self.promote(spec_id)))

    def test_the_pr_answers_for_the_record(self):
        for state, archived in (("MERGED", True), ("OPEN", False)):
            for subject in (SUBJECT, None):
                with self.subTest(state=state, subject=subject):
                    self.pr_view.return_value = (state, WORK)
                    spec_id = self.spec("squash", subject, pr=True)
                    self.assertEqual(0 if archived else 2, self.promote(spec_id)[0])

    def test_the_older_commit_record_is_read(self):
        self.merge("squash", subject="Retitled")
        merged = self.git("rev-parse", "HEAD")
        work = self.git("rev-parse", WORK)
        for commit, code in ((merged, 0), (work, 2)):
            with self.subTest(commit=commit):
                spec_id = self.spec("squash")
                phase, text = self.backend.docs[spec_id]
                self.backend.docs[spec_id] = (phase, text.replace(
                    "  strategy: squash\n", f"  strategy: squash\n  commit: {commit}\n", 1))
                self.assertEqual(code, self.promote(spec_id)[0])

    def test_a_git_that_does_not_answer_leaves_the_record_standing(self):
        run = subprocess.run

        def broken(argv, *args, **kwargs):
            if argv[:2] == ["git", "cherry"]:
                raise subprocess.TimeoutExpired(argv, 30)
            return run(argv, *args, **kwargs)

        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.assertEqual(2, self.promote(spec_id)[0])
        with patch.object(promote.subprocess, "run", side_effect=broken):
            self.assertEqual(0, self.promote(spec_id)[0])

    def test_a_record_with_nothing_to_look_for_stands(self):
        self.assert_archives(self.spec("squash"))

    def test_reconcile_judges_the_archive_on_its_own_remote(self):
        self.git("remote", "rename", "origin", "upstream")
        self.merge("merge-commit", push=False)
        self.git("push", "-q", "upstream", "main")
        self.git("reset", "-q", "--hard", "HEAD~2")
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.assertEqual(["archived"], [r["action"] for r in self.reconcile("upstream")])
        self.assertEqual("archive", self.phase(spec_id))

    def test_the_human_line_counts_the_contradicted_record_apart(self):
        self.spec("rebase", NONE)
        _, out = self.run_verb(reconcile.cmd_reconcile, json=False, write=False, remote="origin")
        self.assertIn("nothing merged is left unarchived; 1 with a merge record the git contradicts",
                      out)

    def lease_repo(self, name):
        """`repo`, with the readers of the leases on the same backend (spec 2542)."""
        self.repo(name)
        self.addCleanup(claims.invalidate)
        for module in ("quenching.specs.backends", "quenching.specs.commands.next",
                       "quenching.specs.commands.read"):
            patch(f"{module}.open_backend", return_value=(self.backend, {})).start()

    def lease(self, spec_id):
        """A live lease of another machine on the origin."""
        store = claims.Store(self.root)
        made = store.make(claims.new_lease(str(spec_id), "other:s", None, 45, claims.now()))
        self.assertTrue(store.swap(str(spec_id), made, None))
        return store

    def leases_after_reconcile(self, write=True):
        _, out = self.run_verb(reconcile.cmd_reconcile, json=True, write=write, remote="origin")
        return [(r["spec"], r["action"]) for r in json.loads(out)["claims"]["released"]]

    def acquire(self, spec_id):
        code, out = self.run_verb(claim.cmd_claim, json=True, claim_action="acquire",
                                  claim_id=str(spec_id), remote="origin", session="s", label=None)
        return code, json.loads(out)

    def test_reconcile_keeps_the_lease_of_the_spec_it_refused(self):
        for write in (True, False):
            for strategy, subject in RECORDS.items():
                with self.subTest(strategy=strategy, write=write):
                    self.lease_repo(f"kept-{strategy}-{write}")
                    spec_id = self.spec(strategy, subject)
                    store = self.lease(spec_id)
                    self.assertEqual([(str(spec_id), "kept")], self.leases_after_reconcile(write))
                    self.assertIn(str(spec_id), store.heads())

    def test_reconcile_releases_the_lease_of_a_merged_spec_it_could_not_archive(self):
        self.lease_repo("no-outcome")
        self.merge("merge-commit")
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        phase, text = self.backend.docs[spec_id]
        self.backend.docs[spec_id] = (phase, text[:text.index("## Outcome")])
        store = self.lease(spec_id)
        self.assertEqual([(str(spec_id), "released")], self.leases_after_reconcile())
        self.assertEqual({}, store.heads())

    def test_reconcile_releases_the_lease_of_a_closed_spec(self):
        for strategy, subject in RECORDS.items():
            with self.subTest(strategy=strategy):
                self.lease_repo(f"closed-{strategy}")
                self.merge(strategy)
                spec_id = self.spec(strategy, subject)
                store = self.lease(spec_id)
                self.assertEqual([(str(spec_id), "released")], self.leases_after_reconcile())
                self.assertEqual({}, store.heads())

    def test_the_readers_respect_the_lease_of_a_contradicted_record(self):
        for merged in (False, True):
            with self.subTest(merged=merged):
                self.lease_repo(f"readers-{merged}")
                if merged:
                    self.merge("merge-commit")
                spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
                self.lease(spec_id)
                _, out = self.run_verb(claim.cmd_claim, json=True, claim_action="list",
                                       remote="origin", session="s")
                self.assertEqual(not merged, json.loads(out)["claims"][0]["live"])
                _, out = self.run_verb(next_module.cmd_next, json=True, front=True, spec=None)
                self.assertEqual([] if merged else [spec_id], json.loads(out)["claimedExcluded"])
                _, out = self.run_verb(read.cmd_status, json=True, spec=str(spec_id))
                self.assertEqual(not merged, json.loads(out)["claim"]["live"])
                code, payload = self.acquire(spec_id)
                self.assertEqual((0, None) if merged else (1, "held"),
                                 (code, payload.get("reason")), payload)

    def refusal_with_open_tasks(self, spec_id, total=3, still=2):
        """The `why` of a refused spec once `still` of its `total` tasks are open."""
        phase, text = self.backend.docs[spec_id]
        boxes = "".join(f"- [{'x' if n >= still else ' '}] 1.{n + 1} T{n}\n" for n in range(total))
        self.backend.docs[spec_id] = (phase, text.replace("- [x] 1.1 Done\n", boxes))
        rows = self.reconcile()
        self.assertEqual([(spec_id, "needs-human")], [(r["id"], r["action"]) for r in rows])
        self.assertEqual("plans", self.phase(spec_id))
        why = rows[0]["why"]
        self.assertIn(f"{still} of {total} tasks still open", why)
        self.assertNotIn("--force", why)
        for step in (f"cq specs task {spec_id} --check", f"cq specs task {spec_id} --descope",
                     "cq specs reconcile --write"):
            self.assertIn(step, why)
        return why

    def close_tasks(self, spec_id):
        phase, text = self.backend.docs[spec_id]
        self.backend.docs[spec_id] = (phase, text.replace("- [ ]", "- [x]"))

    def test_a_contradicted_record_with_open_tasks_never_suggests_force(self):
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        why = self.refusal_with_open_tasks(spec_id)
        self.assertIn(f"cq specs promote {spec_id} --to archive --outcome abandoned", why)
        self.close_tasks(spec_id)
        self.assert_refused(spec_id)
        self.merge("merge-commit")
        self.assert_archives(spec_id)

    def test_a_merged_spec_with_open_tasks_never_suggests_force(self):
        self.merge("merge-commit")
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.refusal_with_open_tasks(spec_id)
        self.close_tasks(spec_id)
        self.assert_archives(spec_id)

    def gh(self, answer):
        """The real `_pr_view` over a stubbed `gh`: the calls it made, and nothing else spawned."""
        patch.stopall()
        for module in (reconcile, promote):
            patch.object(module, "open_backend", return_value=(self.backend, {})).start()
        run, calls = subprocess.run, []

        def spawn(argv, *args, **kwargs):
            if os.path.basename(argv[0]).startswith("git"):
                return run(argv, *args, **kwargs)
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0 if answer else 1, json.dumps(answer), "")

        patch.object(epic, "spawn_argv", side_effect=lambda argv: argv).start()
        patch.object(epic.subprocess, "run", side_effect=spawn).start()
        return calls

    def merge_pr_spec(self, pr, subject=SUBJECT):
        """A squash spec whose PR number is in the `merge` record alone."""
        spec_id = self.spec("squash", subject)
        phase, text = self.backend.docs[spec_id]
        self.backend.docs[spec_id] = (phase, text.replace(
            "  strategy: squash\n", f"  strategy: squash\n  pr: {pr}\n", 1))
        return spec_id

    def test_a_pr_number_only_in_the_merge_record_is_asked(self):
        self.merge("squash", subject="Retitled in the provider")
        for pr in ("42", "https://github.com/o/r/pull/42"):
            for state, head, archives in (("MERGED", WORK, True), ("OPEN", WORK, False),
                                          ("CLOSED", WORK, False), ("MERGED", "plan/9-y", False),
                                          (None, None, False)):
                with self.subTest(pr=pr, state=state, head=head):
                    calls = self.gh({"state": state, "headRefName": head,
                                     "headRefOid": self.git("rev-parse", WORK)} if state else None)
                    spec_id = self.merge_pr_spec(pr)
                    code, payload = self.promote(spec_id)
                    self.assertEqual(0 if archives else 2, code, payload)
                    self.assertEqual(["gh", "pr", "view", "42"], calls[0][:4])

    def test_an_azure_pr_number_only_in_the_merge_record_is_asked(self):
        self.merge("squash", subject="Retitled in the provider")
        calls = self.gh({"status": "completed", "sourceRefName": f"refs/heads/{WORK}",
                         "lastMergeSourceCommit": {"commitId": self.git("rev-parse", WORK)}})
        patch.object(epic, "_provider", return_value="azure-boards").start()
        self.assertEqual(0, self.promote(self.merge_pr_spec("42"))[0])
        self.assertIn("--id=42", calls[0])

    def test_the_pr_record_comes_before_the_merge_record(self):
        self.merge("squash", subject="Retitled in the provider")
        calls = self.gh({"state": "OPEN", "headRefName": WORK})
        spec_id = self.merge_pr_spec("42")
        phase, text = self.backend.docs[spec_id]
        self.backend.docs[spec_id] = (phase, text.replace("merge:\n", "pr: {number: 7}\nmerge:\n", 1))
        self.assertEqual(2, self.promote(spec_id)[0])
        self.assertEqual("7", calls[0][3])

    def test_a_subject_number_matches_only_as_the_recorded_pr(self):
        self.merge("squash", subject=f"{SUBJECT} (#9)")
        for subject, pr, archives in ((f"{SUBJECT} (9)", "9", True), (f"{SUBJECT} (9)", "8", False),
                                      (f"{SUBJECT} (8)", "8", False), (f"{SUBJECT} (8)", "9", False),
                                      ("Another title (9)", "9", False), ("(9)", "9", False)):
            with self.subTest(subject=subject, pr=pr):
                code, payload = self.promote(self.merge_pr_spec(pr, subject))
                self.assertEqual(0 if archives else 2, code, payload)
        self.assertEqual(2, self.promote(self.spec("squash", f"{SUBJECT} (9)"))[0])

    def test_a_subject_number_matches_the_pr_record_too(self):
        self.merge("squash", subject=f"{SUBJECT} (#42)")
        self.assertEqual(0, self.promote(self.spec("squash", f"{SUBJECT} (42)", pr=True))[0])

    def test_a_backport_of_the_numbered_subject_is_another_commit(self):
        self.merge("squash", subject=f"{SUBJECT} (#9) (#50)")
        self.assertEqual(2, self.promote(self.merge_pr_spec("9", f"{SUBJECT} (9)"))[0])

    # What a merged PR proves (epic 2541, D1): each rule with `pr` and with `merge.pr`, through the
    # real `_pr_view` over a stubbed `gh` and a stubbed `az`.

    def pr_answer(self, provider, oid, *, head=WORK, state="MERGED"):
        """What the provider's CLI says of the recorded PR; an `oid` of None is not reported."""
        if provider == "github":
            answer = {"state": state, "headRefName": head, "headRefOid": oid}
        else:
            answer = {"status": {"MERGED": "completed", "OPEN": "active"}[state],
                      "sourceRefName": f"refs/heads/{head}",
                      "lastMergeSourceCommit": {"commitId": oid} if oid else None}
        self.gh(answer)
        patch.object(epic, "_provider", return_value=provider).start()

    def pr_spec(self, record, strategy="squash", subject="Not the subject in the base"):
        """A spec whose PR 42 is in `pr`, in `merge.pr`, or in `pr` with no `merge` record."""
        if record == "merge.pr":
            spec_id = self.merge_pr_spec("42", subject) if strategy == "squash" else None
            if spec_id is None:
                spec_id = self.spec(strategy, subject)
                phase, text = self.backend.docs[spec_id]
                self.backend.docs[spec_id] = (phase, text.replace(
                    f"  strategy: {strategy}\n", f"  strategy: {strategy}\n  pr: 42\n", 1))
            return spec_id
        spec_id = self.spec(strategy, subject, pr=True)
        if record == "pr alone":
            phase, text = self.backend.docs[spec_id]
            start, end = text.index("merge:\n"), text.index("pr:\n")
            self.backend.docs[spec_id] = (phase, text[:start] + text[end:])
        return spec_id

    def grow(self, *names):
        """Commits added to the work after its PR merged."""
        self.git("switch", "-q", WORK)
        for name in names:
            self.commit(name, f"1.3 {name}")
        self.git("switch", "-q", "main")

    def pr_cases(self, records=("pr", "pr alone", "merge.pr")):
        for provider in ("github", "azure-boards"):
            for record in records:
                yield provider, record

    def refused_row(self, spec_id, *texts):
        """Both verbs refuse, saying `texts`; returns the reconcile row."""
        rows = self.reconcile()
        self.assertEqual([(spec_id, "needs-human")], [(r["id"], r["action"]) for r in rows])
        code, payload = self.promote(spec_id)
        self.assertEqual((2, "sp-not-merged"), (code, payload["code"]), payload)
        self.assertEqual("plans", self.phase(spec_id))
        for text in (*texts, f"cq specs promote {spec_id} --to archive --outcome done --force"):
            self.assertIn(text, rows[0]["why"])
            self.assertIn(text, payload["message"])
        return rows[0]

    def test_commits_added_after_the_merged_pr_are_refused(self):
        for strategy in ("squash", "rebase", "merge-commit"):
            for provider, record in self.pr_cases():
                with self.subTest(strategy=strategy, provider=provider, record=record):
                    self.repo(f"after-{strategy}-{provider}-{record}")
                    head = self.git("rev-parse", WORK)
                    self.merge(strategy)
                    self.grow("c", "d")
                    self.pr_answer(provider, head)
                    # The recorded subject IS in the base: it proves the PR, not what came later.
                    spec_id = self.pr_spec(record, strategy, RECORDS[strategy])
                    self.refused_row(spec_id, "PR #42", "2 commit(s) of its own",
                                     f"cq git pr create --base main --head {WORK}",
                                     f"--spec {spec_id}", "cq specs reconcile --write")
                    code, payload = self.promote(spec_id, force=True)
                    self.assertEqual(0, code, payload)

    def test_the_new_pr_the_message_asks_for_closes_the_spec(self):
        for provider, record in self.pr_cases():
            with self.subTest(provider=provider, record=record):
                self.repo(f"second-{provider}-{record}")
                head = self.git("rev-parse", WORK)
                self.merge("squash")
                self.grow("c")
                self.pr_answer(provider, head)
                spec_id = self.pr_spec(record, "squash", SUBJECT)
                self.refused_row(spec_id, "1 commit(s) of its own")
                tip = self.git("rev-parse", WORK)
                self.pr_answer(provider, tip, state="OPEN")  # the new PR, not merged yet
                self.assertEqual(2, self.promote(spec_id)[0])
                self.assertEqual("plans", self.phase(spec_id))
                self.pr_answer(provider, tip)
                self.assert_archives(spec_id)

    def test_a_branch_at_or_behind_the_merged_head_or_deleted_archives(self):
        for where in ("equal", "behind", "deleted"):
            for provider, record in self.pr_cases():
                with self.subTest(where=where, provider=provider, record=record):
                    self.repo(f"{where}-{provider}-{record}")
                    head = self.git("rev-parse", WORK)
                    self.merge("squash", subject="Retitled in the provider")
                    if where == "behind":
                        self.git("branch", "-f", WORK, f"{WORK}~1")
                    elif where == "deleted":
                        self.git("branch", "-D", WORK)
                    self.pr_answer(provider, head)
                    self.assert_archives(self.pr_spec(record))

    def test_an_unknown_head_proves_nothing_for_merge_pr_alone(self):
        for oid, said in ((None, "its head is not reported"), ("b" * 40, "is not in this clone")):
            for provider, record in self.pr_cases():
                with self.subTest(oid=oid, provider=provider, record=record):
                    self.repo(f"unknown-{oid}-{provider}-{record}")
                    self.merge("squash", subject="Retitled in the provider")
                    self.pr_answer(provider, oid)
                    spec_id = self.pr_spec(record)
                    if record == "merge.pr":
                        self.refused_row(spec_id, said)
                        self.assertEqual(0, self.promote(spec_id, force=True)[0])
                    else:
                        self.assert_archives(spec_id)

    def test_an_unknown_head_leaves_the_subject_in_the_base_standing(self):
        self.merge("squash")
        for oid in (None, "b" * 40):
            with self.subTest(oid=oid):
                self.pr_answer("github", oid)
                self.assertEqual(0, self.promote(self.pr_spec("merge.pr", "squash", SUBJECT))[0])

    def test_the_reconcile_the_message_asks_for_fetches_the_head(self):
        self.git("push", "-q", "origin", WORK)
        self.merge("squash", subject="Retitled in the provider")
        other = os.path.join(self.tmp, "other")
        subprocess.run(["git", "clone", "-q", "-b", WORK, self.origin, other], check=True,
                       timeout=30)
        for args in (("config", "user.name", "Fixture"),
                     ("config", "user.email", "fixture@example.test"),
                     ("commit", "-q", "--allow-empty", "-m", "1.3 elsewhere"),
                     ("push", "-q", "origin", WORK)):
            subprocess.run(["git", *args], cwd=other, check=True, timeout=30)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=other, capture_output=True,
                              text=True, encoding="utf-8", check=True, timeout=30).stdout.strip()
        self.pr_answer("github", head)
        spec_id = self.pr_spec("merge.pr")
        code, payload = self.promote(spec_id)
        self.assertEqual((2, "sp-not-merged"), (code, payload["code"]), payload)
        self.assertIn("cq specs reconcile --write", payload["message"])
        self.assert_archives(spec_id)

    def test_a_head_gone_from_the_origin_closes_on_a_persons_word(self):
        self.merge("squash", subject="Retitled in the provider")
        self.pr_answer("github", "b" * 40)
        spec_id = self.pr_spec("merge.pr")
        row = self.refused_row(spec_id, f"compare {WORK} with what the PR merged")
        self.assertNotIn("git fetch", row["why"])
        self.assertEqual(0, self.promote(spec_id, force=True)[0])

    def test_the_pr_of_another_branch_is_refused(self):
        for subject in ("Not the subject in the base", SUBJECT):
            for provider, record in self.pr_cases():
                with self.subTest(subject=subject, provider=provider, record=record):
                    self.repo(f"other-{len(subject)}-{provider}-{record}")
                    head = self.git("rev-parse", WORK)
                    self.merge("squash")
                    self.pr_answer(provider, head, head="plan/9-y")
                    spec_id = self.pr_spec(record, "squash", subject)
                    self.refused_row(spec_id, f"merged plan/9-y, not {WORK}",
                                     f"cq specs record {spec_id} pr --set number=<n>")

    def test_commits_the_base_already_has_are_not_the_works_own(self):
        head = self.git("rev-parse", WORK)
        self.merge("squash")
        self.grow("c")
        self.git("cherry-pick", WORK)
        self.git("push", "-q", "origin", "main")
        self.pr_answer("github", head)
        self.assert_archives(self.pr_spec("pr", "squash", SUBJECT))

    def open_task(self, spec_id):
        phase, text = self.backend.docs[spec_id]
        self.backend.docs[spec_id] = (phase, text.replace("- [x] 1.1 Done", "- [ ] 1.1 Done"))

    def test_promote_says_both_things_that_are_missing_before_force(self):
        head = self.git("rev-parse", WORK)
        self.grow("c")
        for record, why in (("merge", "nothing there shows that merge"),
                            ("pr alone", "1 commit(s) of its own")):
            with self.subTest(record=record):
                self.pr_answer("github", head)
                spec_id = (self.spec("squash", SUBJECT) if record == "merge"
                           else self.pr_spec(record))
                self.open_task(spec_id)
                code, payload = self.promote(spec_id)
                self.assertEqual((2, "sp-open-tasks"), (code, payload["code"]))
                _, human = self.run_verb(promote.cmd_promote, json=False, spec=spec_id,
                                         to="archive", outcome="done", force=False, dry_run=False)
                for text in (payload["message"], human):
                    for part in ("1 of 1 tasks still open", why):
                        self.assertLess(text.index(part), text.index("--force"), text)
                self.assertEqual(0, self.promote(spec_id, force=True)[0])

    def test_promote_never_says_force_waives_a_merge_it_does_not(self):
        self.pr_answer("github", None, state="OPEN")
        for record in (None, "pr alone"):
            with self.subTest(record=record):
                spec_id = self.pr_spec("pr alone")
                if record is None:
                    phase, text = self.backend.docs[spec_id]
                    self.backend.docs[spec_id] = (phase, text.replace("pr:\n  number: 42\n", ""))
                self.open_task(spec_id)
                self.assertIn("waives the open tasks, never", self.promote(spec_id)[1]["message"])
                self.assertEqual("sp-not-merged", self.promote(spec_id, force=True)[1]["code"])

    def test_promote_over_a_proven_merge_names_only_the_tasks(self):
        self.merge("merge-commit")
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.open_task(spec_id)
        self.assertEqual("1 of 1 tasks still open — pass --force, or --outcome abandoned",
                         self.promote(spec_id)[1]["message"])

    def test_reconcile_names_the_open_member_of_a_composite(self):
        for own_task in (False, True):
            for merged in (False, True):
                with self.subTest(own_task=own_task, merged=merged):
                    self.repo(f"composite-{own_task}-{merged}")
                    if merged:
                        self.merge("merge-commit")
                    self.backend.create_spec("plans", _document("- [ ] 1.1 Open\n"))
                    member = max(self.backend.docs)
                    spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
                    phase, text = self.backend.docs[spec_id]
                    self.backend.docs[spec_id] = (phase, text.replace(
                        "- [x] 1.1 Done\n",
                        f"- [{' ' if own_task else 'x'}] 1.1 Done\n- [ ] S1 Member — spec: #{member}\n"))
                    row = next(r for r in self.reconcile() if r["id"] == spec_id)
                    self.assertEqual("needs-human", row["action"])
                    self.assertIn(f"S1 Member (spec {member}, ", row["why"])
                    self.assertEqual(own_task, "--check" in row["why"], row["why"])
                    self.assertEqual(own_task, "--descope" in row["why"])
                    self.assertNotIn("--force", row["why"])
                    if own_task:
                        self.close_tasks(spec_id)
                        phase, text = self.backend.docs[spec_id]
                        self.backend.docs[spec_id] = (phase, text.replace("- [x] S1", "- [ ] S1"))
                    _, text = self.backend.docs[member]
                    self.backend.docs[member] = ("archive", text.replace(
                        "date: 2026-08-11\n", "date: 2026-08-11\noutcome: abandoned\n", 1))
                    if not merged:
                        self.merge("merge-commit")
                    self.assert_archives(spec_id)

    # A spec reopened from the archive (spec 2543): nothing of its last delivery proves the next one.

    def reopen(self, spec_id, code=0, **args):
        got, out = self.run_verb(promote.cmd_promote, **{
            "json": True, "spec": spec_id, "to": "plans", "outcome": None, "force": False,
            "dry_run": False, **args})
        self.assertEqual(code, got, out)
        return json.loads(out) if args.get("json", True) else out

    def rewrite(self, spec_id, old, new):
        phase, text = self.backend.docs[spec_id]
        self.assertIn(old, text)
        self.backend.docs[spec_id] = (phase, text.replace(old, new, 1))

    def archived(self, strategy="merge-commit", **kwargs):
        self.merge(strategy)
        spec_id = self.spec(strategy, RECORDS[strategy], **kwargs)
        self.assert_archives(spec_id)
        return spec_id

    def front(self, spec_id):
        return parse_frontmatter(self.backend.docs[spec_id][1])

    def test_a_reopened_spec_waits_for_the_merge_of_the_redone_work(self):
        for strategy, subject in RECORDS.items():
            with self.subTest(strategy=strategy):
                self.lease_repo(f"reopened-{strategy}")
                self.pr_view.return_value = ("MERGED", WORK, self.git("rev-parse", WORK))
                spec_id = self.archived(strategy, pr=True)
                self.assertEqual(["outcome", "branch", "pr", "merge"],
                                 self.reopen(spec_id)["retired"])
                store = self.lease(spec_id)
                self.assertEqual([], self.reconcile())
                self.assertEqual(1, self.acquire(spec_id)[0])
                redone = "plan/1-again"
                self.git("switch", "-q", "-c", redone)
                self.commit("again", "1.1 Again")
                self.git("switch", "-q", "main")
                self.rewrite(spec_id, "date: 2026-08-11\n",
                             f"date: 2026-08-11\nbranch: {{base: main, work: {redone}}}\n")
                self.assertEqual([], self.reconcile())
                self.assertEqual((2, "sp-not-merged"),
                                 (lambda c, p: (c, p["code"]))(*self.promote(spec_id)))
                self.assertIn(str(spec_id), store.heads())
                self.git("merge", "-q", "--no-ff", redone, "-m", "Again")
                self.git("push", "-q", "origin", "main")
                self.assert_archives(spec_id)

    def test_the_retired_records_stay_readable_in_the_spec(self):
        self.pr_view.return_value = ("MERGED", WORK, self.git("rev-parse", WORK))
        spec_id = self.archived("squash", pr=True)
        self.rewrite(spec_id, "## Discoveries\n\n- none — fixture\n", "## Discoveries\n\n- an old line\n")
        before = self.backend.docs[spec_id][1]
        self.assertEqual(["outcome", "branch", "pr", "merge"],
                         self.reopen(spec_id, dry_run=True)["retired"])
        self.assertEqual(("archive", before), self.backend.docs[spec_id])
        self.reopen(spec_id)
        phase, text = self.backend.docs[spec_id]
        self.assertEqual("plans", phase)
        self.assertEqual({"title", "date"}, set(self.front(spec_id)))
        self.assertIn("## Discoveries\n\n- an old line\n", text)
        self.assertIn("- reopened from the archive; records of the previous delivery: "
                      f"outcome: done; branch: {{base: main, work: {WORK}}}; pr: {{number: 42}}; "
                      f"merge: {{strategy: squash, subject: {SUBJECT}}}\n", text)
        self.assertEqual(before[before.index("## Outcome"):], text[text.index("## Outcome"):])

    def test_a_reopened_spec_with_nothing_to_redo_archives_again_as_the_message_says(self):
        for open_task in (False, True):
            with self.subTest(open_task=open_task):
                self.repo(f"again-{open_task}")
                spec_id = self.archived()
                if open_task:
                    self.open_task(spec_id)
                step = self.reopen(spec_id)["next"]
                self.assertEqual(open_task, f"cq specs task {spec_id} --check" in step)
                self.assertIn(f"cq specs promote {spec_id} --to archive --outcome done`", step)
                self.close_tasks(spec_id)
                self.assertEqual(0, self.promote(spec_id)[0])
                self.assertEqual("done", self.front(spec_id)["outcome"])

    def test_an_abandoned_spec_keeps_the_records_of_the_work_to_resume(self):
        for merged in (False, True):
            with self.subTest(merged=merged):
                self.repo(f"abandoned-{merged}")
                if merged:
                    self.merge("merge-commit")
                spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
                self.assertEqual(0, self.run_verb(
                    promote.cmd_promote, json=True, spec=spec_id, to="archive",
                    outcome="abandoned", force=False, dry_run=False)[0])
                got = self.reopen(spec_id)
                self.assertEqual(["outcome", "branch", "merge"] if merged else ["outcome"],
                                 got["retired"])
                self.assertEqual(not merged, "is not proven" in got["next"])
                self.assertEqual(0 if merged else 2, self.promote(spec_id)[0])

    def assert_reopens_unproven(self, spec_id, why):
        """Closed with `--force` over a refused merge, then reopened: the gate answers as before."""
        row = self.refused_row(spec_id, why)
        front = self.front(spec_id)
        self.assertEqual(0, self.promote(spec_id, force=True)[0])
        got = self.reopen(spec_id)
        self.assertEqual(row, self.refused_row(spec_id, why))
        self.assertEqual(front, self.front(spec_id))
        self.assertEqual(["outcome"], got["retired"])
        self.assertIn(f"the merge of {WORK} is not proven ({row['reason']})", got["next"])
        self.assertNotIn("nothing to redo", got["next"])
        self.assertNotIn("--outcome done`", got["next"])

    def test_a_spec_forced_closed_without_its_merge_reopens_with_its_gate(self):
        for strategy, subject in RECORDS.items():
            with self.subTest(strategy=strategy):
                self.repo(f"forced-{strategy}")
                spec_id = self.spec(strategy, subject)
                self.assert_reopens_unproven(spec_id, "nothing there shows that merge")
                self.merge(strategy)
                self.assert_archives(spec_id)

    def test_a_commit_added_after_the_merged_pr_keeps_the_gate_of_the_reopened_spec(self):
        for provider, record in self.pr_cases():
            with self.subTest(provider=provider, record=record):
                self.repo(f"forced-after-{provider}-{record}")
                head = self.git("rev-parse", WORK)
                self.merge("squash")
                self.grow("c")
                self.pr_answer(provider, head)
                self.assert_reopens_unproven(self.pr_spec(record, "squash", SUBJECT),
                                             "1 commit(s) of its own")

    def test_a_silent_provider_proves_nothing_to_the_reopening(self):
        head = self.git("rev-parse", WORK)
        self.merge("squash")
        self.grow("c")
        self.pr_view.return_value = ("MERGED", WORK, head)
        spec_id = self.spec("squash", SUBJECT, pr=True)
        self.assertEqual(0, self.promote(spec_id, force=True)[0])
        self.pr_view.return_value = None
        got = self.reopen(spec_id)
        self.assertEqual(["outcome"], got["retired"])
        self.assertIn("is not proven (the provider did not answer about PR #42)", got["next"])
        self.pr_view.return_value = ("MERGED", WORK, head)
        self.refused_row(spec_id, "1 commit(s) of its own")

    def test_a_spec_reopened_twice_keeps_both_deliveries_readable(self):
        spec_id = self.archived()
        for times in (1, 2):
            self.reopen(spec_id)
            text = self.backend.docs[spec_id][1]
            self.assertEqual(times, text.count("- reopened from the archive"))
            self.assertEqual(1, text.count(f"work: {WORK}"))
            self.assertEqual(0, self.promote(spec_id)[0])

    def test_a_missing_field_of_any_record_never_breaks_the_reopening(self):
        """Every mix of absent fields: it reopens, loses nothing, and the gate answers as before."""
        self.commit("other", "Another spec")
        self.git("push", "-q", "origin", "main")
        branches = ("", "{base: main}", f"{{work: {WORK}}}", f"{{base: main, work: {WORK}}}",
                    "{base: main, work: main}")
        merges = ("", "{strategy: squash}", "{strategy: merge-commit}", "{subject: A subject}",
                  "{pr: 42}", "{strategy: squash, pr: 42}")
        prs = ("", "{date: 2026-12-16}", "{number: 42}")
        for branch, merge, pr in itertools.product(branches, merges, prs):
            for answer, open_task in ((None, False), (("MERGED", "plan/9-y", ""), True)):
                with self.subTest(branch=branch, merge=merge, pr=pr, answer=answer):
                    self.pr_view.return_value = answer
                    given = {k: v for k, v in (("branch", branch), ("merge", merge), ("pr", pr)) if v}
                    self.backend.create_spec("plans", _document("- [x] 1.1 Done\n").replace(
                        "date: 2026-08-11\n", "date: 2026-08-11\n" + "".join(
                            f"{k}: {v}\n" for k, v in given.items()), 1))
                    spec_id = max(self.backend.docs)
                    before = self.run_verb(promote.cmd_promote, json=True, spec=spec_id, to="archive",
                                           outcome="done", force=False, dry_run=True)[0]
                    if open_task:
                        self.open_task(spec_id)
                    self.assertEqual(0, self.run_verb(
                        promote.cmd_promote, json=True, spec=spec_id, to="archive",
                        outcome="abandoned", force=False, dry_run=False)[0])
                    got = self.reopen(spec_id)
                    phase, text = self.backend.docs[spec_id]
                    self.assertEqual("plans", phase)
                    for name, value in given.items():
                        self.assertIn(f"{name}: {value}", text)
                    self.assertNotIn("None", got.get("next", ""))
                    step = got.get("next", "")
                    silent = "the provider did not answer about PR #42" in step
                    self.assertEqual(before == 0 and bool(given) and not silent,
                                     "with nothing to redo" in step)
                    self.close_tasks(spec_id)
                    self.assertEqual(before, self.promote(spec_id)[0])

    def test_nothing_to_redo_is_the_next_step_and_promote_names_the_missing_sweep(self):
        self.merge("merge-commit")
        spec_id = self.spec("merge-commit", RECORDS["merge-commit"])
        self.rewrite(spec_id, "date: 2026-08-11\n", "date: 2026-08-11\napproved: {date: 2026-12-16, "
                                                    "by: orchestrator-forced}\n")
        self.assertEqual(0, self.run_verb(
            promote.cmd_promote, json=True, spec=spec_id, to="archive", outcome="abandoned",
            force=False, dry_run=False)[0])
        step = self.reopen(spec_id)["next"]
        self.assertIn(f"the next step is: `cq specs promote {spec_id} --to archive --outcome done`, "
                      "which names whatever is still missing (open tasks, the sweep)", step)
        self.assertEqual((2, "sp-unswept"),
                         (lambda c, p: (c, p["code"]))(*self.promote(spec_id)))

    def test_a_record_that_cannot_be_read_refuses_the_reopening(self):
        spec_id = self.archived()
        self.rewrite(spec_id, "  strategy: merge-commit\n",
                     "  strategy: merge-commit\n  strategy: squash\n")
        before = self.backend.docs[spec_id]
        payload = self.reopen(spec_id, code=2)
        self.assertEqual("sp-record-unreadable", payload["code"])
        self.assertIn("the `merge` record", payload["message"])
        self.assertEqual(before, self.backend.docs[spec_id])
        self.rewrite(spec_id, "  strategy: squash\n", "")
        self.reopen(spec_id)

    def test_a_move_that_fails_is_repeated_with_nothing_lost(self):
        spec_id = self.archived()
        refusal = BackendRefusal({"ok": False, "code": "x", "message": "no"})
        with patch.object(self.backend, "move_spec", side_effect=refusal), \
                self.assertRaises(BackendRefusal):
            self.reopen(spec_id)
        self.assertIn(f"work: {WORK}", self.backend.docs[spec_id][1])
        self.reopen(spec_id)
        self.assertEqual("plans", self.phase(spec_id))
        self.assertEqual(1, self.backend.docs[spec_id][1].count("reopened from the archive"))

    def test_the_open_pr_of_another_branch_is_named_by_its_own_branch(self):
        self.merge("squash")
        for provider in ("github", "azure-boards"):
            for head, text in (("plan/9-y", f"PR #42, recorded for {WORK}, is still open and comes "
                                            "from plan/9-y"),
                               (WORK, f"PR #42 of {WORK} is still open")):
                with self.subTest(provider=provider, head=head):
                    self.pr_answer(provider, None, head=head, state="OPEN")
                    code, payload = self.promote(self.pr_spec("pr", "squash", SUBJECT))
                    self.assertEqual((2, text), (code, payload["reason"]))

    def test_reconcile_keeps_the_lease_of_a_merge_record_with_no_strategy(self):
        for merged in (False, True):
            with self.subTest(merged=merged):
                self.lease_repo(f"no-strategy-{merged}")
                if merged:
                    self.merge("merge-commit")
                spec_id = self.spec("merge-commit", "A subject")
                self.rewrite(spec_id, "  strategy: merge-commit\n", "")
                self.lease(spec_id)
                self.assertEqual([(str(spec_id), "released" if merged else "kept")],
                                 self.leases_after_reconcile())

    def test_reconcile_keeps_the_lease_when_the_provider_goes_silent_before_the_archive(self):
        for open_task in (False, True):
            with self.subTest(open_task=open_task):
                self.lease_repo(f"silent-{open_task}")
                self.merge("squash", subject="Retitled in the provider")
                head = self.git("rev-parse", WORK)
                self.pr_view.side_effect = [("MERGED", WORK, head), None]
                spec_id = self.spec("squash", SUBJECT, pr=True)
                if open_task:
                    self.open_task(spec_id)
                self.lease(spec_id)
                self.assertEqual([(str(spec_id), "kept")], self.leases_after_reconcile())
                self.assertEqual("plans", self.phase(spec_id))


if __name__ == "__main__":
    unittest.main()
