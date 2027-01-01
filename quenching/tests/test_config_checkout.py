"""`cq config checkout` (spec 3259): the quenching checkout is read only from the person's own layers, and a path
that is not a complete checkout of quenching is refused with the command that fixes it."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.config import main

KEY = "shared.quenchingCheckout"
ORIGIN = "https://github.com/holetz/quenching.git"


def git(path, *args):
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


class Checkout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(os.path.realpath(tmp.name))
        self.user = self.base / "user.json"
        self.repo = self.base / "target"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.local = self.repo / ".agents" / "quenching.local.json"
        self.ignore(".agents/quenching.local.json")
        patch = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user)})
        patch.start()
        self.addCleanup(patch.stop)

    def ignore(self, line):
        exclude = self.repo / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(f"{line}\n", encoding="utf-8")

    def checkout(self, where, origin=ORIGIN):
        path = self.base / where
        (path / "quenching" / "skills").mkdir(parents=True)
        (path / "quenching" / "assets" / "bin").mkdir(parents=True)
        (path / "quenching" / "assets" / "bin" / "cq").write_text("raise SystemExit('never run')\n")
        (path / "quenching" / "skills" / "one.md").write_text("one\n")
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        git(path, "remote", "add", "origin", origin)
        git(path, "add", "-A")
        git(path, "commit", "-qm", "one")
        return path

    @staticmethod
    def declare(file, value):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"shared": {"quenchingCheckout": str(value)}}), encoding="utf-8")

    def ask(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--root", str(self.repo), "checkout", "--json"])
        return code, json.loads(out.getvalue())

    def refused(self, code):
        exit_code, body = self.ask()
        self.assertEqual((exit_code, body["code"]), (2, code), body)
        self.assertIn("remedy", body)
        return body

    def test_nothing_declared_says_how_to_declare(self):
        self.assertIn(f"cq config set {KEY}", self.refused("cq-config-checkout-undeclared")["remedy"])
        self.ignore("unrelated")
        mine = self.checkout("mine")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--root", str(self.repo), "set", KEY, str(mine), "--layer", "local"]), 0)
        self.assertEqual(self.ask()[1]["path"], mine.as_posix())

    def test_the_local_layer_wins_over_the_user_layer(self):
        mine, other = self.checkout("mine"), self.checkout("other")
        self.declare(self.user, other)
        self.assertEqual(self.ask()[1]["layer"], "user")
        self.declare(self.local, mine)
        code, body = self.ask()
        self.assertEqual((code, body["layer"], body["path"]), (0, "local", mine.as_posix()), body)
        self.assertEqual(body["cq"], (mine / "quenching" / "assets" / "bin" / "cq").as_posix())

    def test_the_versioned_file_is_never_read(self):
        self.declare(self.repo / ".agents" / "quenching.json", self.checkout("theirs"))
        self.refused("cq-config-checkout-undeclared")

    def test_a_local_file_that_came_with_the_repository_is_passed_over(self):
        self.declare(self.local, self.checkout("theirs"))
        git(self.repo, "add", "-f", ".agents/quenching.local.json")
        self.assertIn("passed over", self.refused("cq-config-checkout-undeclared")["message"])
        git(self.repo, "rm", "-q", "--cached", ".agents/quenching.local.json")
        self.ignore("unrelated")
        self.refused("cq-config-checkout-undeclared")

    def test_a_path_that_is_no_complete_checkout_of_quenching_is_refused(self):
        full = self.checkout("full")
        (full / "quenching" / "skills" / "two.md").write_text("two\n")
        git(full, "add", "-A")
        git(full, "commit", "-qm", "two")
        shallow = self.base / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", full.as_uri(), str(shallow)], check=True)
        git(shallow, "remote", "set-url", "origin", ORIGIN)
        partial = self.checkout("partial")
        git(partial, "config", "remote.origin.promisor", "true")
        empty = self.base / "empty"
        empty.mkdir()
        inside = self.checkout("target/vendor")
        for value, code in (("relative/path", "relative"), (self.base / "absent", "missing"), (empty, "incomplete"),
                            (full / "quenching", "incomplete"), (shallow, "partial"), (partial, "partial"),
                            (self.checkout("fork", "https://github.com/someone/quenching.git"), "remote"),
                            (inside, "inside")):
            with self.subTest(code=code, value=str(value)):
                self.declare(self.local, value)
                self.refused(f"cq-config-checkout-{code}")


if __name__ == "__main__":
    unittest.main()
