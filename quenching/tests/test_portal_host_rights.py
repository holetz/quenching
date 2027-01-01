"""Who may write in a hosted portal (spec 3380): the host opened it, the caller has it and the person's role takes it, for
every write of the panels and every action it needs. The policy is read as `enforce` there whatever its mode, and who
has no place in the directory writes nothing. On one machine the policy stays the guard it was."""
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_host as hosts
from test_portal_host_open_writes import ORIGIN, TABLE, Core
from quenching.portal import panel as pm
from quenching.portal.panels import all_panels, solicitacoes
from quenching.portal.server import INSTALLS
from quenching.specs import directory, roles, store_loan
from quenching.specs.backends.memory import MemoryBackend

PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po"]}, {"id": "bruno", "name": "Bruno", "roles": ["dev"]},
          {"id": "sem", "name": "Sem papel", "roles": []}]
#: The bodies that make a write need more than its route says.
BODIES = ({}, {"project": "p1"})


class Judge(hosts.Lender):
    """The loan whose role check and person are the real ones."""

    acting, guard = staticmethod(store_loan.acting), staticmethod(store_loan.guard)


class Judged(hosts.Case):
    def setUp(self):
        super().setUp()
        self.ran, self.config = [], {"people": PEOPLE}
        for patched in (mock.patch("quenching.specs.config.load_config", side_effect=lambda *a, **k: self.read()),
                        mock.patch.dict(os.environ, {"QUENCHING_AGENT": "0"})):
            patched.start()
            self.addCleanup(patched.stop)

    def read(self):
        return {**self.config, "rolePolicy": roles.read_role_policy(self.config)[0]}

    def hosted(self, person, writes=roles.ACTIONS, has=roles.ACTIONS, **over):
        caller = pm.Caller("login", person=person, writes=has)
        return self.make(caller=lambda request: caller, store=MemoryBackend(), lender=Judge(), origin=ORIGIN,
                         writes=writes, extensions=(), **{"panels": self.panels(), **over})

    def panels(self):
        return [Core(p, self.ran) for p in all_panels() if p.id not in INSTALLS]

    def passed(self, portal, body):
        """The writes that ran of the whole table; each other one answered 403 and left nothing."""
        self.ran.clear()
        for route in TABLE:
            status, said = self.ask(portal, f"/api/panels/{route}", body=body, Origin=ORIGIN)
            self.assertEqual(200 if route in self.ran else 403, status, (route, said))
        return set(self.ran)

    @staticmethod
    def expected(names, body):
        return {route for route, write in TABLE.items() if write.action and set(write.needs(body)) <= set(names)}


