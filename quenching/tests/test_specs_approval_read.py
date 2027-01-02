"""The one read of the remote an approval makes (spec 3386): its limit, what it is judged on, and
what it says with no answer. Over a temporary git store and a second clone of it."""
from __future__ import annotations

import contextlib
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
import test_specs_revoke as revoke_test
from quenching.common import git as git_common
from quenching.specs import backends as backends_mod
from quenching.specs import claims, mcp
from quenching.specs.backends import base as base_mod, git as git_mod
from quenching.specs.commands.cli import main
from quenching.specs.parse.sections import approval_version, filled_bodies

REASON = revoke_test.REASON
POSIX = unittest.skipUnless(os.name == "posix", "the hanging remote is a shell script")
HUMAN, TALK, SESSION = (("--set", f"by={by}") for by in ("human", "human-in-context", "session"))


class TwoClones(revoke_test.RevokeFixture):
    """`self.other` is a second clone holding its own copy of the spec, `self.path` the first."""

    approved = True

    def setUp(self):
        super().setUp()
        if self.approved:
            self.approve()
        self.assertEqual(0, self.cli("push")[0])
        self.other = str(pathlib.Path(self.path).parent / f"{pathlib.Path(self.path).name}-outro")
        subprocess.run(["git", "clone", "--quiet", self.remote, self.other], check=True, capture_output=True)
        self.addCleanup(shutil.rmtree, self.other, True)
        self.assertEqual(0, self.fresh("show", self.one, root=self.other)[0])     # its copy, now fresh

    def run_cq(self, *argv, root=None):
        """`(code, payload, stderr)` of one verb in a process with nothing open."""
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        claims.invalidate()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", root or self.other, *argv, "--json"])
        return code, json.loads(out.getvalue()), err.getvalue()

    def there(self, *argv):
        return self.run_cq("record", self.one, "approved", *argv)

    def timed(self, *argv):
        began = time.monotonic()
        answer = self.there(*argv)
        return *answer, time.monotonic() - began

    def refused(self, code: str, answer) -> dict:
        self.assertEqual((2, code), (answer[0], answer[1].get("code")), answer)
        return answer[1]

    def stale(self) -> None:
        """Make the copy of the second clone older than the time a read trusts it."""
        os.remove(git_mod.GitBackend(self.other)._stamp_file())

    @contextlib.contextmanager
    def away(self):
        os.rename(self.remote, self.remote + ".away")
        try:
            yield
        finally:
            os.rename(self.remote + ".away", self.remote)

    def slow(self, seconds: int) -> None:
        """Every read of `origin` by the second clone waits `seconds` before git answers it."""
        script = pathlib.Path(self.other).parent / f"{pathlib.Path(self.other).name}-slow.sh"
        script.write_text(f'#!/bin/sh\nsleep {seconds}\nexec git-upload-pack "$@"\n')
        script.chmod(0o755)
        self.addCleanup(script.unlink)
        subprocess.run(["git", "-C", self.other, "config", "remote.origin.uploadpack", str(script)], check=True)

    def hold_revocation(self, name: str | None = None):
        """The lease of a revocation under way, held by the first clone; returns its release."""
        store = claims.Store(self.path)
        me = claims.holder_of(claims.machine_id(self.path), "s1")
        mine = store.make(claims.new_lease(self.one, me, None, claims.REVOKE_MINUTES, claims.now(),
                                           stage=claims.REVOKE_STAGE))
        self.assertTrue(store.swap(name or self.one, mine, None))
        return lambda: self.assertTrue(store.swap(name or self.one, None, mine))

    @contextlib.contextmanager
    def network(self):
        """The git commands that reach the remote, in order."""
        seen, run = [], git_common.run_network

        def noted(argv, **how):
            seen.append(argv)
            return run(argv, **how)

        with mock.patch.object(git_common, "run_network", noted):
            yield seen

    def write_there(self, heading: str, body: str) -> None:
        with mock.patch("sys.stdin", io.StringIO(body)):
            code, said, _ = self.run_cq("section", self.one, heading, "--write")
        self.assertEqual(0, code, said)


