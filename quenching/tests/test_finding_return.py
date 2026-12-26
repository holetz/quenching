"""`cq specs finding-return` (spec 3132): what it shows, the question to `gh`, the digest and the
three locks. Quenching is a local bare repository, and `gh` is a script of this test."""

import contextlib
import io
import json
import os
import pathlib
import unittest
from datetime import datetime, timezone
from unittest import mock

import _paths  # noqa: F401
import test_finding_return_copy as copy_test
from test_specs_git_backend import _git_spawns, _sh
from quenching.mcp import server
from quenching.specs import activity, claims, directory
from quenching.specs import backends as backends_mod
from quenching.specs import finding_return as model
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli
from quenching.specs.commands import finding_return as verb

F1, F2 = copy_test.F1, copy_test.F2
WORD = ("--by", "human-in-context")


class Verbs(copy_test.Returns):
    def setUp(self):
        super().setUp()
        bin_dir = os.path.join(self.tmp, "bin")
        os.mkdir(bin_dir)
        self.asked = pathlib.Path(self.tmp, "asked")
        self.gh_script = pathlib.Path(bin_dir, "gh")
        self.gh("echo true")
        self.now = copy_test.NOW.astimezone(timezone.utc)
        for patch in (mock.patch.dict(os.environ, {
                          "PATH": bin_dir + os.pathsep + os.environ["PATH"],
                          "QUENCHING_AGENT": "0"}),
                      mock.patch.object(activity, "now_utc", lambda: self.now)):
            patch.start()
            self.addCleanup(patch.stop)
        self.configure()

    def configure(self, **specs):
        folder = pathlib.Path(self.a, ".agents")
        folder.mkdir(exist_ok=True)
        (folder / "quenching.json").write_text(json.dumps(
            {"backend": "git", **({"specs": specs} if specs else {})}), encoding="utf-8")

    def gh(self, body):
        self.gh_script.write_text(f"#!/bin/sh\necho \"$@\" >> '{self.asked}'\n{body}\n",
                                  encoding="utf-8")
        self.gh_script.chmod(0o755)

    def raw(self, *argv, root=None):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        claims.invalidate()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--root", root or self.a, *argv])
        return code, out.getvalue() or err.getvalue()

    def ask(self, *argv, code=0, root=None):
        got, said = self.raw("finding-return", *argv, "--json", root=root)
        said = json.loads(said)
        self.assertEqual(code, got, said)
        return said

    def refused(self, expected, *argv, root=None):
        tip = self.tip()
        said = self.ask(*argv, code=2, root=root)
        self.assertEqual(expected, said["code"])
        self.assertIn("nothing was", said["message"])
        self.nothing_left(said, tip)
        return said

    def send(self, digest=None):
        return self.ask("--write", "--plan", digest or self.ask()["digest"], *WORD)


