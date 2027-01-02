"""The claims of a Postgres store: a row each, compared and swapped in the database, and judged by its
clock. The real `cq` over two clones of one repository, and no ref under `refs/quenching/`."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401
import _postgres
from _pg_repo import CQ, PgRepo

from quenching.specs import backends, claims
from quenching.specs.backends import postgres
from quenching.specs.commands.cli import main

BODIES = {"Problem": "P.", "Proposal": "Q.", "Out of Scope": "O.", "Impact": "I.", "Validation": "`true`",
          "Design": "D.", "Alternatives Considered": "None.", "Open Decisions": "None.", "Risks": "None.",
          "Tasks": "- [ ] 1.1 Work\n      files: a.txt\n      verify: true"}
REVOKE = ("specs", "record", "1", "approved", "--revoke", "Wrong scope", "--set", "by=human-in-context")


class Claims(PgRepo):
    def setUp(self):
        super().setUp()
        self.other = self.top / "other"
        self.git("clone", "-q", str(self.origin), str(self.other), cwd=self.top)

    def claim(self, action: str, *argv: str, spec: str = "7", cwd=None, session: str = "s1"):
        return self.cq("specs", "claim", action, *(() if action == "list" else (spec,)), "--session", session,
                       *argv, cwd=cwd)

    def sql(self, statement: str) -> str:
        return self.server.ask(statement)

    def here(self) -> str:
        return f"where repository = {_postgres.literal(self.repository)}"

    def rows(self) -> str:
        return self.sql(f"select count(*) from quenching.claim {self.here()}")

    def lapse(self) -> None:
        self.sql(f"update quenching.claim set expires = clock_timestamp() - interval '1 second' {self.here()}")

    def no_refs(self) -> None:
        for at in (self.repo, self.other, self.origin):
            self.assertEqual("", self.git("for-each-ref", "--format=%(refname)", "refs/quenching/", cwd=at))

    def test_one_of_two_sessions_wins_and_the_other_gets_the_holders_name(self):
        procs = [subprocess.Popen([sys.executable, CQ, "specs", "claim", "acquire", "7", "--session", name, "--json"],
                                  cwd=at, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for name, at in (("sa", self.repo), ("sb", self.other))]
        outs = []
        for proc in procs:
            out, err = proc.communicate(timeout=60)
            outs.append((proc.returncode, json.loads(out)))
        self.assertEqual([0, 1], sorted(code for code, _ in outs), outs)
        winner = next(said for code, said in outs if code == 0)
        loser = next(said for code, said in outs if code == 1)
        self.assertEqual("store", winner["scope"])
        self.assertEqual(winner["lease"]["holder"], loser["heldBy"]["holder"])
        self.no_refs()

    def test_renew_release_and_list_answer_as_on_git(self):
        code, first = self.claim("acquire", "--label", "laptop")
        self.assertEqual((0, "laptop"), (code, first["lease"]["label"]), first)
        self.assertEqual((1, "not-holder"), (lambda c, s: (c, s["reason"]))(*self.claim("renew", cwd=self.other)))
        self.assertEqual((1, "not-holder"), (lambda c, s: (c, s["reason"]))(*self.claim("release", cwd=self.other)))
        code, renewed = self.claim("renew")
        self.assertEqual((0, first["lease"]["acquired"]), (code, renewed["lease"]["acquired"]), renewed)
        code, listed = self.claim("list", cwd=self.other)
        self.assertEqual((0, "store", [("7", False, True)]),
                         (code, listed["scope"], [(r["spec"], r["mine"], r["live"]) for r in listed["claims"]]))
        self.assertEqual((0, True), (lambda c, s: (c, s["released"]))(*self.claim("release")))
        self.assertEqual((0, False), (lambda c, s: (c, s["released"]))(*self.claim("release")))
        self.assertEqual((1, "absent"), (lambda c, s: (c, s["reason"]))(*self.claim("renew")))

    def test_the_database_writes_the_times_and_judges_the_expiry(self):
        future = datetime.datetime(2099, 1, 1, tzinfo=datetime.timezone.utc)
        self.assertEqual(0, self.claim("acquire")[0])
        span = self.sql("select expires - renewed, minutes, abs(extract(epoch from clock_timestamp() - renewed)) < 30 "
                        f"from quenching.claim {self.here()}")
        self.assertEqual("00:45:00|45|t", span)
        # A machine whose clock is years ahead takes nothing: its clock is not asked.
        with mock.patch.object(claims, "now", return_value=future):
            store = claims.open_store(str(self.repo))
            at = store.now()
            sha, lease = store.read("7")
            self.assertTrue(claims.view(lease, "x:y", at)["live"])
            claims.invalidate()
            self.assertTrue(claims.reading(claims.snapshot(str(self.other)), "7")["live"])
        self.assertEqual((1, "held"), (lambda c, s: (c, s["reason"]))(*self.claim("acquire", cwd=self.other)))
        # Past its end by the database's clock it is taken, with none of the tolerance git keeps.
        self.lapse()
        code, took = self.claim("acquire", cwd=self.other, session="s2")
        self.assertEqual((0, True), (code, took["replaced"]["expired"]), took)

    def test_take_replaces_a_live_lease(self):
        self.assertEqual(0, self.claim("acquire")[0])
        code, taken = self.claim("take", cwd=self.other, session="s2")
        self.assertEqual((0, True), (code, taken["taken"]["live"]), taken)
        self.assertEqual("1", self.rows())

    def test_a_swap_that_names_an_older_row_loses_even_after_a_delete(self):
        store = claims.open_store(str(self.repo))
        first = claims.new_lease("0007", "a:1", None, 45, store.now())
        self.assertTrue(store.swap("0007", first, None))
        self.assertFalse(store.swap("7", claims.new_lease("7", "b:1", None, 45, store.now()), None))
        self.assertTrue(store.swap("7", None, first.held))
        second = claims.new_lease("7", "b:1", None, 45, store.now())
        self.assertTrue(store.swap("7", second, None))
        self.assertFalse(store.swap("7", None, first.held))
        self.assertFalse(store.swap("7", claims.new_lease("7", "a:1", None, 45, store.now()), first.held))
        self.assertEqual(["7"], sorted(store.heads()))
        # A lease read before goes back as it was.
        sha, was = store.read("7")
        third = claims.new_lease("7", "b:2", None, 10, store.now())
        self.assertTrue(store.swap("7", third, sha))
        self.assertTrue(store.swap("7", was, third.held))
        self.assertEqual((was["expires"], "b:1"),
                         (lambda lease: (lease["expires"], lease["holder"]))(store.read("7")[1]))

    def test_a_write_whose_answer_was_lost_is_believed_only_when_the_row_says_so(self):
        store = claims.open_store(str(self.repo))
        send = store.store.psql.send

        def unheard(sql, *values):
            answer = send(sql, *values)
            if not sql.startswith("select"):
                raise postgres.Unanswered({"message": "no answer"})
            return answer

        def lost(sql, *values):
            if not sql.startswith("select"):
                raise postgres.Unanswered({"message": "no answer"})
            return send(sql, *values)

        with mock.patch.object(store.store.psql, "send", unheard):
            mine = claims.new_lease("7", "a:1", None, 45, store.now())
            self.assertTrue(store.swap("7", mine, None))
        with mock.patch.object(store.store.psql, "send", lost):
            with self.assertRaises(claims.ClaimError):
                store.swap("7", claims.new_lease("7", "b:1", None, 45, store.now()), mine.held)
            with self.assertRaises(claims.ClaimError):
                store.swap("7", None, mine.held)
        self.assertEqual("a:1", store.read("7")[1]["holder"])

    def test_a_lost_answer_whose_row_cannot_be_read_again_is_not_known(self):
        store = claims.open_store(str(self.repo))
        new = claims.new_lease("7", "a:1", None, 45, store.now())
        gone = postgres.BackendRefusal({"code": "sp-pg-unreachable", "exit": 2, "message": "nothing was written"})
        lost = postgres.Unanswered({"message": "no answer", "code": "sp-pg-unanswered", "exit": 2})
        with mock.patch.object(store.store.psql, "send", side_effect=lost), \
                mock.patch.object(store, "_rows", side_effect=gone), \
                self.assertRaises(claims.ClaimError) as caught:
            store.swap("7", new, None)
        self.assertEqual("sp-pg-unanswered", caught.exception.code)
        self.assertNotIn("nothing was written", str(caught.exception))

    def test_the_read_only_guard_and_a_closed_repository_refuse_a_claim(self):
        with mock.patch.dict("os.environ", {"QUENCHING_SPECS_READ_ONLY": "1"}):
            code, said = self.claim("acquire")
            self.assertEqual((2, "sp-read-only"), (code, said["code"]), said)
        store = claims.open_store(str(self.repo))
        self.sql(f"update quenching.repository set state = 'moved' where name = "
                 f"{_postgres.literal(self.repository)}")
        with self.assertRaises(claims.ClaimError):
            store.swap("7", claims.new_lease("7", "a:1", None, 45, store.now()), None)
        self.assertEqual(2, self.claim("acquire")[0])
        self.assertEqual("0", self.rows())

    def test_a_repository_file_that_is_gone_gives_no_claim_on_git(self):
        shutil.rmtree(self.repo / ".agents")
        code, said = self.claim("acquire")
        self.assertEqual((2, "sp-store-config-lost"), (code, said["code"]), said)
        (self.repo / ".agents").mkdir()
        (self.repo / ".agents" / "quenching.json").write_text("{", encoding="utf-8")
        self.assertEqual(2, self.claim("acquire")[0])
        self.no_refs()

    def test_the_preflight_probes_no_ref(self):
        code, said = self.cq("git", "preflight", "--probe-claims")
        claim = next(check for check in said["checks"] if check["id"] == "claims")
        self.assertEqual("skipped", claim["status"], said)
        self.no_refs()

    def test_an_approval_is_revoked_under_the_stores_claim(self):
        self.ok("specs", "new", "Greet", "--complexity", "low")
        for heading, body in BODIES.items():
            self.ok("specs", "section", "1", heading, "--write", stdin=body + "\n")
        self.ok("specs", "record", "1", "approved", "--set", "by=orchestrator-forced", "--set", "date=2027-01-01")
        self.assertEqual(0, self.claim("acquire", spec="1", cwd=self.other)[0])
        code, said = self.cq(*REVOKE)
        self.assertEqual((2, "sp-revoke-started"), (code, said["code"]), said)
        self.assertEqual(0, self.claim("release", spec="1", cwd=self.other)[0])
        code, said = self.cq(*REVOKE)
        self.assertEqual(0, code, said)
        code, said = self.claim("acquire", spec="1", cwd=self.other)
        self.assertEqual((1, "revoked"), (code, said["reason"]), said)
        self.assertEqual("0", self.rows())
        self.no_refs()

    def test_an_approval_is_judged_on_the_stores_claim_and_on_the_newest_document(self):
        self.ok("specs", "new", "Greet", "--complexity", "low")
        for heading, body in BODIES.items():
            self.ok("specs", "section", "1", heading, "--write", stdin=body + "\n")
        approve = ("specs", "record", "1", "approved", "--set")
        self.ok(*approve, "by=human-in-context")
        store = claims.open_store(str(self.repo))
        held = claims.new_lease("1", "a:1", None, claims.REVOKE_MINUTES, store.now(), stage=claims.REVOKE_STAGE)
        self.assertTrue(store.swap("1", held, None))
        for by in ("by=human-in-context", "by=session"):
            code, said = self.cq(*approve, by, cwd=self.other)
            self.assertEqual((2, "sp-record-revoking"), (code, said["code"]), said)
        self.assertTrue(store.swap("1", None, held.held))
        code, said = self.cq(*approve, "by=human-in-context", cwd=self.other)
        self.assertEqual((0, "human-in-context"), (code, said["value"]["by"]), said)
        self.assertEqual(0, self.cq(*REVOKE)[0])
        code, said = self.cq(*approve, "by=session", cwd=self.other)
        self.assertEqual((2, "sp-approved-revoked"), (code, said["code"]), said)
        self.ok(*approve, "by=human-in-context")
        self.no_refs()

    def test_a_revocation_that_ends_between_the_lease_and_the_document_shows(self):
        self.ok("specs", "new", "Greet", "--complexity", "low")
        for heading, body in BODIES.items():
            self.ok("specs", "section", "1", heading, "--write", stdin=body + "\n")
        self.ok("specs", "record", "1", "approved", "--set", "by=session")
        read, raced = postgres.PostgresClaims.read, []

        def then_revoked(store, *argv, **how):
            answer = read(store, *argv, **how)
            if not raced:
                raced.append(self.cq(*REVOKE, cwd=self.other)[0])
            return answer

        backends._BACKEND_CACHE.clear()
        out = io.StringIO()
        with mock.patch.object(postgres.PostgresClaims, "read", then_revoked), contextlib.redirect_stdout(out):
            code = main(["--root", str(self.repo), "record", "1", "approved", "--set", "by=session", "--json"])
        self.assertEqual(([0], 2, "sp-approved-revoked"), (raced, code, json.loads(out.getvalue())["code"]))


if __name__ == "__main__":
    unittest.main()
