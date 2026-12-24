"""`cq git state`'s `isolation`: whose checkout this is, over throwaway repositories and an
in-memory store."""
import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.git.state import cmd_state
from quenching.specs.backends.memory import MemoryBackend

OWN, OTHER = "1", "2"
CQ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "bin", "cq")


def _git(cwd, *argv):
    subprocess.run(["git", "-C", cwd, *argv], check=True, capture_output=True)


# (row, checkout, branch, records {id: work}, marking, spec asked, own, why)
TABLE = (
    ("base", "primary", "main", {}, None, OWN, False, "base"),
    ("base, no spec", "primary", "main", {}, None, None, False, "base"),
    ("base in a linked worktree", "linked", "main", {}, None, OWN, False, "base"),
    ("own branch", "primary", "fix/1-a", {}, None, OWN, True, "name"),
    ("another spec's branch", "primary", "perf/2-b", {}, None, OWN, False, "other-spec"),
    ("another spec's branch, linked", "linked", "perf/2-b", {}, None, OWN, False, "other-spec"),
    ("own slot resumed", "slot", "fix/1-a", {OWN: "fix/1-a"}, None, OWN, True, "record"),
    ("another spec's slot", "slot", "perf/2-b", {OTHER: "perf/2-b"}, None, OWN, False, "other-spec"),
    ("own inside slot resumed", "inside", "fix/1-a", {OWN: "fix/1-a"}, None, OWN, True, "record"),
    ("another spec's inside slot", "inside", "perf/2-b", {}, None, OWN, False, "other-spec"),
    ("detached", "primary", None, {}, None, OWN, False, "detached"),
    ("detached, linked", "linked", None, {}, None, OWN, False, "detached"),
    ("own hotfix", "primary", "hotfix/1-a", {}, None, OWN, True, "name"),
    ("no spec, primary", "primary", "feature/x", {}, None, OWN, False, "no-spec"),
    ("no spec, slot", "slot", "feature/x", {}, None, OWN, False, "no-spec"),
    ("no spec, inside slot", "inside", "feature/x", {}, None, OWN, False, "no-spec"),
    ("no spec, hand or harness worktree", "linked", "feature/x", {}, None, OWN, True, "linked"),
    ("no spec, no id asked", "primary", "feature/x", {}, None, None, True, "work-branch"),
    ("dated name", "primary", "chore/2026-12-17-note", {}, None, None, True, "work-branch"),
    ("spec branch, no id asked", "primary", "plan/2-b", {}, None, None, False, "other-spec"),
    ("unknown prefix", "primary", "feature/2-x", {}, None, None, False, "other-spec"),
    ("no handle", "linked", "fix/2", {}, None, OWN, False, "other-spec"),
    ("another spec's custom record", "linked", "my-work", {OTHER: "my-work"}, None, OWN, False,
     "other-spec"),
    ("custom record, no id asked", "primary", "my-work", {OTHER: "my-work"}, None, None, False,
     "other-spec"),
    ("own custom record", "primary", "my-work", {OWN: "my-work"}, None, OWN, True, "record"),
    ("marked", "primary", "my-work", {}, OWN, OWN, True, "marking"),
    ("marked by another", "primary", "my-work", {}, OTHER, OWN, False, "other-spec"),
    ("renamed or unfetched", "primary", "fix/1-new", {OWN: "fix/1-gone"}, None, OWN, False,
     "record-unseen"),
    ("unseen record, marked", "primary", "my-work", {OWN: "fix/1-gone"}, OWN, OWN, False,
     "record-unseen"),
    ("unseen record, harness worktree", "linked", "feature/x", {OWN: "fix/1-gone"}, None, OWN,
     False, "record-unseen"),
    ("unseen record, on the base", "primary", "main", {OWN: "fix/1-gone"}, None, OWN, False,
     "record-unseen"),
    ("record alive elsewhere", "primary", "fix/1-new", {OWN: "kept"}, None, OWN, False,
     "record-elsewhere"),
    ("archived spec's branch", "primary", "plan/9-old", {}, None, OWN, False, "other-spec"),
    ("archived spec's branch, no id", "primary", "plan/9-old", {}, None, None, False,
     "other-spec"),
    ("own year", "primary", "release/2024-12", {}, None, None, True, "work-branch"),
    ("own bug number", "primary", "fix/404-page", {}, None, None, True, "work-branch"),
    ("own issue number", "linked", "issue/77", {}, None, None, True, "work-branch"),
    ("bug number, id asked", "primary", "fix/404-page", {}, None, OWN, False, "other-spec"),
    ("unknown spec asked", "primary", "feature/x", {}, None, "77", False, "spec-unknown"),
)