class Every(Judged):
    def test_each_person_takes_the_writes_of_their_role_and_no_other(self):
        default = roles.DEFAULT_POLICY["actions"]
        for body in BODIES:
            for person, role in (("ana", "po"), ("bruno", "dev")):
                may = [action for action in roles.ACTIONS if role in default[action]]
                with self.subTest(person=person, body=body):
                    self.assertEqual(self.expected(may, body), self.passed(self.hosted(person), body))
        self.assertNotEqual(self.expected(["capture", "assign", "triage"], {}),
                            self.expected(["capture", "assign", "triage"], {"project": "p1"}))

    def test_who_has_no_place_in_the_directory_writes_nothing_in_any_mode(self):
        for mode in roles.MODES:
            for agents in roles.AGENT_MODES:
                for person in ("", "zoe", "sem", "Ana"):
                    self.config = {"people": PEOPLE, "rolePolicy": {"mode": mode, "agents": agents}}
                    with self.subTest(mode=mode, agents=agents, person=person):
                        self.assertEqual(set(), self.passed(self.hosted(person), {}))
                self.config = {"people": [], "rolePolicy": {"mode": mode, "agents": agents}}
                self.assertEqual(set(), self.passed(self.hosted("ana"), {}), "an empty directory")

    def test_a_role_the_policy_refuses_is_refused_in_every_mode_and_by_an_agent_too(self):
        for mode in roles.MODES:
            self.config = {"people": PEOPLE, "rolePolicy": {"mode": mode}}
            for agent in ("0", "1"):
                with mock.patch.dict(os.environ, {"QUENCHING_AGENT": agent}), self.subTest(mode=mode, agent=agent):
                    self.assertEqual(self.expected(["capture", "assign", "triage"], {}),
                                     self.passed(self.hosted("bruno"), {}))
        self.config = {"people": PEOPLE, "rolePolicy": {"actions": {a: [] for a in roles.ACTIONS}}}
        self.assertEqual(set(), self.passed(self.hosted("ana"), {}))

    def test_a_second_name_closed_by_any_of_the_three_stops_the_write(self):
        rest = [a for a in roles.ACTIONS if a != "plan"]
        for route, body in (("tarefas/child-new", {}), ("tarefas/capture", {"project": "p1"}),
                            ("portfolio/milestone-new", {"project": "p1"})):
            with self.subTest(route=route):
                self.assertIn(route, self.passed(self.hosted("ana"), body))
                self.assertNotIn(route, self.passed(self.hosted("ana", writes=rest), body), "the host")
                self.assertNotIn(route, self.passed(self.hosted("ana", has=rest), body), "the caller")
                self.config = {"people": PEOPLE, "rolePolicy": {"mode": "off", "actions": {"plan": ["dev"]}}}
                self.assertNotIn(route, self.passed(self.hosted("ana"), body), "the role")
                self.config = {"people": PEOPLE}

    def test_a_triage_takes_the_action_of_each_field_it_sends(self):
        """An accept also sets what it is given: the owner is `scope`, the milestone is `plan`."""
        sent = {"spec": "1", "decision": "accept"}
        for field, action in (("owner", "scope"), ("milestone", "plan")):
            rest = [a for a in roles.ACTIONS if a != action]
            for who, portal in (("the host", self.hosted("ana", writes=rest)), ("the caller", self.hosted("ana", has=rest)),
                                ("the role", self.hosted("ana"))):
                self.config = {"people": PEOPLE, **({"rolePolicy": {"actions": {action: ["dev"]}}} if who == "the role" else {})}
                with self.subTest(field=field, closed_by=who):
                    self.ran.clear()
                    status, said = self.ask(portal, "/api/panels/revisao/triage", body={**sent, field: "x"}, Origin=ORIGIN)
                    self.assertEqual((403, []), (status, self.ran), said)
                    status, said = self.ask(portal, "/api/panels/revisao/triage", body={**sent, field: ""}, Origin=ORIGIN)
                    self.assertEqual((200, ["revisao/triage"]), (status, self.ran), said)
                self.config = {"people": PEOPLE}
            self.ran.clear()
            status, said = self.ask(self.hosted("ana"), "/api/panels/revisao/triage", body={**sent, field: "x"}, Origin=ORIGIN)
            self.assertEqual((200, ["revisao/triage"]), (status, self.ran), said)

    def test_the_team_of_an_accept_takes_the_triage_alone(self):
        sent = {"spec": "1", "decision": "accept", "team": "core"}
        for who, portal, status in (("triage", self.hosted("bruno", writes=["triage"], has=["triage"]), 200),
                                    ("all but triage", self.hosted("ana", has=[a for a in roles.ACTIONS if a != "triage"]), 403)):
            with self.subTest(has=who):
                self.ran.clear()
                answered, said = self.ask(portal, "/api/panels/revisao/triage", body=sent, Origin=ORIGIN)
                self.assertEqual((status, ["revisao/triage"] if status == 200 else []), (answered, self.ran), said)

    def test_a_policy_nobody_could_read_refuses_everybody(self):
        self.config = {"people": PEOPLE, "policyUnread": {"code": "sp-role-policy-unread", "exit": 2, "message": "m",
                                                          "config": "quenching.json"}}
        self.assertEqual(set(), self.passed(self.hosted("ana"), {}))

    def test_what_a_person_may_not_do_is_said_before_they_try(self):
        said = self.ask(self.hosted("bruno"), "/api/frame")[1]
        may = self.expected(["capture", "assign", "triage"], {})
        self.assertEqual(set(TABLE) - may, set(said["denied"]))
        self.assertEqual("po ou agilist", said["denied"]["tarefas/approve"])
        self.assertFalse(said["read_only"])
        said = self.ask(self.hosted("ana", writes=["capture"]), "/api/frame")[1]
        self.assertEqual("quem o anfitrião do portal autorizar", said["denied"]["tarefas/approve"])
        self.assertTrue(self.ask(self.hosted("ana", has=()), "/api/frame")[1]["read_only"])

    def test_no_other_role_is_taken_under_a_host(self):
        token = directory.ACTING.set("bruno")
        try:
            refusal = roles.guard_action("approve", self.root, role="po", reason="x")[1]
            self.assertEqual("sp-role-bad-override", refusal["code"])
            self.assertEqual("sp-role-bad-override", roles.guard_action("capture", self.root, role="po", reason="x")[1]["code"])
        finally:
            directory.ACTING.reset(token)


class OneMachine(Judged):
    def test_the_policy_of_a_loopback_portal_is_the_guard_it_was(self):
        with mock.patch.object(directory, "git_identity", return_value=("Nobody", "n@example.com")):
            for config, allowed in (({"people": []}, True), ({"people": PEOPLE}, True),
                                    ({"people": PEOPLE, "rolePolicy": {"mode": "off"}}, True)):
                self.config = config
                self.assertEqual(allowed, roles.guard_action("approve", self.root, agent=False)[1] is None, config)
        with mock.patch.object(directory, "git_identity", return_value=("Bruno", "b@example.com")):
            self.config = {"people": PEOPLE}
            self.assertEqual("sp-role-forbidden", roles.guard_action("approve", self.root, agent=False)[1]["code"])
            self.assertEqual("override", roles.guard_action("approve", self.root, role="po", reason="x")[0]["why"])
            self.config = {"people": PEOPLE, "rolePolicy": {"mode": "warn"}}
            self.assertEqual("warn", roles.guard_action("approve", self.root, agent=False)[0]["why"])

    def test_a_form_of_this_machine_is_judged_by_its_first_action_alone(self):
        lender = hosts.Lender()
        portal = self.make(token="t", lender=lender, store=MemoryBackend(), extensions=(), panels=self.panels())
        portal._write("tarefas", "capture", {"project": "p1"})
        self.assertEqual(["capture"], [action for action, _ in lender.guarded])


class WhoAsks(unittest.TestCase):
    def test_a_request_is_said_to_be_of_the_person_of_the_host_and_never_of_the_server(self):
        loan = mock.Mock(configured_identity=mock.Mock(return_value=("Service", "s@example.com")),
                         person_name=lambda root, name, email, person="": {"ana": "Ana"}.get(person, name))
        panel = solicitacoes.Solicitacoes(loan)
        for caller, said in ((pm.Caller("x", person="ana"), "Ana"), (pm.Caller("x"), ""), (None, "Service")):
            self.assertEqual(said, panel._me(pm.PortalContext("/r", "r", caller=caller)))


if __name__ == "__main__":
    unittest.main()