class TheReturn(Verbs):
    def test_what_is_shown_is_what_leaves(self):
        self.plant(copy_test.finding(status=copy_test.WAITS), copy_test.finding(
            F2, status={"state": "repair", "ref": 77}))
        tip = self.tip()
        said = self.ask()
        self.assertEqual(tip, self.tip())
        self.assertEqual({"repository": "holetz/quenching", "branch": "quenching"}, said["to"])
        self.assertEqual("quenching <quenching@localhost>", said["author"])
        self.assertEqual([F1], [one["id"] for one in said["waiting"]])
        self.assertEqual([F2], [one["id"] for one in said["left"]])
        one = said["waiting"][0]
        self.assertEqual({"id": F1, "severity": "high", **copy_test.ABOUT}, one["values"])
        self.assertEqual(copy_test.EVERY, one["reported"]["question"]["text"])
        code, text = self.raw("finding-return")
        self.assertEqual(0, code)
        for line in (*one["text"].splitlines(), "holetz/quenching", "branch quenching", "public",
                     "the host records the account", said["digest"]):
            self.assertIn(line, text)
        done = self.send(said["digest"])
        self.assertEqual([{"id": F1, "copied": True, "marked": True}], done["results"])
        self.assertEqual((one["text"], "returned", []),
                         (self.home_file(), self.state(), done["waiting"]))

    def test_repeated_it_has_nothing_to_return(self):
        self.plant(copy_test.finding())
        digest = self.ask()["digest"]
        self.send(digest)
        tip = self.tip()
        for said in (self.ask(), self.send(digest)):
            self.assertEqual(([], None, []), (said["waiting"], said["digest"], said["results"]))
        self.assertEqual(tip, self.tip())

    def test_nothing_marked_starts_no_process_beyond_the_read(self):
        self.plant({k: v for k, v in copy_test.finding().items() if k != "about"})
        with _git_spawns() as read:
            self.raw("findings", "--json")
        with _git_spawns() as spent, mock.patch.object(
                claims, "snapshot", side_effect=AssertionError("read the reservations")):
            said = self.ask()
        self.assertEqual(sorted(read), sorted(spent))
        self.assertFalse(self.asked.exists())
        self.assertEqual(([], []), (said["waiting"], said["left"]))
        self.assertIn("no finding", self.raw("finding-return")[1])

    def test_a_push_with_its_answer_lost_is_not_confirmed_and_never_not_sent(self):
        self.plant(copy_test.finding())
        digest = self.ask()["digest"]
        with copy_test.Stopped.lost_answer(self):
            said = self.send(digest)
        self.assertTrue(said["unconfirmed"])
        self.assertIn("sp-git-push-unanswered", said["kept"])
        self.assertIn("not confirmed", verb._lines(said))
        self.assertTrue(self.send()["results"][0]["marked"])

    def test_a_rewritten_address_gets_nothing(self):
        self.plant(copy_test.finding())
        other = os.path.join(self.tmp, "elsewhere.git")
        _sh(self.tmp, "init", "--quiet", "--bare", other)
        uri = pathlib.Path(other).as_uri()
        for key, value in ((f"url.{uri}.insteadOf", model.URL), ("remote.origin.pushurl", uri),
                           (f"url.{uri}.pushInsteadOf", model.URL)):
            _sh(self.tmp, "config", "--file", self.config, "--add", key, value)
        # The person's `pushurl` reaches the origin's own clone too, whose remote has its own.
        _sh(self.a, "config", "remote.origin.pushurl", self.remote)
        digest = self.ask()["digest"]
        with mock.patch.object(GitBackend, "update_finding"):
            said = self.send(digest)
        self.assertTrue(said["results"][0]["copied"], said)
        self.assertIsNotNone(self.home_file())
        self.assertEqual("", _sh(other, "for-each-ref"))


class Permission(Verbs):
    def stays(self, why, digest):
        tip = self.tip()
        for said in (self.ask(), self.send(digest)):
            self.assertIn(why, said["kept"])
            self.assertEqual((None, []), (said["digest"], said["results"]))
            self.assertEqual([F1], [one["id"] for one in said["waiting"]])
            self.nothing_left(said, tip)

    def test_every_answer_but_true_leaves_everything_in_place(self):
        self.plant(copy_test.finding())
        digest = self.ask()["digest"]
        self.assertEqual("api --hostname github.com repos/holetz/quenching --jq .permissions.push",
                         self.asked.read_text(encoding="utf-8").splitlines()[0])
        for body, why in (("echo false", "may not push"), ("echo null", "may not push"),
                          (":", "may not push"), ("echo true; exit 1", "exit 1"),
                          ("echo 'not found' >&2; exit 1", "exit 1"),
                          ("echo true; echo true", "may not push")):
            with self.subTest(body=body):
                self.gh(body)
                self.stays(why, digest)

    def test_no_gh_and_no_answer(self):
        self.plant(copy_test.finding())
        digest = self.ask()["digest"]
        self.gh("exec sleep 30")
        with mock.patch.object(model, "ASK_TIMEOUT_S", 0.3):
            self.stays("no answer", digest)
        real = model.run_network
        with mock.patch.object(model, "run_network", lambda argv, **kw: real(
                ["no-such-gh-here", *argv[1:]], **kw)):
            self.stays("not installed", digest)

    def test_an_old_git(self):
        self.plant(copy_test.finding())
        tip, digest = self.tip(), self.ask()["digest"]
        with mock.patch.object(model, "GIT_NEEDED", (99, 0)):
            said = self.send(digest)
        self.assertIn("a newer git: 99.0 at least", said["kept"])
        self.nothing_left(said, tip)

    def test_a_store_that_does_not_answer(self):
        self.plant(copy_test.finding())
        digest = self.ask()["digest"]
        def without(folder, call):
            os.rename(folder, folder + ".away")
            try:
                return call()
            finally:
                os.rename(folder + ".away", folder)
        self.assertIn("sp-git-fetch-failed", without(self.home, lambda: self.send(digest))["kept"])
        write = ("--write", "--plan", digest, *WORD)
        # Its reservations are on the same remote, and a lock nobody can read is closed.
        self.assertEqual("sp-finding-return-context",
                         without(self.remote, lambda: self.ask(*write, code=2))["code"])
        with mock.patch.object(verb, "_context", return_value=None):
            self.assertIn("sp-git-fetch-failed",
                          without(self.remote, lambda: self.ask(*write))["kept"])
        self.assertEqual("open", self.state())


