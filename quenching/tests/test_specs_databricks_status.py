"""`database status` and `doctor` with the credential `databricks`: who is connected and what is missing."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, FakeDatabricks
from _pg_repo import SECRET, PgRepo


class Status(PgRepo):
    def setUp(self):
        super().setUp()
        self.fake = FakeDatabricks(self.top / "bin", token=self.server.password, userName=self.server.user)
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path})
        env.start()
        self.addCleanup(env.stop)
        del os.environ[SECRET]
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "databricks", "profile": "team", "host": self.server.host}}}}), encoding="utf-8")
        self.declare(endpoint=ENDPOINT)

    def said(self, *argv) -> tuple[int, str]:
        done = self.raw(*argv, "--json")
        self.assertNotIn(self.server.password, done.stdout + done.stderr)
        return done.returncode, done.stdout

    def doctor(self) -> dict:
        return {f["code"]: f for f in json.loads(self.said("specs", "doctor")[1])["findings"]}

    def bare_role(self) -> str:
        role = f"bare_{self.repository.split('-')[-1]}"
        self.server.run(f"create role {role} login password '{self.server.password}'")
        self.addCleanup(self.server.run, f"drop role {role}", False)
        self.fake.set(userName=role)
        return role

    def test_both_say_who_is_connected_and_how(self):
        code, out = self.said("specs", "database", "status")
        answer = json.loads(out)
        self.assertEqual((0, self.server.user), (code, answer["user"]), answer)
        self.assertEqual({"source": "databricks", "profile": "team", "endpoint": ENDPOINT}, answer["login"])
        found = self.doctor()["sp-pg-status"]
        self.assertIn("a token of the Databricks CLI (profile team)", found["message"])
        self.assertEqual(self.server.user, found["user"])

    def test_both_name_the_grant_a_role_without_permission_needs(self):
        grant = f"cq specs database prepare --grant {self.bare_role()} --write"
        code, out = self.said("specs", "database", "status")
        self.assertEqual(1, code, out)
        self.assertIn(grant, "\n".join(json.loads(out)["missing"]))
        self.assertTrue(any(grant in f["message"] for f in self.doctor().values()))

    def test_both_say_the_way_out_of_an_expired_login_and_ask_the_cli_once(self):
        self.fake.set(stderr="Error: the refresh token is invalid")
        code, out = self.said("specs", "database", "status")
        self.assertEqual(2, code, out)
        self.assertIn("databricks auth login --profile team", out)
        before = len(self.fake.calls())
        self.assertEqual("databricks auth login --profile team", self.doctor()["sp-databricks-login"]["remedy"])
        self.assertEqual(1, len(self.fake.calls()) - before)


if __name__ == "__main__":
    unittest.main()
