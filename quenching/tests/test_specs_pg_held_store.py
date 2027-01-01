"""The configuration file of a Postgres repository goes missing or cannot be read. A process that holds the
store open goes on answering the configuration and the role policy from it, as its writes go there; one that
holds none says so, and `doctor` and the preflight take no git store in its place."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import SECRET, PgRepo, forget

from quenching.mcp.server import dispatch
from quenching.specs import config as config_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.commands.cli import main

GIT = '{"backend": "git"}'
CONFLICT = "<<<<<<< a\n{}\n=======\n{}\n>>>>>>> b\n"
PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["dev"]}]
POLICY = {"mode": "enforce", "agents": "enforce", "actions": {"prioritize": ["po"]}}


class HeldStore(PgRepo):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana", "QUENCHING_AGENT": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.new_process)
        self.new_process()
        self.file = self.repo / ".agents" / "quenching.json"
        self.declared = self.file.read_text(encoding="utf-8")

    def new_process(self) -> None:
        forget()
        for held in (git_mod._STORES, config_mod._FILE_ROLES, config_mod._FILE_STORE, config_mod._FILE_UNREAD):
            held.clear()

    def here(self, *argv) -> tuple[int, dict]:
        """One verb in this process, as the MCP server runs it."""
        code, out, err = dispatch(main, [*argv, "--json"], cwd=self.root)
        self.assertNotIn("Traceback", err)
        return code, json.loads(out)

    def branch(self, key: str, value) -> None:
        done = self.raw("config", "set", "--layer", "branch", f"specs.{key}", json.dumps(value))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def commit(self, text: str) -> None:
        self.file.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Change the store")

    def lose(self) -> None:
        self.file.unlink()

    def break_it(self) -> None:
        self.file.write_text(CONFLICT, encoding="utf-8")

    def teams(self) -> list[str]:
        code, answer = self.here("teams")
        self.assertEqual(0, code, answer)
        self.assertNotIn("storeRead", answer)
        return [team["id"] for team in answer["teams"]]

    # -- the configuration and the role policy -------------------------------------- #
    def test_the_teams_of_a_held_store_outlive_its_file(self):
        self.branch("teams", [{"id": "core", "name": "Core"}])
        for act in (self.lose, self.break_it):
            with self.subTest(act.__name__):
                self.new_process()
                self.assertEqual(["core"], self.teams())
                act()
                self.assertEqual(["core"], self.teams())
                self.file.write_text(self.declared, encoding="utf-8")
                self.assertEqual(["core"], self.teams())

    def test_the_teams_of_a_held_git_store_outlive_its_file(self):
        self.commit(GIT)
        self.branch("teams", [{"id": "core", "name": "Core"}])
        self.new_process()
        self.assertEqual(0, self.here("list")[0])
        self.assertEqual(["core"], self.teams())
        self.lose()
        self.assertEqual(["core"], self.teams())

    def test_the_role_policy_of_a_held_store_outlives_its_file(self):
        self.branch("people", PEOPLE)
        self.branch("rolePolicy", POLICY)
        self.new_process()
        write = ("milestone-set", "k1", "--name", "K")
        code, before = self.here(*write)
        self.assertEqual((2, "sp-role-forbidden"), (code, before.get("code")), before)
        self.lose()
        code, after = self.here(*write)
        self.assertEqual((2, "sp-role-forbidden"), (code, after.get("code")), after)
        self.assertEqual(["dev"], self.here("roles")[1]["actor"]["roles"])

    def test_a_guarded_write_stays_refused_while_the_file_cannot_be_read(self):
        self.assertEqual([], self.teams())
        self.break_it()
        code, answer = self.here("milestone-set", "k1", "--name", "K")
        self.assertEqual((2, "sp-role-policy-unread"), (code, answer.get("code")), answer)

    def test_a_readable_file_decides_though_another_store_is_held(self):
        self.commit(GIT)
        self.branch("teams", [{"id": "onbranch", "name": "On the branch"}])
        self.commit(self.declared)
        self.branch("teams", [{"id": "core", "name": "Core"}])
        self.new_process()
        self.assertEqual(["core"], self.teams())
        self.commit(GIT)
        self.assertEqual(["onbranch"], self.teams())

    # -- the notice ------------------------------------------------------------------ #
    def test_the_notice_comes_from_the_store_the_file_names_after_doctor(self):
        self.commit(GIT)
        self.assertEqual(0, self.cq("specs", "new", "one")[0])
        self.assertEqual(0, self.cq("specs", "push")[0])
        self.commit(self.declared)
        for first in ("doctor", "config"):
            with self.subTest(first=first):
                self.new_process()
                self.here(first)
                self.assertEqual(first == "doctor", bool(git_mod._STORES))
                forget()
                with mock.patch.dict(os.environ, {SECRET: "wrong"}):
                    _, answer = self.here("config")
                self.assertEqual("sp-store-read-refused", (answer.get("storeRead") or {}).get("code"), answer)

    # -- doctor and the preflight ---------------------------------------------------- #
    def lost_in_doctor(self) -> tuple[int, list[str]]:
        code, answer = self.cq("specs", "doctor")
        return code, [f["severity"] for f in answer["findings"] if f["code"] == "sp-store-config-lost"]

    def test_doctor_gives_an_error_for_a_store_refused_because_its_file_is_lost(self):
        self.assertEqual((0, []), self.lost_in_doctor())
        self.lose()
        self.assertEqual((1, ["error"]), self.lost_in_doctor())

    def test_doctor_says_nothing_of_a_git_repository_that_lost_its_file(self):
        self.commit(GIT)
        self.lose()
        self.assertEqual((0, []), self.lost_in_doctor())

    def probe(self) -> tuple[str, int]:
        """The status of the `claims` check, and how many claim refs `origin` was sent."""
        log, hook = self.top / "received", self.origin / "hooks" / "post-receive"
        log.write_text("", encoding="utf-8")
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\ncat >> '{log}'\n", encoding="utf-8")
        hook.chmod(0o755)
        _, answer = self.cq("git", "preflight", "--probe-claims")
        status = next(c["status"] for c in answer["checks"] if c["id"] == "claims")
        return status, log.read_text(encoding="utf-8").count("refs/quenching/claims/")

    def test_the_preflight_writes_no_probe_when_the_file_of_the_store_is_lost(self):
        self.lose()
        self.assertEqual(("skipped", 0), self.probe())

    @unittest.skipIf(os.name == "nt", "the hook that counts is a shell script")
    def test_the_preflight_still_probes_a_git_repository_that_lost_its_file(self):
        self.commit(GIT)
        self.lose()
        self.assertEqual(("ok", 2), self.probe())


if __name__ == "__main__":
    unittest.main()