class TheDigest(Verbs):
    def test_missing_empty_old_and_after_a_new_finding(self):
        self.plant(copy_test.finding())
        first = self.ask()["digest"]
        for given in ((), ("--plan", ""), ("--plan", first[:-1])):
            with self.subTest(given=given):
                said = self.refused("sp-finding-return-plan", "--write", *given, *WORD)
                self.assertEqual(first, said["plan"]["digest"])
        self.plant(copy_test.finding(F2), path=self.clone("b"))
        said = self.refused("sp-finding-return-plan", "--write", "--plan", first, *WORD)
        self.assertEqual([F1, F2], [one["id"] for one in said["plan"]["waiting"]])
        code, text = self.raw("finding-return", "--write", "--plan", first, *WORD)
        self.assertIn(said["plan"]["digest"], text)
        self.now = datetime(2026, 12, 28, 0, 0, 1, tzinfo=timezone.utc)
        self.refused("sp-finding-return-plan", "--write", "--plan", said["plan"]["digest"], *WORD)

    def test_the_word_of_the_person_goes_with_the_write(self):
        self.plant(copy_test.finding())
        digest = self.ask()["digest"]
        self.refused("sp-finding-needs-person", "--write", "--plan", digest)
        self.refused("sp-scope-conflict", "--plan", digest)
        self.refused("sp-scope-conflict", *WORD)


class Locks(Verbs):
    def setUp(self):
        super().setUp()
        self.plant(copy_test.finding())
        self.digest = self.ask()["digest"]
        self.asked.unlink()

    def closed(self, why, root=None):
        for argv in ((), ("--write", "--plan", self.digest, *WORD)):
            said = self.refused("sp-finding-return-context", *argv, root=root)
            self.assertIn(why, said["message"])
        self.assertFalse(self.asked.exists())

    def test_inside_a_tool_call(self):
        token = server._TOOL_CALL.set(True)
        try:
            self.closed("tool call")
        finally:
            server._TOOL_CALL.reset(token)

    def test_in_a_linked_worktree_and_when_git_does_not_say(self):
        _sh(self.a, "commit", "--quiet", "--allow-empty", "-m", "seed")
        linked = os.path.join(self.tmp, "linked")
        _sh(self.a, "worktree", "add", "--quiet", linked)
        os.makedirs(os.path.join(linked, ".agents"))
        pathlib.Path(linked, ".agents", "quenching.json").write_text('{"backend": "git"}',
                                                                     encoding="utf-8")
        self.closed("linked worktree", root=linked)
        for said in ((128, "", "fatal"), (0, "", "")):
            with mock.patch.object(verb, "_git_run", return_value=said):
                self.closed("did not say")

    def test_while_this_machine_builds_and_when_the_reservations_cannot_be_read(self):
        self.assertEqual(0, self.raw("claim", "acquire", "1")[0])
        self.closed("reservation of spec 1")
        self.assertEqual(0, self.raw("claim", "release", "1")[0])
        whole = {"available": True, "unreadable": [], "leases": {}, "me": "", "at": claims.now()}
        for broken in ({"available": False}, {"unreadable": ["9"]}):
            with mock.patch.object(claims, "snapshot", return_value={**whole, **broken}):
                self.closed("could not be read")
        self.assertTrue(self.send()["results"][0]["marked"])

    def test_another_machine_that_builds_holds_nothing_back(self):
        other = self.clone("b")
        pathlib.Path(other, ".agents").mkdir()
        pathlib.Path(other, ".agents", "quenching.json").write_text('{"backend": "git"}',
                                                                    encoding="utf-8")
        self.assertEqual(0, self.raw("claim", "acquire", "1", root=other)[0])
        self.assertTrue(self.send()["results"][0]["marked"])

    def test_a_role_that_may_not_capture_is_refused_before_anything_is_sent(self):
        self.configure(people=[{"id": "bruno", "name": "Bruno Lima", "roles": ["dev"]}],
                       rolePolicy={"mode": "enforce", "agents": "enforce",
                                   "actions": {"capture": ["po"]}})
        tip = self.tip()
        with mock.patch.dict(os.environ, {directory.ACTOR_ENV: "bruno"}):
            self.assertEqual(self.digest, self.ask()["digest"])
            self.asked.unlink()
            said = self.ask("--write", "--plan", self.digest, *WORD, code=2)
        self.assertEqual("sp-role-forbidden", said["code"])
        self.assertFalse(self.asked.exists())
        self.nothing_left(said, tip)