@POSIX
class ARemoteThatHangs(TwoClones):
    """Finding 20261229-a55eaac7."""
    approved = False

    def setUp(self):
        super().setUp()
        for patched in (mock.patch.object(git_mod, "FRESH_FETCH_S", 1),      # the verb
                        mock.patch.object(base_mod, "FRESH_FETCH_S", 1),     # the question of the MCP server
                        mock.patch.dict(os.environ, {git_common.TIMEOUT_ENV: "8"})):
            patched.start()
            self.addCleanup(patched.stop)

    def test_an_approval_ends_inside_the_limit_whoever_gives_it_and_says_so(self):
        self.slow(30)
        for stale in (False, True):
            for by in (TALK, SESSION):
                with self.subTest(by=by, stale=stale):
                    subprocess.run(["git", "-C", self.other, "update-ref", "-d", "refs/quenching/pending/quenching"],
                                   check=True)
                    if stale:
                        self.stale()
                    code, said, warned, took = self.timed(*by)
                    self.assertEqual(0, code, said)
                    self.assertLess(took, 6)
                    self.assertIn("was not checked", warned)
                    self.assertIn("ran out", said["notChecked"])
                    self.assertNotIn("creating a spec", warned)
                    self.assertNotIn(git_common.TIMEOUT_ENV, warned)
                    self.assertNotIn(self.remote, warned)

    def test_a_lower_limit_of_git_still_applies(self):
        self.slow(30)
        with mock.patch.object(git_mod, "FRESH_FETCH_S", 20), \
                mock.patch.dict(os.environ, {git_common.TIMEOUT_ENV: "1"}):
            code, said, _, took = self.timed(*TALK)
        self.assertEqual(0, code, said)
        self.assertLess(took, 6)

    def test_a_restatement_answers_from_the_copy(self):
        self.assertEqual(0, self.there(*HUMAN)[0])
        self.slow(30)
        code, said, warned, took = self.timed(*HUMAN)
        self.assertEqual((0, "human"), (code, said["value"]["by"]), said)
        self.assertLess(took, 6)
        self.assertIn("was not checked", warned)

    def test_the_branch_stamp_keeps_the_limit_of_git(self):
        self.hold_revocation()
        self.slow(3)
        self.refused("sp-record-revoking", self.run_cq("record", self.one, "branch", "--set", "base=develop",
                                                       "--set", "work=feat/x"))

    def test_a_new_spec_keeps_its_own_limit(self):
        self.slow(2)
        with mock.patch("sys.stdin", io.StringIO("")):
            code, said, _ = self.run_cq("new", "outro")
        self.assertEqual(0, code, said)
        self.assertNotIn("provisional", said)

    def asked(self) -> tuple[dict | None, str | None, float]:
        """`(refusal before the question, the question, seconds)` of the tool."""
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        args, began = {"spec": self.one, "name": "approved", "by": "human"}, time.monotonic()
        refused = mcp._preflight_record(args, self.other)
        question = None if refused else mcp._gate_record(args, self.other)
        return refused, question, time.monotonic() - began

    def test_the_question_to_the_person_ends_inside_the_limit(self):
        self.slow(30)
        refused, question, took = self.asked()
        self.assertIsNone(refused)
        self.assertIn("could not be read", question)
        self.assertLess(took, 6)

    def test_with_an_old_copy_the_tool_refuses_before_the_question_as_it_did_and_in_time(self):
        self.slow(30)
        self.stale()
        refused, _, took = self.asked()
        self.assertEqual("sp-git-fetch-failed", refused["code"])
        self.assertLess(took, 6)


class OneRead(TwoClones):
    approved = False

    def test_one_call_to_the_remote_whoever_by_is_and_however_old_the_copy(self):
        for by in (HUMAN, TALK, SESSION):
            for stale in (False, True):
                with self.subTest(by=by, stale=stale):
                    subprocess.run(["git", "-C", self.other, "update-ref", "-d", "refs/quenching/pending/quenching"],
                                   check=True)
                    if stale:
                        self.stale()
                    with self.network() as seen:
                        code, said, warned = self.there(*by)
                    self.assertEqual((0, "", 1), (code, warned, len(seen)), (said, seen))

    def test_a_plain_read_of_a_fresh_copy_asks_nothing(self):
        with self.network() as seen:
            self.assertEqual(1, self.there()[0])
        self.assertEqual([], seen)


