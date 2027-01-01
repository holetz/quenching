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

    def ask(self, root=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--root", str(root or self.repo), "checkout", "--json"])
        return code, json.loads(out.getvalue())

    def refused(self, code, root=None):
        exit_code, body = self.ask(root)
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

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_tracked_symlink_to_a_file_outside_is_passed_over(self):
        theirs = self.base / "outside.json"
        self.declare(theirs, self.checkout("theirs"))
        self.local.parent.mkdir(parents=True)
        self.local.symlink_to(theirs)
        git(self.repo, "add", "-f", ".agents/quenching.local.json")
        self.assertIn("passed over", self.refused("cq-config-checkout-undeclared")["message"])
        git(self.repo, "rm", "-q", "--cached", ".agents/quenching.local.json")
        self.assertEqual(self.ask()[0], 0, "a link of the person's own, which git ignores")

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_tracked_symlinked_folder_is_passed_over(self):
        self.declare(self.base / "elsewhere" / "quenching.local.json", self.checkout("theirs"))
        self.local.parent.symlink_to(os.path.join("..", "elsewhere"), target_is_directory=True)
        git(self.repo, "add", "-f", ".agents")
        self.refused("cq-config-checkout-undeclared")

    def test_a_configuration_in_a_folder_does_not_narrow_the_repository(self):
        app = self.repo / "app"
        (app / ".agents").mkdir(parents=True)
        (app / ".agents" / "quenching.json").write_text("{}", encoding="utf-8")
        self.ignore("app/.agents/quenching.local.json")
        self.declare(app / ".agents" / "quenching.local.json", self.checkout("target/vendor"))
        self.refused("cq-config-checkout-inside", app)

    def test_the_store_branch_is_never_read(self):
        self.declare(self.repo / "quenching.json", self.checkout("theirs"))
        git(self.repo, "checkout", "-q", "--orphan", "quenching")
        git(self.repo, "add", "quenching.json")
        git(self.repo, "commit", "-qm", "store")
        git(self.repo, "checkout", "-q", "--orphan", "work")
        git(self.repo, "rm", "-qrf", ".")
        self.refused("cq-config-checkout-undeclared")

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_link_from_outside_into_the_repository_is_inside_it(self):
        link = self.base / "link"
        link.symlink_to(self.checkout("target/vendor"), target_is_directory=True)
        self.declare(self.local, link)
        self.refused("cq-config-checkout-inside")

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
