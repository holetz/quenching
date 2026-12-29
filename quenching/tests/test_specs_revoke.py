"""An approval revoked before the build starts (spec 3200): the record, the refusals, the race with
the build and what the readers answer afterwards. Over a temporary git store."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import pathlib
import shutil
import subprocess
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import _ready
import test_specs_steps as steps_test
from quenching.specs import backends as backends_mod
from quenching.common import git as git_common
from quenching.specs import claims, contract, mcp
from quenching.specs.commands import fields
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.cli import main
from quenching.specs.parse.sections import approval_version, filled_bodies

ROOT = pathlib.Path(__file__).resolve().parents[2]
REASON = "o desenho mudou depois da conversa"
READY = ("Problem", "Proposal", "Out of Scope", "Impact", "Validation", "Design",
         "Alternatives Considered", "Open Decisions", "Risks", "Tasks")


class RevokeFixture(steps_test.VerbFixture):
    def setUp(self):
        super().setUp()
        self.one = self.spec("um")
        with mock.patch("sys.stdin", io.StringIO(_ready.markdown())):
            code, said = self.cli("section", self.one, ",".join(_ready.headings()), "--write")
        self.assertEqual(0, code, said)

    def approve(self, by: str = "human", root=None) -> None:
        code, said = self.cli("record", self.one, "approved", "--set", f"by={by}", root=root)
        self.assertEqual(0, code, said)

    def revoke(self, reason: str = REASON, *argv, root=None):
        return self.cli("record", self.one, "approved", "--revoke", reason, *argv, root=root)

    def document(self, root=None) -> str:
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        info, err = GitBackend(root or self.path).read_spec(int(self.one))
        self.assertFalse(err, err)
        return info["text"]

    def record(self, name: str):
        return self.fresh("record", self.one, name)[1].get("value")

    def assert_refused(self, code: str, result) -> dict:
        status, said = result
        self.assertEqual((2, code), (status, said.get("code")), said)
        return said

    def people(self, *rows: dict) -> None:
        pathlib.Path(self.path, ".agents").mkdir(exist_ok=True)
        pathlib.Path(self.path, ".agents", "quenching.json").write_text(
            json.dumps({"specs": {"people": list(rows)}}))


def warned_cli(case, *argv):
    """`(code, payload, stderr)` of one verb."""
    git_mod._STORES.clear()
    backends_mod._BACKEND_CACHE.clear()
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(["--root", case.path, *argv, "--json"])
    return code, json.loads(out.getvalue()), err.getvalue()


def hold_revocation(case):
    """The lease of a revocation under way, held from the first clone; returns its release."""
    store = claims.Store(case.path)
    me = claims.holder_of(claims.machine_id(case.path), "s1")
    lease = claims.new_lease(case.one, me, None, claims.REVOKE_MINUTES, claims.now(),
                             stage=claims.REVOKE_STAGE)
    mine = store.make(lease)
    case.assertTrue(store.swap(case.one, mine, None))
    return lambda: case.assertTrue(store.swap(case.one, None, mine))


class TheRevocation(RevokeFixture):
    def test_it_removes_the_approval_keeps_who_and_why_and_adds_one_line(self):
        self.people({"id": "ana", "name": "Ana Souza", "handles": {}, "roles": ["po"]})
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.approve("human-in-context")
            code, said = self.revoke()
        today = datetime.date.today().isoformat()
        held = {"date": today, "by": "human", "person": "ana", "reason": REASON,
                "approvedDate": today, "approvedBy": "human-in-context"}
        self.assertEqual((0, held), (code, said["value"]), said)
        self.assertIsNone(self.record("approved"))
        self.assertEqual(held, self.record("revoked"))
        self.assertIn(f"- approval revoked: {today} by ana — {REASON}", self.document())

    def test_the_feed_keeps_both_events(self):
        self.approve()
        self.assertEqual(0, self.revoke()[0])
        rows = self.fresh("activity", "--spec", self.one)[1]["events"]
        written = [e["fields"] for e in rows if e["kind"] == "record"]
        self.assertEqual([["approved"], ["approved", "revoked"]], written, rows)

    def test_a_second_cycle_keeps_both_lines_and_the_last_record(self):
        self.approve()
        self.assertEqual(0, self.revoke("primeira vez: {a}, \"b\" # c")[0])
        self.approve()
        self.assertEqual(0, self.revoke("segunda vez")[0])
        text = self.document()
        self.assertEqual(2, text.count("- approval revoked: "), text)
        self.assertEqual("segunda vez", self.record("revoked")["reason"])

    def test_it_is_refused_writing_nothing(self):
        self.assert_refused("sp-revoke-not-approved", self.revoke())
        self.approve()
        before = self.document()
        for reason in ("", "  ", "duas\nlinhas", "avise fulano@exemplo.co", "x" * 201):
            self.assert_refused("sp-revoke-reason", self.revoke(reason))
        for by in ("session", "orchestrator-forced"):
            self.assert_refused("sp-revoke-by", self.revoke(REASON, "--set", f"by={by}"))
        self.assert_refused("sp-revoke-by", self.revoke(REASON, "--set", "date=2020-01-01"))
        self.assert_refused("sp-revoke-flags", self.revoke(REASON, "--supersede", "outra"))
        self.assert_refused("sp-revoke-not-approval", self.cli("record", self.one, "branch",
                                                              "--revoke", REASON))
        self.assertEqual(before, self.document())

    def test_an_agent_revokes_only_with_the_persons_yes(self):
        self.approve()
        before = self.document()
        said = self.assert_refused("sp-approved-agent-human",
                                   self.agent("record", self.one, "approved", "--revoke", REASON))
        self.assertIn("human-in-context", said["message"])
        self.assertEqual(before, self.document())
        code, said = self.agent("record", self.one, "approved", "--revoke", REASON,
                                "--by", "human-in-context")
        self.assertEqual((0, "human-in-context"), (code, said["value"]["by"]), said)

    def test_a_role_that_may_not_approve_may_not_revoke(self):
        self.approve()
        self.people({"id": "bia", "name": "Bia Lima", "handles": {}, "roles": ["dev"]})
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "bia"}):
            before = self.document()
            self.assert_refused("sp-role-forbidden", self.revoke())
            self.assertEqual(before, self.document())

    def test_the_revoked_record_has_no_other_writer(self):
        self.approve()
        for argv in (["--set", "reason=outro"], ["--revoke", "outro"]):
            self.assert_refused("sp-record-not-writable",
                                self.cli("record", self.one, "revoked", *argv))


class TheBuildStarted(RevokeFixture):
    """Each sign of a started build refuses, writing nothing."""

    def setUp(self):
        super().setUp()
        self.approve()

    def assert_started(self, sign: str, root=None) -> None:
        before = self.document()
        said = self.assert_refused("sp-revoke-started", self.revoke(root=root))
        self.assertIn(sign, said["sign"])
        self.assertIn("abandon", said["message"])
        self.assertEqual(before, self.document())

    def stamp(self, name: str, *pairs: str) -> None:
        sets = [word for pair in pairs for word in ("--set", pair)]
        code, said = self.cli("record", self.one, name, *sets)
        self.assertEqual(0, code, said)

    def test_a_branch_record_unsent_or_sent(self):
        self.stamp("branch", "base=develop", "work=feat/x")
        self.assert_started("branch:")
        self.assertEqual(0, self.cli("push")[0])
        self.assert_started("branch:")

    def test_a_pr_record(self):
        self.stamp("pr", "number=1", "url=https://example.test/1", "date=2027-01-10")
        self.assert_started("pr:")

    def test_a_merge_record(self):
        self.stamp("merge", "strategy=squash", "subject=x")
        self.assert_started("merge:")

    def test_a_ticked_task_and_a_blocked_one(self):
        self.assertEqual(0, self.cli("task", "--spec", self.one, "--block", "1.1",
                                     "--reason", "espera")[0])
        self.assert_started("ticked or blocked")
        self.assertEqual(0, self.cli("task", "--spec", self.one, "--check", "1.1")[0])
        self.assert_started("ticked or blocked")

    def test_an_archived_spec(self):
        with mock.patch("sys.stdin", io.StringIO("Abandonada.\n")):
            self.assertEqual(0, self.cli("section", self.one, "Outcome", "--write")[0])
        with mock.patch("sys.stdin", io.StringIO("Um problema.\n")):
            self.assertEqual(0, self.cli("section", self.one, "Problem", "--write")[0])
        code, said = self.cli("promote", self.one, "--outcome", "abandoned")
        self.assertEqual(0, code, said)
        self.assert_started("archived")

    def test_a_run_record_alone_is_no_sign(self):
        self.stamp("run", "state=continue", "verifier=not-run", "date=2027-01-10")
        code, said = self.revoke()
        self.assertEqual(0, code, said)

    def test_a_live_lease_of_this_machine_and_a_lapsed_one(self):
        self.assertEqual(0, self.cli("claim", "acquire", self.one)[0])
        self.assert_started("live lease")
        later = claims.now() + datetime.timedelta(hours=2)
        with mock.patch.object(claims, "now", return_value=later):
            code, said = self.revoke()
        self.assertEqual(0, code, said)
        self.assertEqual({}, claims.Store(self.path).heads(self.one))

    def test_a_remote_that_does_not_answer(self):
        before = self.document()
        away = self.remote + ".away"
        os.rename(self.remote, away)
        try:
            self.assert_refused("sp-revoke-remote", self.cli(
                "record", self.one, "approved", "--revoke", REASON))
        finally:
            os.rename(away, self.remote)
        self.assertEqual(before, self.document())

    def test_the_revocation_is_on_the_remote_when_it_answers(self):
        self.assertEqual(0, self.revoke()[0])
        blob = subprocess.run(["git", "-C", self.remote, "show", f"quenching:specs/{self.one}.md"],
                              capture_output=True, text=True, check=True).stdout
        self.assertIn("revoked:", blob)
        self.assertNotIn("\napproved:", blob)
        self.assertEqual({}, claims.Store(self.path).heads(self.one))


class TheRace(RevokeFixture):
    """Two clones over one bare remote, and the two sides of one machine."""

    def setUp(self):
        super().setUp()
        self.approve()
        self.assertEqual(0, self.cli("push")[0])
        self.other = str(pathlib.Path(self.path).parent / f"{pathlib.Path(self.path).name}-outro")
        subprocess.run(["git", "clone", "--quiet", self.remote, self.other], check=True,
                       capture_output=True)
        self.addCleanup(shutil.rmtree, self.other, True)

    def claim(self, action: str = "acquire", root=None):
        return self.fresh("claim", action, self.one, root=root)

    def stamp_branch(self, root=None):
        return self.fresh("record", self.one, "branch", "--set", "base=develop", "--set",
                          "work=feat/x", root=root)

    def test_with_the_builds_lease_held_the_revocation_is_refused(self):
        self.assertEqual(0, self.claim(root=self.other)[0])
        before = self.document()
        self.assert_refused("sp-revoke-started", self.revoke())
        self.assertEqual(before, self.document())

    def test_with_the_revocations_lease_held_nothing_starts_on_either_machine(self):
        store = claims.Store(self.path)
        me = claims.holder_of(claims.machine_id(self.path), "s1")
        lease = claims.new_lease(self.one, me, None, claims.REVOKE_MINUTES, claims.now(),
                                 stage=claims.REVOKE_STAGE)
        self.assertTrue(store.swap(self.one, store.make(lease), None))
        for root in (self.path, self.other):
            for action in ("acquire", "renew", "take", "release"):
                code, said = self.claim(action, root=root)
                self.assertEqual((1, "revoking"), (code, said.get("reason")), (root, action, said))
            self.assert_refused("sp-record-revoking", self.stamp_branch(root))
            # The approval still stands, and a stamp that restates it is no answer to a person.
            self.assert_refused("sp-record-revoking", self.fresh(
                "record", self.one, "approved", "--set", "by=human", root=root))
        self.assert_refused("sp-revoke-started", self.revoke())

    def test_a_lease_taken_between_the_read_and_the_swap_refuses_the_revocation(self):
        self.assertEqual(0, self.claim(root=self.other)[0])
        before = self.document()
        with mock.patch.object(claims.Store, "read", return_value=(None, {})):
            said = self.assert_refused("sp-revoke-started", self.revoke())
        self.assertIn("another writer", said["sign"])
        self.assertEqual(before, self.document())

    def test_a_claim_that_cannot_fetch_the_spec_keeps_no_lease(self):
        refused = BackendRefusal({"code": "sp-git-fetch-failed", "message": "sem resposta"})
        with mock.patch.object(GitBackend, "read_spec_fetched", side_effect=refused):
            code, said = self.claim()
        self.assertEqual((2, "sp-claim-git"), (code, said["code"]), said)
        self.assertEqual({}, claims.Store(self.path).heads(self.one))

    def test_a_second_acquire_that_cannot_fetch_gives_back_the_lease_it_held(self):
        self.assertEqual(0, self.claim()[0])
        store = claims.Store(self.path)
        held = store.read(self.one)[0]
        refused = BackendRefusal({"code": "sp-git-fetch-failed", "message": "sem resposta"})
        later = claims.now() + datetime.timedelta(minutes=10)
        with mock.patch.object(claims, "now", return_value=later), \
                mock.patch.object(GitBackend, "read_spec_fetched", side_effect=refused):
            code, said = self.claim()
        self.assertEqual((2, "sp-claim-git"), (code, said["code"]), said)
        self.assertEqual(held, store.read(self.one)[0])

    def test_a_stamp_unsent_when_the_lease_lapsed_is_refused_at_the_push_after_it(self):
        self.assertEqual(0, self.claim(root=self.other)[0])
        code, said = self.stamp_branch(self.other)          # held in that clone, never sent
        self.assertEqual(0, code, said)
        later = claims.now() + datetime.timedelta(hours=2)
        with mock.patch.object(claims, "now", return_value=later):
            code, said = self.revoke()
        self.assertEqual(0, code, said)
        code, said = self.cli("push", root=self.other)
        self.assertNotEqual(0, code, said)
        document = subprocess.run(["git", "-C", self.remote, "show",
                                   f"quenching:specs/{self.one}.md"],
                                  capture_output=True, text=True, check=True).stdout
        self.assertIn("revoked:", document)
        self.assertNotIn("\nbranch:", document)

    def test_after_it_landed_nothing_starts_on_either_machine(self):
        self.assertEqual(0, self.cli("show", self.one, root=self.other)[0])   # a cache to outdate
        self.assertEqual(0, self.revoke()[0])
        for root in (self.path, self.other):
            code, said = self.claim(root=root)
            self.assertEqual((1, "revoked", REASON),
                             (code, said.get("reason"), said.get("revoked", {}).get("reason")), said)
            self.assertEqual({}, claims.Store(root).heads(self.one))
            self.assert_refused("sp-record-revoked", self.stamp_branch(root))

    def test_a_write_on_the_spec_between_the_read_and_the_push_fails_the_revocation(self):
        real = GitBackend._push
        raced = []

        def push(backend, lease, commit, **limit):
            if not raced and "refs/heads/quenching" in (lease or ""):
                raced.append(True)
                self.assertEqual(0, self.cli("record", self.one, "branch", "--set", "base=develop",
                                             "--set", "work=feat/x", root=self.other)[0])
                self.assertEqual(0, self.cli("push", root=self.other)[0])
            return real(backend, lease, commit, **limit)

        with mock.patch.object(claims, "revoking", return_value=False), \
                mock.patch.object(GitBackend, "_push", push):
            code, said = self.revoke()
        self.assertEqual((True, 2), (bool(raced), code), said)
        self.assertIn(said["code"], ("sp-revoke-changed", "sp-revoke-started"), said)
        self.assertIn("approved:", self.document())
        self.assertIsNone(self.record("revoked"))


class ProgressOnARevokedSpec(RevokeFixture):
    def setUp(self):
        super().setUp()
        body = "### 1. A\n\n- [ ] 1.1 Fazer\n      files: a.txt\n"
        with mock.patch("sys.stdin", io.StringIO(body)):
            self.assertEqual(0, self.cli("section", self.one, "Tasks", "--write")[0])
        self.approve()
        self.assertEqual(0, self.revoke()[0])

    def test_no_tick_and_no_pr_record_and_no_extra_fetch(self):
        before = self.document()
        sentence = self.assert_refused("sp-record-revoked", self.cli(
            "record", self.one, "branch", "--set", "base=develop", "--set", "work=feat/x"))
        with mock.patch.object(GitBackend, "read_spec_fetched",
                               side_effect=AssertionError("an extra fetch")):
            for argv in (("--check", "1.1"), ("--descope", "1.1", "--reason", "fora")):
                said = self.assert_refused("sp-record-revoked",
                                           self.cli("task", "--spec", self.one, *argv))
                self.assertEqual(sentence["message"], said["message"])
            said = self.assert_refused("sp-record-revoked", self.cli(
                "record", self.one, "pr", "--set", "number=1", "--set",
                "url=https://example.test/1", "--set", "date=2027-01-10"))
        self.assertEqual(sentence["message"], said["message"])
        self.assertEqual(before, self.document())

    def test_the_tick_goes_on_after_a_person_approves_again(self):
        self.approve()
        self.assertEqual(0, self.cli("task", "--spec", self.one, "--check", "1.1")[0])


@unittest.skipUnless(os.name == "posix", "the hanging remote is a shell script")
class TheRemoteThatHangs(RevokeFixture):
    """The lease read of an approval has its own deadline (finding 20261229-a55eaac7)."""

    def setUp(self):
        super().setUp()
        self.assertEqual(0, self.cli("push")[0])
        for patched in (mock.patch.object(fields, "APPROVAL_READ_S", 1, create=True),
                        mock.patch.dict(os.environ, {git_common.TIMEOUT_ENV: "8"})):
            patched.start()
            self.addCleanup(patched.stop)

    def slow(self, seconds: int) -> None:
        """Every `ls-remote` and fetch of `origin` waits `seconds` before git answers it."""
        script = pathlib.Path(self.path).parent / f"{pathlib.Path(self.path).name}-slow.sh"
        script.write_text(f'#!/bin/sh\nsleep {seconds}\nexec git-upload-pack "$@"\n')
        script.chmod(0o755)
        self.addCleanup(script.unlink)
        subprocess.run(["git", "-C", self.path, "config", "remote.origin.uploadpack",
                        str(script)], check=True)

    def approve_timed(self):
        began = time.monotonic()
        code, said, warned = warned_cli(self, "record", self.one, "approved", "--set",
                                        "by=human-in-context")
        return code, said, warned, time.monotonic() - began

    def test_an_approval_does_not_wait_the_git_limit_and_says_what_it_did_not_read(self):
        self.slow(30)
        code, said, warned, took = self.approve_timed()
        self.assertEqual(0, code, said)
        self.assertLess(took, 6)
        self.assertIn("could not be read", warned)

    def test_a_lower_git_limit_still_applies(self):
        self.slow(30)
        with mock.patch.object(fields, "APPROVAL_READ_S", 20, create=True), \
                mock.patch.dict(os.environ, {git_common.TIMEOUT_ENV: "1"}):
            code, said, warned, took = self.approve_timed()
        self.assertEqual(0, code, said)
        self.assertLess(took, 6)

    def test_an_answering_remote_is_read_and_nothing_is_warned(self):
        code, said, warned, _ = self.approve_timed()
        self.assertEqual((0, ""), (code, warned), said)

    def test_the_branch_stamp_keeps_the_git_limit(self):
        hold_revocation(self)
        self.slow(3)
        self.assert_refused("sp-record-revoking", self.fresh(
            "record", self.one, "branch", "--set", "base=develop", "--set", "work=feat/x"))


class TheOldCopy(RevokeFixture):
    """Another clone, inside the 30 s of its cache (finding 20261229-e764b955)."""

    def setUp(self):
        super().setUp()
        self.approve()
        self.assertEqual(0, self.cli("push")[0])
        self.other = str(pathlib.Path(self.path).parent / f"{pathlib.Path(self.path).name}-outro")
        subprocess.run(["git", "clone", "--quiet", self.remote, self.other], check=True,
                       capture_output=True)
        self.addCleanup(shutil.rmtree, self.other, True)
        self.assertEqual(0, self.fresh("show", self.one, root=self.other)[0])     # its old copy

    def there(self, *argv):
        return self.fresh("record", self.one, "approved", *argv, root=self.other)

    def refused_while_revoking(self) -> None:
        release = hold_revocation(self)
        self.assert_refused("sp-record-revoking", self.there("--set", "by=human"))
        release()

    def test_approving_again_after_the_refusal_is_judged_on_the_revoked_spec(self):
        self.refused_while_revoking()
        self.assertEqual(0, self.revoke()[0])
        code, said = self.there("--set", "by=human")
        self.assertEqual(0, code, said)
        # A person's new approval, written over the revocation, and not the old copy's answer.
        text = self.document(root=self.other)
        self.assertIn("\nrevoked:", text)
        self.assertIn("\napproved:", text)

    def test_a_clone_that_was_never_refused_is_not_told_it_stands(self):
        self.assertEqual(0, self.revoke()[0])
        self.assert_refused("sp-record-revoked", self.there("--set", "by=human"))

    def test_another_word_than_the_one_held_is_told_of_the_revocation(self):
        self.assertEqual(0, self.revoke()[0])
        self.assert_refused("sp-record-revoked", self.there("--set", "by=session"))

    def test_a_read_after_the_refusal_sees_the_revocation(self):
        self.refused_while_revoking()
        self.assertEqual(0, self.revoke()[0])
        code, said = self.there()
        self.assertEqual((1, None), (code, said.get("value")), said)

    def test_a_standing_approval_restated_answers_as_before(self):
        code, said = self.there("--set", "by=human")
        self.assertEqual((0, "human"), (code, said.get("value", {}).get("by")), said)

    def test_with_the_remote_away_the_restated_approval_answers_from_the_copy(self):
        away = self.remote + ".away"
        os.rename(self.remote, away)
        try:
            code, said = self.there("--set", "by=human")
        finally:
            os.rename(away, self.remote)
        self.assertEqual((0, "human"), (code, said.get("value", {}).get("by")), said)


class ApprovingAgain(RevokeFixture):
    def setUp(self):
        super().setUp()
        self.approve()
        self.assertEqual(0, self.revoke()[0])

    def test_no_session_and_no_orchestrator_undoes_it(self):
        before = self.document()
        for by in ("session", "orchestrator-forced", "low-gear"):
            for who in (self.cli, self.agent):
                self.assert_refused("sp-approved-revoked",
                                    who("record", self.one, "approved", "--set", f"by={by}"))
        self.assertEqual(before, self.document())

    def test_an_agent_does_not_approve_again_as_a_person(self):
        self.assert_refused("sp-approved-agent-human",
                            self.agent("record", self.one, "approved", "--set", "by=human"))
        self.assert_refused("sp-approved-agent-human", self.agent("record", self.one, "approved",
                                                                  "--set", "date=2027-01-10"))

    def test_a_person_approves_and_the_revocation_stays_as_history(self):
        for by in ("human", "human-in-context"):
            self.approve(by)
            self.assertEqual(by, self.record("approved")["by"])
            self.assertEqual(REASON, self.record("revoked")["reason"])
            self.assertEqual(0, self.revoke()[0])

    def test_a_clone_that_never_fetched_it_does_not_approve_over_it(self):
        other = str(pathlib.Path(self.path).parent / f"{pathlib.Path(self.path).name}-outro")
        subprocess.run(["git", "clone", "--quiet", self.remote, other], check=True,
                       capture_output=True)
        self.addCleanup(shutil.rmtree, other, True)
        self.assert_refused("sp-approved-revoked", self.fresh(
            "record", self.one, "approved", "--set", "by=orchestrator-forced", root=other))


class AReadFromBeforeIt(RevokeFixture):
    def version(self) -> str:
        info, _ = GitBackend(self.path).read_spec(int(self.one))
        return json.dumps(approval_version(info["id"], info["frontmatter"].get("title"),
                                           filled_bodies(info["sections"]), self.path))

    def test_an_approval_over_what_was_read_before_a_revocation_is_refused(self):
        with mock.patch("sys.stdin", io.StringIO("Um problema.\n")):
            self.assertEqual(0, self.cli("section", self.one, "Problem", "--write")[0])
        read = self.version()
        self.approve()
        self.assertEqual(0, self.revoke()[0])
        said = self.assert_refused("sp-approve-changed", self.cli(
            "record", self.one, "approved", "--set", "by=human", "--expect", read))
        self.assertIn("revoked", said["changed"])
        self.assertIsNone(self.record("approved"))


class OverMcp(RevokeFixture):
    """The tool over the git store: the confirmed revocation, and the word read in the talk."""

    def call(self, args: dict, accept: bool):
        asked = []

        def ask(message):
            asked.append(message)
            return {"action": "accept", "content": {"confirm": accept}}

        payload, failed = mcp.call_tool("specs_record", args, self.path,
                                        mcp.Session(ask=ask, elicitation=True))
        return payload, failed, asked

    def test_a_confirmed_revocation_is_written_and_asked_once(self):
        self.approve()
        args = {"spec": int(self.one), "name": "approved", "revoke": REASON}
        with mock.patch.dict(os.environ, steps_test.AGENT):
            payload, failed, asked = self.call(args, False)
            self.assertEqual((True, 1), (failed, len(asked)), payload)
            self.assertIsNotNone(self.record("approved"))
            payload, failed, asked = self.call(args, True)
        self.assertEqual((False, "human", 1), (failed, payload["value"]["by"], len(asked)), payload)
        self.assertIsNone(self.record("approved"))

    def test_the_word_read_in_the_conversation_is_not_asked_again(self):
        self.approve()
        payload, failed, asked = self.call({"spec": int(self.one), "name": "approved",
                                            "revoke": REASON, "by": "human-in-context"}, False)
        self.assertEqual((False, "human-in-context", []), (failed, payload["value"]["by"], asked))

    def test_approving_again_is_asked_saying_when_by_whom_and_why(self):
        for heading in READY:
            body = "- [ ] 1.1 Fazer\n" if heading == "Tasks" else "Preenchida.\n"
            with mock.patch("sys.stdin", io.StringIO(body)):
                self.assertEqual(0, self.cli("section", self.one, heading, "--write")[0])
        self.approve()
        self.assertEqual(0, self.cli("push")[0])
        other = str(pathlib.Path(self.path).parent / f"{pathlib.Path(self.path).name}-outro")
        subprocess.run(["git", "clone", "--quiet", self.remote, other], check=True,
                       capture_output=True)
        self.addCleanup(shutil.rmtree, other, True)
        self.assertEqual(0, self.cli("show", self.one, root=other)[0])   # a copy to outdate
        args = {"spec": int(self.one), "name": "approved"}

        def asked_from(root):
            asked = []

            def ask(message):
                asked.append(message)
                return {"action": "accept", "content": {"confirm": False}}

            mcp.call_tool("specs_record", args, root, mcp.Session(ask=ask, elicitation=True))
            return asked[0]

        self.assertNotIn("revoked", asked_from(other))
        self.assertEqual(0, self.revoke()[0])
        today = datetime.date.today().isoformat()
        said = asked_from(other)
        self.assertIn(f"was revoked on {today} by human: {REASON}.", said)
        self.assertIn("Stamp the `approved` record", said)
        refused = BackendRefusal({"code": "sp-git-fetch-failed", "message": "sem resposta"})
        with mock.patch.object(GitBackend, "read_spec_fetched", side_effect=refused):
            said = asked_from(self.path)
        self.assertIn("could not be read", said)
        self.assertIn(REASON, said)


class TheReaders(RevokeFixture):
    """What status, next and the waiting list answer for a spec that is ready and then revoked."""

    def setUp(self):
        super().setUp()
        for heading in READY:
            body = ("### 1. A\n\n- [ ] 1.1 Fazer\n      files: a.txt\n      verify: true\n"
                    if heading == "Tasks" else "Preenchida.\n")
            with mock.patch("sys.stdin", io.StringIO(body)):
                code, said = self.cli("section", self.one, heading, "--write")
            self.assertEqual(0, code, said)

    def status(self) -> dict:
        code, said = self.fresh("status", self.one, "--contract", "management/v1")
        self.assertEqual((0, []), (code, contract.validate(said, "specStatus")), said)
        return said

    def test_it_reads_as_not_approved_and_says_it_was_revoked(self):
        self.assertEqual("ready", self.status()["stage"])
        self.approve()
        approved = self.status()
        self.assertNotIn("revoked", approved)
        self.assertEqual(0, self.revoke()[0])
        said = self.status()
        self.assertEqual(("ready", None, REASON), (said["stage"], said["records"]["approved"],
                                                   said["revoked"]["reason"]), said)
        step = self.fresh("next", self.one)[1]
        self.assertEqual((None, REASON), (step["approved"], step["revoked"]["reason"]), step)
        waits = [i for g in self.fresh("waiting")[1]["groups"] for i in g["items"]]
        self.assertEqual(["approval"], [i["kind"] for i in waits], waits)
        self.assertIn(REASON, waits[0]["reason"])
        self.approve()
        said = self.status()
        self.assertNotIn("revoked", said)
        self.assertEqual(REASON, said["records"]["revoked"]["reason"])

    def test_the_run_set_leaves_it_out_as_revoked_whatever_the_autonomy(self):
        epic = self.spec("epico")
        self.assertEqual(0, self.cli("level", epic, "epic")[0])
        self.assertEqual(0, self.cli("link", "add", epic, self.one)[0])
        self.approve()
        self.assertEqual([self.one], self.fresh("next", "--epic", epic)[1]["order"])
        self.assertEqual(0, self.revoke()[0])
        for argv in ((), ("--autonomous",)):
            got = self.fresh("next", "--epic", epic, *argv)[1]
            self.assertEqual([], got["order"], got)
            row = got["leftOut"][0]
            self.assertEqual((self.one, "revoked"), (row["spec"], row["reason"]), got)
            self.assertIn(REASON, row["why"])

    def test_the_additions_count_only_while_approved_and_from_the_latest_approval(self):
        self.approve()
        self.assertEqual(0, self.cli("discover", self.one, "decision: antes da retirada")[0])
        self.assertIn("afterApproval", self.status())
        self.assertEqual(0, self.revoke()[0])
        self.assertNotIn("afterApproval", self.status())
        self.approve()
        self.assertNotIn("afterApproval", self.status())
        self.assertEqual(0, self.cli("discover", self.one, "decision: depois da nova")[0])
        self.assertEqual(["depois da nova"],
                         [d["text"] for d in self.status()["afterApproval"]["decisions"]])


class TheFlows(unittest.TestCase):
    def said(self, name: str) -> str:
        path = ROOT / "quenching/skills/quenching-specs/references" / name
        return " ".join(path.read_text(encoding="utf-8").split())

    def test_execute_stops_on_a_revoked_spec(self):
        text = self.said("specs-execute/step-2-tree-isolation-state.md")
        for words in ("A `revoked` key in that `status`", "**Stop**", "`revoked` or `revoking`",
                      "needs-human: the approval was revoked"):
            self.assertIn(words, text)

    def test_orchestrate_asks_a_person_whatever_the_complexity(self):
        text = self.said("orchestrate.md")
        for words in ("`revoked` needs a person", "whatever its `complexity`",
                      "`--autonomous` does not cover it"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
