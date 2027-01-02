"""What `cq specs doctor` and the preflight say of a Postgres store."""
import unittest
import uuid

import _paths  # noqa: F401
import _postgres
from _pg_repo import SECRET, PgRepo, forget

from quenching.git.preflight import _store, _types
from quenching.specs.backends import postgres


class Doctor(PgRepo):
    def findings(self) -> dict:
        _, answer = self.cq("specs", "doctor")
        return {f["code"]: f for f in answer["findings"]}

    def test_it_says_who_answers_and_with_which_shape(self):
        found = self.findings()
        self.assertEqual((self.server.user, max(postgres.shape_steps())), (found["sp-pg-status"]["user"], found["sp-pg-status"]["shape"]))
        self.assertNotIn("sp-pg-missing", found)
        self.assertNotIn("sp-store-branch-unmarked", found)
        self.assertNotIn(self.server.password, str(found))

    def test_a_database_out_of_reach_or_a_repository_it_lacks_is_an_error(self):
        self.declare(port=1)
        code, answer = self.cq("specs", "doctor")
        found = {f["code"]: f["severity"] for f in answer["findings"]}
        self.assertEqual((1, "error"), (code, found.get("sp-pg-unreachable")), answer)
        self.declare(repository="acme/other")
        self.assertIn("sp-pg-denied", self.findings())

    def test_a_permission_the_login_lacks_is_named(self):
        role = f"reader_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {role} login password 'reader-secret'; "
                        f"grant usage on schema quenching to {role}; "
                        f"grant select on all tables in schema quenching to {role}")
        self.addCleanup(self.server.run, f"drop owned by {role}; drop role {role}", False)
        user = self.top / "user.json"
        user.write_text(user.read_text().replace(f'"user": "{self.server.user}"', f'"user": "{role}"'))
        import os
        os.environ[SECRET] = "reader-secret"        # `setUp` restores the environment
        missing = [f["message"] for f in self.cq("specs", "doctor")[1]["findings"] if f["code"] == "sp-pg-missing"]
        self.assertIn("the login may not insert on quenching.spec", missing)
        forget()
        check = _store(self.root, "origin", "postgres")
        self.assertEqual("fail", check["status"], check)
        self.assertIn("may not", check["message"])

    def test_a_branch_nothing_marked_beside_the_database_is_said(self):
        self.declare({"backend": "git"})
        self.ok("specs", "new", "No ramo")
        self.ok("specs", "push")
        self.declare()
        self.assertIn("sp-store-branch-unmarked", self.findings())

    def test_the_preflight_asks_the_database_and_no_branch(self):
        self.assertEqual("ok", _store(self.root, "origin", "postgres")["status"])
        self.assertEqual("skipped", _types("postgres")["status"])
        code, answer = self.cq("git", "preflight")
        self.assertEqual("ok", {c["id"]: c["status"] for c in answer["checks"]}["store"], answer)
        forget()
        self.server.run(f"update quenching.repository set state = 'moved' "
                        f"where name = {_postgres.literal(self.repository)}")
        check = _store(self.root, "origin", "postgres")
        self.assertEqual(("fail", "sp-store-moved"), (check["status"], check["reason"]), check)


if __name__ == "__main__":
    unittest.main()
