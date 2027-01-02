"""Each answer comes from the store the repository declares, and says what a person can do (spec 3413)."""
import datetime as dt
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import PgRepo
from _pg_two import TwoRepositories
import test_specs_store_moved as moved

from quenching.common.identity import SESSION_ENVS
from quenching.config import schema as config_schema
from quenching.specs.backends import held_config, open_backend

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
UNREACHABLE = "https://127.0.0.1:1/o/r.git"
HOSTS = "specs.credential.postgres.host"


class ProofsOnPostgres(PgRepo):
    def test_a_no_is_proven_by_the_database_with_the_code_host_out_of_reach(self):
        self.git("remote", "set-url", "origin", UNREACHABLE)
        for verb in ("card-choice", "findings-log"):
            with self.subTest(verb):
                code, answer = self.cq("specs", verb)
                self.assertEqual(0, code, answer)


class HintOnPostgres(PgRepo):
    def test_the_hint_of_a_note_is_given_once_for_a_session(self):
        soon = (dt.date.today() + dt.timedelta(days=5)).isoformat()
        open_backend(self.root)[0].write_config(
            {"milestones": [{"id": "beta-launch", "name": "Beta launch", "due": soon}]})
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "0"}):
            self.ok("specs", "new", "Alpha")
            self.ok("specs", "milestone", "1", "beta-launch")
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "1", **dict.fromkeys(SESSION_ENVS, ""),
                                          "CLAUDE_CODE_SESSION_ID": "s1"}):
            answers = [self.ok("specs", "discover", "1", "--text", text) for text in ("decision: one", "decision: two")]
        self.assertEqual([True, False], ["noteHint" in answer for answer in answers], answers)


class ArtifactsOnPostgres(PgRepo):
    def test_a_saved_artifact_is_not_called_unsent(self):
        self.ok("specs", "new", "Alpha")
        for argv, stdin in ((("write", "1", "--name", "f.txt"), "x\n"), (("rm", "1", "--name", "f.txt"), None)):
            with self.subTest(argv[0]):
                done = self.raw("specs", "artifact", *argv, stdin=stdin)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertNotIn("unsent", done.stdout)


class PreflightAfterTheFileIsLost(PgRepo):
    def test_the_store_check_gives_the_refusal_of_the_lost_store(self):
        self.git("push", "-q", "origin", "main:quenching")
        (self.repo / ".agents" / "quenching.json").unlink()
        done = self.raw("git", "preflight", "--json")
        checks = {c["id"]: c for c in json.loads(done.stdout)["checks"]}
        self.assertEqual(("fail", "sp-store-config-lost"),
                         (checks["store"]["status"], checks["store"].get("reason")), checks["store"])


class MovedUnderAGuardedVerb(moved.OnTheBranch):
    def test_the_role_policy_of_a_moved_store_keeps_the_code_of_the_move(self):
        (self.late / ".agents").mkdir(exist_ok=True)
        (self.late / ".agents" / "quenching.json").write_text('{"backend": "git"}', encoding="utf-8")
        self.mark('{"state": "moved"}')
        moved.git(self.late, "fetch", "-q", "origin")
        _specs, refusal = held_config(str(self.late))
        self.assertEqual("sp-store-moved", refusal["code"], refusal)


# The cases of the base class are `test_specs_store_moved`'s own.
for name in [n for n in vars(moved.OnTheBranch) if n.startswith("test_")]:
    setattr(MovedUnderAGuardedVerb, name, None)


class MembersInOneDatabase(TwoRepositories):
    def test_a_member_of_another_repository_has_its_phase_and_stage(self):
        self.ok("specs", "new", "The epic")
        self.there("specs", "new", "Beside")
        self.ok("specs", "link", "add", "1", f"{self.other}#1")
        of = "' ' || coalesce({0}, '') from quenching_v1.{1} where repository = '{2}' and spec = 1"
        own = self.server.ask("select phase || " + of.format("stage", "spec", self.other).replace("spec = 1", "id = 1"))
        said = self.server.ask("select member_phase || " + of.format("member_stage", "composition", self.repository))
        self.assertEqual((True, own), (own.startswith("plans "), said))


class WhatTheGuideSaysOfTheHosts(unittest.TestCase):
    def test_the_hosts_are_of_the_password_and_of_the_token(self):
        texts = {lang: json.loads((ASSETS / "bin/quenching/config/guide" / f"{lang}.json")
                                  .read_text(encoding="utf-8"))["keys"][HOSTS]["text"] for lang in ("en", "pt-BR")}
        row = next(k for k in config_schema.schema()["keys"] if k["key"] == HOSTS)
        for said in (*texts.values(), json.dumps(row, ensure_ascii=False)):
            self.assertIn("token", said)


if __name__ == "__main__":
    unittest.main()
