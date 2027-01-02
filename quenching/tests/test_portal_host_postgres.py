"""A host over a Postgres store (`embed(..., database=…)`, spec 3380): the project is a folder with no `.git`, and the
login is what the host answers at each connection, kept and shown nowhere."""
import contextlib
import gc
import io
import json
import os
import shutil
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _environment import end_senders, environment
from _pg_repo import SECRET, PgRepo, forget
from test_portal_host import checked
from test_specs_store_loan_write import Hosted
from quenching.common import lent
from quenching.portal import host
from quenching.portal import panel as pm
from quenching.specs import backends, members, store, store_loan
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address
from quenching.specs.commands import epic

ORIGIN = "https://portal.example.com"
PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po"]}, {"id": "bruno", "name": "Bruno", "roles": ["dev"]},
          {"id": "sem", "name": "Sem papel", "roles": []}]
WHO = "x-who"


class HostedPg(PgRepo):
    """A store with one story and one epic, written by a clone, and a deployed folder that has neither `.git` nor a
    credential of its own."""

    people = {name: pm.Caller(name, person=name) for name in ("ana", "bruno", "sem", "zoe")}

    def setUp(self):
        super().setUp()
        person = mock.patch.dict(os.environ, {"QUENCHING_AGENT": "0"})      # the directory is a person's to write
        person.start()
        self.addCleanup(person.stop)
        for key, value in (("people", PEOPLE), ("workItemTypes", {"story": {"name": "Story", "description": "Value"}}),
                           ("teams", [{"id": "core", "name": "Core"}])):
            self.ok("config", "set", "--layer", "branch", f"specs.{key}", json.dumps(value))
        self.story = str(self.ok("specs", "new", "A story", "--type", "story")["id"])
        self.app = self.top / "app"
        (self.app / ".agents").mkdir(parents=True)
        shutil.copy(self.repo / ".agents" / "quenching.json", self.app / ".agents" / "quenching.json")
        self.asked = []
        self.login = {"user": self.server.user, "password": self.server.password}
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.top / "nobody.json")})
        env.start()
        self.addCleanup(env.stop)
        self.clone = {"QUENCHING_USER_CONFIG": str(self.top / "user.json"), SECRET: os.environ.pop(SECRET),
                      "PATH": os.environ["PATH"]}
        for held in (mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"}),
                     mock.patch.dict(store._HOST_LOGINS),
                     # what a server turns on for the rest of its process
                     mock.patch.object(epic, "_DEFERRED", None), mock.patch.object(members, "_RENEWED", members._RENEWED),
                     contextlib.redirect_stderr(io.StringIO())):
            self.said = held.__enter__()
            self.addCleanup(held.__exit__, None, None, None)
        forget()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        self.addCleanup(end_senders)        # runs before the environment goes back

    def ok_as_clone(self, *argv, stdin=None):
        """What a person writes from a clone, with the credential of their own machine."""
        with environment(self.clone):       # a send of the portal may be up
            return self.ok(*argv, stdin=stdin)

    def database(self):
        self.asked.append(1)
        return dict(self.login)

    def embed(self, **over):
        given = {"database": self.database, "language": "en", **over}
        return host.embed(str(self.app), lambda request: self.people.get(request.headers.get(WHO)), **given)

    def ask(self, portal, target, who="ana", body=None, origin=ORIGIN):
        headers = {WHO: who, "Content-Type": "application/json", **({"Origin": origin} if origin else {})}
        with checked():
            status, _, raw = portal.handle("GET" if body is None else "POST", target, headers,
                                           b"" if body is None else json.dumps(body).encode())
        return status, json.loads(raw) if raw[:1] in (b"{", b"[") else raw

    def good(self, portal, target, who="ana", body=None):
        status, read = self.ask(portal, target, who, body)
        self.assertEqual(200, status, read)
        return read


