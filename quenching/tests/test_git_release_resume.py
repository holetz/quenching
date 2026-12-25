"""A release an agent could not push finds its way back (spec 2891): the handed command runs from
anywhere, and `release status` names the pending step without ever assuming the GitHub Release.

Real git over a bare `origin` reached by a fake ssh (so the provider is GitHub), and a fake `gh` on
`PATH` whose merge really merges there. Every `cq` runs as its own process."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_git_release_status as status
from quenching.git import release, release_status
from test_git_inventory import Flow, git

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
AGENT_MARKS = ("QUENCHING_AGENT", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "OPENCODE",
               "OPENCODE_SESSION_ID", "OPENCODE_PID", "AGENT", "AI_AGENT", "CODEX_SANDBOX",
               "CODEX_THREAD_ID", "GEMINI_CLI", "CURSOR_AGENT")

FAKE_SSH = """#!{python}
import os, sys
verb = sys.argv[-1].split()[0]
os.execvp(verb, [verb, {bare!r}])
"""

FAKE_GH = """#!{python}
import json, subprocess, sys
state_path, bare, work = {state!r}, {bare!r}, {work!r}
state = json.load(open(state_path))
argv = sys.argv[1:]
URL = "https://github.com/o/r/pull/7"


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def done(out="", err="", code=0):
    json.dump(state, open(state_path, "w"))
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)


state["calls"].append(argv[:2])
if argv[:2] == ["release", "view"]:
    if argv[2] in state["releases"]:
        done("https://github.com/o/r/releases/tag/" + argv[2] + "\\n")
    done(err="release not found\\n", code=1)
if argv[:2] == ["release", "create"]:
    state["releases"].append(argv[2])
    done("https://github.com/o/r/releases/tag/" + argv[2] + "\\n")
if argv[:2] == ["pr", "list"]:
    done("[]")
if argv[:2] == ["pr", "create"]:
    done(URL + "\\n")
if argv[:2] == ["pr", "checks"]:
    done(json.dumps([{{"name": "gate", "bucket": "pass"}}]))
if argv[:2] == ["pr", "merge"]:
    git(".", "clone", "-q", "-b", "develop", bare, work)
    git(work, "-c", "user.name=T", "-c", "user.email=t@example.com", "merge", "-q", "--no-ff",
        "--no-verify", "-m", "Merge pull request #7", "origin/main")
    git(work, "push", "-q", "origin", "develop")
    state["merged"] = True
    done()
if argv[:2] == ["pr", "view"]:
    head = git(bare, "rev-parse", "main").strip()
    done(json.dumps({{"state": "MERGED" if state.get("merged") else "OPEN", "headRefOid": head,
                     "baseRefName": "develop", "headRefName": "main", "isCrossRepository": False,
                     "mergeStateStatus": "CLEAN", "number": 7, "url": URL}}))