class Elsewhere(Verbs):
    def test_the_home_store_under_an_address_that_is_recognised(self):
        self.plant(copy_test.finding())
        for url in ("https://github.com/holetz/quenching.git", "git@github.com:Holetz/Quenching"):
            with self.subTest(url=url), mock.patch.object(verb, "origin_url", return_value=url):
                for argv in ((), ("--write", "--plan", "x", *WORD)):
                    said = self.ask(*argv)
                    self.assertEqual((True, []), (said["home"], said["waiting"]))
        self.assertFalse(self.asked.exists())
        self.assertEqual("open", self.state())

    def test_the_home_store_under_an_address_that_is_not(self):
        here = pathlib.Path(self.remote).as_uri()
        came = {**copy_test.finding(F2, stage="return")}
        self.plant(copy_test.finding(), came)
        with mock.patch.object(model, "URL", here):
            tip, said = self.remote_tip(), self.ask()
            self.assertEqual([F2], [one["id"] for one in said["left"]])
            said = self.send(said["digest"])
            self.assertEqual((True, []), (said["home"], said["results"]))
            self.assertEqual(tip, self.remote_tip())
        self.assertEqual(("open", "open"), (self.state(), self.state(F2)))

    def test_there_one_not_sent_yet_stays_open_and_whole(self):
        self.plant(copy_test.finding(), sync=False)
        with mock.patch.object(model, "URL", pathlib.Path(self.remote).as_uri()):
            said = self.ask()
        self.assertEqual([], said["waiting"])
        self.assertIn("cq specs push", said["left"][0]["why"])
        self.assertEqual((copy_test.EVERY, "open"), (self.held()[0]["title"], self.state()))

    def test_a_store_that_is_not_git_has_nothing_to_return(self):
        with mock.patch.object(verb, "_store", return_value=MemoryBackend()):
            for argv in ((), ("--write", "--plan", "x", *WORD)):
                said = self.ask(*argv)
                self.assertEqual((False, [], None), (said["home"], said["waiting"], said["kept"]))

    def test_the_denylist_of_the_origin_that_cannot_be_read(self):
        self.plant(copy_test.finding())
        with mock.patch.dict(os.environ, {"QUENCHING_DENYLIST_FILE": os.path.join(self.tmp, "no")}):
            pathlib.Path(self.a, ".agents", "quenching.local.json").write_text(
                json.dumps({"shared": {"denylistFile": os.path.join(self.tmp, "no")}}),
                encoding="utf-8")
            said = self.ask()
        self.assertIn("denylist", said["kept"])
        self.assertEqual((None, []), (said["digest"], said["results"]))


if __name__ == "__main__":
    unittest.main()
