"""Whom the portal says it is open as (spec 3256): git's name for the repository and the directory's person, never an
e-mail; under a host, the person the host names and nothing of the machine's git."""
import json
import os
import subprocess
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_host as hosting
import test_portal_server as base
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.specs import directory, store_loan

PEOPLE = [{"id": "ana", "name": "Ana Ficticia", "handles": {"github": "anaf"}},
          {"id": "bia", "name": "Bia Inventada", "handles": {}}]


def git(root, *args):
    subprocess.run(["git", "-C", root, *args], check=True, capture_output=True)


def apart(case):
    """No identity but what the test sets: neither the user's files nor the environment."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_AUTHOR_", "GIT_CONFIG"))
           and k != directory.ACTOR_ENV}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    patched = mock.patch.dict(os.environ, env, clear=True)
    patched.start()
    case.addCleanup(patched.stop)
    reading = mock.patch.object(store_loan, "load_config", return_value={"people": PEOPLE})
    reading.start()
    case.addCleanup(reading.stop)


def lends(lender):
    """What `store_loan` lends for the user, on a lender of the server's tests."""
    lender.configured_identity = store_loan.configured_identity
    lender.person_name = store_loan.person_name


class Local(base.Case):
    def setUp(self):
        super().setUp()
        apart(self)
        lends(self.lender)
        git(self.root, "init", "-q")

    def user(self, route="shell"):
        return json.loads(self.get(f"/api/{route}")[2]).get("user")

    def named(self, name):
        git(self.root, "config", "user.name", name)

    def test_no_identity_is_said_with_an_empty_name(self):
        for route in ("frame", "shell"):
            self.assertEqual({"name": "", "person": ""}, self.user(route), route)

    def test_the_name_is_gits_and_the_person_the_directorys(self):
        self.named("anaf")
        git(self.root, "config", "user.email", "ana@example.invalid")
        self.assertEqual({"name": "anaf", "person": ""}, self.user("frame"), "the frame reads no directory")
        self.assertEqual({"name": "anaf", "person": "Ana Ficticia"}, self.user())

    def test_an_included_file_and_the_environment_count_as_git_counts_them(self):
        self.named("Antes")
        included = os.path.join(self.tmp, "included")
        with open(included, "w", encoding="utf-8") as out:
            out.write("[user]\n\tname = Depois <b>\n")
        git(self.root, "config", "include.path", included)
        self.assertEqual("Depois <b>", self.user()["name"], "text, as it is")
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "Do Ambiente"}):
            self.portal._identity = None
            self.assertEqual("Do Ambiente", self.user()["name"])

    def test_an_email_never_reaches_the_page(self):
        self.named("ana.ficticia@example.invalid")
        git(self.root, "config", "user.email", "segredo@example.invalid")
        for route in ("frame", "shell"):
            raw = self.get(f"/api/{route}")[2]
            self.assertEqual("ana.ficticia", json.loads(raw)["user"]["name"])
            self.assertNotIn(b"example.invalid", raw)

    def test_it_is_read_once_and_again_after_a_refresh(self):
        self.named("Primeiro")
        with mock.patch.object(self.lender, "configured_identity", wraps=store_loan.configured_identity) as read:
            self.assertEqual("Primeiro", self.user("frame")["name"])
            self.named("Segundo")
            self.assertEqual("Primeiro", self.user()["name"])
            self.assertEqual(1, read.call_count)
            self.post("/api/refresh", {})
            self.assertEqual("Segundo", self.user()["name"])
            self.assertEqual(2, read.call_count)


class UnderAHost(hosting.Case):
    people = {"ana": pm.Caller("login-ana", person="ana"), "nova": pm.Caller("n", person="carla@example.invalid"),
              "so-login": pm.Caller("pessoa@example.invalid")}

    def setUp(self):
        super().setUp()
        apart(self)
        lends(self.lender)
        git(self.root, "init", "-q")
        git(self.root, "config", "user.name", "Maquina Sentinela")
        git(self.root, "config", "user.email", "sentinela@example.invalid")

    def test_the_user_is_the_person_the_host_names(self):
        portal = self.embedded()
        self.assertEqual({"name": "Ana Ficticia", "person": ""}, self.ask(portal, "/api/shell")[1]["user"])
        self.assertEqual("carla", self.ask(portal, "/api/shell", "nova")[1]["user"]["name"])
        self.assertNotIn("user", self.ask(portal, "/api/shell", "so-login")[1])
        self.assertNotIn("user", self.ask(portal, "/api/frame")[1])

    def test_the_machines_git_identity_is_in_no_answer(self):
        portal = self.embedded()
        with mock.patch.object(self.lender, "configured_identity") as configured, \
                mock.patch.object(directory, "git_identity") as author:
            for who in self.people:
                for target in ("/api/frame", "/api/shell", "/api/search", "/api/send", "/api/panels/notes/list"):
                    said = json.dumps(self.ask(portal, target, who)[1])
                    self.assertNotIn("entinela", said, (who, target))
                said = json.dumps(self.ask(portal, "/api/refresh", who, {})[1])
                self.assertNotIn("entinela", said, who)
        configured.assert_not_called()
        author.assert_not_called()


if __name__ == "__main__":
    unittest.main()
