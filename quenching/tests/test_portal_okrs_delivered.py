"""The OKR row, its total and `cq specs okrs` judge an archived contribution by its pull request (spec 3244). A
temporary git store with a local bare remote; the provider is faked and every name is invented."""
import contextlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_portal_okrs as screen
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands.cli import main
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import okrs as okrs_cmd

ARCHIVED = "---\ntitle: {title}\ndate: 2026-01-01\noutcome: done\npr:\n  number: {pr}\n{merge}---\n"
MERGED_BY_RECORD = "merge:\n  strategy: merge-commit\n  pr: {pr}\n"


class Delivered(screen.Case):
    def delivery(self, pr, recorded=False, extra="", url=None):
        merge = (MERGED_BY_RECORD.format(pr=pr) if recorded else "") + extra
        if url:
            merge = f"  url: {url}\n" + merge
        return self.spec(phase="archive", text=ARCHIVED.format(title=f"Entrega {pr}", pr=pr, merge=merge))

    def work(self, spec, branch):
        """Stamp the `branch.work` of an archived spec."""
        self.fresh()
        self.assertEqual(0, self.cli("record", spec, "branch", "--set", "base=develop", "--set", f"work={branch}")[0])

    def agreed(self):
        """`(state by spec, totals)`, after asserting the screen and the CLI give the same."""
        self.fresh()
        said = self.cli("okrs", "cadastro-rapido")[1]["okr"]["keyResults"][0]
        shown = self.objective()["keyResults"][0]
        self.assertEqual(said["totals"], shown["totals"])
        states = {str(r["spec"]): r.get("verdict") or "done" for r in said["contributions"]}
        self.assertEqual(states, {r["spec"]: r["step"] for r in shown["contributions"]})
        self.assertEqual({str(r["spec"]): r.get("left") for r in said["contributions"]},
                         {r["spec"]: r.get("left") for r in shown["contributions"]})
        return states, shown["totals"]

    def linked(self, *specs):
        for spec in specs:
            self.link(spec)

    def provider(self, answers):
        """Patch the one call: `answers` is `{PR: (state, head) | None}`; the queries made are returned."""
        queries = []

        def run(argv, **_kwargs):
            queries.append(argv)
            data = {alias: {"pullRequest": answers[int(n)] and dict(zip(("state", "headRefName"), answers[int(n)]))}
                    for alias, n in re.findall(r"(p\d+): repository\([^)]*\) \{ pullRequest\(number: (\d+)", argv[4])}
            return subprocess.CompletedProcess(argv, 1, json.dumps({"data": data}).encode(), b"")

        patched = mock.patch.object(epic_cmd, "run_network", run)
        patched.start()
        self.addCleanup(patched.stop)
        return queries

    def merged_here(self, pr, branch, ref="refs/remotes/origin/main", owner="acme"):
        """A merge of PR `pr` from `owner`'s `branch` in `ref` of the clone."""
        def git(*argv, data=None):
            return subprocess.run(["git", "-C", self.path, *argv], input=data, capture_output=True, text=True,
                                  check=True).stdout.strip()

        tree = git("hash-object", "-w", "-t", "tree", "--stdin", data="")
        first = git("commit-tree", tree, "-m", "a")
        second = git("commit-tree", tree, "-p", first, "-m", "b")
        subject = f"Merge pull request #{pr} from {owner}/{branch}"
        git("update-ref", ref,
            git("commit-tree", tree, "-p", first, "-p", second, "-m", subject))
        patched = mock.patch.object(okrs_cmd, "origin_remote", lambda _root: "https://github.com/acme/app.git")
        patched.start()
        self.addCleanup(patched.stop)

    def test_the_row_the_total_and_the_verb_say_the_same_delivery(self):
        self.declare()
        merged, open_pr, lost = self.delivery(1), self.delivery(2), self.delivery(3)
        recorded, renamed = self.delivery(4, recorded=True), self.delivery(5)
        in_git = self.delivery(6, extra="branch:\n  work: fix/six\n")
        unreadable = self.spec(phase="archive", text="---\ntitle: X\ndate: 2026-01-01\noutcome: done\npr: 7\n---\n")
        self.linked(merged, open_pr, lost, recorded, renamed, in_git, unreadable)
        self.merged_here(6, "fix/six")
        queries = self.provider({1: ("MERGED", "a"), 2: ("OPEN", "b"), 3: None, 5: ("MERGED", "other")})
        self.work(renamed, "fix/five")
        self.fresh()
        self.cli("okrs")
        self.assertEqual(1, len(queries), "one call for all of them")
        self.assertEqual({"1", "2", "3", "5"}, set(re.findall(r"number: (\d+)", queries[0][4])),
                         "what the merge record or git proves is not asked")
        states, totals = self.agreed()
        self.assertEqual({merged: "done", open_pr: "unmerged", lost: "unread", recorded: "done", renamed: "unread",
                          in_git: "done", unreadable: "unread"}, states)
        self.assertEqual((90, 3, True), (totals["measured"], totals["count"], totals["floor"]))
        self.assertEqual([int(open_pr)], [int(i) for i in totals["unmerged"]])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--root", self.path, "okrs", "cadastro-rapido"])
        self.assertIn("at least 3 spec(s)", out.getvalue())
        self.assertIn("at least 90", out.getvalue())
        with mock.patch.object(okrs_cmd, "LOOKUPS", 1):
            queries.clear()
            self.fresh()
            self.cli("okrs")
        self.assertEqual(["5"], re.findall(r"number: (\d+)", queries[0][4]), "newest first")

    def test_a_url_with_a_suffix_is_read_and_one_not_understood_is_never_asked_by_number(self):
        self.declare()
        web = "https://github.com/other/lib/pull/"
        urls = {1: web + "1/files", 2: web + "2?tab=x", 3: web + "3#discussion", 4: "https://github.com/other/lib/issues/4",
                5: "github.com/other/lib/pull/5"}
        specs = {pr: self.delivery(pr, url=url) for pr, url in urls.items()}
        self.linked(*specs.values())
        queries = self.provider({pr: ("MERGED", "a") for pr in urls})
        here = mock.patch.object(okrs_cmd, "origin_remote", lambda _root: "git@github.com:other/lib.git")
        here.start()
        self.addCleanup(here.stop)
        states, _totals = self.agreed()
        self.assertEqual({specs[1]: "done", specs[2]: "done", specs[3]: "done", specs[4]: "unread",
                          specs[5]: "unread"}, states)
        query = queries[0][4]
        self.assertEqual(3, query.count('repository(owner: "other", name: "lib")'), query)
        self.assertNotIn("$owner", query)

    def test_an_address_is_looked_up_only_in_the_repository_of_the_origin(self):
        hub, az = "https://github.com/acme/app", "https://dev.azure.com/org/Proj/_git/app"
        old = "https://org.visualstudio.com/DefaultCollection/Proj/_git/app"
        pr, apr = "/pull/1", "/pullrequest/1"
        same = [
            (hub + pr, hub), (hub + pr, hub + ".git"), (hub + pr + "/files", "git@github.com:acme/app.git"),
            (hub + pr, "ssh://git@ssh.github.com:443/Acme/App.git"), ("https://GitHub.com/ACME/App/pull/1", hub),
            (hub + pr, "git@work.github.com:acme/app.git"),
            ("https://ghe.corp.test/acme/app/pull/1", "git@ghe.corp.test:acme/app.git"),
            (az + apr, az), (az + apr + "?_a=files", "git@ssh.dev.azure.com:v3/org/Proj/app"),
            (old + apr, az), (az + apr, old), (az + apr, "org@vs-ssh.visualstudio.com:v3/org/proj/APP"),
            ("https://dev.azure.com/org/My%20Proj/_git/app" + apr, "git@ssh.dev.azure.com:v3/org/My%20Proj/app"),
            ("https://dev.azure.com/org/_git/app" + apr, "https://org@dev.azure.com/org/app/_git/app"),
        ]
        other = [
            (az + apr, hub), (hub + pr, az), (az + apr, "https://dev.azure.com/two/Proj/_git/app"),
            (az + apr, "https://dev.azure.com/org/Else/_git/app"), (az + apr, "https://dev.azure.com/org/Proj/_git/lib"),
            (hub + pr, "https://ghe.corp.test/acme/app"), ("https://ghe.corp.test/acme/app/pull/1", hub),
            (hub + pr, "https://github.com/else/app"), (hub + pr, "https://github.com/acme/lib"),
            (hub + pr, "https://github.com/x/acme/app"), (hub + pr, "git@work:acme/app.git"), (hub + pr, ""),
            (hub + pr, "/srv/acme/app.git"), ("https://github.com/acme/app/issues/1", hub),
            ("github.com/acme/app/pull/1", hub),
        ]
        for expected, pairs in ((True, same), (False, other)):
            for url, origin in pairs:
                with self.subTest(url=url, origin=origin):
                    self.assertEqual(expected, epic_cmd.pr_url_of_origin(url, origin))
        self.assertTrue(epic_cmd.pr_url_of_origin(hub + pr, "git@work:acme/app.git", "github"), "a declared alias")

    def test_an_address_of_another_provider_is_not_asked_by_its_number(self):
        self.declare()
        spec = self.delivery(1, url="https://dev.azure.com/org/Proj/_git/app/pullrequest/1",
                             extra="branch:\n  work: fix/1\n")
        self.link(spec)
        self.merged_here(1, "fix/1")
        queries = self.provider({1: ("MERGED", "fix/1")})
        states, _totals = self.agreed()
        self.assertEqual(({spec: "unread"}, []), (states, queries))

    def test_only_a_merge_in_the_base_or_release_branch_from_the_own_owner_proves(self):
        self.declare()
        work = "branch:\n  work: fix/{}\n"
        specs = {pr: self.delivery(pr, extra=work.format(pr)) for pr in (1, 2, 3, 4)}
        self.linked(*specs.values())
        self.merged_here(1, "fix/1")
        self.merged_here(2, "fix/2", ref="refs/heads/feature")
        self.merged_here(3, "fix/3", ref="refs/remotes/fork/main")
        self.merged_here(4, "fix/4", owner="stranger", ref="refs/remotes/origin/main")
        queries = self.provider({pr: ("OPEN", f"fix/{pr}") for pr in (1, 2, 3, 4)})
        self.merged_here(1, "fix/1")
        states, _totals = self.agreed()
        self.assertEqual({specs[1]: "done", specs[2]: "unmerged", specs[3]: "unmerged", specs[4]: "unmerged"}, states)
        self.assertNotIn("1", re.findall(r"number: (\d+)", queries[0][4]))

    def test_the_screen_does_not_wait_for_git(self):
        self.declare()
        spec = self.delivery(1, extra="branch:\n  work: fix/1\n")
        self.link(spec)
        release, asked = threading.Event(), []
        self.addCleanup(release.set)

        def merges(*_args):
            release.wait(30)
            return {("1", "acme/fix/1")}

        with mock.patch.object(epic_cmd, "_DEFERRED", epic_cmd.DeferredLookups()), \
                mock.patch.object(epic_cmd, "_pr_view", lambda *_a: asked.append(1)), \
                mock.patch.object(okrs_cmd, "_merged_in_git", merges), \
                mock.patch.object(okrs_cmd, "origin_remote", lambda _root: "https://github.com/acme/app.git"):
            started = time.monotonic()
            row = self.row(spec)
            self.assertLess(time.monotonic() - started, 10)
            self.assertEqual("unread", row["step"])
            release.set()
            for _ in range(100):
                if self.row(spec)["step"] != "unread":
                    break
                time.sleep(0.05)
            self.assertEqual("done", self.row(spec)["step"])
        self.assertEqual([], asked, "what git proves is not asked")

    def test_nothing_undecided_or_only_planned_asks_nothing(self):
        self.declare()
        recorded, planned = self.delivery(4, recorded=True), self.delivery(2)
        self.link(recorded)
        self.fresh()
        self.assertEqual(0, self.cli("okr-link", planned, "cadastro-rapido", "espera", "--status", "planned",
                                     "--why", "parcela")[0])
        queries = self.provider({})
        states, totals = self.agreed()
        self.assertEqual([], queries)
        self.assertEqual({recorded: "done", planned: "unread"}, states)
        self.assertNotIn("floor", totals)

    def test_a_spec_the_store_does_not_return_is_not_delivered(self):
        self.declare()
        spec = self.spec("Sumida")
        self.link(spec)
        with mock.patch.object(GitBackend, "read_specs", lambda _self, ids: {str(i): None for i in ids}):
            self.fresh()
            totals = self.cli("okrs")[1]["okrs"][0]["keyResults"][0]["totals"]
        self.assertEqual((0, True), (totals["count"], totals["floor"]))

    @unittest.skipIf(os.name == "nt", "the fake `gh` is a shebang script")
    def test_a_provider_that_hangs_is_killed_with_its_children_and_reads_unread(self):
        self.declare()
        spec = self.delivery(1)
        self.link(spec)
        with tempfile.TemporaryDirectory() as tmp:
            pids = pathlib.Path(tmp, "pid")
            gh = pathlib.Path(tmp, "gh")
            gh.write_text(f"#!/bin/sh\nsleep 60 &\necho $! > {pids}\nwait\n", "utf-8")
            gh.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": tmp + os.pathsep + os.environ["PATH"]}), \
                    mock.patch.object(okrs_cmd, "LOOKUP_SECONDS", 1):
                started = time.monotonic()
                states, totals = self.agreed()
                self.assertLess(time.monotonic() - started, 20)
            child = int(pids.read_text())
        self.assertEqual(({spec: "unread"}, True), (states, totals["floor"]))
        for _ in range(100):
            try:
                if pathlib.Path(f"/proc/{child}/stat").read_text().split(") ")[1][0] == "Z":
                    break
            except OSError:
                break
            time.sleep(0.05)
        else:
            self.fail("the child of the killed provider is still running")

    def test_the_screen_answers_before_the_provider_does(self):
        self.declare()
        spec = self.delivery(1)
        self.link(spec)
        release = threading.Event()
        self.addCleanup(release.set)

        def view(*_args):
            release.wait(30)
            return ("MERGED", "a", "")

        with mock.patch.object(epic_cmd, "_DEFERRED", epic_cmd.DeferredLookups()), \
                mock.patch.object(epic_cmd, "_pr_view", view):
            started = time.monotonic()
            row = self.row(spec)
            self.assertLess(time.monotonic() - started, 20)
        self.assertEqual("unread", row["step"])

    def test_on_azure_one_list_call_answers_and_an_older_pr_is_not_read(self):
        def member(n):
            return {"frontmatter": {"pr": {"number": str(n)}}}

        rows = [{"pullRequestId": 1, "status": "completed", "sourceRefName": "refs/heads/a"}]
        with mock.patch.object(epic_cmd, "_asked", return_value=rows) as asked:
            views = epic_cmd._one_call([("1", member(1), None), ("2", member(2), None)], "azure-boards", ".", 1)
        self.assertEqual([("MERGED", "a", ""), None], views)
        self.assertEqual((1, ["az", "repos", "pr", "list"]), (asked.call_count, asked.call_args[0][0][:4]))

    def test_both_screens_have_words_for_every_reason_to_leave_a_row_out(self):
        assets = pathlib.Path(__file__).resolve().parents[1] / "assets"
        schema = json.loads((assets / "specs" / "management" / "v1" / "schema.json").read_text("utf-8"))
        reasons = schema["$defs"]["contribution"]["properties"]["left"]["enum"]
        for screen_js, name in (("okrs.js", "LEFT"), ("tarefas/detail.js", "OKR_LEFT")):
            text = (assets / "portal" / "shell" / "screens" / screen_js).read_text("utf-8")
            words = re.search(rf"const {name} = \{{(.*?)\}};", text, re.DOTALL)[1]
            self.assertEqual(set(reasons), set(re.findall(r"(\w+): tr\(", words)), screen_js)


if __name__ == "__main__":
    unittest.main()
