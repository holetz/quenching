"""The writes a host opens by name (`embed(writes=…)`, spec 3380): none by default, each name the ones it says and no
other, over a store that commits at once and from the page the host declared. The table of writes is read from the
panels, so a new one cannot be left out."""
import unittest
from dataclasses import replace

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_host as hosts
from quenching.portal import extension as ex
from quenching.portal import panel as pm
from quenching.portal.panels import all_panels
from quenching.portal.server import INSTALLS
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.roles import ACTIONS

ORIGIN = "https://portal.example.com"
#: `{"panel/write": Action}` of every core panel a host may serve.
TABLE = {f"{panel.id}/{name}": write for panel in all_panels() if panel.id not in INSTALLS
         for name, write in panel.writes().items()}
#: What the host may open of them, by the names each one needs; one with no name could be given to nobody.
OPENABLE = {route: set(write.needs({})) for route, write in TABLE.items() if write.action or write.opens}
#: Every name a host may open: the actions of the role policy and `request`.
NAMES = (*ACTIONS, "request")


class Later(MemoryBackend):
    """A store whose write waits to be sent, as git's does."""

    commits_at_once = False


class Core(pm.Panel):
    """A core panel with its own writes, each recorded instead of run."""

    def __init__(self, panel, ran):
        self.id, self.title, self.section, self.order = panel.id, panel.title, panel.section, panel.order
        self._writes, self.ran = panel.writes, ran

    def writes(self):
        def run(name):
            return lambda ctx, body: self.ran.append(f"{self.id}/{name}") or {}
        return {name: replace(write, run=run(name)) for name, write in self._writes().items()}


