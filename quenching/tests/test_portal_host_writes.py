"""A host over a git store opens no write: one that still asks to rank (`writes=("rank",)`, `specs.hostWrites`) starts,
offers none and keeps the store as it was, and one that names a write does not start. Real portal, real loan and a
temporary bare remote."""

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
from quenching.portal.extension import HostRefused
from quenching.specs import roles, store_loan

ORIGIN = "https://portal.example.com"
#: The writes the portal had: each is gone. The ones it has come from the panels.
GONE = ("tarefas/rank", "portfolio/rank", "portfolio/milestone-order", "portfolio/epic-new")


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

    def test_a_host_that_opens_a_write_does_not_start_and_is_told_why(self):
        for name in roles.ACTIONS:
            with self.subTest(write=name), self.assertRaises(HostRefused) as refused:
                srv.Portal(self.root, store=self.portal.store, lender=store_loan, writes=(name,), origin=ORIGIN,
                           caller=lambda request: None)
            self.assertEqual("sp-portal-writes-store", refused.exception.code)
            self.assertIn(name, refused.exception.message)
            self.assertIn("Postgres", refused.exception.remedy)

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
        writes = [f"{panel.id}/{name}" for panel in self.portal.panels for name in panel.writes()]
        self.assertGreater(len(writes), 25)
        for route in (*writes, *GONE):
            with self.subTest(route=route):
                status, _, raw = self.portal.handle("POST", f"/api/panels/{route}", headers, b"{}")
                self.assertIn((status, json.loads(raw)["code"]), ((403, "sp-read-only"), (404, "sp-portal-not-found")))
        self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))


if __name__ == "__main__":
    unittest.main()
