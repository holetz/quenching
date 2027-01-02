"""`backend: postgres`: what the repository file says of the database, what the person's layer says of the
login, and that no secret of either reaches an argument or a message."""
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.common.config import keeps_git_store, keeps_own_store, store_declaration
from quenching.specs import store

PASSWORD = "p4ss-word-of-this-test"
DATABASE = {"host": "localhost", "database": "quenching", "repository": "acme/widgets"}
LOGIN = {"source": "env", "user": "daily", "env": "PG_TEST_SECRET"}
#: Every host these tests declare; which one a credential serves is `test_specs_pg_credential_host`'s.
HOSTS = ["localhost", "127.0.0.1", "::1", "/var/run/postgresql", "127.example.com", "10.0.0.5", "db.example.com"]


class Declared(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        self.root = pathlib.Path(top.name, "repo")
        (self.root / ".agents").mkdir(parents=True)
        (self.root / ".git").mkdir()
        self.home = pathlib.Path(top.name, "home")
        (self.home / "quenching").mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.home / "quenching" / "config.json"),
                                          "PG_TEST_SECRET": PASSWORD})
        env.start()
        self.addCleanup(env.stop)
        self.declare(DATABASE)
        self.log_in({**LOGIN, "host": HOSTS})

    def declare(self, block, **more):
        document = {"backend": "postgres", "specs": {"store": {"postgres": block}, **more}}
        (self.root / ".agents" / "quenching.json").write_text(json.dumps(document), encoding="utf-8")

    def log_in(self, entry):
        (self.home / "quenching" / "config.json").write_text(
            json.dumps({"specs": {"credential": {"postgres": entry}}}), encoding="utf-8")

    def address(self):
        return store.postgres_address(str(self.root))

    def refuses(self, code):
        address, _, refusal = self.address()
        self.assertIsNone(address)
        self.assertEqual(code, refusal.get("code"), refusal)
        self.assertNotIn(PASSWORD, json.dumps(refusal))
        return refusal

    def test_the_word_postgres_names_a_store_that_is_not_the_branch(self):
        document = {"backend": " postgres "}
        self.assertEqual("postgres", store_declaration(document))
        self.assertEqual((False, True), (keeps_git_store(document), keeps_own_store(document)))

    def test_the_address_and_the_login(self):
        address, repository, refusal = self.address()
        self.assertEqual({}, refusal)
        self.assertEqual(("localhost", 5432, "quenching", "daily", PASSWORD, "acme/widgets"),
                         (address.host, address.port, address.database, address.user, address.password, repository))
        self.assertEqual({"sslmode": "prefer"}, address.options)
        self.assertNotIn(PASSWORD, address.conninfo() + repr(address))

    def test_the_address_may_come_from_variables(self):
        self.declare({"host": "env:H", "port": "env:P", "database": "env:D", "repository": "acme/widgets"})
        self.log_in({**LOGIN, "user": "env:U", "host": HOSTS})
        with mock.patch.dict(os.environ, {"H": "db.example.com", "P": "6432", "D": "specs", "U": "me"}):
            address, _, refusal = self.address()
        self.assertEqual({}, refusal)
        self.assertEqual(("db.example.com", 6432, "specs", "me"),
                         (address.host, address.port, address.database, address.user))
        self.assertEqual("env:H", store.declared_store(str(self.root))[0]["postgres"]["host"])
        self.refuses("sp-store-env-missing")

    def test_tls_is_checked_unless_the_host_is_this_machine(self):
        for host, local in (("localhost", True), ("127.0.0.1", True), ("::1", True), ("/var/run/postgresql", True),
                            ("127.example.com", False), ("10.0.0.5", False), ("db.example.com", False)):
            with self.subTest(host):
                self.declare({**DATABASE, "host": host})
                self.assertEqual({"sslmode": "prefer"} if local else
                                 {"sslmode": "verify-full", "sslrootcert": "system"}, self.address()[0].options)
        self.log_in({**LOGIN, "rootCert": "/etc/ca.pem", "host": HOSTS})
        self.assertEqual({"sslmode": "verify-full", "sslrootcert": "/etc/ca.pem"}, self.address()[0].options)

    def test_a_secret_or_a_login_in_the_repository_file_is_refused(self):
        for block, code in (({**DATABASE, "password": "x"}, "sp-store-secret"),
                            ({**DATABASE, "user": "x"}, "sp-store-unknown-key"),
                            ({**DATABASE, "sslmode": "disable"}, "sp-store-unknown-key"),
                            ({**DATABASE, "rootCert": "x"}, "sp-store-unknown-key")):
            with self.subTest(block):
                self.declare(block)
                self.refuses(code)
        self.declare(DATABASE, credential={"postgres": LOGIN})
        self.refuses("sp-store-secret")

    def test_what_is_not_one_host_port_or_repository_is_refused(self):
        for change in ({"host": "localhost,evil.example.com"}, {"host": "a b"}, {"port": "0"}, {"port": "x"},
                       {"repository": "env:R"}, {"repository": "widgets"}, {"database": ""}, {"host": "env:"}):
            with self.subTest(change):
                self.declare({**DATABASE, **change})
                self.refuses("sp-store-invalid")
        self.declare(None)
        self.refuses("sp-store-unknown-key")

    def test_a_root_certificate_is_an_absolute_path_or_one_from_home(self):
        self.declare({**DATABASE, "host": "db.example.com"})
        token = {"source": "databricks", "profile": "team", "host": HOSTS}
        for entry in ({**LOGIN, "host": HOSTS}, token):
            for path in ("ca.pem", "certs/ca.pem", "./ca.pem", "system"):
                with self.subTest(source=entry["source"], path=path):
                    self.log_in({**entry, "rootCert": path})
                    self.refuses("sp-credential-source")
        self.log_in({**LOGIN, "host": HOSTS, "rootCert": "~/ca.pem"})
        self.assertEqual(os.path.expanduser("~/ca.pem"), self.address()[0].options["sslrootcert"])

    def test_a_nul_in_a_name_of_the_repository_file_is_refused(self):
        for key in ("host", "port", "database", "repository", "endpoint"):
            with self.subTest(key=key):
                self.declare({**DATABASE, key: "a\x00b"})
                self.refuses("sp-store-invalid")

    def test_a_login_nobody_declared_says_what_to_write(self):
        for entry in (None, {"source": "login"}, {**LOGIN, "env": "not a name"}, {**LOGIN, "user": " "},
                      {**LOGIN, "rootCert": 1}):
            with self.subTest(entry):
                self.log_in(entry)
                self.assertIn("~/.config/quenching/config.json", self.refuses("sp-credential-source")["message"])
        self.log_in(LOGIN)
        with mock.patch.dict(os.environ, {"PG_TEST_SECRET": ""}):
            self.refuses("sp-credential-env-missing")


if __name__ == "__main__":
    unittest.main()
