"""The one write a host may make (`store_loan.writing`, spec 3080): a rank, as the person of the request, through a
pending ref of its own, saved only when the remote is known to hold it. Temporary bare remotes only."""

import contextlib
import json
import os
import stat
import subprocess
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import _sh
from test_specs_notes import PEOPLE, Store
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend

SHARED = "refs/quenching/pending/quenching"
HOSTED = "refs/quenching/pending-host/"


def rank(spec, level):
    return ["record", str(spec), "priority", f"--set=level={level}"]


class Hosted(Store):
    """A clone of a store with two specs that grants a host `rank`; the process itself runs as Ana, a `po`, and the
    request is Bruno's unless a test says otherwise."""

    def setUp(self):
        super().setUp()
        self.declare()
        self.root = os.path.realpath(self.a)
        store_loan._ANSWERS.clear()
        for held in (store_loan._HOST_READERS, store_loan._HOST_QUEUES):
            held.clear()
            self.addCleanup(held.clear)
        self.addCleanup(git_mod._STORES.clear)
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.before = self.tip()

    def declare(self, people=None, **specs):
        document = {"backend": "git", "specs": {
            "people": people or [PEOPLE[0], {**PEOPLE[1], "roles": ["po"]}], "hostWrites": ["rank"], **specs}}
        with open(os.path.join(self.a, ".agents", "quenching.json"), "w") as handle:
            json.dump(document, handle)

    def tip(self):
        return _sh(self.remote, "rev-parse", "refs/heads/quenching").strip()

    def held(self, ref):
        return subprocess.run(["git", "-C", self.a, "rev-parse", "-q", "--verify", ref],
                              capture_output=True, text=True).stdout.strip()

    def host_refs(self):
        return _sh(self.a, "for-each-ref", "--format=%(refname)", HOSTED).split()

    def remote_spec(self, number):
        return _sh(self.remote, "cat-file", "-p", f"refs/heads/quenching:specs/{number}.md")

    @contextlib.contextmanager
    def request(self, person="bruno"):
        with store_loan.acting("login", person, remote_of=self.root):
            yield

    def move(self, *changes, person="bruno", before_save=None):
        """One host write of `changes` (`(spec, level)`), as the portal makes it."""
        with self.request(person), store_loan.writing(self.root, "rank", "Portal") as lane:
            for spec, level in changes:
                code, got = store_loan.verb(self.root, rank(spec, level))
                self.assertEqual(0, code, got)
            if before_save:
                before_save()
            return lane.save()

    def refusal(self, *changes, **given):
        with self.assertRaises(BackendRefusal) as refused:
            self.move(*changes, **given)
        return refused.exception.err

    def another_session(self, spec, level):
        """A rank another session of this clone wrote and did not send; returns its pending ref."""
        code, got = self.run_cli(self.a, *rank(spec, level), "--json")
        self.assertEqual(0, code, got)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return self.held(SHARED)

    def hook(self, script):
        path = os.path.join(self.remote, "hooks", "pre-receive")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("#!/bin/sh\n" + script)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class Saved(Hosted):
    def test_an_accepted_push_is_saved_and_signed_by_the_person_through_the_host(self):
        self.assertEqual("saved", self.move((1, 10), (2, 20)))
        self.assertIn("level: 10", self.remote_spec(1))
        self.assertIn("level: 20", self.remote_spec(2))
        self.assertEqual(([], ""), (self.host_refs(), self.held(SHARED)))
        with self.request():
            events = GitBackend(self.root).list_events()[0]
        written = [e for e in events if e["kind"] == "record"]
        self.assertEqual({("bruno", "host", "Portal")}, {(e["actor"], e["via"], e["host"]) for e in written})
        self.assertEqual(2, len(written))

    def test_two_writes_of_one_request_leave_in_one_push(self):
        real = GitBackend._push
        with mock.patch.object(GitBackend, "_push", autospec=True, side_effect=real) as pushed:
            self.move((1, 10), (2, 20))
        self.assertEqual(1, pushed.call_count)

    def test_a_move_that_changes_nothing_leaves_the_branch_and_every_ref(self):
        mine = self.another_session(2, 5)
        with self.request(), store_loan.writing(self.root, "rank", "Portal") as lane:
            self.assertEqual("unchanged", lane.save())
        self.assertEqual((self.before, mine, []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_push_another_clone_got_ahead_of_is_replayed_and_saved(self):
        other = self.repo("b", PEOPLE)

        def another_clone():
            code, got = self.run_cli(other, *rank(2, 7), "--json")
            self.assertEqual(0, code, got)
            self.push(other)

        def ahead():
            thread = threading.Thread(target=another_clone)    # a new thread holds nothing of this request
            thread.start()
            thread.join()
        self.assertEqual("saved", self.move((1, 10), before_save=ahead))
        self.assertIn("level: 10", self.remote_spec(1))
        self.assertIn("level: 7", self.remote_spec(2))


class NotSaved(Hosted):
    def test_a_rejected_push_removes_only_the_requests_ref(self):
        mine = self.another_session(2, 5)
        self.hook("exit 1\n")
        err = self.refusal((1, 10))
        self.assertEqual("sp-git-push-failed", err["code"], err)
        self.assertEqual((self.before, mine, []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_successful_request_leaves_the_other_sessions_ref_and_never_sends_it(self):
        mine = self.another_session(2, 5)
        self.assertEqual("saved", self.move((1, 10)))
        self.assertEqual((mine, []), (self.held(SHARED), self.host_refs()))
        self.assertNotIn("level: 5", self.remote_spec(2))

    def test_a_spec_another_session_has_an_unsent_write_on_is_refused_by_name(self):
        mine = self.another_session(2, 5)
        err = self.refusal((1, 10), (2, 20))
        self.assertEqual(("sp-host-pending-foreign", ["2"]), (err["code"], err["specs"]), err)
        self.assertIn("#2", err["message"])
        self.assertEqual((self.before, mine, []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_request_that_fails_between_two_writes_keeps_nothing(self):
        with self.assertRaises(RuntimeError), self.request(), store_loan.writing(self.root, "rank", "Portal"):
            self.assertEqual(0, store_loan.verb(self.root, rank(1, 10))[0])
            self.assertEqual(1, len(self.host_refs()))
            raise RuntimeError
        self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_fetch_that_fails_writes_nothing(self):
        _sh(self.a, "config", "remote.origin.url", os.path.join(self.tmp, "gone.git"))
        err = self.refusal((1, 10))
        self.assertEqual("sp-git-fetch-failed", err["code"], err)
        self.assertEqual([], self.host_refs())

    def test_the_person_is_judged_on_what_was_fetched(self):
        """The store branch drops Bruno's role after this clone last read it: the next write sees it."""
        other = self.repo("b", PEOPLE)
        backend = GitBackend(other)
        backend.write_config({"people": PEOPLE, "hostWrites": ["rank"]})
        err = self.refusal((1, 10))
        self.assertEqual("sp-role-forbidden", err["code"], err)
        self.assertEqual([], self.host_refs())

    def test_each_person_and_grant_that_may_not_write_is_refused_before_any_write(self):
        people = [PEOPLE[0], {**PEOPLE[1], "roles": ["po"]}]
        for code, specs, person in (("sp-host-writes-off", {"hostWrites": []}, "bruno"),
                                    ("sp-host-no-person", {}, ""),
                                    ("sp-host-unknown-person", {}, "zed"),
                                    ("sp-host-person-ambiguous", {"people": [*people, people[1]]}, "bruno"),
                                    ("sp-role-forbidden", {"people": PEOPLE, "rolePolicy": {"mode": "warn"}}, "bruno")):
            with self.subTest(code):
                self.declare(**{"people": people, **specs})
                self.assertEqual(code, self.refusal((1, 10), person=person)["code"])
                self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_read_only_process_and_an_agent_server_write_nothing(self):
        for code, env in (("sp-read-only", {"QUENCHING_SPECS_READ_ONLY": "1"}),
                          ("sp-host-agent-run", {"QUENCHING_AGENT": "1"})):
            with self.subTest(code), mock.patch.dict(os.environ, env):
                self.assertEqual(code, self.refusal((1, 10))["code"])
                self.assertEqual((self.before, []), (self.tip(), self.host_refs()))


class OnlyTheRank(Hosted):
    def test_every_other_write_stays_refused_inside_the_hosts_write(self):
        others = (["record", "1", "approved", "--set=by=human"], ["record", "1", "priority", "--set=by=bruno"],
                  ["record", "1", "priority", "--set=level=1", "--set=why=x"], [*rank(1, 1), "--as-role=po"],
                  ["record", "1", "costOfDelay", "--set=level=1"], ["note", "1", "--subject=risk", "x"],
                  ["discover", "1", "decision: x"], ["milestone-set", "m1", "--name=x"], ["new", "x"], ["push"],
                  ["push", "--drop", "1"])
        with self.request(), store_loan.writing(self.root, "rank", "Portal") as lane:
            for argv in others:
                with self.subTest(argv=argv):
                    code, got = store_loan.verb(self.root, argv)
                    self.assertNotEqual(0, code, got)
            self.assertEqual("unchanged", lane.save())
        self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_rank_outside_the_hosts_write_is_refused_by_the_store(self):
        with self.request():
            code, got = store_loan.verb(self.root, rank(1, 10))
        self.assertEqual((2, "sp-read-only"), (code, got["code"]), got)
        self.assertEqual((self.before, ""), (self.tip(), self.held(SHARED)))

    def test_the_requests_store_keeps_no_card(self):
        with self.request(), store_loan.writing(self.root, "rank", "Portal") as lane:
            self.assertIsNone(lane.backend.card())


class NotKnown(Hosted):
    """A push that got no answer."""

    def no_answer(self, landed: bool):
        real = GitBackend._push

        def push(backend, lease, commit, timeout=None):
            if landed:
                real(backend, lease, commit, timeout)
            return git_mod.GIT_NO_ANSWER, "the remote did not answer"
        return mock.patch.object(GitBackend, "_push", push)

    def test_one_that_the_remote_shows_landed_is_saved(self):
        with self.no_answer(landed=True):
            self.assertEqual("saved", self.move((1, 10)))
        self.assertEqual([], self.host_refs())

    def test_one_that_cannot_be_confirmed_is_never_saved_and_never_sent_again(self):
        mine = self.another_session(2, 5)
        real = GitBackend._fetch

        def unreadable(backend, resolve=True, timeout=None):
            if pushed:
                raise git_mod._refusal("sp-git-fetch-failed", "the remote did not answer")
            return real(backend, resolve, timeout)
        pushed = []
        with self.no_answer(landed=False), mock.patch.object(GitBackend, "_fetch", unreadable):
            err = self.refusal((1, 10), before_save=lambda: pushed.append(True))
        self.assertEqual("sp-host-save-unknown", err["code"], err)
        kept = self.host_refs()
        self.assertEqual(1, len(kept))
        self.assertEqual(mine, self.held(SHARED))
        git_mod._STORES.clear()
        GitBackend(self.a).push()          # the next push of the clone: it sends the other session's write alone
        self.assertEqual(kept, self.host_refs())
        self.assertIn("level: 5", self.remote_spec(2))
        self.assertNotIn("level: 10", self.remote_spec(1))

    def test_a_remote_that_does_not_show_it_yet_is_no_proof_it_never_will(self):
        with self.no_answer(landed=False):
            err = self.refusal((1, 10))
        self.assertEqual("sp-host-save-unknown", err["code"], err)
        self.assertEqual((self.before, 1), (self.tip(), len(self.host_refs())))


if __name__ == "__main__":
    unittest.main()
