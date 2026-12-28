"""`pr create` and `pr merge` of a repair, on real repositories: what may follow the reviewed commit,
on both providers. The hosts are faked and every finding and spec here is invented."""

import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401
import test_git_azure_merge as azure_test
import test_git_merge_guards as github_test
import test_specs_repair_rules as rules
from quenching.git import azure_pull, pull, repair_head
from quenching.specs import repair as model
from quenching.specs.backends.memory import MemoryBackend

WORK = "feat/1-repair"
GUARD, OTHER, TEST = rules.GUARD, "notes/other.txt", rules.TESTS
CONCLUDE = "docs(specs): conclude docs: say it"
FINDING = {"id": rules.F1, "where": [{"path": GUARD, "line": 3}]}
DOC = ("---\ntitle: S\ndate: 2026-12-26\n{records}---\n\n## Problem\n\nx\n")


class Store(MemoryBackend):
    """A store with one repair, whose artifact and findings a test gives."""

    doc: dict | None = None

    def read_artifact(self, spec_id, name):
        return model.render(self.doc)

    def list_findings(self, closed=False, ident=None):
        return {"open": [FINDING], "closed": []}


class Heads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        env = mock.patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_CONFIG_GLOBAL": os.devnull})
        env.start()
        self.addCleanup(env.stop)
        self.repo = os.path.join(tmp.name, "repo")
        self.git("init", "-q", "-b", "main", self.repo, cwd=tmp.name)
        self.git("init", "-q", "--bare", os.path.join(tmp.name, "origin.git"), cwd=tmp.name)
        self.git("remote", "add", "origin", os.path.join(tmp.name, "origin.git"))
        self.base = self.commit("seed", {GUARD: "one\ntwo\nthree\nfour\nfive\n", OTHER: "a\n"})
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", WORK)
        self.reviewed = self.commit("fix(x): 1.1 fix it", {GUARD: "ONE\ntwo\nthree\nfour\nfive\n",
                                                           TEST: "t\n"})
        os.chdir(self.repo)
        self.store = Store()
        self.review()

    def git(self, *argv, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               *argv], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def write(self, files):
        for name, text in files.items():
            path = pathlib.Path(self.repo, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
        self.git("add", "-A")

    def commit(self, subject, files):
        self.write(files)
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def on(self, branch, subject, files, start="main"):
        """A commit on another branch, published; the work branch is checked out again."""
        self.git("checkout", "-q", "-B", branch, start)
        self.commit(subject, files)
        self.git("push", "-q", "--force", "origin", branch)
        self.git("checkout", "-q", WORK)

    def review(self, *inputs, record=True, state=None):
        doc = rules.whole()
        doc, _ = model.add_round(doc, model.review_given(json.dumps(
            rules.review(doc, *inputs, head=self.reviewed))), [rules.F1], {rules.F1: [GUARD]},
            rules.DAY)
        self.store.doc = doc
        held = model.record("7@abcdef1", [rules.F1], doc, rules.DAY)
        said = ", ".join(f"{k}: {v}" for k, v in {**held, "state": state or held["state"]}.items())
        self.store.docs.clear()
        self.store.create_spec("plans", DOC.format(records=f"branch: {{base: main, work: {WORK}}}\n"
                                                   + (f"repair: {{{said}}}\n" if record else "")))
        self.spec = str(max(self.store.docs))

    def problem(self, head=None):
        with mock.patch.object(pull, "open_backend", return_value=(self.store, {})):
            said = pull.unreviewed(self.spec, head or self.git("rev-parse", "HEAD"), "main", WORK)
        if said is not None:
            self.assertEqual(repair_head.CODE, said["code"])
        return said and said["message"]


class WhatMayFollow(Heads):
    def test_the_reviewed_head_and_a_conclude_commit_on_documents_pass(self):
        self.assertIsNone(self.problem())
        self.commit(CONCLUDE, {OTHER: "b\n"})
        self.assertIsNone(self.problem())

    def test_a_state_that_is_not_clean(self):
        self.review(rules.named())
        self.assertIn("`defect`", self.problem())
        self.review(state="open")
        self.assertIn("`open`", self.problem())
        self.review()
        self.store.doc["cases"].append(rules.case(rules.F1, "sibling", text="later"))
        self.assertIn("not `clean`", self.problem())

    def test_a_record_nobody_can_read(self):
        info = self.store.read_spec(self.spec)[0]
        line = next(one for one in info["text"].splitlines() if one.startswith("repair:"))
        self.store.write_spec(info, info["text"].replace(line, "repair: clean"))
        self.assertIn("cannot be read", self.problem())

    def test_a_head_older_than_the_review_or_beside_it(self):
        self.assertIn("does not carry", self.problem(self.base))
        self.git("checkout", "-q", "-b", "beside", self.base)
        self.assertIn("does not carry", self.problem(self.commit(CONCLUDE, {OTHER: "c\n"})))

    def test_a_commit_that_is_not_the_concludes(self):
        self.commit("fix(x): 1.2 one more", {OTHER: "b\n"})
        self.assertIn("not the conclude's", self.problem())

    def test_a_conclude_commit_over_a_place_or_over_a_test_of_a_case(self):
        for path in (GUARD, TEST):
            with self.subTest(path=path):
                self.git("checkout", "-q", "-B", WORK, self.reviewed)
                self.commit("fix(x): conclude review: tidy", {path: "other\n"})
                self.assertIn(path, self.problem())

    def test_a_clean_merge_of_the_base_passes_even_over_a_place(self):
        self.on("main", "their work", {GUARD: "one\ntwo\nthree\nfour\nFIVE\n"})
        self.git("merge", "-q", "--no-edit", "main")
        self.assertIsNone(self.problem())

    def test_a_merge_with_a_hand_edit_in_a_place(self):
        self.on("main", "their work", {OTHER: "theirs\n"})
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        self.commit("Merge branch 'main'", {GUARD: "edited by hand\n"})
        self.assertIn(f"{GUARD} inside a merge", self.problem())

    def test_a_conflict_is_read_only_where_the_review_looked(self):
        for path, mine, theirs, passes in ((OTHER, "mine\n", "theirs\n", True),
                                           (GUARD, None, "UNO\ntwo\nthree\nfour\nfive\n", False)):
            with self.subTest(path=path):
                self.git("checkout", "-q", "-B", WORK, self.reviewed)
                if mine:
                    self.commit(CONCLUDE, {path: mine})
                self.on("main", "their work", {path: theirs}, self.base)
                with self.assertRaises(subprocess.CalledProcessError):      # the conflict
                    self.git("merge", "-q", "main")
                self.commit("Merge branch 'main'", {path: "settled\n"})
                self.assertEqual(passes, self.problem() is None)

    def test_a_merge_of_another_branch(self):
        self.on("feat/9-other", "other work", {OTHER: "theirs\n"})
        self.git("merge", "-q", "--no-ff", "--no-edit", "feat/9-other")
        self.assertIn("not of main", self.problem())

    def test_what_git_cannot_answer_is_refused_with_the_reason(self):
        self.assertIn("not in this clone", self.problem("f" * 40))
        self.on("main", "their work", {OTHER: "theirs\n"})
        self.git("merge", "-q", "--no-edit", "main")
        real = repair_head._git_run
        with mock.patch.object(repair_head, "_git_run", side_effect=lambda cwd, *argv, **kw: (
                (129, "", "unknown option") if argv[0] == "merge-tree" else real(cwd, *argv, **kw))):
            self.assertIn("unknown option", self.problem())

    def test_a_spec_that_cannot_be_read_any_more_is_refused(self):
        with mock.patch.object(pull, "open_backend", return_value=(self.store, {})), \
                mock.patch.object(pull, "read_one", return_value=(None, {"message": "gone"})):
            said = pull.unreviewed(self.spec, self.reviewed, "main", WORK)
        self.assertEqual("git-pr-spec-unknown", said["code"])
        self.assertIn("gone", said["message"])

    def test_a_spec_that_is_no_repair_reads_nothing(self):
        self.review(record=False)
        self.commit("anything", {GUARD: "x\n"})
        with mock.patch.object(Store, "read_artifact", side_effect=AssertionError):
            self.assertIsNone(self.problem())


class OnBothHosts(Heads):
    """The refusal comes before any PR, and before any merge."""

    def setUp(self):
        super().setUp()
        synced = {"ok": True, "skipped": "test"}
        for patch in (mock.patch.object(pull, "open_backend", return_value=(self.store, {})),
                      mock.patch("quenching.specs.commands.fields.open_backend",
                                 return_value=(self.store, {})),
                      mock.patch.object(pull, "sync_store", return_value=synced),
                      mock.patch.object(azure_pull, "sync_store", return_value=synced),
                      mock.patch.object(pull, "boards_gate", return_value={}),
                      mock.patch.object(pull, "azure_repository", return_value=[]),
                      mock.patch.object(pull, "_checks", return_value=("green", github_test.GREEN,
                                                                       "")),
                      mock.patch.object(azure_pull, "origin_remote",
                                        return_value=azure_test.ORIGIN),
                      mock.patch("quenching.config.ci.read", return_value=("required", [])),
                      mock.patch("quenching.git.window.merge_refusal", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_pr(self, provider, action, state="OPEN"):
        """`(exit, payload, what the host was asked to write)` for the head now on the remote."""
        self.git("push", "-q", "--force", "origin", WORK)
        head, writes = self.git("rev-parse", "HEAD"), []
        gh = github_test.Gh(head=WORK, base="main", shas=(head,),
                            states=(state, "MERGED") if state == "OPEN" else (state,))
        pr = {**azure_test.PR, "sourceRefName": f"refs/heads/{WORK}",
              "targetRefName": "refs/heads/main", "lastMergeSourceCommit": {"commitId": head}}
        prs = [pr, pr, {**pr, "status": "completed"}] if state == "OPEN" else [
            {**pr, "status": "completed"}]

        def fake_gh(*argv, stdin=None):
            if argv[:2] in (("pr", "create"), ("pr", "merge")):
                writes.append(argv[1])
            return (0, github_test.URL + "\n", "") if argv[:2] == ("pr", "create") else gh(*argv)

        def fake_az(*argv):
            if argv[:3] == ("repos", "pr", "create"):
                writes.append("create")
                return 0, json.dumps({"pullRequestId": 7, "repository": {
                    "webUrl": "https://dev.azure.com/o/p/_git/r"}}), ""
            if argv[:4] == ("repos", "pr", "policy", "list"):
                return 0, json.dumps([azure_test.BUILD]), ""
            if argv[:3] == ("pipelines", "build", "show"):
                return 0, json.dumps({"triggerInfo": {"pr.sourceSha": head}}), ""
            if argv[0] == "rest":
                writes.append("merge")
                return 0, "{}", ""
            return 0, json.dumps(prs.pop(0) if len(prs) > 1 else prs[0]), ""

        azure = provider == "azure-boards"
        args = SimpleNamespace(action=action, base="main", head=WORK, title="t", body="b",
                               spec=self.spec, json=True, work_item=None, wait=0, number=None,
                               transition_work_items=False, delete_source_branch=False,
                               url=azure_test.URL if azure else github_test.URL)
        with mock.patch.object(pull, "_provider", return_value=provider), \
                mock.patch.object(pull, "_gh", side_effect=fake_gh), \
                mock.patch.object(pull, "_az", side_effect=fake_az), \
                mock.patch.object(azure_pull, "_az", side_effect=fake_az), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(args)
        return code, json.loads(out.getvalue()), writes

    def test_a_covered_head_opens_and_merges(self):
        for provider in ("github", "azure-boards"):
            for action in ("create", "merge"):
                with self.subTest(provider=provider, action=action):
                    self.review()
                    code, said, writes = self.run_pr(provider, action)
                    self.assertEqual((0, [action]), (code, writes), said)

    def test_a_head_no_review_read_opens_nothing_and_merges_nothing(self):
        self.commit("fix(x): 1.2 after a red CI", {GUARD: "x\n"})
        for provider in ("github", "azure-boards"):
            for action in ("create", "merge"):
                with self.subTest(provider=provider, action=action):
                    code, said, writes = self.run_pr(provider, action)
                    self.assertEqual((2, repair_head.CODE, []), (code, said.get("code"), writes))

    def test_a_pr_already_merged_is_still_recorded(self):
        self.commit("fix(x): 1.2 after a red CI", {GUARD: "x\n"})
        for provider in ("github", "azure-boards"):
            with self.subTest(provider=provider):
                self.review()
                code, said, _ = self.run_pr(provider, "merge", "MERGED")
                self.assertEqual((0, True), (code, said["alreadyMerged"]), said)
                self.assertTrue(self.store.read_spec(self.spec)[0]["frontmatter"].get("merge"))


if __name__ == "__main__":
    unittest.main()
