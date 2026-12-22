"""`cq git window` and the merge it holds (spec 2698), over throwaway repositories with a bare
`origin`: the ref is written, compared and swapped on the remote, never only in the clone."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching import git as git_pillar
from quenching.common import identity
from quenching.git import window
from quenching.specs.commands.cli import main as specs_main
from test_git_inventory import Flow, git

DOC = {"backend": "git",
       "shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}},
       "specs": {"release": {"window": {"open": "make shadow"}}}}


class WindowRepo(unittest.TestCase):
    """Specs 11 (`tables/a`) and 12 (`tables/b`) wait on `develop`; release 90 tests them."""

    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        env = {"QUENCHING_USER_CONFIG": os.path.join(self.flow.root, "none.json")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.declare(DOC)
        self.flow.spec("plan/11-a", {"tables/a/model.sql": "1\n", "tables/a/é.sql": "1\n"})
        self.flow.spec("plan/12-b", {"tables/b/model.sql": "1\n"})

    def declare(self, document: dict) -> None:
        path = pathlib.Path(self.repo, ".agents", "quenching.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")

    def cq(self, *argv: str, repo: str | None = None) -> tuple[int, dict]:
        before = os.getcwd()
        os.chdir(repo or self.repo)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = git_pillar.main([*argv, "--json"])
        finally:
            os.chdir(before)
        return code, json.loads(out.getvalue())

    def open(self, release: str = "90", specs: str = "11") -> tuple[int, dict]:
        return self.cq("window", "open", "--spec", release, "--specs", specs)

    def remote_ref(self) -> str:
        return git(self.repo, "ls-remote", "origin", window.REF).strip()

    def branch(self, name: str, files: dict[str, str]) -> str:
        """A pushed branch cut from `develop`; returns its head, unmerged."""
        git(self.repo, "checkout", "-q", "-B", name, "develop")
        for path, text in files.items():
            self.flow.write(path, text)
        sha = self.flow.commit("work")
        git(self.repo, "push", "-q", "-f", "origin", name)
        return sha


class TheRef(WindowRepo):
    def test_open_writes_the_ref_on_the_remote_with_the_members_directories(self):
        code, result = self.open(specs="11,12")
        self.assertEqual(0, code, result)
        self.assertTrue(self.remote_ref())
        opened = result["window"]
        self.assertEqual(("90", ["11", "12"], ["tables/a", "tables/b"]),
                         (opened["spec"], opened["members"], opened["dirs"]))
        code, shown = self.cq("window", "show")
        self.assertEqual((0, True, opened), (code, shown["open"], shown["window"]))
        self.assertEqual({"open": "make shadow", "close": None}, shown["commands"])

    def test_a_directory_a_member_left_by_a_rename_is_in_the_window(self):
        git(self.repo, "checkout", "-q", "-b", "plan/13-c", "develop")
        pathlib.Path(self.repo, "tables/c").mkdir()
        git(self.repo, "mv", "tables/b/model.sql", "tables/c/model.sql")
        self.flow.commit("plan/13-c: 1.1 move")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "-m",
            "Merge pull request #3 from owner/plan/13-c", "plan/13-c")
        self.flow.push()
        self.assertEqual(["tables/b", "tables/c"], self.open(specs="13")[1]["window"]["dirs"])

    def test_a_second_open_is_refused_while_one_is_open(self):
        self.open()
        for release in ("90", "91"):
            code, result = self.open(release, "12")
            self.assertEqual((1, "already-open", "90"),
                             (code, result["reason"], result["window"]["spec"]))

    def test_of_two_concurrent_opens_only_one_wins(self):
        real = window._make

        def raced(repo, document):
            rival = real(repo, {**document, "spec": "91"})
            self.assertTrue(window._swap(repo, rival, None))
            return real(repo, document)

        with mock.patch.object(window, "_make", side_effect=raced):
            code, result = self.open()
        self.assertEqual((1, "lost", "91"), (code, result["reason"], result["window"]["spec"]))

    def test_open_refuses_what_the_inventory_does_not_list_and_the_trunk_flow(self):
        code, result = self.open(specs="11,77")
        self.assertEqual((2, "git-window-not-in-inventory", ["77"]),
                         (code, result["code"], result["specs"]))
        self.assertEqual("git-window-id", self.open(release="../x")[1]["code"])
        self.declare({"backend": "git"})
        self.assertEqual((2, "git-window-trunk"), (lambda c, r: (c, r["code"]))(*self.open()))
        self.assertEqual("", self.remote_ref())

    def test_close_belongs_to_the_release_that_opened(self):
        self.open()
        code, result = self.cq("window", "close", "--spec", "91")
        self.assertEqual((1, "not-owner"), (code, result["reason"]))
        self.assertTrue(self.remote_ref())
        code, result = self.cq("window", "close", "--spec", "90")
        self.assertEqual((0, True), (code, result["closed"]))
        self.assertEqual("", self.remote_ref())
        code, result = self.cq("window", "close", "--spec", "90")
        self.assertEqual((0, False, "absent"), (code, result["closed"], result["reason"]))

    def test_abandon_closes_any_window_and_records_why_on_the_release(self):
        self.open()
        for argv in (["--abandon"], ["--reason", "x"], ["--spec", "90", "--abandon", "--reason", "x"],
                     []):
            self.assertEqual("git-window-close-args", self.cq("window", "close", *argv)[1]["code"])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, specs_main(["--root", self.repo, "new", "A release", "--json"]))
        release = str(json.loads(out.getvalue())["id"])
        self.cq("window", "close", "--spec", "90")
        self.open(release)
        code, result = self.cq("window", "close", "--abandon", "--reason", "release\ncanceled")
        self.assertEqual((0, True, {"ok": True}), (code, result["closed"], result["recorded"]))
        self.assertEqual("", self.remote_ref())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            specs_main(["--root", self.repo, "section", release, "Discoveries"])
        self.assertIn("release canceled", out.getvalue())

    def test_an_abandon_whose_reason_was_not_recorded_says_so(self):
        self.open()
        code, result = self.cq("window", "close", "--abandon", "--reason", "x")
        self.assertEqual((1, True, "record-failed"), (code, result["closed"], result["reason"]))
        self.assertEqual("", self.remote_ref())

    def test_without_an_origin_there_is_no_window(self):
        git(self.repo, "remote", "remove", "origin")
        self.assertEqual("git-window-no-remote", self.cq("window", "show")[1]["code"])

    def test_the_window_commit_crosses_the_identity_gate_with_no_exemption(self):
        self.open()
        sha = self.remote_ref().split("\t")[0]
        line = f"{sha} {sha} {window.REF} {'0' * 40}\n"
        self.assertEqual([], identity.push_findings(self.repo, line, ["t@example.com"]))
        self.assertEqual(2, len(identity.push_findings(self.repo, line, ["other@example.com"])))


if __name__ == "__main__":
    unittest.main()
