"""`shared.denylistFile`: a repository's private denylist, named by the local or the user layer.

One resolver answers the store write, `cq security leak` and the store sync. A declared list is
required wherever it is read, the versioned file never holds the key, and no answer carries a term.
Every term and path here is the test's own."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching import security
from quenching.common import leak
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli
from quenching.specs.commands.push import sync_store

TERM = "acme-corp"
OTHER = "globex-inc"


def spec(body: str) -> str:
    return f"---\ntitle: guard\n---\n\n## Problem\n\n{body}\n"


class Case(GitStoreFixture):
    """A git store whose home, user layer and lists are the test's own, with the variable unset."""

    def setUp(self):
        super().setUp()
        self.home = pathlib.Path(self.tmp, "home")
        self.home.mkdir()
        self.user = pathlib.Path(self.tmp, "user.json")
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "QUENCHING_USER_CONFIG": str(self.user)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(leak.DENYLIST_ENV, None)
        self.root = self.clone("a")
        self.write(pathlib.Path(self.root, ".agents", "quenching.json"), {"backend": "git"})
        self.terms = self.list_of("terms.txt", TERM)

    def list_of(self, name: str, *terms: str) -> pathlib.Path:
        path = pathlib.Path(self.home, name)
        path.write_text("\n".join(terms) + "\n", encoding="utf-8")
        return path

    @staticmethod
    def write(path: pathlib.Path, document: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")

    def declare(self, value, layer: str = "local") -> None:
        shared = {"shared": {"denylistFile": str(value) if isinstance(value, pathlib.Path) else value}}
        if layer == "user":
            return self.write(self.user, shared)
        name = "quenching.local.json" if layer == "local" else "quenching.json"
        self.write(pathlib.Path(self.root, ".agents", name), {"backend": "git", **shared})

    def refused(self, code: str, text: str = "clean") -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            GitBackend(self.root).create_spec("plans", spec(text))
        err = caught.exception.err
        self.assertEqual((err["code"], err["exit"]), (code, 2), err)
        self.assertNotIn(TERM, json.dumps(err))
        self.assertEqual(self.remote_tip(), "")
        return err

    def leak_gate(self, root: str | None = None) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = security.main(["--root", root or self.root, "leak", "--all", "--json"])
        return code, json.loads(out.getvalue())


class Resolution(Case):
    def test_each_layer_names_the_list_and_the_local_one_wins(self):
        self.declare(self.list_of("user.txt", OTHER), "user")
        self.refused("sp-leak", f"org {OTHER}")
        self.declare("~/terms.txt")
        self.assertEqual(leak.denylist_path(self.root), self.terms)
        self.refused("sp-leak", f"org {TERM}")
        GitBackend(self.root).create_spec("plans", spec(f"org {OTHER}"))

    def test_the_variable_wins_and_a_declaration_makes_its_file_required(self):
        self.declare(self.terms)
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(self.list_of("env.txt", OTHER))}):
            self.refused("sp-leak", f"org {OTHER}")
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(self.home / "none.txt")}):
            self.assertIn("none.txt", self.refused("leak-denylist-missing")["message"])

    def test_with_no_declaration_nothing_changes(self):
        default = self.home / ".config" / "quenching" / "denylist.txt"
        self.assertEqual(leak.denylist_source(self.root), (default, False))
        GitBackend(self.root).create_spec("plans", spec(f"org {TERM}"))
        code, payload = self.leak_gate()
        self.assertEqual((code, payload["code"]), (2, "leak-denylist-missing"))

    def test_a_linked_worktree_reads_the_primary_checkouts_layer(self):
        def git(*argv):
            subprocess.run(["git", *argv], cwd=self.root, check=True, capture_output=True)
        git("add", ".agents/quenching.json")
        git("commit", "-q", "-m", "config")
        self.declare(self.terms)
        for place in (pathlib.Path(self.tmp, "beside"), pathlib.Path(self.root, ".worktrees", "in")):
            with self.subTest(place=place.name):
                git("worktree", "add", "-q", "--detach", str(place))
                self.assertEqual(leak.denylist_source(str(place)), (self.terms, True))
                own = self.list_of("own.txt", OTHER)
                self.write(place / ".agents" / "quenching.local.json",
                           {"shared": {"denylistFile": str(own)}})
                self.assertEqual(leak.denylist_path(str(place)), own)


