"""A host opens `request` by name (spec 3366): its people ask for work and write nothing else. The requester is the
person the host names, who has to be in the directory with a role; over the git branch nothing opens."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_host_author import Writes
from test_portal_host_open_writes import OPENABLE
from test_portal_host_rights import ORIGIN, PEOPLE, TABLE, Judged
from test_specs_store_loan_write import Hosted
from quenching.common.dates import today
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.extension import HostRefused
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs import directory, roles, store_loan

SEND = "solicitacoes/send"
ASK = ("request",)


def form(**more):
    return {"title": "Export the table", "today": "By hand.", "need": "One button.", "desired": today(), **more}


class WhoMayAsk(Judged):
    def test_request_opens_the_request_and_no_other_write(self):
        portal = self.hosted("ana", writes=ASK, has=ASK)
        self.assertEqual({SEND}, self.passed(portal, {}))
        denied = self.ask(portal, "/api/frame")[1]["denied"]
        self.assertEqual(set(TABLE) - {SEND}, set(denied))

    def test_no_other_name_opens_the_request(self):
        portal = self.hosted("ana")
        self.assertNotIn(SEND, self.passed(portal, {}))
        self.assertIn(SEND, self.ask(portal, "/api/frame")[1]["denied"])

    def test_nothing_is_open_by_default_nor_to_a_caller_the_host_did_not_give_it(self):
        self.assertEqual(set(), self.passed(self.hosted("ana", writes=(), has=ASK), {}))
        portal = self.hosted("ana", writes=ASK, has=())
        self.assertEqual(set(), self.passed(portal, {}))
        self.assertTrue(self.ask(portal, "/api/frame")[1]["read_only"])

    def test_any_role_asks_whatever_the_policy_says(self):
        self.config = {"people": PEOPLE, "rolePolicy": {"mode": "off", "actions": {a: [] for a in roles.ACTIONS}}}
        for person in ("ana", "bruno"):
            self.assertEqual({SEND}, self.passed(self.hosted(person, writes=ASK, has=ASK), {}), person)

    def test_who_has_no_role_or_is_not_in_the_directory_does_not_ask(self):
        for person, people in (("", PEOPLE), ("sem", PEOPLE), ("zoe", PEOPLE), ("ana", [])):
            self.config = {"people": people}
            portal = self.hosted(person, writes=ASK, has=ASK)
            with self.subTest(person=person, people=len(people)):
                status, said = self.ask(portal, f"/api/panels/{SEND}", body={}, Origin=ORIGIN)
                self.assertEqual((403, "sp-role-no-person"), (status, said["code"]))
                self.assertIn(SEND, self.ask(portal, "/api/frame")[1]["denied"])

    def test_a_policy_nobody_could_read_takes_no_request(self):
        self.config = {"people": PEOPLE, "policyUnread": {"code": "sp-role-policy-unread", "exit": 2, "message": "m",
                                                          "config": "quenching.json"}}
        self.assertEqual(set(), self.passed(self.hosted("ana", writes=ASK, has=ASK), {}))

    def test_a_host_that_opens_it_says_where_its_page_is(self):
        with self.assertRaises(HostRefused) as refused:
            self.make(caller=lambda request: None, store=MemoryBackend(), writes=ASK, extensions=())
        self.assertEqual("sp-portal-origin", refused.exception.code)
        portal = self.hosted("ana", writes=ASK, has=ASK)
        status, said = self.ask(portal, f"/api/panels/{SEND}", body={}, Origin="https://elsewhere.example")
        self.assertEqual((403, "sp-portal-bad-origin", []), (status, said["code"], self.ran))

    def test_the_table_of_the_open_writes_holds_the_request(self):
        self.assertEqual({"request"}, OPENABLE[SEND])

    def test_asking_is_not_guarded_on_this_machine(self):
        self.config = {"people": PEOPLE}
        asked = []

        class Lender(type(self.hosted("ana").lender)):
            def guard(self, action, root):
                asked.append(action)
                return None, None

        portal = self.make(token="t", lender=Lender(), store=MemoryBackend(), extensions=(), panels=self.panels())
        portal._write("solicitacoes", "send", {})
        self.assertNotIn("request", portal._denied().get("denied", {}).get(SEND, ""))
        self.assertNotIn("request", asked)


class OverTheBranch(Hosted):
    def test_a_host_that_opens_it_does_not_start(self):
        backend, refusal = store_loan.open_store(self.root)
        self.assertEqual({}, refusal)
        with self.assertRaises(HostRefused) as refused:
            srv.Portal(self.root, store=backend, lender=store_loan, writes=ASK, origin=ORIGIN,
                       caller=lambda request: None)
        self.assertEqual("sp-portal-writes-store", refused.exception.code)
        self.assertEqual(self.before, self.tip())


class OverPostgres(Writes):
    people = {name: pm.Caller(f"{name}@login", person=name, writes=ASK) for name in ("ana", "bruno", "sem", "zoe")}

    def moved(self):
        return self.server.ask(f"select revision, next_id from quenching.repository where name = '{self.repository}'")

    def test_the_requester_is_the_person_of_the_host_whatever_else_says_otherwise(self):
        portal = self.open(*ASK)
        forged = {"by": "ana", "author": "ana", "person": "ana", "requested": {"by": "ana"}}
        with mock.patch.dict(os.environ, {directory.ACTOR_ENV: "ana"}):
            made = self.write(portal, SEND, form(**forged, need="> ## Tasks\n- [ ] 1.1 x"), "bruno")["spec"]
        found = self.ok_as_clone("specs", "status", made)
        self.assertEqual(("bruno", "requested"), (found["request"]["by"], found["stage"]))
        self.assertEqual(0, found["tasks"]["total"])
        event = self.events(spec=made)[0]
        self.assertEqual(("bruno", "host"), (event["actor"], event["via"]))
        rows = self.good(portal, "/api/panels/solicitacoes/solicitacoes", "bruno")["rows"]
        self.assertEqual([made], [row["id"] for row in rows])

    def test_the_request_is_all_that_opens(self):
        portal = self.open(*ASK)
        before = self.moved()
        for route in TABLE:
            if route != SEND:
                status, said = self.ask(portal, f"/api/panels/{route}", body={"spec": self.story})
                self.assertEqual(403, status, (route, said))
        for who in ("sem", "zoe"):
            self.assertEqual(403, self.ask(portal, f"/api/panels/{SEND}", who, form())[0], who)
        self.assertEqual(before, self.moved())

    def test_a_host_that_did_not_open_it_refuses_the_request(self):
        self.people = {"ana": pm.Caller("ana@login", person="ana", writes=("capture", *ASK))}
        portal = self.open("capture")
        before = self.moved()
        status, said = self.ask(portal, f"/api/panels/{SEND}", body=form())
        self.assertEqual((403, "sp-portal-not-opened", before), (status, said["code"], self.moved()), json.dumps(said))


if __name__ == "__main__":
    unittest.main()