class TheOldCopy(TwoClones):
    """Another clone, inside the 30 s of its copy (finding 20261229-e764b955)."""

    def refused_while_revoking(self) -> None:
        release = self.hold_revocation()
        self.refused("sp-record-revoking", self.there(*HUMAN))
        release()

    def no_approval(self) -> None:
        code, said, _ = self.there()
        self.assertEqual((1, None), (code, said.get("value")), said)

    def test_the_revocation_is_told_once_with_its_reason_and_then_a_person_approves(self):
        for by in (HUMAN, SESSION):
            with self.subTest(by=by):
                self.assertEqual(0, self.revoke()[0])
                said = self.refused("sp-record-revoked", self.there(*by))
                self.assertIn(REASON, said["message"])
                self.assertEqual(REASON, said["revoked"]["reason"])
                self.refused("sp-approved-revoked", self.there(*SESSION))
                self.assertEqual(0, self.there(*HUMAN)[0])
                text = self.document(root=self.other)
                self.assertIn("\nrevoked:", text)
                self.assertIn("\napproved:", text)
                self.assertEqual(0, self.run_cq("push")[0])
                self.assertEqual(0, self.fresh("show", self.one, "--full")[0])

    def test_an_approval_after_the_refusal_is_judged_on_the_revoked_spec(self):
        self.refused_while_revoking()
        self.assertEqual(0, self.revoke()[0])
        self.refused("sp-record-revoked", self.there(*HUMAN))
        self.assertEqual(0, self.there(*HUMAN)[0])
        self.assertIn("\nrevoked:", self.document(root=self.other))

    def test_a_read_after_it_was_told_sees_the_revocation_whichever_verb_told_it(self):
        for argv in (("record", self.one, "approved", *HUMAN), ("claim", "acquire", self.one),
                     ("record", self.one, "branch", "--set", "base=develop", "--set", "work=feat/x")):
            with self.subTest(argv=argv):
                release = self.hold_revocation()
                self.assertIn("revoking", json.dumps(self.run_cq(*argv)[1]))
                self.assertEqual(0, self.there()[0])            # a read while the lease is held
                release()
                self.assertEqual(0, self.revoke()[0])
                self.no_approval()
                self.approve()
                self.assertEqual(0, self.cli("push")[0])
                self.stale()
                self.assertEqual(0, self.there()[0])

    def test_a_told_copy_does_not_answer_with_the_remote_away(self):
        self.refused_while_revoking()
        with self.away():
            for argv in ((), HUMAN, SESSION):
                self.refused("sp-record-revoking", self.there(*argv))
            later = claims.now() + claims.SKEW * 2 + claims.datetime.timedelta(minutes=claims.REVOKE_MINUTES)
            with mock.patch.object(claims, "now", return_value=later):       # the revocation is over by then
                self.assertEqual(0, self.there(*HUMAN)[0])

    def test_with_the_remote_away_it_answers_from_the_copy_and_says_so(self):
        with self.away():
            code, said, warned = self.there(*HUMAN)
        self.assertEqual((0, "human"), (code, said["value"]["by"]), said)
        self.assertIn("was not checked", warned)

    def test_a_standing_approval_restated_answers_as_before(self):
        code, said, warned = self.there(*HUMAN)
        self.assertEqual((0, "human", ""), (code, said["value"]["by"], warned), said)
        self.assertNotIn("notChecked", said)

    def test_a_new_approval_after_a_revocation_is_no_standing_revocation(self):
        self.assertEqual(0, self.revoke()[0])
        self.approve("human-in-context")
        self.assertEqual(0, self.cli("push")[0])
        code, said, _ = self.there(*TALK)
        self.assertEqual((0, "human-in-context"), (code, said["value"]["by"]), said)