class Isolation(unittest.TestCase):
    def _repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = os.path.join(tmp.name, "repo")
        os.mkdir(repo)
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "-c", "user.email=t@e", "-c", "user.name=T", "commit", "-q",
             "--allow-empty", "-m", "c")
        _git(repo, "branch", "kept")
        return repo

    def _checkout(self, repo, kind, branch):
        if kind == "primary":
            _git(repo, "checkout", "-q", *(["--detach"] if branch is None else ["-B", branch]))
            return repo
        path = {"slot": f"{repo}-slot-1",
                "inside": os.path.join(repo, ".worktrees", "repo-slot-1"),
                "linked": os.path.join(os.path.dirname(repo), "hand")}[kind]
        if branch == "main":
            _git(repo, "checkout", "-q", "--detach")
            _git(repo, "worktree", "add", "-q", path, branch)
        else:
            _git(repo, "worktree", "add", "-q",
                 *(["--detach", path] if branch is None else ["-b", branch, path]))
        return path

    def _state(self, cwd, records, spec, backend=None):
        store = MemoryBackend()
        # ids 1 and 2 are the specs asked about; 9 is archived.
        for sid in range(1, 10):
            work = records.get(str(sid))
            branch = f"branch: {{base: main, work: {work}}}\n" if work else ""
            store.docs[sid] = ("archive" if sid == 9 else "plans",
                               f"---\ntitle: t\n{branch}---\n# t\n")
        out = io.StringIO()
        before = os.getcwd()
        os.chdir(cwd)
        try:
            with mock.patch("quenching.git.isolation.open_backend",
                            backend or (lambda root: (store, {}))), redirect_stdout(out):
                cmd_state(argparse.Namespace(json=True, spec=spec))
        finally:
            os.chdir(before)
        return json.loads(out.getvalue())

    def test_table(self):
        for row, kind, branch, records, marking, spec, own, why in TABLE:
            for dirty in (False, True):
                with self.subTest(row=row, dirty=dirty):
                    repo = self._repo()
                    path = self._checkout(repo, kind, branch)
                    if marking:
                        _git(repo, "config", f"branch.{branch}.description",
                             f"note\nquenching-specs: {marking}")
                    if dirty:
                        with open(os.path.join(path, "dirt"), "w", encoding="utf-8") as fh:
                            fh.write("x")
                    payload = self._state(path, records, spec)
                    expected = {"own": own, "why": why}
                    if why.startswith("record-"):
                        expected["work"] = records[OWN]
                    self.assertEqual(payload["isolation"], expected)
                    self.assertEqual(payload["complete"], why != "spec-unknown")

    def test_release_branch_is_never_own(self):
        repo = self._repo()
        os.mkdir(os.path.join(repo, ".agents"))
        with open(os.path.join(repo, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"shared": {"git": {"integrationBranch": "develop",
                                          "releaseBranch": "main"}}}, fh)
        payload = self._state(repo, {OWN: "main"}, OWN)
        self.assertEqual(payload["isolation"], {"own": False, "why": "release"})

    def _failed(self, payload, why):
        self.assertEqual(payload["isolation"], {"own": False, "why": why})
        self.assertFalse(payload["complete"])
        self.assertTrue(payload["errors"])

    def test_a_store_that_fails_with_a_spec_adopts_nothing(self):
        repo = self._repo()
        path = self._checkout(repo, "linked", "feature/x")
        for backend in (self._raises, lambda root: (None, {"message": "no store"})):
            self._failed(self._state(path, {}, OWN, backend), "store-unreadable")

    @staticmethod
    def _raises(root):
        raise OSError("unreadable")

    def test_without_a_spec_a_store_that_fails_leaves_the_branch_to_decide(self):
        repo = self._repo()
        path = self._checkout(repo, "primary", "plan/2-b")
        for backend, complete in (
                (lambda root: (None, {"code": "sp-provider-unknown", "message": "no store"}), True),
                (lambda root: (None, {"code": "sp-git-no-remote", "message": "no store"}), True),
                (lambda root: (None, {"code": "sp-config-unknown-backend", "message": "x"}), False),
                (self._raises, False)):
            payload = self._state(path, {}, None, backend)
            self.assertEqual(payload["isolation"], {"own": True, "why": "work-branch"})
            self.assertEqual(payload["complete"], complete)
            self.assertEqual([e["read"] for e in payload["errors"]], ["specs read"])

    def test_a_marking_or_git_read_that_fails_adopts_nothing(self):
        from quenching.git import isolation

        repo = self._repo()
        path = self._checkout(repo, "linked", "feature/x")
        real = isolation._run
        for argv, why in (("config", "marking-unreadable"), ("rev-parse", "git-unreadable")):
            def run(cwd, *args, env=None, argv=argv):
                return (128, "") if args[0] == argv else real(cwd, *args, env=env)

            with mock.patch.object(isolation, "_run", run):
                self._failed(self._state(path, {}, OWN), why)


