"""The `inicio` panel of the project portal (spec 2693), ported from bricksmith's
`tests/unit/portal/test_portal_home.py`: it keeps the contract, leads the navigation and is `ok`, and the single queue
the screen shows is the shell's merged inbox, heaviest state first and oldest first."""
import json
import pathlib
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import all_panels, inicio

SHELL = pathlib.Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell"
TOKEN, PORT = "t0ken", 4321
AUTH = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN}


class Alerts(pm.Panel):
    id, title, section, order = "alerts", "Alertas", "work", 10

    def inbox(self, ctx):
        return [pm.InboxItem("alerts", "old", "Velho", "attention", since="2026-01-01"),
                pm.InboxItem("alerts", "hot", "Quente", "critical")]


class Runs(pm.Panel):
    id, title, section, order = "runs", "Rodadas", "work", 20

    def inbox(self, ctx):
        return [pm.InboxItem("runs", "new", "Novo", "attention", since="2026-02-01",
                             action={"label": "Aprovar", "write": "approve", "body": {"spec": "1"}})]


class Contract(unittest.TestCase):
    def test_the_panel_keeps_the_contract_and_leads_the_navigation(self):
        self.assertIsNone(pm.check(inicio.PANEL))
        self.assertEqual((inicio.PANEL.id, inicio.PANEL.section, inicio.PANEL.order, inicio.PANEL.screen),
                         ("inicio", "overview", 0, True))
        self.assertEqual(all_panels()[0].id, "inicio")

    def test_it_is_ok_with_nothing_waiting_and_adds_no_read_or_write(self):
        summary = inicio.PANEL.summary(pm.PortalContext("/tmp", "p"))
        self.assertEqual((summary.state, summary.waiting), ("ok", 0))
        self.assertEqual((inicio.PANEL.reads(), inicio.PANEL.writes()), ({}, {}))


class Queue(unittest.TestCase):
    def shell(self, panels):
        portal = srv.Portal("/tmp", TOKEN, port=PORT, panels=panels)
        status, _, body = portal.handle("GET", "/api/shell", AUTH)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_the_queue_is_sorted_by_severity_then_age(self):
        shell = self.shell([inicio.PANEL, Alerts(), Runs()])
        self.assertEqual([i["id"] for i in shell["inbox"]], ["hot", "old", "new"])

    def test_an_item_carries_the_write_of_its_owner_panel(self):
        shell = self.shell([inicio.PANEL, Runs()])
        self.assertEqual(shell["inbox"][0]["action"], {"label": "Aprovar", "write": "approve", "body": {"spec": "1"}})
        self.assertEqual([p["id"] for p in shell["panels"]], ["inicio", "runs"])


class Screen(unittest.TestCase):
    def setUp(self):
        self.text = (SHELL / "screens" / "inicio.js").read_text("utf-8")

    def test_it_reads_the_shell_and_posts_only_to_the_panel_that_owns_the_item(self):
        self.assertIn('"/api/shell"', self.text)
        self.assertIn("/api/panels/${encodeURIComponent(item.panel)}/${encodeURIComponent(action.write)}", self.text)
        self.assertIsNone(re.search(r'"/api/panels/[a-z0-9-]+', self.text))

    def test_a_spec_waiting_for_approval_leads_to_its_page(self):
        self.assertIn('item.kind === "approval" ? tr("Ler e aprovar")', self.text)
        self.assertNotIn('"approve"', self.text)

    def test_the_screen_is_served_from_its_own_path(self):
        portal = srv.Portal("/tmp", TOKEN, port=PORT, panels=[inicio.PANEL])
        status, headers, _ = portal.handle("GET", "/screens/inicio.js", {"Host": AUTH["Host"]})
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])


if __name__ == "__main__":
    unittest.main()
