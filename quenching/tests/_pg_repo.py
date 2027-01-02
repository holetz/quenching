"""A code repository that declares the Postgres store, over the server of `_postgres`, with the real `cq`.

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
import _postgres

from quenching.specs import backends
from quenching.specs.backends import git, postgres

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
SECRET = "QUENCHING_TEST_PG_SECRET"


def forget() -> None:
    """Drop every store this process holds, as a new process would start."""
    for store, _ in postgres._OPENED.values():
        if store is not None:
            store.close()
    postgres._OPENED.clear()
    backends._BACKEND_CACHE.clear()
    git._STORES.clear()     # a kept git store answers from the tip it read for `git.TIP_MEMO_S`


class PgRepo(unittest.TestCase):
    def setUp(self):
        self.server = _postgres.server()
        self.repository = f"acme/{_postgres.repository()}"
        self.server.run(f"update quenching.repository set name = {_postgres.literal(self.repository)} "
                        f"where name = {_postgres.literal(self.repository.split('/')[1])}")
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.top = pathlib.Path(top.name)
        self.repo, self.origin = self.top / "repo", self.top / "origin.git"
        user = self.top / "user.json"
        user.write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "env", "user": self.server.user, "env": SECRET}}}}), encoding="utf-8")
        binaries = os.path.dirname(self.server.psql)
        env = mock.patch.dict(os.environ, {
            "QUENCHING_USER_CONFIG": str(user), SECRET: self.server.password, "XDG_CACHE_HOME": str(self.top / "cache"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "PATH": binaries + os.pathsep + os.environ["PATH"] if binaries else os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)
        forget()
        self.addCleanup(forget)
        self.git("init", "-q", "--bare", "-b", "main", str(self.origin), cwd=self.top)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.top)
        for key, value in (("user.name", "Ana"), ("user.email", "ana@example.com")):
            self.git("config", key, value)
        self.git("remote", "add", "origin", str(self.origin))
        self.declare()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Declare the store")
        self.git("push", "-q", "origin", "main")
        self.root = str(self.repo)

    def git(self, *argv, cwd=None) -> str:
        return subprocess.run(["git", *argv], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def declaration(self, **database) -> dict:
        return {"backend": "postgres", "specs": {"store": {"postgres": {
            "host": self.server.host, "port": self.server.port, "database": self.server.database,
            "repository": self.repository, **database}}}}

    def declare(self, document=None, **database) -> None:
        (self.repo / ".agents").mkdir(exist_ok=True)
        (self.repo / ".agents" / "quenching.json").write_text(
            json.dumps(self.declaration(**database) if document is None else document), encoding="utf-8")

    def cq(self, *argv, stdin=None, cwd=None) -> tuple[int, dict]:
        done = self.raw(*argv, "--json", stdin=stdin, cwd=cwd)
        try:
            return done.returncode, json.loads(done.stdout)
        except ValueError:
            raise AssertionError(f"{argv}: {done.returncode}\n{done.stdout}\n{done.stderr}") from None

    def raw(self, *argv, stdin=None, cwd=None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, CQ, *argv], cwd=cwd or self.repo, input=stdin, capture_output=True,
                              text=True, encoding="utf-8", timeout=120)

    def ok(self, *argv, stdin=None) -> dict:
        code, answer = self.cq(*argv, stdin=stdin)
        self.assertEqual(0, code, answer)
        return answer

    def has_store_branch(self) -> bool:
        return any("quenching" in self.git("for-each-ref", "--format=%(refname)", cwd=at)
                   for at in (self.repo, self.origin))