class RealStore(unittest.TestCase):
    """A git store over a local bare origin, and a second clone of it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.origin = os.path.join(tmp.name, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        self.first = self._clone("first")
        os.makedirs(os.path.join(self.first, ".agents"))
        with open(os.path.join(self.first, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"backend": "git"}, fh)
        _git(self.first, "add", ".")
        _git(self.first, "commit", "-q", "-m", "c")
        _git(self.first, "push", "-q", "origin", "HEAD:main")

    def _clone(self, name):
        path = os.path.join(self.tmp, name)
        subprocess.run(["git", "clone", "-q", self.origin, path], check=True, capture_output=True)
        _git(path, "config", "user.email", "t@e")
        _git(path, "config", "user.name", "T")
        return path

    def _state(self, cwd, *argv):
        done = subprocess.run([sys.executable, CQ, "git", "state", "--json", *argv], cwd=cwd,
                              check=True, capture_output=True, text=True, encoding="utf-8")
        return json.loads(done.stdout)

    def _store(self, record):
        """Push one live spec, numbered 1, to the store branch."""
        work = self._clone("store")
        _git(work, "checkout", "-q", "--orphan", "quenching")
        _git(work, "rm", "-q", "-rf", ".")
        os.makedirs(os.path.join(work, "specs"))
        with open(os.path.join(work, "specs", "1.md"), "w", encoding="utf-8") as fh:
            fh.write(f"---\ntitle: t\n{record}---\n# t\n")
        _git(work, "add", "specs")
        _git(work, "commit", "-q", "-m", "s")
        _git(work, "push", "-q", "origin", "quenching")

    def test_a_record_only_on_origin_is_unseen_until_fetched(self):
        self._store("branch: {base: main, work: fix/1-a}\n")
        second = self._clone("second")
        hand = os.path.join(self.tmp, "hand")
        _git(second, "worktree", "add", "-q", "-b", "feature/x", hand)
        _git(self.first, "checkout", "-q", "-b", "fix/1-a")
        _git(self.first, "push", "-q", "origin", "fix/1-a")
        unseen = {"own": False, "why": "record-unseen", "work": "fix/1-a"}
        self.assertEqual(self._state(hand, "--spec", "1")["isolation"], unseen)
        _git(second, "fetch", "-q", "origin")
        self.assertEqual(self._state(hand, "--spec", "1")["isolation"],
                         {**unseen, "why": "record-elsewhere"})

    def test_a_repository_with_no_store_branch_is_complete(self):
        _git(self.first, "checkout", "-q", "-b", "fix/404-page")
        payload = self._state(self.first)
        self.assertEqual(payload["isolation"], {"own": True, "why": "work-branch"})
        self.assertEqual((payload["complete"], payload["errors"]), (True, []))

    def test_a_broken_store_ref_is_said(self):
        self._store("")
        _git(self.first, "checkout", "-q", "-b", "plan/1-a")
        self.assertEqual(self._state(self.first)["isolation"]["why"], "other-spec")
        # An origin that does not answer, so no fetch repairs the ref.
        _git(self.first, "remote", "set-url", "origin", os.path.join(self.tmp, "gone"))
        ref = os.path.join(self.first, ".git", "refs", "remotes", "origin", "quenching")
        for content in ("garbage\n", "1" * 40 + "\n"):
            os.makedirs(os.path.dirname(ref), exist_ok=True)
            with open(ref, "w", encoding="utf-8") as fh:
                fh.write(content)
            payload = self._state(self.first)
            self.assertFalse(payload["complete"], content)
            self.assertEqual([e["read"] for e in payload["errors"]], ["specs read"], content)


if __name__ == "__main__":
    unittest.main()
