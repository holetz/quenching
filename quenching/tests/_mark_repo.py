"""A repository on git whose clone may remember Postgres. No server: a refused store is never reached.

Not named `test*.py`, therefore never collected as a test."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.common import config as config_mod
from quenching.specs import backends
from quenching.specs.backends import git as git_mod
from quenching.specs.backends import postgres as postgres_mod

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
REFUSED = (2, "sp-store-was-postgres")
GIT = json.dumps({"backend": "git"})
POSTGRES = json.dumps({"backend": "postgres", "specs": {"store": {"postgres": {
    "host": "127.0.0.1", "port": 1, "database": "d", "repository": "acme/r"}}}})
#: The texts of a file that says nothing of the store: each one leaves git in force where nobody used Postgres.
SILENT = {"no store": "{}", "conflict": f"<<<<<<< a\n{GIT}\n=======\n{POSTGRES}\n>>>>>>> b\n",
          "byte order mark": "\ufeff" + POSTGRES, "a list": "[]"}


class MarkRepo(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.top = pathlib.Path(top.name).resolve()
        env = mock.patch.dict(os.environ, {
            "QUENCHING_USER_CONFIG": str(self.top / "user.json"), "XDG_CACHE_HOME": str(self.top / "cache"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.new_process)
        self.new_process()
        self.repo, self.origin = self.make("repo")
        self.file = self.repo / ".agents" / "quenching.json"
        self.root = str(self.repo)

    def new_process(self) -> None:
        backends._BACKEND_CACHE.clear()
        git_mod._STORES.clear()
        config_mod._GOVERNED.clear()
        postgres_mod._OPENED.clear()

    def uses(self, at) -> None:
        """A command in `at` opened the Postgres store, and it answered: there is no server here."""
        user = self.top / "user.json"
        user.write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "env", "user": "u", "env": "QUENCHING_MARK_SECRET"}}}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"QUENCHING_MARK_SECRET": "x"}), \
                mock.patch.object(postgres_mod.PostgresBackend, "opens"):
            store, refusal = postgres_mod.open_postgres_backend(str(at))
        self.assertIsNotNone(store, refusal)
        user.unlink()

    def git(self, *argv, cwd=None) -> str:
        return subprocess.run(["git", *argv], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def make(self, name: str) -> tuple[pathlib.Path, pathlib.Path]:
        repo, origin = self.top / name, self.top / f"{name}.git"
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.top)
        self.git("init", "-q", "-b", "main", str(repo), cwd=self.top)
        self.person(repo)
        self.git("remote", "add", "origin", str(origin), cwd=repo)
        (repo / "a.txt").write_text("a", encoding="utf-8")
        self.commit("First", cwd=repo)
        self.git("push", "-q", "origin", "main", cwd=repo)
        return repo, origin

    def person(self, repo) -> None:
        for key, value in (("user.name", "Ana"), ("user.email", "ana@example.com")):
            self.git("config", key, value, cwd=repo)

    def commit(self, subject: str, cwd=None) -> None:
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-q", "-m", subject, cwd=cwd)

    def write(self, text: str, folder=None, home: str = ".agents") -> pathlib.Path:
        path = pathlib.Path(folder or self.repo) / home / "quenching.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def used_postgres(self, folder=None, at=None) -> pathlib.Path:
        """A command in `at` used the Postgres store the file of `folder` names; git tracks nothing of it."""
        path = self.write(POSTGRES, folder)
        self.uses(at or folder or self.repo)
        self.new_process()
        return path

    def cq(self, *argv, cwd=None) -> tuple[int, dict]:
        done = subprocess.run([sys.executable, CQ, *argv, "--json"], cwd=cwd or self.repo, capture_output=True,
                              text=True, encoding="utf-8", timeout=120)
        try:
            return done.returncode, json.loads(done.stdout)
        except ValueError:
            raise AssertionError(f"{argv}: {done.returncode}\n{done.stdout}\n{done.stderr}") from None

    def said(self, *argv, cwd=None) -> tuple[int, str | None]:
        code, answer = self.cq(*argv, cwd=cwd)
        return code, answer.get("code")

    def marks(self, repo=None) -> list[str]:
        """The folders the clone holds a mark of, as the marks say them."""
        folder = pathlib.Path(repo or self.repo) / ".git" / "quenching-postgres"
        return sorted(path.read_text(encoding="utf-8") for path in folder.iterdir()) if folder.is_dir() else []

    def branches(self, *repos) -> bool:
        return any("quenching" in self.git("for-each-ref", "--format=%(refname)", cwd=at)
                   for at in repos or (self.repo, self.origin))

    def refused_everywhere(self, cwd=None, repos=()) -> dict:
        """Reading, writing and sending are refused, and no branch appears."""
        for argv in (("list",), ("new", "Another"), ("push",)):
            code, answer = self.cq("specs", *argv, cwd=cwd)
            self.assertEqual(REFUSED, (code, answer.get("code")), (argv, answer))
        self.assertFalse(self.branches(*repos))
        return answer
