"""`cq specs status --no-fetch` resolves no remote, calls no API and writes no cache."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"


class NoFetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-no-fetch-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        self.bin = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "gh.log")
        os.makedirs(self.repo)
        os.makedirs(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as handle:
            handle.write(f'#!/bin/sh\necho "$@" >> {self.log}\nexit 1\n')
        os.chmod(gh, 0o755)
        self.env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"],
                    "XDG_CACHE_HOME": os.path.join(self.tmp, "cache")}
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin",
                        "https://github.com/example/fixture.git"], check=True)

    def status(self):
        run = subprocess.run([sys.executable, str(CQ), "--root", self.repo, "specs", "status",
                              "--spec", "1", "--no-fetch", "--json"],
                             capture_output=True, text=True, env=self.env)
        return run.returncode, json.loads(run.stdout or run.stderr)

    def listing(self):
        run = subprocess.run([sys.executable, str(CQ), "--root", self.repo, "specs", "list",
                              "--no-fetch", "--json"], capture_output=True, text=True, env=self.env)
        return run.returncode, json.loads(run.stdout or run.stderr)

    def declare_git(self):
        os.makedirs(os.path.join(self.repo, ".claude"))
        with open(os.path.join(self.repo, ".claude", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)

    def test_the_github_backend_refuses_without_the_api_or_a_cache(self):
        code, payload = self.status()
        self.assertEqual(2, code)
        self.assertEqual("sp-no-local-read", payload["code"])
        self.assertFalse(os.path.exists(self.log), "gh was called")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cache", "quenching", "github")))

    def test_a_missing_local_ref_is_named_rather_than_an_unknown_id(self):
        self.declare_git()
        code, payload = self.status()
        self.assertEqual(2, code)
        self.assertEqual("sp-no-local-ref", payload["code"])

    def test_the_pending_writes_are_read_without_a_fetch(self):
        self.declare_git()
        doc = os.path.join(self.tmp, "1.md")
        with open(doc, "w") as handle:
            handle.write("---\ntitle: Pending only\n---\n\n## Problem\n\nlocal\n")
        git = ["git", "-C", self.repo]
        env = {**self.env, "GIT_INDEX_FILE": os.path.join(self.tmp, "index"),
               "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.test",
               "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.test"}
        blob = subprocess.run([*git, "hash-object", "-w", doc], capture_output=True, text=True,
                              check=True).stdout.strip()
        subprocess.run([*git, "update-index", "--add", "--cacheinfo", f"100644,{blob},specs/1.md"],
                       check=True, env=env)
        tree = subprocess.run([*git, "write-tree"], capture_output=True, text=True, check=True,
                              env=env).stdout.strip()
        commit = subprocess.run([*git, "commit-tree", tree, "-m", "pending"], capture_output=True,
                                text=True, check=True, env=env).stdout.strip()
        subprocess.run([*git, "update-ref", "refs/quenching/pending/quenching", commit], check=True)
        code, payload = self.status()
        self.assertEqual(0, code, payload)
        self.assertEqual("Pending only", payload["title"])

    def test_list_refuses_like_status_without_a_local_copy(self):
        code, payload = self.listing()
        self.assertEqual(2, code)
        self.assertEqual("sp-no-local-read", payload["code"])
        self.assertFalse(os.path.exists(self.log), "gh was called")

    def test_list_names_a_missing_local_ref(self):
        self.declare_git()
        code, payload = self.listing()
        self.assertEqual(2, code)
        self.assertEqual("sp-no-local-ref", payload["code"])


class ListSkipsTheClaimsFetch(unittest.TestCase):
    def _list(self, *argv):
        import contextlib
        import io
        from unittest import mock

        import _paths  # noqa: F401
        from quenching.specs import claims
        from quenching.specs.backends.memory import MemoryBackend
        from quenching.specs.commands import read as read_module
        from quenching.specs.commands.cli import DISPATCH, build_parser
        from quenching.specs.commands.output import Emitter

        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: A\ndate: 2026-01-01\n---\n\n# A\n\n"
                            "## Problem\n\nx\n")
        backend.has_local_ref = lambda: True
        args = build_parser()[0].parse_args(["list", *argv])
        buf = io.StringIO()
        snap = {"available": True, "scope": "remote", "me": "m", "at": claims.now(),
                "leases": {}}
        with mock.patch.object(read_module, "open_backend", lambda _root: (backend, {})), \
                mock.patch.object(claims, "snapshot", return_value=snap) as taken, \
                contextlib.redirect_stdout(buf):
            DISPATCH["list"](args, "/nowhere", Emitter())
        return taken, json.loads(buf.getvalue())

    def test_no_fetch_reads_no_claims(self):
        taken, payload = self._list("--json", "--no-fetch")
        taken.assert_not_called()
        self.assertIsNone(payload["specs"][0]["claim"])

    def test_without_the_flag_the_claims_are_read(self):
        taken, _ = self._list("--json")
        taken.assert_called_once()


if __name__ == "__main__":
    unittest.main()
