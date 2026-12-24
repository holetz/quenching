"""`cq git state`'s `isolation`: whose checkout this is, over throwaway repositories and an
in-memory store."""
import argparse
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.git.state import cmd_state
from quenching.specs.backends.memory import MemoryBackend

OWN, OTHER = "1", "2"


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
    ("detached", "primary", None, {}, None, OWN, False, "detached"),
    ("detached, linked", "linked", None, {}, None, OWN, False, "detached"),
    ("own hotfix", "primary", "hotfix/1-a", {}, None, OWN, True, "name"),
    ("no spec, primary", "primary", "feature/x", {}, None, OWN, False, "no-spec"),
    ("no spec, slot", "slot", "feature/x", {}, None, OWN, False, "no-spec"),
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
    ("renamed branch", "primary", "fix/1-new", {OWN: "fix/1-gone"}, None, OWN, True, "name"),
    ("record alive elsewhere", "primary", "fix/1-new", {OWN: "kept"}, None, OWN, False,
     "record-elsewhere"),
    ("archived spec's branch", "primary", "plan/9-old", {}, None, OWN, False, "other-spec"),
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
        path = f"{repo}-slot-1" if kind == "slot" else os.path.join(os.path.dirname(repo), "hand")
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
                    self.assertEqual(payload["isolation"], {"own": own, "why": why})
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

    def test_a_store_that_does_not_read_adopts_nothing(self):
        repo = self._repo()
        path = self._checkout(repo, "linked", "feature/x")

        def broken(root):
            raise OSError("unreadable")

        for backend in (broken, lambda root: (None, {"message": "no store"})):
            for spec in (OWN, None):
                self._failed(self._state(path, {}, spec, backend), "store-unreadable")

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


if __name__ == "__main__":
    unittest.main()
