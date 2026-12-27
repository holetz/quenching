"""`cq git window` and the merge it holds (spec 2698), over throwaway repositories with a bare
`origin`: the ref is written, compared and swapped on the remote, never only in the clone."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching import git as git_pillar
from quenching.common import identity
from quenching.git import azure_pull, pull, window
from quenching.mcp import cli as mcp_cli
from quenching.specs.commands.cli import main as specs_main
from test_git_azure_merge import BUILD, ORIGIN, PR as AZURE_PR, URL as AZURE_URL
from test_git_inventory import Flow, git

DOC = {"backend": "git",
       "shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main",
                          "generated": ["gen/**"]}},
       "specs": {"release": {"window": {"open": "make shadow", "ignore": ["shared/**", "reg.yml"]}}}}


GIT = DOC["shared"]["git"]
MALFORMED_FLOWS = (
    ([], "`shared` must be"), ("develop", "`shared` must be"), ({"git": []}, "`shared.git` must be"),
    ({"git": {**GIT, "integrationBranch": 7}}, "integrationBranch"),
    ({"git": {**GIT, "integrationBranch": ""}}, "integrationBranch"),
    ({"git": {**GIT, "integrationBranch": "  "}}, "integrationBranch"),
    ({"git": {**GIT, "releaseBranch": ["main"]}}, "releaseBranch"))
MALFORMED_WINDOWS = ({"files": [1]}, {"files": [["tables/a/model.sql"]]}, {"files": [{}]},
                     {"files": None}, {"members": [None]}, {"members": "11"}, {"spec": 90})


class WindowRepo(unittest.TestCase):
    """Specs 11 (`tables/a`) and 12 (`tables/b`) wait on `develop`; release 90 tests them. Both
    change the shared `reg.yml` and 11 a generated and a shared file, never compared."""

    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        env = {"QUENCHING_USER_CONFIG": os.path.join(self.flow.root, "none.json")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.declare(DOC)
        self.flow.spec("plan/11-a", {"tables/a/model.sql": "1\n", "tables/a/é.sql": "1\n",
                                     "gen/a/out.json": "1\n", "shared/a.txt": "1\n",
                                     "reg.yml": "a\n"})
        self.flow.spec("plan/12-b", {"tables/b/model.sql": "1\n", "reg.yml": "a\nb\n"})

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

    def open_legacy(self) -> None:
        """A window as `open` wrote it before spec 2739: directories, no `files`."""
        document = {"spec": "90", "members": ["11"], "dirs": ["tables/a"],
                    "openedAt": "2026-12-22T00:00:00Z", "openedBy": "m:-"}
        self.assertTrue(window._swap(self.repo, window._make(self.repo, document), None))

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
    def test_open_writes_the_ref_on_the_remote_with_the_members_files(self):
        code, result = self.open(specs="11,12")
        self.assertEqual(0, code, result)
        self.assertTrue(self.remote_ref())
        opened = result["window"]
        self.assertEqual(
            ("90", ["11", "12"], ["tables/a/model.sql", "tables/a/é.sql", "tables/b/model.sql"]),
            (opened["spec"], opened["members"], opened["files"]))
        self.assertNotIn("dirs", opened)
        code, shown = self.cq("window", "show")
        self.assertEqual((0, True, opened), (code, shown["open"], shown["window"]))
        self.assertEqual({"open": "make shadow", "close": None}, shown["commands"])
        self.assertEqual({"generated": ["gen/**"], "ignore": ["shared/**", "reg.yml"]},
                         shown["notCompared"])

    def test_show_fills_the_id_of_the_open_release_and_only_then(self):
        commands = {"open": "make shadow R={id}", "close": "make unshadow R={id}"}
        self.declare({**DOC, "specs": {"release": {"window": commands}}})
        absent = ({"open": None, "close": None}, commands)
        shown = self.cq("window", "show")[1]
        self.assertEqual(absent, (shown["commands"], shown["templates"]))
        self.open()
        shown = self.cq("window", "show")[1]
        self.assertEqual({"open": "make shadow R=90", "close": "make unshadow R=90"},
                         shown["commands"])
        self.assertNotIn("templates", shown)
        shell = {"open": "make shadow R=${id}", "close": "make unshadow"}
        self.declare({**DOC, "specs": {"release": {"window": shell}}})
        shown = self.cq("window", "show")[1]
        self.assertEqual((shell, False), (shown["commands"], "templates" in shown))
        self.declare({**DOC, "specs": {"release": {"window": commands}}})
        for ident in ("90;id", "abc", "\u0663"):   # the ref comes from the remote
            document = {"spec": ident, "members": ["11"], "files": []}
            self.assertTrue(window._swap(self.repo, window._make(self.repo, document),
                                         window._remote_sha(self.repo)))
            shown = self.cq("window", "show")[1]
            self.assertEqual(absent, (shown["commands"], shown["templates"]), ident)

    def test_a_malformed_ignore_opens_no_window(self):
        self.declare({**DOC, "specs": {"release": {"window": {"ignore": "shared/**"}}}})
        code, result = self.open()
        self.assertEqual(2, code)
        self.assertIn("specs.release.window.ignore", result["message"])
        self.assertEqual("", self.remote_ref())

    def test_both_names_of_a_file_a_member_renamed_are_in_the_window(self):
        git(self.repo, "checkout", "-q", "-b", "plan/13-c", "develop")
        pathlib.Path(self.repo, "tables/c").mkdir()
        git(self.repo, "mv", "tables/b/model.sql", "tables/c/model.sql")
        self.flow.commit("plan/13-c: 1.1 move")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "-m",
            "Merge pull request #3 from owner/plan/13-c", "plan/13-c")
        self.flow.push()
        self.assertEqual(["tables/b/model.sql", "tables/c/model.sql"],
                         self.open(specs="13")[1]["window"]["files"])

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

    def test_open_refuses_a_member_the_primary_matches_by_patch_alone(self):
        self.declare({**DOC, "shared": {"git": {**GIT, "promotion": "selective"}}})
        sha = git(self.repo, "rev-parse", "origin/develop^^2").strip()   # the commit of 11
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(sha, trailer=False)
        code, result = self.open(specs="11,12")
        self.assertEqual((2, "git-window-doubtful-spec", ["11"]),
                         (code, result["code"], result["specs"]), result)
        self.assertIn(sha, result["remedy"])
        self.assertEqual("", self.remote_ref())

    def test_open_accepts_a_partial_doubt_and_names_it(self):
        self.declare({**DOC, "shared": {"git": {**GIT, "promotion": "selective"}}})
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "checkout", "-q", "-b", "plan/55-z")
        self.flow.write("z/1.txt", "1\n")
        first = self.flow.commit("plan/55-z: 1.1 one")
        self.flow.write("z/2.txt", "2\n")
        self.flow.commit("plan/55-z: 1.2 two")
        git(self.repo, "checkout", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge branch 'plan/55-z'", "plan/55-z")
        self.flow.push()
        self.flow.hotfix({"m.txt": "m\n"})
        self.flow.copy(first, trailer=False)
        code, result = self.open(specs="55")
        self.assertEqual((0, {"55": [first]}), (code, result.get("doubts")), result)
        self.assertIn("cq git inventory --doubts", result["note"])
        self.cq("window", "close", "--spec", "90")
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                git_pillar.main(["window", "open", "--spec", "90", "--specs", "55"])
        finally:
            os.chdir(before)
        self.assertIn("in doubt on the primary: 55", out.getvalue())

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
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                mock.patch("sys.stdin", io.StringIO("")):
            self.assertEqual(0, specs_main(["--root", self.repo, "new", "A release", "--json"]))
        release = str(json.loads(out.getvalue())["id"])
        self.cq("window", "close", "--spec", "90")
        self.open(release)
        code, result = self.cq("window", "close", "--abandon", "--reason", "release\ncanceled")
        self.assertEqual((0, True, {"ok": True}), (code, result["closed"], result["recorded"]))
        self.assertEqual("", self.remote_ref())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            specs_main(["--root", self.repo, "section", release, "Execution"])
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


class TheMerge(WindowRepo):
    """`pr merge` on both providers against a real window; `gh` and `az` are stubbed."""

    URL = "https://github.com/o/r/pull/7"

    def github(self, branch: str, head: str, base: str | list = "develop", fork: bool = False,
               argv: tuple = (), pending=lambda: False):
        """A `base` list is read at each view, so a test may retarget the PR midway."""
        bases = base if isinstance(base, list) else [base]
        self.calls = []

        def gh(*argv, **_kwargs):
            self.calls.append(argv)
            if argv[:2] == ("pr", "merge"):
                return 0, "", ""
            if argv[:2] == ("pr", "checks"):
                bucket = "pending" if pending() else "pass"
                return 0, json.dumps([{"name": "gate", "bucket": bucket}]), ""
            view = {"headRefOid": head, "mergeStateStatus": "CLEAN", "baseRefName": bases[0],
                    "headRefName": branch, "isCrossRepository": fork}
            if argv[-1] == "state,url":
                return 0, json.dumps({"state": "OPEN", "url": self.URL}), ""
            merged = any(c[:2] == ("pr", "merge") for c in self.calls)
            state = {"state": "MERGED" if merged else "OPEN"}
            return 0, json.dumps(state if "state" in argv else view), ""

        # The fixture's branches are not at the simulated head; `test_git_pr_checks_head.py`
        # proves that comparison.
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_head_on_remote", return_value={}), \
                mock.patch.object(pull, "sync_store", return_value={"ok": True}):
            return self.cq("pr", "merge", "--url", self.URL, *argv)

    def azure(self, branch: str, head: str, argv: tuple = (), pending=lambda: False, **extra):
        pr = {**AZURE_PR, "sourceRefName": f"refs/heads/{branch}",
              "targetRefName": "refs/heads/develop",
              "lastMergeSourceCommit": {"commitId": head}, **extra}
        reads = iter([pr, pr, {**pr, "status": "completed"}])
        self.calls = []

        def az(*argv):
            self.calls.append(argv)
            if argv[:4] == ("repos", "pr", "policy", "list"):
                build = {**BUILD, "status": "running"} if pending() else BUILD
                return 0, json.dumps([build]), ""
            if argv[:3] == ("pipelines", "build", "show"):
                return 0, json.dumps({"triggerInfo": {"pr.sourceSha": head}}), ""
            return 0, "{}" if argv[0] == "rest" else json.dumps(next(reads)), ""

        with mock.patch.object(azure_pull, "_az", side_effect=az), \
                mock.patch.object(azure_pull, "origin_remote", return_value=ORIGIN), \
                mock.patch.object(pull, "_head_on_remote", return_value={}), \
                mock.patch.object(azure_pull, "sync_store", return_value={"ok": True}):
            return self.cq("pr", "merge", "--url", AZURE_URL, *argv)

    def during_the_wait(self, provider: str, branch: str, head: str, happen):
        """Merge with a CI that is still running; `happen` runs while the verb waits for it."""
        checks = []

        def wait(_seconds):
            happen()

        def first_time():
            checks.append(1)
            return len(checks) == 1

        # Only the verbs' own clock: `subprocess` also sleeps while a slow git finishes.
        clock = SimpleNamespace(monotonic=time.monotonic, sleep=wait)
        with mock.patch.object(pull, "time", clock), mock.patch.object(azure_pull, "time", clock), \
                contextlib.redirect_stderr(io.StringIO()):
            return provider(branch, head, argv=("--wait", "60"), pending=first_time)

    def merge_calls(self) -> list:
        return [c for c in self.calls if c[:2] == ("pr", "merge") or c[0] == "rest"]

    def test_a_window_opened_during_the_ci_wait_holds_the_merge_on_both_providers(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for merge in (self.github, self.azure):
            with self.subTest(provider=merge.__name__):
                self.cq("window", "close", "--spec", "90")
                code, result = self.during_the_wait(merge, "plan/20-x", head, self.open)
                self.assertEqual((1, False, "release-window", ["tables/a/model.sql"]),
                                 (code, result["ok"], result.get("reason"), result.get("files")))
                self.assertEqual([], self.merge_calls())

    def test_a_window_unreadable_after_the_ci_wait_never_merges(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for merge in (self.github, self.azure):
            with mock.patch.object(window, "_remote_sha",
                                   side_effect=[None, window.WindowError("offline")]):
                code, result = self.during_the_wait(merge, "plan/20-x", head, lambda: None)
            self.assertEqual((1, "release-window-unreadable"), (code, result.get("reason")))
            self.assertEqual([], self.merge_calls())

    def test_a_pr_retargeted_to_the_integration_during_the_wait_is_judged_by_its_new_base(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        base = ["main"]
        code, result = self.during_the_wait(
            lambda *a, **k: self.github(*a, base=base, **k), "plan/20-x", head,
            lambda: base.__setitem__(0, "develop"))
        self.assertEqual((1, "release-window"), (code, result.get("reason")))
        self.assertEqual([], self.merge_calls())

    def test_the_window_is_read_twice_and_never_without_an_integration_branch(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for document, reads in ((DOC, 2), ({"backend": "git"}, 0)):
            self.declare(document)
            for merge in (self.github, self.azure):
                with mock.patch.object(window, "_remote_sha", return_value=None) as remote:
                    self.assertEqual(0, merge("plan/20-x", head)[0])
                self.assertEqual(reads, remote.call_count)

    def test_a_pr_touching_a_held_file_waits_on_both_providers(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n", "notes/x.txt": "x\n"})
        for merge in (self.github, self.azure):
            code, result = merge("plan/20-x", head)
            self.assertEqual((1, False, "release-window", ["tables/a/model.sql"], "90"),
                             (code, result["ok"], result["reason"], result["files"],
                              result["window"]["spec"]))
            self.assertIn("opened by", result["message"])
            self.assertFalse([c for c in self.calls if "checks" in c or "policy" in c
                              or c[:2] == ("pr", "merge") or c[0] == "rest"], self.calls)

    def test_a_held_file_moved_elsewhere_is_held(self):
        self.open()
        git(self.repo, "checkout", "-q", "-b", "plan/20-x", "develop")
        pathlib.Path(self.repo, "elsewhere").mkdir()
        git(self.repo, "mv", "tables/a/model.sql", "elsewhere/model.sql")
        head = self.flow.commit("work")
        git(self.repo, "push", "-q", "origin", "plan/20-x")
        self.assertEqual(["tables/a/model.sql"], self.github("plan/20-x", head)[1]["files"])

    def test_the_head_is_fetched_when_this_clone_lacks_it(self):
        other = os.path.join(self.flow.root, "other")
        git(self.flow.root, "clone", "-q", self.flow.bare, other)
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        os.makedirs(os.path.join(other, ".agents"))
        pathlib.Path(other, ".agents", "quenching.json").write_text(json.dumps(DOC),
                                                                    encoding="utf-8")
        self.repo = other
        self.assertEqual("release-window", self.github("plan/20-x", head)[1]["reason"])

    def test_a_malformed_ignore_never_merges(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/b/other.sql": "2\n"})
        self.declare({**DOC, "specs": {"release": {"window": {"ignore": "shared/**"}}}})
        for merge in (self.github, self.azure):
            self.assert_unreadable(merge("plan/20-x", head), "specs.release.window.ignore")

    def test_a_pr_of_only_generated_or_ignored_files_merges(self):
        self.open()
        head = self.branch("plan/20-x", {"gen/a/out.json": "2\n", "shared/a.txt": "2\n",
                                         "reg.yml": "c\n"})
        for merge in (self.github, self.azure):
            self.assertEqual(0, merge("plan/20-x", head)[0])

    def test_a_window_with_directories_is_judged_by_directory_until_it_closes(self):
        self.open_legacy()
        inside = self.branch("plan/20-x", {"tables/a/other.sql": "2\n"})
        outside = self.branch("plan/21-y", {"tables/b/other.sql": "2\n", "shared/a.txt": "2\n"})
        for merge in (self.github, self.azure):
            code, result = merge("plan/20-x", inside)
            self.assertEqual((1, "release-window", ["tables/a"]),
                             (code, result["reason"], result["dirs"]))
            self.assertNotIn("files", result)
            self.assertEqual(0, merge("plan/21-y", outside)[0])
        self.assertEqual(["tables/a"], self.cq("window", "show")[1]["window"]["dirs"])
        self.assertTrue(self.cq("window", "close", "--spec", "90")[1]["closed"])

    def test_a_pr_with_other_files_of_the_directory_and_one_into_the_primary_merge(self):
        self.open()
        outside = self.branch("plan/20-x", {"tables/a/other.sql": "2\n"})
        self.assertEqual(0, self.github("plan/20-x", outside)[0])
        self.assertEqual(0, self.azure("plan/20-x", outside)[0])
        inside = self.branch("plan/21-y", {"tables/a/model.sql": "2\n"})
        self.assertEqual(0, self.github("plan/21-y", inside, base="main")[0])

    def test_the_back_merge_and_a_member_pass_and_a_fork_never_does(self):
        self.open()
        for branch in ("main", "plan/11-a", "fix/11-again"):
            head = self.branch(f"tmp-{branch.replace('/', '-')}", {"tables/a/model.sql": "2\n"})
            self.assertEqual(0, self.github(branch, head)[0], branch)
            self.assertEqual(0, self.azure(branch, head)[0], branch)
            self.assertEqual("release-window", self.github(branch, head, fork=True)[1]["reason"])
            self.assertEqual("release-window",
                             self.azure(branch, head, forkSource={"name": "f"})[1]["reason"])

    def test_without_a_window_the_merge_makes_the_calls_it_made_before(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        self.assertEqual(0, self.github("plan/20-x", head)[0])
        self.assertEqual([("pr", "view"), ("pr", "view"), ("pr", "checks"), ("pr", "view"),
                          ("pr", "merge"), ("pr", "view")], [c[:2] for c in self.calls])

    def truncate_config(self) -> None:
        pathlib.Path(self.repo, ".agents", "quenching.json").write_text('{"backend": ',
                                                                        encoding="utf-8")

    def write_window(self, **fields) -> None:
        """Replace the open window by one whose document carries `fields`."""
        document = {"spec": "90", "members": ["11"], "files": ["tables/a/model.sql"],
                    "openedAt": "2026-12-22T00:00:00Z", "openedBy": "m:-", **fields}
        self.assertTrue(window._swap(self.repo, window._make(self.repo, document),
                                     window._remote_sha(self.repo)))

    def test_a_window_with_a_wrong_type_never_merges(self):
        head = self.branch("topic", {"tables/a/model.sql": "2\n"})
        for fields in MALFORMED_WINDOWS:
            self.write_window(**fields)
            for merge in (self.github, self.azure):
                with self.subTest(fields=fields, provider=merge.__name__):
                    self.assert_unreadable(merge("topic", head), "no readable window.json")
            with self.subTest(fields=fields, verb="check"):
                code, result = self.cq("window", "check", "--base", "develop", "--head", head,
                                       "--source", "topic")
                self.assertEqual((1, True, "release-window-unreadable"),
                                 (code, result["held"], result["reason"]))

    def raw_window(self, text: bytes | None) -> str:
        """Put a window whose `window.json` is `text` on the remote, or one with no such file."""
        entry = b""
        if text is not None:
            blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, check=True,
                                  input=text, capture_output=True).stdout.strip()
            entry = b"100644 blob " + blob + b"\twindow.json\n"
        tree = subprocess.run(["git", "mktree"], cwd=self.repo, check=True, input=entry,
                              capture_output=True).stdout.decode().strip()
        sha = git(self.repo, "commit-tree", tree, "-m", "w").strip()
        self.assertTrue(window._swap(self.repo, sha, window._remote_sha(self.repo)))
        return sha

    def test_an_unreadable_window_holds_every_merge_until_it_is_abandoned_by_name(self):
        head = self.branch("topic", {"notes/x.txt": "x\n"})
        for text in (b"{not json", None):
            sha = self.raw_window(text)
            for merge in (self.github, self.azure):
                self.assert_unreadable(merge("topic", head), "no readable window.json")
            for argv in (["close", "--spec", "90"], ["close", "--abandon"],
                         ["open", "--spec", "91", "--specs", "11"], ["show"]):
                self.assertEqual(2, self.cq("window", *argv)[0], argv)
            self.assertIn(sha, self.remote_ref())
            for merge in (self.github, self.azure):   # nothing above let a merge through
                self.assert_unreadable(merge("topic", head), "no readable window.json")
            self.assertTrue(self.abandon(sha)[1]["closed"])
            self.assertEqual("", self.remote_ref())
            self.assertEqual(0, self.github("topic", head)[0])

    def abandon(self, sha: str | None = None, reason: str = "x") -> tuple[int, dict]:
        return self.cq("window", "close", "--abandon", "--reason", reason,
                       *(["--sha", sha] if sha else []))

    def test_an_unreadable_window_is_shown_before_it_is_dropped(self):
        """Without the sha of what it shows, or with another one, the abandon deletes nothing."""
        for text, content in ((b"{not \xff json", "{not \\xff json"), (None, None)):
            sha = self.raw_window(text)
            for given in (None, "f" * 40, sha[:12]):
                with self.subTest(text=text, given=given):
                    code, result = self.abandon(given, "it's broken")
                    self.assertEqual((2, "git-window-abandon-unseen", sha, content),
                                     (code, result["code"], result["found"]["sha"],
                                      result["found"]["content"]))
                    self.assertEqual(["cq", "git", "window", "close", "--abandon", "--reason",
                                      "it's broken", "--sha", sha], shlex.split(result["remedy"]))
                    self.assertIn(sha, self.remote_ref())
            self.assertTrue(self.cq(*shlex.split(result["remedy"])[2:])[1]["closed"])
            self.assertEqual("", self.remote_ref())

    def test_the_sha_shown_drops_no_other_window(self):
        shown = self.raw_window(b"{not json")
        moved = self.raw_window(b"{other")
        code, result = self.abandon(shown)
        self.assertEqual((2, moved), (code, result["found"]["sha"]))
        self.write_window()   # repaired since: a readable one answers to its own sha too
        self.assertEqual((1, "lost"), (lambda c, r: (c, r["reason"]))(*self.abandon(moved)))
        self.assertTrue(self.remote_ref())
        self.assertEqual("git-window-close-args", self.cq("window", "close", "--spec", "90",
                                                          "--sha", moved)[1]["code"])
        self.assertTrue(self.abandon()[1]["closed"])   # a readable window keeps the one call

    def test_the_mcp_tool_takes_the_same_two_steps(self):
        sha = self.raw_window(b"{not json")
        surface = mcp_cli.surface()

        def close(**more):
            return surface.call_tool("git_external", {"verb": "window_close", "abandon": True,
                                                      "reason": "x", **more}, self.repo, None)[0]

        self.assertEqual(("git-window-abandon-unseen", sha), (
            lambda r: (r["code"], r["found"]["sha"]))(close()))
        self.assertIn(sha, self.remote_ref())
        self.assertTrue(close(sha=sha)["closed"])
        self.assertEqual("", self.remote_ref())

    def test_abandoning_an_unreadable_window_shows_what_it_drops(self):
        for text, content in ((b"{not \xff json", "{not \\xff json"), (b"", ""),
                              (b'{"spec": 90}', '{"spec": 90}')):
            sha = self.raw_window(text)
            code, result = self.abandon(sha, "broken")
            self.assertEqual((1, True, "record-failed", {"ref": window.REF, "sha": sha,
                                                         "path": "window.json", "content": content}),
                             (code, result["closed"], result["reason"], result["dropped"]))
            self.assertIn("recorded nowhere", result["message"])
        dropped = self.abandon(self.raw_window(None), "broken")[1]["dropped"]
        self.assertIsNone(dropped["content"])
        self.assertIn("window.json", dropped["unread"])

    def test_the_text_answers_of_an_abandon_show_the_content(self):
        sha = self.raw_window(b"{not\x1b[2J json")
        argv = ["window", "close", "--abandon", "--reason", "broken"]
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            for more in ([], ["--sha", sha]):
                with contextlib.redirect_stdout(io.StringIO()) as out, \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    git_pillar.main([*argv, *more])
                said = out.getvalue() + err.getvalue()
                self.assertIn("window.json", said)
                self.assertIn('"{not\\u001b[2J json"', said)
                self.assertIn(sha, said)
                self.assertEqual(not more, f"cq git {' '.join(argv)} --sha {sha}" in said)
        finally:
            os.chdir(before)

    def test_the_reason_goes_to_the_release_an_unreadable_window_still_names(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                mock.patch("sys.stdin", io.StringIO("")):
            self.assertEqual(0, specs_main(["--root", self.repo, "new", "A release", "--json"]))
        release = str(json.loads(out.getvalue())["id"])
        sha = self.raw_window(json.dumps({"spec": release, "members": "11"}).encode())
        code, result = self.abandon(sha, "broken members")
        self.assertEqual((0, {"ok": True}), (code, result["recorded"]))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            specs_main(["--root", self.repo, "section", release, "Execution"])
        self.assertIn("broken members", out.getvalue())

    def test_a_remote_or_a_git_that_does_not_answer_is_never_abandoned(self):
        """Valid or not, a window git failed to read is not an unreadable one."""
        real = window._git_run
        for text in (b"{not json", json.dumps({"spec": "90", "members": ["11"],
                                               "files": []}).encode()):
            sha = self.raw_window(text)
            for verb, code in (("ls-remote", 128), ("ls-tree", 128), ("ls-tree", -9),
                               ("cat-file", 128), ("cat-file", -9), ("cat-file", 124),
                               ("cat-file", 127)):
                def failing(repo, *argv, verb=verb, code=code, **kw):
                    if argv[0] == verb and argv[1] != "-e":
                        return code, "", "no answer"
                    return real(repo, *argv, **kw)
                for given in (None, sha):
                    with self.subTest(text=text, verb=verb, code=code, given=given), \
                            mock.patch.object(window, "_git_run", side_effect=failing):
                        got, result = self.abandon(given)
                        self.assertEqual((2, "git-window-git"), (got, result.get("code")))
                    self.assertIn(sha, self.remote_ref())

    def test_a_corrupt_document_is_never_abandoned(self):
        sha = self.raw_window(b'{"spec": "90", "members": ["11"], "files": []}')
        blob = git(self.repo, "rev-parse", f"{sha}:window.json").strip()
        path = pathlib.Path(self.repo, ".git", "objects", blob[:2], blob[2:])
        path.chmod(0o644)
        path.write_bytes(b"garbage")
        for given in (None, sha):
            code, result = self.abandon(given)
            self.assertEqual((2, "git-window-git"), (code, result.get("code")))
            self.assertIn(sha, self.remote_ref())

    def test_an_abandon_that_loses_the_race_drops_nothing(self):
        sha = self.raw_window(b"{not json")
        real = window._dropped

        def raced(*args):
            self.write_window()
            return real(*args)

        with mock.patch.object(window, "_dropped", side_effect=raced):
            code, result = self.abandon(sha)
        self.assertEqual((1, "lost", "90"), (code, result["reason"], result["window"]["spec"]))
        self.assertTrue(self.remote_ref())

    def test_no_flow_hook_or_other_verb_abandons_a_window(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        told = re.compile(r"window[ _]close[^\n]*abandon|abandon[^\n]*window[ _]close")
        found = [str(path.relative_to(root)) for folder in ("agents", "skills", "references", "assets")
                 for path in (root / "quenching" / folder).rglob("*")
                 if path.suffix in {".md", ".py", ".sh", ".json", ".ts", ".js", ".yml"}
                 and told.search(path.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual([], found)

    def test_a_flow_declared_with_a_wrong_type_never_merges(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for shared, says in MALFORMED_FLOWS:
            self.declare({**DOC, "shared": shared})
            for merge in (self.github, self.azure):
                with self.subTest(shared=shared, provider=merge.__name__):
                    self.assert_unreadable(merge("plan/20-x", head), says)
            with self.subTest(shared=shared, verb="check"):
                code, result = self.cq("window", "check", "--base", "develop", "--head", head)
                self.assertEqual((1, True, "release-window-unreadable"),
                                 (code, result["held"], result["reason"]))

    def test_a_flow_not_declared_merges_and_reads_no_remote(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for shared in (None, {}, {"git": None}, {"git": {"integrationBranch": None}},
                       {"git": {"releaseBranch": 7}}):
            self.declare({**DOC, "shared": shared})
            with self.subTest(shared=shared), \
                    mock.patch.object(window, "_remote_sha") as remote:
                self.assertEqual(0, self.github("plan/20-x", head)[0])
                self.assertEqual(0, self.cq("window", "check", "--base", "develop",
                                            "--head", head)[0])
                remote.assert_not_called()

    def assert_unreadable(self, result: tuple[int, dict], says: str) -> None:
        code, payload = result
        self.assertEqual((1, "release-window-unreadable"), (code, payload.get("reason")))
        self.assertIn(says, payload["message"])
        self.assertEqual([], self.merge_calls())

    def test_a_config_that_does_not_parse_never_merges_on_either_read(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for merge in (self.github, self.azure):
            with self.subTest(provider=merge.__name__, read="second"):
                self.declare(DOC)
                self.assert_unreadable(
                    self.during_the_wait(merge, "plan/20-x", head, self.truncate_config),
                    "quenching.json does not parse")
            with self.subTest(provider=merge.__name__, read="first"):
                self.assert_unreadable(merge("plan/20-x", head), "quenching.json does not parse")

    def test_a_wrong_integration_branch_holds_while_a_window_is_open(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        git(self.repo, "update-ref", "refs/remotes/origin/old", "develop")   # renamed on the remote
        for wrong in ("origin/develop", "refs/heads/develop", "no-such", "dev*", "old"):
            self.cq("window", "close", "--spec", "90")
            self.declare(DOC)
            self.open()
            self.declare({**DOC, "shared": {"git": {**GIT, "integrationBranch": wrong}}})
            for merge in (self.github, self.azure):
                with self.subTest(wrong=wrong, provider=merge.__name__):
                    self.assert_unreadable(merge("plan/20-x", head), "integrationBranch")
            with self.subTest(wrong=wrong, verb="check"):
                code, result = self.cq("window", "check", "--base", "develop", "--head", head)
                self.assertEqual((1, True, "release-window-unreadable"),
                                 (code, result["held"], result["reason"]))
            self.assertEqual(0, self.github("plan/20-x", head, base="main")[0])   # the release branch
            self.declare(DOC)
            self.cq("window", "close", "--spec", "90")
            self.declare({**DOC, "shared": {"git": {**GIT, "integrationBranch": wrong}}})
            self.assertEqual(0, self.github("plan/20-x", head)[0], wrong)   # nothing to hold

    def test_another_base_is_held_when_the_remote_does_not_answer(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        self.branch("feature/z", {"z.txt": "1\n"})
        self.assertEqual(0, self.github("plan/20-x", head, base="feature/z")[0])
        git(self.repo, "remote", "set-url", "origin", os.path.join(self.flow.root, "gone.git"))
        self.assert_unreadable(self.github("plan/20-x", head, base="feature/z"), "ls-remote")

    def test_an_empty_base_under_an_integration_branch_never_merges(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for base in ("", None):
            with self.subTest(provider="github", base=base):
                self.assert_unreadable(self.github("plan/20-x", head, base=base), "no base branch")
        with self.subTest(provider="azure"):
            self.assert_unreadable(self.azure("plan/20-x", head, targetRefName="refs/heads/"),
                                   "no base branch")
        with self.subTest(provider="github", read="second"):
            bases = ["develop"]
            self.assert_unreadable(self.during_the_wait(
                lambda *a, **k: self.github(*a, base=bases, **k), "plan/20-x", head,
                lambda: bases.__setitem__(0, "")), "no base branch")

    def test_without_a_config_file_there_is_no_window(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        pathlib.Path(self.repo, ".agents", "quenching.json").unlink()
        for merge in (self.github, self.azure):
            with mock.patch.object(window, "_remote_sha") as remote:
                self.assertEqual(0, merge("plan/20-x", head)[0])
            remote.assert_not_called()

    def test_a_window_git_cannot_read_never_merges(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/b/other.sql": "2\n"})
        with mock.patch.object(window, "_remote_sha", side_effect=window.WindowError("offline")):
            code, result = self.github("plan/20-x", head)
        self.assertEqual((1, "release-window-unreadable"), (code, result["reason"]))
        self.assertIn("offline", result["message"])
        code, result = self.github("plan/20-x", "f" * 40)   # neither the sha nor its diff
        self.assertEqual((1, "release-window-unreadable"), (code, result["reason"]))


class TheCheck(WindowRepo):
    """`window check`: the answer of the merge for a provider that completes it by itself."""

    def check(self, head: str, *argv: str, base: str = "develop") -> tuple[int, dict]:
        return self.cq("window", "check", "--base", base, "--head", head, *argv)

    def test_free_and_held(self):
        held = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        self.assertEqual((0, {"ok": True, "held": False}), self.check(held))
        self.open()
        code, result = self.check(held, "--source", "plan/20-x")
        self.assertEqual((1, False, True, "release-window", ["tables/a/model.sql"], "90"),
                         (code, result["ok"], result["held"], result["reason"], result["files"],
                          result["window"]["spec"]))
        self.assertIn("run this check again", result["message"])
        free = self.branch("plan/21-y", {"tables/a/other.sql": "2\n"})
        self.assertEqual((0, {"ok": True, "held": False}), self.check(free))

    def test_the_head_may_be_a_ref_of_the_checkout(self):
        self.open()
        self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})   # left checked out
        self.assertEqual("release-window", self.check("HEAD")[1]["reason"])

    def test_the_full_ref_a_ci_variable_carries_is_the_same_branch(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        self.assertEqual("release-window", self.check(head, base="refs/heads/develop")[1]["reason"])
        self.assertEqual(0, self.check(head, "--source", "refs/heads/plan/11-a",
                                       base="refs/heads/develop")[0])

    def test_every_form_of_the_integration_branch_is_the_same_base(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        for base in ("develop", "refs/heads/develop", "origin/develop",
                     "refs/remotes/origin/develop"):
            with self.subTest(base=base):
                self.assertEqual((1, "release-window"), (
                    lambda c, r: (c, r.get("reason")))(*self.check(head, base=base)))

    def test_a_source_written_as_a_tracking_ref_is_no_member(self):
        self.open()
        head = self.branch("plan/11-a", {"tables/a/model.sql": "2\n"})
        self.assertEqual("release-window",
                         self.check(head, "--source", "origin/plan/11-a")[1]["reason"])

    def test_a_base_the_remote_does_not_carry_is_held_while_a_window_is_open(self):
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        wrong = ("Develop", "no-such", "refs/heads/no-such", "dev*", "HEAD", "refs/tags/develop")
        for base in wrong:
            self.assertEqual((0, {"ok": True, "held": False}), self.check(head, base=base), base)
        self.open()
        for base in wrong:
            with self.subTest(base=base):
                code, result = self.check(head, base=base)
                self.assertEqual((1, False, True, "release-window-unreadable"),
                                 (code, result["ok"], result["held"], result.get("reason")))
                self.assertIn("no branch", result["message"])

    def test_a_base_that_exists_and_is_not_the_integration_is_free(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/a/model.sql": "2\n"})
        self.branch("feature/z", {"z.txt": "1\n"})
        real = window._git_run
        with mock.patch.object(window, "_git_run", side_effect=real) as run:
            for base in ("feature/z", "origin/feature/z"):
                self.assertEqual(0, self.check(head, base=base)[0])
        # only the declared integration is asked of the remote, whatever form the base is written in
        self.assertEqual([("--", "origin", window.REF, "refs/heads/develop")] * 2,
                         [c.args[2:] for c in run.call_args_list if c.args[1] == "ls-remote"])
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/feature/z")   # a narrow CI clone
        for base in ("feature/z", "origin/feature/z"):
            with mock.patch.object(window, "_git_run", side_effect=real) as run:
                self.assertEqual(0, self.check(head, base=base)[0], base)
            self.assertIn(("--", "origin", window.REF, "refs/heads/feature/z"),
                          [c.args[2:] for c in run.call_args_list if c.args[1] == "ls-remote"])
        self.assertEqual("release-window-unreadable", self.check(head, base="feature")[1]["reason"])

    def test_outside_a_git_repository_is_held(self):
        with tempfile.TemporaryDirectory() as outside:
            code, result = self.cq("window", "check", "--base", "develop", "--head", "HEAD",
                                   repo=outside)
        self.assertEqual((1, True, "release-window-unreadable"),
                         (code, result["held"], result.get("reason")))

    def test_the_back_merge_and_a_member_are_free_and_a_fork_never_is(self):
        self.open()
        head = self.branch("tmp", {"tables/a/model.sql": "2\n"})
        for source in ("main", "plan/11-a", "fix/11-again"):
            self.assertEqual(0, self.check(head, "--source", source)[0], source)
            code, result = self.check(head, "--source", source, "--fork")
            self.assertEqual((1, "release-window"), (code, result["reason"]))

    def test_what_git_cannot_answer_is_held(self):
        self.open()
        head = self.branch("plan/20-x", {"tables/b/other.sql": "2\n"})
        self.assertEqual((1, "release-window-unreadable", True), (
            lambda c, r: (c, r["reason"], r["held"]))(*self.check("no-such-ref")))
        self.assertEqual("release-window-unreadable", self.check(head, base="")[1]["reason"])
        self.assertEqual("release-window-unreadable", self.check("")[1]["reason"])
        git(self.repo, "remote", "remove", "origin")
        self.assertEqual((1, "release-window-unreadable"),
                         (lambda c, r: (c, r["reason"]))(*self.check(head)))

    def test_another_base_is_free_and_nothing_is_read(self):
        self.open()
        with mock.patch.object(window, "_git_run") as run:
            self.assertEqual(0, self.check("HEAD", base="main")[0])
        run.assert_not_called()


class TheBackMerge(WindowRepo):
    """The recipe's PR (spec 2765): proven by what its head holds, never by the branch name."""

    BRANCH, HELD = "back-merge/2026-01-01", "tables/a/model.sql"

    def setUp(self):
        super().setUp()
        self.open()
        self.flow.hotfix({self.HELD: "hotfix\n", "m.txt": "m\n"})

    def resolve(self, extra: dict[str, str] | None = None, then=lambda: None) -> str:
        """The recipe: cut from the primary, merge the integration, resolve, push."""
        git(self.repo, "checkout", "-q", "--no-track", "-B", self.BRANCH, "origin/main")
        merged = subprocess.run(["git", "merge", "-q", "--no-ff", "origin/develop"], cwd=self.repo,
                                capture_output=True, check=False)
        self.assertEqual(1, merged.returncode, merged.stderr)
        for path, text in {self.HELD: "both\n", **(extra or {})}.items():
            self.flow.write(path, text)
        then()
        return self.push(self.flow.commit("Merge develop into the back-merge"))

    def push(self, sha: str) -> str:
        git(self.repo, "push", "-q", "-f", "origin", self.BRANCH)
        return sha

    def check(self, head: str, *argv: str) -> tuple[int, dict]:
        return self.cq("window", "check", "--base", "develop", "--head", head,
                       "--source", self.BRANCH, *argv)

    def assert_held(self, head: str, *argv: str) -> None:
        code, result = self.check(head, *argv)
        self.assertEqual((1, "release-window"), (code, result.get("reason")), result)
        self.assertIn("cq git window close --spec 90", result["message"])

    github, azure, URL = TheMerge.github, TheMerge.azure, TheMerge.URL

    def test_the_recipe_passes_the_check_and_both_providers(self):
        head = self.resolve()
        proof = {"conflicted": [self.HELD]}
        self.assertEqual((0, {"ok": True, "held": False, "provenBackMerge": proof}),
                         self.check(head))
        for merge in (self.github, self.azure):
            code, result = merge(self.BRANCH, head)
            self.assertEqual((0, proof), (code, result.get("provenBackMerge")), result)

    def test_a_merge_someone_else_completed_still_names_the_conflicted_files(self):
        head = self.resolve()
        view = {"headRefOid": head, "mergeStateStatus": "CLEAN", "baseRefName": "develop",
                "headRefName": self.BRANCH, "isCrossRepository": False,
                "state": "OPEN", "url": self.URL}

        def gh(*argv, **_kwargs):
            if argv[:2] == ("pr", "merge"):
                return 1, "", "already merged"
            if argv[:2] == ("pr", "checks"):
                return 0, json.dumps([{"name": "gate", "bucket": "pass"}]), ""
            return 0, json.dumps(view), ""

        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_is_merged", side_effect=[True]), \
                mock.patch.object(pull, "sync_store", return_value={"ok": True}):
            code, result = self.cq("pr", "merge", "--url", self.URL)
        self.assertEqual((0, True, {"conflicted": [self.HELD]}),
                         (code, result.get("alreadyMerged"), result.get("provenBackMerge")), result)

    def test_the_text_answer_names_the_conflicted_files(self):
        head = self.resolve()
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                git_pillar.main(["window", "check", "--base", "develop", "--head", head])
        finally:
            os.chdir(before)
        self.assertIn(f"proven back-merge, read the conflicted files: {self.HELD}", out.getvalue())

    def test_a_name_with_a_line_break_stays_on_the_note_line(self):
        note = window.proven_note({"provenBackMerge": {"conflicted": ["a\nb", "é.sql"]}})
        self.assertEqual(['passed the release window as a proven back-merge, read the conflicted '
                          'files: "a\\nb", é.sql'], note.strip("\n").split("\n"))

    def test_a_conflicted_file_of_another_type_or_mode_is_held(self):
        path = pathlib.Path(self.repo, self.HELD)

        def symlink():
            path.unlink()
            path.symlink_to("/etc/passwd")
            git(self.repo, "add", self.HELD)

        def gitlink():
            sha = self.flow.head("origin/main")
            git(self.repo, "update-index", "--cacheinfo", f"160000,{sha},{self.HELD}")

        def executable():
            git(self.repo, "update-index", "--chmod=+x", self.HELD)

        def deleted():
            git(self.repo, "rm", "-q", "-f", self.HELD)

        for then in (symlink, gitlink, executable, deleted):
            with self.subTest(then.__name__):
                git(self.repo, "reset", "-q", "--hard")
                self.assert_held(self.resolve(then=then))

    def test_a_file_one_side_deleted_may_stay_deleted(self):
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "rm", "-q", "README.md")
        self.flow.commit("fix: drop the readme")
        self.flow.push()
        self.flow.spec("plan/14-d", {"README.md": "changed\n"})
        head = self.resolve(then=lambda: git(self.repo, "rm", "-q", "-f", "README.md"))
        code, result = self.check(head)
        self.assertEqual((0, ["README.md", self.HELD]),
                         (code, result.get("provenBackMerge", {}).get("conflicted")), result)

    def test_a_shallow_checkout_is_held(self):
        head = self.resolve()
        shallow = os.path.join(self.flow.root, "shallow")
        git(self.flow.root, "clone", "-q", "--depth", "2", "--no-single-branch",
            pathlib.Path(self.flow.bare).as_uri(), shallow)
        self.assertEqual("true\n", git(shallow, "rev-parse", "--is-shallow-repository"))
        os.makedirs(os.path.join(shallow, ".agents"), exist_ok=True)
        pathlib.Path(shallow, ".agents", "quenching.json").write_text(json.dumps(DOC),
                                                                      encoding="utf-8")
        self.repo = shallow
        self.assert_held(head)
        self.assertIn("git fetch --unshallow", self.check(head)[1]["message"])

    def test_it_still_passes_after_the_integration_moves_on(self):
        head = self.resolve()
        self.flow.spec("plan/13-c", {"c.txt": "1\n"})
        self.assertEqual(0, self.check(head)[0])

    def test_a_fork_is_held(self):
        self.assert_held(self.resolve(), "--fork")

    def test_a_branch_of_the_recipes_name_with_its_own_work_is_held(self):
        self.assert_held(self.branch(self.BRANCH, {self.HELD: "own\n"}))

    def test_own_work_after_the_merge_is_held(self):
        self.resolve()
        self.flow.write("own.txt", "1\n")
        self.assert_held(self.push(self.flow.commit("own work")))

    def test_work_smuggled_into_the_merge_is_held(self):
        for path in ("README.md", "m.txt", "tables/a/é.sql", "new.txt"):
            with self.subTest(path=path):
                self.assert_held(self.resolve({path: "smuggled\n"}))

    def test_a_head_without_the_tip_of_the_primary_is_held(self):
        head = self.resolve()
        self.flow.hotfix({"n.txt": "n\n"})
        self.assert_held(head)

    def test_what_git_cannot_answer_is_held(self):
        head = self.resolve()
        real = window._git_run

        def old_git(repo, *argv, **kwargs):
            if argv[0] == "merge-tree":
                return 129, "", "unknown option"
            return real(repo, *argv, **kwargs)

        with mock.patch.object(window, "_git_run", side_effect=old_git):
            self.assert_held(head)


if __name__ == "__main__":
    unittest.main()