class TheLease(TwoClones):
    def test_a_lease_under_a_padded_id_is_seen_and_the_one_of_another_spec_is_not(self):
        release = self.hold_revocation(f"0{self.one}")
        self.refused("sp-record-revoking", self.there(*HUMAN))
        release()
        self.hold_revocation(f"1{self.one}")
        self.assertEqual(0, self.there(*HUMAN)[0])

    def test_a_lease_that_is_there_and_was_not_read_refuses(self):
        empty = subprocess.run(["git", "-C", self.path, "commit-tree", "-m", "x",
                                "4b825dc642cb6eb9a060e54bf8d69288fbee4904"], check=True, capture_output=True,
                               text=True, env={**os.environ, **claims.IDENTITY}).stdout.strip()
        self.assertTrue(claims.Store(self.path).swap(self.one, empty, None))
        said = self.refused("sp-record-lease-unread", self.there(*HUMAN))
        self.assertIn(f"claim acquire {self.one}", said["message"])
        self.assertEqual(0, self.run_cq("claim", "acquire", self.one)[0])       # what the refusal says to do
        self.assertEqual(0, self.run_cq("claim", "release", self.one)[0])
        self.assertEqual(0, self.there(*HUMAN)[0])

    def test_a_lease_the_remote_names_and_the_fetch_did_not_bring_refuses(self):
        self.hold_revocation()
        fetch = git_mod.GitBackend._fetch

        def failed(backend, *argv, beside=None, **how):
            if beside:
                raise git_mod._refusal("sp-git-fetch-failed", "a lock file stands")
            return fetch(backend, *argv, **how)

        with mock.patch.object(git_mod.GitBackend, "_fetch", failed):
            self.refused("sp-record-lease-unread", self.there(*HUMAN))

    def test_the_lease_of_a_build_stops_no_approval(self):
        self.assertEqual(0, self.cli("claim", "acquire", self.one)[0])
        self.assertEqual(0, self.there(*HUMAN)[0])


class UnsentWrites(TwoClones):
    """What the second clone wrote and did not send stays, and is what is judged and written."""

    def version(self) -> str:
        info, _ = git_mod.GitBackend(self.other).read_spec(int(self.one))
        return json.dumps(approval_version(info["id"], info["frontmatter"].get("title"),
                                           filled_bodies(info["sections"]), self.other))

    def test_an_unsent_approval_restated_answers_as_before(self):
        self.assertEqual(0, self.revoke()[0])
        self.refused("sp-record-revoked", self.there(*HUMAN))
        self.assertEqual(0, self.there(*HUMAN)[0])
        code, said, warned = self.there(*HUMAN)
        self.assertEqual((0, "human", ""), (code, said["value"]["by"], warned), said)

    def test_unsent_text_of_another_spec_and_of_this_one_stays(self):
        self.write_there("Risks", "Um risco que só este clone escreveu.\n")
        self.assertEqual(0, self.there(*HUMAN)[0])
        self.assertIn("só este clone escreveu", self.document(root=self.other))

    def test_a_revocation_over_unsent_text_is_told_and_the_text_stays(self):
        self.write_there("Risks", "Um risco que só este clone escreveu.\n")
        self.assertEqual(0, self.revoke()[0])
        for _ in range(2):
            said = self.refused("sp-record-revoked", self.there(*HUMAN))
            self.assertIn("specs push", said["message"])
        self.refused("sp-record-revoked", self.there(*HUMAN, "--expect", self.version()))
        self.assertIn("só este clone escreveu", self.document(root=self.other))

    def test_expect_is_compared_with_what_the_read_brought(self):
        self.assertEqual(0, self.revoke()[0])
        self.assertEqual(0, self.cli("push")[0])
        self.stale()
        self.assertEqual(0, self.fresh("show", self.one, root=self.other)[0])
        read = self.version()
        with mock.patch("sys.stdin", io.StringIO("Um texto que ninguém leu.\n")):
            self.assertEqual(0, self.cli("section", self.one, "Proposal", "--write")[0])
        self.assertEqual(0, self.cli("push")[0])
        said = self.refused("sp-approve-changed", self.there(*HUMAN, "--expect", read))
        self.assertIn("Proposal", said["changed"])
        self.assertNotIn("\napproved:", self.document(root=self.other))


class TheTool(TwoClones):
    def test_a_stamp_nobody_is_asked_about_is_judged_by_the_verb(self):
        self.assertEqual(0, self.revoke()[0])
        for stale in (False, True):
            with self.subTest(stale=stale):
                if stale:
                    self.stale()
                    self.assertEqual(0, self.there(*HUMAN)[0])
                    self.assertEqual(0, self.run_cq("push")[0])
                    self.stale()
                    self.fresh("show", self.one)
                    self.assertEqual(0, self.revoke("de novo")[0])
                git_mod._STORES.clear()
                backends_mod._BACKEND_CACHE.clear()
                payload, failed = mcp.call_tool("specs_record", {"spec": int(self.one), "name": "approved",
                                                                 "by": "human-in-context"}, self.other, mcp.Session())
                self.assertEqual((True, "sp-record-revoked"), (failed, payload.get("code")), payload)


if __name__ == "__main__":
    unittest.main()
