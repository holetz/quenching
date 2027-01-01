"""A host that still asks to rank (`writes=("rank",)`, `specs.hostWrites`): the portal starts, offers no write and
keeps the store as it was. Real portal, real loan and a temporary bare remote."""

import contextlib
import io
import json
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_store_loan_write import SHARED, Hosted
from quenching.common import lent
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.specs import store_loan

ORIGIN = "https://portal.example.com"
#: Every write the portal has or had: each is refused or gone.
WRITES = ("tarefas/rank", "portfolio/rank", "portfolio/milestone-order", "tarefas/capture", "portfolio/epic-new",
          "portfolio/epic-team", "portfolio/owner", "portfolio/place",
          "tarefas/owner", "tarefas/due", "tarefas/milestone-unlink",
          "tarefas/approve", "tarefas/note", "tarefas/effort", "tarefas/milestone-link", "tarefas/child-new",
          "portfolio/milestone-new", "portfolio/milestone-date", "portfolio/milestone-owner",
          "portfolio/milestone-link", "okrs/objective",
          "revisao/message", "revisao/triage")


class AHostThatAsksToRank(Hosted):
    def setUp(self):
        super().setUp()
        loaned = mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"})
        loaned.start()
        self.addCleanup(loaned.stop)
        capture = contextlib.redirect_stderr(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        backend, refusal = store_loan.open_store(self.root)
        self.assertEqual({}, refusal)
        bruno = pm.Caller("b@example.com", person="bruno", writes={"rank"})
        self.portal = srv.Portal(self.root, store=backend, lender=store_loan, writes=("rank",), origin=ORIGIN,
                                 name="Portal", caller=lambda request: bruno)

    def test_it_starts_and_no_screen_offers_a_write(self):
        status, _, raw = self.portal.handle("GET", "/api/panels/tarefas/board", {})
        self.assertEqual(200, status, raw[:300])
        self.assertFalse(json.loads(raw)["writable"])

    def test_the_detail_of_a_spec_offers_no_write_either(self):
        _, _, raw = self.portal.handle("GET", "/api/panels/tarefas/board", {})
        ident = next(card for lane in json.loads(raw)["lanes"] for card in lane["cards"])
        status, _, raw = self.portal.handle("GET", f"/api/panels/tarefas/spec?id={ident}", {})
        self.assertEqual(200, status, raw[:300])
        read = json.loads(raw)
        self.assertEqual((False, False), (read["writable"], read["can_approve"]))

    def test_every_write_is_refused_or_gone_and_the_store_stays(self):
        headers = {"Content-Type": "application/json", "Origin": ORIGIN}
        for route in WRITES:
            with self.subTest(route=route):
                status, _, raw = self.portal.handle("POST", f"/api/panels/{route}", headers, b"{}")
                self.assertIn((status, json.loads(raw)["code"]), ((403, "sp-read-only"), (404, "sp-portal-not-found")))
        self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))


if __name__ == "__main__":
    unittest.main()