class WithNoClone(HostedPg):
    def test_a_folder_with_no_git_serves_the_board_a_spec_and_the_findings(self):
        portal = self.embed()
        self.assertFalse((self.app / ".git").exists())
        cards = [card for lane in self.good(portal, "/api/panels/tarefas/board")["lanes"] for card in lane["cards"]]
        self.assertEqual([self.story], [str(c) for c in cards])
        self.assertEqual("A story", self.good(portal, f"/api/panels/tarefas/spec?id={self.story}")["title"])
        self.good(portal, "/api/frame")
        self.good(portal, "/api/shell")

    def test_the_login_is_asked_at_each_connection_and_no_oftener(self):
        portal = self.embed()
        self.good(portal, "/api/panels/tarefas/board")
        self.good(portal, "/api/panels/tarefas/board")
        self.assertEqual(1, len(self.asked))
        backends.open_backend(str(self.app))[0].psql.close()
        self.good(portal, f"/api/panels/tarefas/spec?id={self.story}")
        self.assertEqual(2, len(self.asked))

    def test_a_renewed_credential_logs_in_where_the_old_one_no_longer_does(self):
        role = f"app_{self.repository[-8:]}"
        self.server.run(f"create role {role} login superuser password 'first'")
        self.addCleanup(self.server.run, f"drop role {role}")
        self.login = {"user": role, "password": "first"}
        portal = self.embed()
        self.server.run(f"alter role {role} password 'second'")
        held = backends.open_backend(str(self.app))[0]
        held.psql.close()
        with self.assertRaises(BackendRefusal) as refused:
            held._revision()
        self.assertEqual("sp-pg-denied", refused.exception.err["code"])
        self.login["password"] = "second"
        self.good(portal, "/api/panels/tarefas/board")
        held.psql.close()

    def test_the_credential_is_kept_shown_and_logged_nowhere(self):
        class Secret(str):
            """A text that the collector can find."""
        kept = []

        def answers():
            kept.append(None)
            return {**self.login, "password": Secret(self.login["password"])}
        portal = self.embed(database=answers)
        self.good(portal, "/api/panels/tarefas/board")
        store_ = backends.open_backend(str(self.app))[0]
        self.assertEqual(1, len(kept))
        self.assertIsNone(store_.psql.address.password)
        self.assertNotIn(self.login["password"], repr(vars(store_.psql)) + repr(store_.psql.address))
        gc.collect()
        holders = [found for found in gc.get_objects() if isinstance(found, dict) and found is not self.login
                   and any(type(v) is Secret for v in list(found.values()))]
        self.assertEqual([], holders)
        self.login["password"] = "wr0ng-secret"
        store_.psql.close()
        status, read = self.ask(portal, f"/api/panels/tarefas/spec?id={self.story}")
        self.assertNotEqual(200, status)
        self.assertNotIn("wr0ng-secret", json.dumps(read) + self.said.getvalue())

    def test_what_the_function_raises_or_answers_wrong_stops_the_start_and_is_not_repeated(self):
        def failing():
            raise RuntimeError("token=s3cret")
        given = (failing, lambda: None, lambda: {"user": "app"}, lambda: {"user": "app", "password": ""},
                 lambda: {"user": "app", "password": "s3cret", "s3cret": 1},
                 lambda: {"user": "host=evil", "password": "s3cret"},
                 lambda: {"user": "app", "password": "s3cret", "host": 7},
                 lambda: {"user": "app", "password": "s3cret", "rootCert": ""})
        for answer in given:
            with self.assertRaises(host.HostRefused) as refused:
                self.embed(database=answer)
            self.assertEqual("sp-credential-source", refused.exception.code)
            self.assertNotIn("s3cret", str(refused.exception) + repr(refused.exception.__dict__) + self.said.getvalue())

    def test_the_password_goes_only_to_a_server_the_host_names(self):
        document = self.declaration(host="db.example.com")
        (self.app / ".agents" / "quenching.json").write_text(json.dumps(document), encoding="utf-8")
        for named in ({}, {"host": "other.example.com"}, {"host": []}):
            self.login = {"user": "app", "password": "s3cret", **named}
            with mock.patch.object(Address, "environment", side_effect=AssertionError("a login was tried")), \
                    self.assertRaises(host.HostRefused) as refused:
                self.embed()
            self.assertEqual("sp-credential-host", refused.exception.code)
        login = store._HostLogin(lambda: {"user": "app", "password": "s3cret", "host": "DB.example.com."},
                                 "db.example.com", "db.example.com")()
        self.assertEqual({"sslmode": "verify-full", "sslrootcert": "system"}, login["options"])

    def test_the_user_layer_says_nothing_to_a_host_that_logs_in_itself(self):
        with mock.patch.object(store, "_postgres_login", side_effect=AssertionError("the user layer was read")):
            self.embed()

    def test_without_a_function_the_credential_of_the_user_layer_serves_as_before(self):
        with self.assertRaises(host.HostRefused) as refused:
            self.embed(database=None)
        self.assertEqual("sp-credential-source", refused.exception.code)


class OnGit(Hosted):
    def test_a_database_credential_for_a_git_store_stops_the_start(self):
        with mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"}), \
                mock.patch.dict(store._HOST_LOGINS), self.assertRaises(host.HostRefused) as refused:
            host.embed(self.root, lambda request: None, database=lambda: {"user": "a", "password": "b"})
        self.assertEqual("sp-store-invalid", refused.exception.code)
        self.assertEqual({}, {k: v for k, v in store._HOST_LOGINS.items() if k == self.root})

    def test_a_database_that_is_no_function_stops_the_start(self):
        with mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"}), \
                self.assertRaises(host.HostRefused) as refused:
            host.embed(self.root, lambda request: None, database={"user": "a", "password": "b"})
        self.assertEqual("portal-bad-database", refused.exception.code)


if __name__ == "__main__":
    unittest.main()