class Opened(hosts.Case):
    def setUp(self):
        super().setUp()
        self.ran = []

    def hosted(self, writes=(), has=None, **over):
        caller = pm.Caller("ana", person="ana", writes=NAMES if has is None else has, actions=over.pop("actions", ()))
        given = {"store": MemoryBackend(), "origin": ORIGIN, "extensions": (), "writes": writes,
                 "panels": [Core(p, self.ran) for p in all_panels() if p.id not in INSTALLS], **over}
        return self.make(caller=lambda request: caller, **given)

    def passed(self, portal):
        """The writes that ran, with every one of the table asked."""
        self.ran.clear()
        for route in TABLE:
            status, body = self.ask(portal, f"/api/panels/{route}", body={}, Origin=ORIGIN)
            self.assertEqual(route in self.ran, status == 200, (route, status, body))
            if status != 200:
                self.assertEqual(403, status, (route, body))
        return set(self.ran)

    def test_the_table_is_what_the_screens_of_today_write(self):
        self.assertEqual(set(NAMES), set().union(*OPENABLE.values()))
        self.assertEqual(set(), set(TABLE) - set(OPENABLE))

    def test_every_core_route_that_names_an_action_names_what_it_runs(self):
        self.assertEqual([], [route for route in OPENABLE if not TABLE[route].runs])

    def test_a_core_write_that_names_no_verb_it_runs_does_not_run(self):
        ran = self.ran

        class Bare(pm.Panel):
            id, title, section = "bare", "Bare", "overview"

            def writes(self):
                return {"go": pm.Action(lambda ctx, body: ran.append("bare/go") or {}, "capture")}

        portal = self.hosted(ACTIONS, panels=[Bare()])
        status, said = self.ask(portal, "/api/panels/bare/go", body={}, Origin=ORIGIN)
        self.assertEqual((403, [], "sp-portal-not-opened"), (status, self.ran, said["code"]), said)

    def test_nothing_opens_by_default_nor_with_rank(self):
        for writes in ((), ("rank",), "rank"):
            self.assertEqual(set(), self.passed(self.hosted(writes)), writes)

    def test_a_declared_origin_is_kept_with_no_write_of_the_core_opened(self):
        """An extension writes with `writes` left out, and the host declared where its page is served from."""
        given = {"extensions": [self.extension()], "panels": [self.notes], "actions": ("acme:operate",)}
        for writes in ((), ("rank",)):
            portal = self.hosted(writes, **given)
            for origin, status in (("https://evil.example", 403), (None, 403), (ORIGIN, 200)):
                with self.subTest(writes=writes, origin=origin):
                    said = self.ask(portal, "/api/panels/jobs/repair", body={}, **({"Origin": origin} if origin else {}))
                    self.assertEqual(status, said[0], said)
        self.assertEqual(2, len(self.jobs.wrote))

    def test_each_name_opens_the_writes_it_says_and_no_other(self):
        for name in NAMES:
            with self.subTest(name=name):
                self.assertEqual({route for route, needs in OPENABLE.items() if needs == {name}},
                                 self.passed(self.hosted((name,))))
        self.assertEqual(set(OPENABLE) - {"solicitacoes/send"}, self.passed(self.hosted(ACTIONS)))
        self.assertEqual(set(OPENABLE), self.passed(self.hosted(NAMES)))

    def test_a_write_of_two_names_needs_both(self):
        for writes, ran in ((("capture",), False), (("plan",), False), (("capture", "plan"), True)):
            self.assertEqual(ran, "tarefas/child-new" in self.passed(self.hosted(writes)), writes)

    def test_the_caller_has_only_what_the_host_says_of_them(self):
        self.assertEqual(set(), self.passed(self.hosted(ACTIONS, has=())))
        self.assertEqual({r for r, needs in OPENABLE.items() if needs == {"scope"}},
                         self.passed(self.hosted(ACTIONS, has={"scope"})))
        self.assertEqual(set(), self.passed(self.hosted({"scope"}, has={"assign"})))

    def test_an_action_of_an_extension_opens_no_write_of_the_core(self):
        with self.assertRaises(pm.Refused):
            pm.Caller("ana", actions={"approve"})
        portal = self.hosted(actions={"acme:approve"}, has=(), extensions=[self.extension()])
        self.assertEqual(set(), self.passed(portal))
        status, body = self.ask(self.hosted(ACTIONS, extensions=[self.extension()]), "/api/panels/jobs/plan", body={},
                                Origin=ORIGIN)
        self.assertEqual((403, "sp-read-only"), (status, body["code"]), "nor does an opened one reach an extension")

    def test_read_only_closes_what_the_host_opened(self):
        self.assertEqual(set(), self.passed(self.hosted(ACTIONS, read_only=True)))
        self.lender.store_locked = lambda: "the specs backend is read-only"
        self.assertEqual(set(), self.passed(self.hosted(ACTIONS)))

    def test_a_post_from_another_page_is_refused_before_anything_is_asked(self):
        portal = self.hosted(ACTIONS)
        for origin in ("", "null", "https://elsewhere.example", "http://portal.example.com"):
            status, body = self.ask(portal, "/api/panels/tarefas/capture", body={}, **({"Origin": origin} if origin else {}))
            self.assertEqual((403, "sp-portal-bad-origin"), (status, body["code"]), origin)
        self.assertEqual([], self.ran)

    def test_nothing_is_sent_for_a_host(self):
        status, body = self.ask(self.hosted(ACTIONS), "/api/send", body={}, Origin=ORIGIN)
        self.assertEqual((403, "sp-read-only", []), (status, body["code"], self.lender.sent))


class Start(Opened):
    def refused(self, **over):
        with self.assertRaises(ex.HostRefused) as refused:
            self.hosted(**over)
        return refused.exception

    def test_the_host_says_where_its_page_is(self):
        self.assertEqual("sp-portal-origin", self.refused(writes=("capture",), origin="").code)
        self.assertEqual("", self.hosted(("rank",), origin="").origin)

    def test_a_store_that_does_not_commit_at_once_stops_the_start(self):
        for store in (Later(), None):
            self.assertEqual("sp-portal-writes-store", self.refused(writes=("capture",), store=store).code)
        self.hosted((), store=Later())

    def test_there_is_no_name_for_all(self):
        for writes in ("all", "*", ("capture", "all"), (None,)):
            self.assertEqual("sp-portal-writes", self.refused(writes=writes).code)

    def test_a_portal_of_one_machine_opens_nothing_by_name(self):
        with self.assertRaises(ex.HostRefused) as refused:
            self.make(token="t", store=MemoryBackend(), writes=("capture",), origin=ORIGIN)
        self.assertEqual("sp-portal-writes", refused.exception.code)

    def test_an_extension_written_for_the_contract_before_mounts(self):
        portal = self.hosted(extensions=[replace(self.extension(), contract="1.4")])
        self.assertEqual(("1.5", "jobs"), (ex.CONTRACT, portal.panels[-1].id))


if __name__ == "__main__":
    unittest.main()