class Sync(Case):
    """Another worker wrote without the list; this clone's sync is what would publish it."""

    def pending(self, text: str) -> tuple[GitBackend, int]:
        backend = GitBackend(self.root)
        locator = backend.create_spec("plans", spec("clean"))
        self.path = locator.removeprefix("quenching:")
        spec_id = int(locator.rsplit("/", 1)[1].removesuffix(".md"))
        backend.push()
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + text + "\n")
        return backend, spec_id

    def test_a_pending_write_made_without_the_list_is_not_sent(self):
        backend, spec_id = self.pending(f"org {TERM}")
        tip = self.remote_tip()
        self.declare(self.terms)
        for send in (lambda: sync_store(self.root), lambda: self.push_error(backend)):
            err = send()
            self.assertEqual((err["code"], self.remote_tip()), ("sp-leak", tip), err)
            self.assertIn(f"--drop {spec_id}", err["message"])
            self.assertNotIn(TERM, json.dumps(err))
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"].replace(TERM, "the client"))
        self.assertTrue(sync_store(self.root)["ok"])
        self.assertIn("org the client", self.remote_file(self.path))

    def test_a_dropped_write_no_longer_holds_the_sync(self):
        backend, spec_id = self.pending(f"org {TERM}")
        self.declare(self.terms)
        backend.push(drop=(spec_id,))
        self.assertIsNone(backend.pending_state())

    def test_lines_the_remote_already_holds_are_not_judged_again(self):
        backend, spec_id = self.pending(f"legacy {TERM}")
        backend.push()
        self.declare(self.terms)
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + "a clean line\n")
        backend.move_spec(backend.read_spec(spec_id)[0], "archive")
        backend.push()
        self.assertIn("a clean line", self.remote_file(f"specs/archive/{spec_id}.md"))

    def test_a_sync_that_writes_over_a_pending_text_does_not_carry_its_term(self):
        backend, spec_id = self.pending(f"org {TERM}")
        tip = self.remote_tip()
        self.declare(self.terms)
        text = backend.read_spec(spec_id)[0]["text"] + "one more line\n"
        with self.assertRaises(BackendRefusal) as caught:
            backend._store(lambda _view: ({self.path: text}, None), "record")
        self.assertEqual((caught.exception.err["code"], self.remote_tip()), ("sp-leak", tip))

    def test_without_a_declaration_the_sync_judges_nothing_again(self):
        backend, _ = self.pending(f"org {TERM}")
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(self.terms)}):
            self.assertTrue(sync_store(self.root)["ok"])

    def test_a_list_that_went_missing_holds_the_sync(self):
        self.pending("clean")
        self.declare("~/gone.txt")
        self.assertEqual(sync_store(self.root)["code"], "leak-denylist-missing")

    def push_error(self, backend: GitBackend) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            backend.push()
        return caught.exception.err


class Refusals(Case):
    def test_a_declared_list_that_is_missing_or_unreadable_refuses_every_caller(self):
        self.declare("~/gone.txt")
        self.assertIn(str(self.home / "gone.txt"), self.refused("leak-denylist-missing")["message"])
        code, payload = self.leak_gate()
        self.assertEqual((code, payload["code"]), (2, "leak-denylist-missing"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.root, "scrub", "--json"])
        self.assertEqual((code, json.loads(out.getvalue())["code"]), (2, "leak-denylist-missing"))
        self.terms.write_bytes(b"\xff\xfe")
        self.declare(self.terms)
        self.refused("leak-denylist-unreadable")

    def test_an_invalid_expression_is_named_by_its_line_alone(self):
        self.terms.write_text(f"# mine\n({TERM}\n", encoding="utf-8")
        self.declare(self.terms)
        self.assertIn("line 2", self.refused("leak-denylist-unreadable")["message"])

    def test_the_versioned_file_never_holds_the_key(self):
        self.declare(self.terms, "project")
        for env in ({}, {leak.DENYLIST_ENV: str(self.terms)}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assertNotIn("terms.txt", json.dumps(self.refused("leak-denylist-versioned")))
        code, payload = self.leak_gate()
        self.assertEqual((code, payload["code"]), (2, "leak-denylist-versioned"))
        self.assertNotIn("terms.txt", json.dumps(payload))

    def test_a_path_that_is_not_absolute_or_that_git_could_commit_is_refused(self):
        for value in ("terms.txt", "", None, 3):
            with self.subTest(value=value):
                self.declare(value)
                self.refused("leak-denylist-invalid")
        inside = pathlib.Path(self.root, "terms.txt")
        inside.write_text(f"{TERM}\n", encoding="utf-8")
        self.declare(inside)
        self.refused("leak-denylist-inside")
        pathlib.Path(self.root, ".git", "info", "exclude").write_text("/terms.txt\n", encoding="utf-8")
        self.refused("sp-leak", f"org {TERM}")

    def test_a_broken_layer_that_cites_the_key_refuses(self):
        path = pathlib.Path(self.root, ".agents", "quenching.local.json")
        path.write_text('{"shared": {"denylistFile": "~/terms.txt",}', encoding="utf-8")
        self.refused("leak-denylist-invalid")
        path.write_text('{"shared": {', encoding="utf-8")
        GitBackend(self.root).create_spec("plans", spec("clean"))


if __name__ == "__main__":
    unittest.main()
