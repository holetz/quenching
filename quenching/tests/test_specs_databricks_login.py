"""The credential `databricks`: a token of the Databricks CLI as the password of the Postgres store.

The CLI is `_fake_databricks` and the database a local Postgres whose password is the token the fake
answers. No host but the one the person wrote makes the CLI run, and no output holds the token."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, TOKEN, FakeDatabricks
from _pg_repo import SECRET, PgRepo

from quenching.specs import databricks_login, store
from quenching.specs.backends.base import BackendRefusal


def login(**over) -> databricks_login.DatabricksLogin:
    return databricks_login.DatabricksLogin(**{
        "profile": "team", "endpoint": ENDPOINT, "declared": ENDPOINT, "user": None, "user_written": None,
        "options": (("sslmode", "prefer"),), **over})


class Cli(unittest.TestCase):
    """The login alone, with no database."""

    def setUp(self):
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.fake = FakeDatabricks(pathlib.Path(top.name, "bin"))
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path, "DATABRICKS_LOG_FILE": "cli.log"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("DATABRICKS_CONFIG_FILE", None)  # the machine's own would be in every answer
        os.environ.pop("DATABRICKS_AUTH_STORAGE", None)
        for held in (databricks_login._TOKENS, databricks_login._USERS):
            patch = mock.patch.dict(held, clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def refused(self, call) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        error = caught.exception
        while error is not None:                    # a chained error may hold what the CLI printed
            self.assertNotIn(TOKEN, repr(error))
            error = error.__context__
        return caught.exception.err

    def test_asks_for_the_endpoint_with_input_closed_in_the_home(self):
        answer = login()()
        self.assertEqual(("ana@example.com", TOKEN), (answer["user"], answer["password"]))
        first = self.fake.calls()[0]
        self.assertEqual(["postgres", "generate-database-credential", ENDPOINT, "-o", "json", "--profile=team"],
                         first["argv"])
        self.assertEqual(("", os.path.realpath(os.path.expanduser("~"))),
                         (first["input"], os.path.realpath(first["cwd"])))
        self.assertNotIn(TOKEN, json.dumps(dict(os.environ)))

    def test_of_the_databricks_variables_only_two_reach_the_cli(self):
        kept = ["DATABRICKS_AUTH_STORAGE", "DATABRICKS_CONFIG_FILE"]
        with mock.patch.dict(os.environ, {name: "elsewhere" for name in (
                "DATABRICKS_HOST", "DATABRICKS_TOKEN", "DATABRICKS_CONFIG_PROFILE", "DATABRICKS_CLIENT_SECRET",
                "DATABRICKS_LOG_LEVEL", "DATABRICKS_LOG_FORMAT", "DATABRICKS_AUTH_TYPE", *kept)}):
            login()()                       # `DATABRICKS_LOG_FILE` is set for every test of this class
        self.assertEqual([kept] * 2, [call["env"] for call in self.fake.calls()])

    @unittest.skipIf(os.name == "nt", "a variable has one name in any case there")
    def test_a_name_in_another_case_does_not_reach_the_cli(self):
        with mock.patch.dict(os.environ, {"databricks_auth_storage": "x", "Databricks_Config_File": "x"}):
            login()()
        self.assertEqual([[]] * 2, [call["env"] for call in self.fake.calls()])

    def test_a_cli_inside_the_repository_is_never_started(self):
        clone = self.fake.folder.parent / "clone"
        (clone / ".git").mkdir(parents=True)
        inside = FakeDatabricks(clone / "bin")
        os.environ["PATH"] = str(inside.folder)
        refusal = self.refused(login(within=str(clone)))
        self.assertEqual("sp-databricks-no-cli", refusal["code"])
        self.assertEqual([], inside.calls())

    def test_a_declared_role_is_the_user_and_the_cli_is_not_asked_who_it_is(self):
        self.assertEqual("team readers", login(user="team readers")()["user"])
        self.assertEqual(1, len(self.fake.calls()))

    def test_each_failure_has_its_own_code_and_way_out(self):
        self.fake.set(stderr=f"Error: default auth: cannot configure default credentials {TOKEN}")
        expired = self.refused(login())
        self.assertEqual("sp-databricks-login", expired["code"])
        self.assertIn("databricks auth login --profile team", expired["message"])
        self.fake.set(stderr=f"Error: PERMISSION_DENIED for {TOKEN}")
        self.assertEqual("sp-databricks-failed", self.refused(login())["code"])
        self.fake.set(stderr="", stdout=f"{{cut {TOKEN}")
        self.assertEqual("sp-databricks-answer", self.refused(login())["code"])
        self.fake.set(stdout=json.dumps({"userName": "host=elsewhere"}))
        self.assertEqual("sp-databricks-answer", self.refused(login())["code"])

    def test_no_cli_on_path_says_how_to_install_it_and_a_relative_entry_is_not_searched(self):
        self.addCleanup(os.chdir, os.getcwd())    # the directory found, which the next test may read
        os.chdir(self.fake.folder)
        os.environ["PATH"] = "." + os.pathsep + os.path.join(os.path.dirname(str(self.fake.folder)), "none")
        refusal = self.refused(login())
        self.assertEqual("sp-databricks-no-cli", refusal["code"])
        self.assertIn("install", refusal["message"])
        self.assertEqual([], self.fake.calls())

    def test_a_cli_that_does_not_answer_is_left_after_its_limit(self):
        with mock.patch.object(databricks_login, "CLI_TIMEOUT_S", 0.001):
            refusal = self.refused(login())
        self.assertEqual("sp-databricks-failed", refusal["code"])
        self.assertIn("did not answer", refusal["message"])

    def test_github_and_azure_go_on_refusing_this_source(self):
        user = pathlib.Path(self.fake.folder, "user.json")
        user.write_text(json.dumps({"specs": {"credential": {
            tool: {"source": "databricks", "profile": "team"} for tool in ("github", "azure")}}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(user)}):
            for tool in ("github", "azure"):
                env, refusal = store.credential_env(tool)
                self.assertEqual(({}, "sp-credential-source"), (env, refusal["code"]))
        self.assertEqual([], self.fake.calls())


class Store(PgRepo):
    """The real `cq` over a local Postgres that takes the token as its password."""

    def setUp(self):
        super().setUp()
        self.fake = FakeDatabricks(self.top / "bin", token=self.server.password, userName=self.server.user)
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path})
        env.start()
        self.addCleanup(env.stop)
        del os.environ[SECRET]                          # `PgRepo` restores the environment
        self.credential()
        self.declare(endpoint=ENDPOINT)

    def credential(self, **over):
        entry = {"source": "databricks", "profile": "team", "host": [self.server.host], **over}
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            k: v for k, v in entry.items() if v is not None}}}}), encoding="utf-8")

    def said(self, *argv) -> tuple[int, str]:
        done = self.raw(*argv, "--json")
        return done.returncode, done.stdout + done.stderr

    def test_writes_and_reads_the_store_and_says_no_token(self):
        self.ok("specs", "new", "logged-in-with-a-token", "--title", "Logged in with a token")
        code, said = self.said("specs", "list")
        self.assertEqual(0, code, said)
        self.assertIn("Logged in with a token", said)
        self.assertNotIn(self.server.password, said)
        self.assertGreater(self.fake.minted(), 0)
        for folder, _, names in os.walk(self.top / "cache"):
            for name in names:
                self.assertNotIn(self.server.password.encode(), pathlib.Path(folder, name).read_bytes(), name)
        self.assertNotIn(self.server.password, (self.fake.folder / "calls.jsonl").read_text(encoding="utf-8"))

    def test_a_host_the_person_did_not_write_never_reaches_the_cli(self):
        for hosts in (None, [], ["db.example.com"]):
            with self.subTest(hosts=hosts):
                self.credential(host=hosts)
                code, answer = self.cq("specs", "list")
                self.assertEqual((2, "sp-credential-host"), (code, answer["code"]), answer)
                self.assertIn("a token of yours", answer["message"])
        self.assertEqual([], self.fake.calls())

    def test_an_endpoint_that_is_not_a_resource_name_never_reaches_the_cli(self):
        os.environ["ELSEWHERE"] = "--host=elsewhere"
        for endpoint in (None, "--debug", "projects/a/branches/b/endpoints/c --debug", "env:ELSEWHERE"):
            with self.subTest(endpoint=endpoint):
                self.declare(**({"endpoint": endpoint} if endpoint else {}))
                code, answer = self.cq("specs", "list")
                self.assertEqual((2, "sp-store-invalid"), (code, answer["code"]), answer)
                self.assertNotIn("--host=elsewhere", answer["message"])
        self.assertEqual([], self.fake.calls())

    def test_an_identity_with_no_role_gets_the_sql_an_owner_runs(self):
        self.fake.set(userName="nobody@example.com")
        code, said = self.said("specs", "list")
        self.assertEqual(2, code, said)
        answer = json.loads(said[:said.rindex("}") + 1])
        self.assertEqual("sp-databricks-role", answer["code"], said)
        self.assertIn("databricks_create_role('nobody@example.com', 'USER')", answer["message"])
        self.assertNotIn(self.server.password, said)

    def test_an_address_and_a_role_read_from_variables_are_still_told_apart_and_not_shown(self):
        os.environ.update(WHERE=self.server.host, WHO="nobody_from_a_variable")
        self.credential(user="env:WHO")
        self.declare(host="env:WHERE", endpoint=ENDPOINT)
        code, answer = self.cq("specs", "list")
        self.assertEqual((2, "sp-databricks-role"), (code, answer["code"]), answer)
        self.assertIn("<the role in env:WHO>", answer["message"])
        self.assertNotIn("nobody_from_a_variable", answer["message"])

    def test_a_role_with_no_permission_gets_the_grant(self):
        role = f"bare_{self.repository.split('-')[-1]}"
        self.server.run(f"create role {role} login password '{self.server.password}'")
        self.addCleanup(self.server.run, f"drop role {role}", False)
        self.fake.set(userName=role)
        code, answer = self.cq("specs", "list")
        self.assertEqual(2, code, answer)
        self.assertIn(f"cq specs database prepare --grant {role} --write", answer["message"])


if __name__ == "__main__":
    unittest.main()