done(err="unexpected: " + " ".join(argv) + "\\n", code=1)
"""


class TheWholeWay(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo, self.root = self.flow.repo, pathlib.Path(self.flow.root)
        tools = self.root / "tools"
        tools.mkdir()
        self.state = self.root / "gh.json"
        self.state.write_text(json.dumps({"calls": [], "releases": []}), encoding="utf-8")
        for name, body in (("ssh", FAKE_SSH), ("gh", FAKE_GH)):
            path = tools / name
            path.write_text(body.format(python=sys.executable, bare=self.flow.bare,
                                        state=str(self.state), work=str(self.root / "server")),
                            encoding="utf-8")
            path.chmod(0o755)
        for key, value in (("core.sshCommand", str(tools / "ssh")), ("ssh.variant", "simple")):
            git(self.repo, "config", key, value)
        git(self.repo, "remote", "set-url", "origin", "git@gh-alias:o/r.git")
        self.base_env = {key: value for key, value in os.environ.items() if key not in AGENT_MARKS}
        self.base_env.update(PATH=f"{tools}{os.pathsep}{os.environ['PATH']}",
                             QUENCHING_USER_CONFIG=str(self.root / "none.json"))
        self.flow.hotfix({".gitignore": ".agents/\n", "CHANGELOG.md": "# Changelog\n"})
        git(self.repo, "tag", "-a", "1.0.0", "-m", "1.0.0", "main")
        git(self.repo, "push", "-q", "origin", "1.0.0")
        self.state.write_text(json.dumps({"calls": [], "releases": ["1.0.0"]}), encoding="utf-8")
        self.flow.back_merge()
        config = self.root / "repo" / ".agents" / "quenching.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps({"backend": "github", "shared": {"git": status.INTEGRATION}}),
                          encoding="utf-8")

    def cq(self, *argv: str, code: int = 0, agent: bool = True) -> dict:
        env = {**self.base_env, **({"QUENCHING_AGENT": "true"} if agent else {})}
        done = subprocess.run([sys.executable, str(CQ), "git", *argv, "--json"], cwd=self.repo,
                              env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(code, done.returncode, done.stdout + done.stderr)
        return json.loads(done.stdout or done.stderr)

    def publish_signal(self, payload: dict) -> dict:
        return next(s["signal"] for s in payload["stages"] if s["name"] == "publish")

    def remote_tag(self) -> str:
        return git(self.flow.bare, "tag", "-l", "1.1.0").strip()

    def test_refused_agent_person_push_status_publish_back_merge(self):
        self.flow.spec("plan/7-a", {"a.txt": "a\n"})
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge develop", "develop")
        self.flow.push()
        self.cq("release", "draft", "1.1.0", "--write")
        self.cq("release", "tag", "1.1.0")

        refused = self.cq("release", "push", "1.1.0", code=2)
        self.assertEqual("git-release-unconfirmed", refused["code"])
        self.assertEqual("", self.remote_tag())
        command = refused["remedy"]
        self.assertIn(self.repo, command)

        waiting = self.cq("release", "status")   # a new session, before the person ran it
        seen = self.publish_signal(waiting)
        self.assertEqual(("publish", "1.1.0", command),
                         (waiting["next"], seen.get("unpushed"), seen.get("push")), waiting)

        ran = subprocess.run(["bash", "-c", command], cwd="/", env=self.base_env,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(0, ran.returncode, command + ran.stdout + ran.stderr)
        self.assertEqual("1.1.0", self.remote_tag())

        self.flow.spec("plan/8-b", {"b.txt": "b\n"})   # the integration branch moves on
        pushed = self.cq("release", "status")
        seen = self.publish_signal(pushed)
        self.assertEqual(("return", "missing", "1.1.0", 1),
                         (pushed["next"], seen.get("release"), seen.get("pending"),
                          seen.get("newCommits")), pushed)

        self.assertEqual("create", self.cq("release", "publish", "1.1.0")["action"])
        published = self.cq("release", "status")
        self.assertEqual(("return", "present"),
                         (published["next"], self.publish_signal(published).get("release")))

        self.assertEqual("merged", self.cq("back-merge")["action"])
        git(self.flow.bare, "merge-base", "--is-ancestor", "main", "develop")


class TheProviderIsAsked(status.Release):
    """What `status` says of the publication, by what `gh` answers."""

    def setUp(self):
        super().setUp()
        self.configure({"releaseBranch": "main"})
        self.flow.hotfix({"CHANGELOG.md": "# Changelog\n"})
        git(self.repo, "tag", "-a", "1.0.0", "-m", "1.0.0", "main")
        git(self.repo, "push", "-q", "origin", "1.0.0")
        self.asked: list[tuple] = []

    def answer(self, reply, provider: str | None = "github") -> tuple[str | None, dict]:
        def gh(*argv, stdin=None):
            self.asked.append(argv)
            return reply

        with mock.patch.object(release, "_provider_of", return_value=provider), \
                mock.patch.object(release, "_gh", gh):
            payload = self.status()
        return payload["next"], self.signal(payload, "publish")

    def test_a_release_the_provider_has_is_done(self):
        after, seen = self.answer((0, "https://x\n", ""))
        self.assertEqual((None, "present"), (after, seen.get("release")))

    def test_a_gh_that_is_missing_or_fails_is_unknown_never_done(self):
        for reply in ((127, "", "No such file or directory: 'gh'"), (1, "", "HTTP 401")):
            with self.subTest(reply=reply):
                after, seen = self.answer(reply)
                self.assertEqual(("publish", "unknown", reply[2]),
                                 (after, seen.get("release"), seen.get("reason")))

    def test_a_provider_with_no_releases_is_done_by_the_tag(self):
        for provider in ("azure-boards", None):
            with self.subTest(provider=provider):
                after, seen = self.answer((1, "", "no"), provider)
                self.assertEqual((None, "none", []), (after, seen.get("release"), self.asked))

    def test_a_repository_that_does_not_publish_is_never_asked(self):
        self.configure({"releaseBranch": "main"}, {"publish": False})
        after, _ = self.answer((1, "", "no"))
        self.assertEqual((None, []), (after, self.asked))

    def test_a_version_stamped_early_still_waits_for_the_provider(self):
        self.member(11, released="{date: 2026-12-22, version: 1.0.0}")

        def gh(*argv, stdin=None):
            return 1, "", "release not found"

        with mock.patch.object(release, "_provider_of", return_value="github"), \
                mock.patch.object(release, "_gh", gh):
            payload = self.status("11")
        seen = self.signal(payload, "publish")
        self.assertEqual(("publish", "missing", "1.0.0"),
                         (payload["next"], seen.get("release"), seen.get("pending")))


class AnOldReleaseNeverHoldsTheNewOne(status.Release):
    """1.0.0 is out and back in develop, yet the provider does not show its release."""

    def setUp(self):
        super().setUp()
        self.configure(status.INTEGRATION)
        self.flow.hotfix({"CHANGELOG.md": "# Changelog\n"})
        git(self.repo, "tag", "-a", "1.0.0", "-m", "1.0.0", "main")
        git(self.repo, "push", "-q", "origin", "1.0.0")
        self.flow.back_merge()

    def answer(self, reply) -> tuple[str | None, dict]:
        with mock.patch.object(release, "_provider_of", return_value="github"), \
                mock.patch.object(release, "_gh", lambda *a, stdin=None: reply):
            payload = self.status()
        return payload["next"], self.signal(payload, "publish")

    def test_new_work_goes_on_and_the_old_release_is_still_named(self):
        for reply, state in (((1, "", "release not found"), "missing"), ((1, "", "HTTP 401"), "unknown")):
            with self.subTest(state=state):
                after, seen = self.answer(reply)
                self.assertEqual(("publish", 0), (after, seen.get("newCommits")))
        self.flow.spec("plan/7-a", {"a.txt": "a\n"})
        for reply, state in (((1, "", "release not found"), "missing"), ((1, "", "HTTP 401"), "unknown")):
            with self.subTest(state=state):
                after, seen = self.answer(reply)
                self.assertEqual(("promote", state, "1.0.0", 1),
                                 (after, seen.get("release"), seen.get("pending"), seen.get("newCommits")))


class ATagThatStayedBehind(status.Release):
    """A release tagged here and not on the remote is never lost."""

    def setUp(self):
        super().setUp()
        self.configure({"releaseBranch": "main"})
        self.flow.hotfix({"CHANGELOG.md": "# Changelog\n"})
        git(self.repo, "tag", "-a", "1.9.0", "-m", "1.9.0", "main")
        git(self.repo, "push", "-q", "origin", "1.9.0")
        git(self.repo, "checkout", "-q", "main")
        self.flow.write("bump.txt", "1.10.0\n")
        self.flow.commit("release: 1.10.0")
        git(self.repo, "tag", "-a", "1.10.0", "-m", "release: 1.10.0")

    def publish(self) -> tuple[str | None, dict]:
        payload = self.status()
        return payload["next"], self.signal(payload, "publish")

    def move_the_remote(self) -> None:
        other = os.path.join(self.flow.root, "other")
        git(self.flow.root, "clone", "-q", "-b", "main", self.flow.bare, other)
        git(other, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
            "--allow-empty", "--no-verify", "-m", "someone else")
        git(other, "push", "-q", "origin", "main")

    def test_a_remote_that_moved_keeps_the_tag_named_with_the_way_out(self):
        self.move_the_remote()
        for merged in (False, True):
            with self.subTest(merged=merged):
                if merged:
                    git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge main", "origin/main")
                after, seen = self.publish()
                self.assertEqual(("publish", "1.10.0", None), (after, seen.get("unpushed"), seen.get("push")))
                self.assertIn("tag -d 1.10.0", seen["blocked"])
                self.assertIn("git release tag 1.10.0", seen["blocked"])
                self.assertIn("person", seen["blocked"])
        self.assertEqual("1.10.0\n1.9.0\n", git(self.repo, "tag", "-l"))   # nothing moved or deleted
        git(self.repo, "tag", "-d", "1.10.0")
        git(self.repo, "tag", "-a", "1.10.0", "-m", "release: 1.10.0")
        self.assertIn("git release push 1.10.0", self.publish()[1].get("push", ""))

    def foreign(self, tag: str) -> None:
        """An annotated tag on a line the local primary does not contain, as an `upstream` fetch leaves."""
        git(self.repo, "checkout", "-q", "-b", f"line-{tag}", "origin/main")
        self.flow.write(f"{tag}.txt", "x\n")
        self.flow.commit(f"line {tag}")
        git(self.repo, "tag", "-a", tag, "-m", tag)
        git(self.repo, "checkout", "-q", "main")

    def test_a_foreign_tag_is_named_and_hides_nothing(self):
        self.foreign("5.0.0")
        self.foreign("0.4.0")
        after, seen = self.publish()
        self.assertEqual(("publish", "1.10.0", ["0.4.0", "5.0.0"]),
                         (after, seen.get("unpushed"), seen.get("otherTags")))
        self.assertIn("git release push 1.10.0", seen["push"])
        git(self.repo, "push", "-q", "origin", "main", "1.10.0")
        after, seen = self.publish()
        self.assertEqual((None, None, ["0.4.0", "5.0.0"]), (after, seen.get("unpushed"), seen.get("otherTags")))

    def test_an_upstream_tag_merged_into_the_primary_is_not_ours(self):
        git(self.repo, "tag", "-d", "1.10.0")
        git(self.repo, "reset", "-q", "--hard", "origin/main")
        self.foreign("5.0.0")
        git(self.repo, "merge", "-q", "--no-ff", "--no-verify", "-m", "Merge line", "line-5.0.0")
        seen = self.publish()[1]
        self.assertEqual((None, ["5.0.0"]), (seen.get("unpushed"), seen.get("otherTags")))

    def test_a_rebase_leaves_the_pending_tag_marked_newer_than_any_published(self):
        self.foreign("0.4.0")
        self.move_the_remote()
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "rebase", "-q", "origin/main")
        after, seen = self.publish()
        self.assertEqual(("publish", None, ["0.4.0", "1.10.0"], ["1.10.0"]),   # next as without the tag
                         (after, seen.get("unpushed"), seen.get("otherTags"), seen.get("newerTags")))
        text = release_status._human(self.status())
        self.assertIn("1.10.0 is newer than any published version; if it is an abandoned release of "
                      "this repository, a person decides", text)
        self.assertNotIn("0.4.0 is newer", text)

    def test_the_tag_at_the_tip_wins_over_a_higher_one_behind_it(self):
        git(self.repo, "tag", "-a", "3.0.0", "-m", "older line", "main~1")
        self.flow.write("next.txt", "x\n")
        self.flow.commit("release: 1.11.0")
        git(self.repo, "tag", "-a", "1.11.0", "-m", "release: 1.11.0")
        self.assertEqual("1.11.0", self.publish()[1].get("unpushed"))

    def test_a_primary_the_tag_is_not_on_only_names_it(self):
        git(self.repo, "reset", "-q", "--hard", "origin/main")
        for gone in (False, True):
            with self.subTest(local_primary_gone=gone):
                if gone:
                    git(self.repo, "checkout", "-q", "develop")
                    git(self.repo, "branch", "-q", "-D", "main")
                after, seen = self.publish()
                self.assertEqual((None, None, ["1.10.0"]),
                                 (after, seen.get("unpushed"), seen.get("otherTags")))

    def test_without_a_checkout_on_the_primary_only_commands_are_quoted(self):
        self.move_the_remote()
        for tip in (False, True):
            with self.subTest(tag_on_tip=not tip):
                git(self.repo, "checkout", "-q", "develop")
                blocked = self.publish()[1]["blocked"]
                for quoted in blocked.split("`")[1::2]:
                    self.assertTrue(quoted.startswith(("git ", "cd ")), blocked)
                self.assertIn("no checkout", blocked)
                git(self.repo, "checkout", "-q", "main")
                git(self.repo, "reset", "-q", "--hard", "1.10.0")

    def test_an_old_leftover_the_remote_history_holds_is_not_a_release_under_way(self):
        git(self.repo, "tag", "-d", "1.10.0")
        git(self.repo, "reset", "-q", "--hard", "origin/main")
        git(self.repo, "tag", "-a", "0.1.0", "-m", "old", "main")
        self.assertNotIn("unpushed", self.publish()[1])


class TheHandedCommand(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        git(self.repo, "checkout", "-q", "develop")
        self.other = os.path.join(self.flow.root, "the primary")

    def test_it_points_at_the_worktree_that_holds_the_primary_and_its_own_cq(self):
        git(self.repo, "worktree", "add", "-q", self.other, "main")
        own = pathlib.Path(self.other, ".agents", "quenching", "bin", "cq")
        own.parent.mkdir(parents=True)
        own.write_text("", encoding="utf-8")
        line = release.person_push(self.repo, "main", "1.1.0", "upstream")
        self.assertIn(f"cd '{os.path.realpath(self.other)}' && ", line)
        self.assertIn(f"'{os.path.realpath(own)}' git release push 1.1.0 --remote upstream", line)

    def test_no_checkout_on_the_primary_has_no_command(self):
        self.assertIsNone(release.person_push(self.repo, "main", "1.1.0", "origin"))


if __name__ == "__main__":
    unittest.main()
