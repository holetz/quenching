"""The `entregas` panel (spec 3276): a delivery per milestone or epic, where a manager can act, what changed since a
day and the effect of a change of priority. It reads only, so the store stays at the same commit."""
import json
import os
import unittest
from datetime import date, timedelta

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as git_store
from quenching.common.config import find_repo_root
from quenching.common.dates import today
from quenching.portal import panel as pm
from quenching.portal.panels import all_panels, entregas, portfolio
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from test_portal_marcos import MarcosCase, spec


class Panel(unittest.TestCase):
    def test_it_keeps_the_contract_reads_only_and_sits_after_the_portfolio(self):
        panel = entregas.PANEL
        self.assertIsNone(pm.check(panel))
        self.assertEqual((panel.section, panel.screen, set(panel.writes())), ("work", True, set()))
        self.assertEqual(set(panel.reads()), {"entregas", "simulate"})
        ids = [p.id for p in all_panels()]
        self.assertEqual(ids.index("portfolio") + 1, ids.index("entregas"))


class Deliveries(MarcosCase):
    """The store of the Marcos screen, with enough history to forecast."""

    def setUp(self):
        super().setUp()
        day = date.fromisoformat(today())
        for n in range(12):
            self.backend.create_spec("archive", spec(
                f"Feita {n}", f"outcome: done\nreviewed: {{date: {day - timedelta(days=n)}}}\n"))
        self.deliveries = entregas.Entregas(loan=store_loan)

    def read(self, **query):
        return self.deliveries.entregas(self.ctx, query)

    def test_a_milestone_has_the_date_and_the_forecast_of_the_marcos_screen(self):
        rows = {r["id"]: r for r in self.read()["rows"]}
        cards = {m["id"]: m for m in self.panel.marcos(self.ctx, {})["milestones"]}
        self.assertEqual(set(rows), set(cards))
        for ident, card in cards.items():
            for key in ("due", "situation", "forecast", "impediments"):
                self.assertEqual(rows[ident][key], card[key], (ident, key))
            self.assertEqual((rows[ident]["done"], rows[ident]["total"]),
                             (card["totals"]["done"], card["totals"]["total"]))
        effort = self.cli("milestones", "primeiro")["effort"]
        self.assertEqual(rows["primeiro"]["effort"],
                         {"agent": effort["agent"]["ahead"], "human": effort["human"]["ahead"]})

    def test_no_row_carries_the_title_of_a_spec_inside_a_delivery(self):
        for by in ("milestone", "epic"):
            said = json.dumps(self.read(by=by)["rows"], ensure_ascii=False)
            for title in ("Historia", "Dupla", "Base", "Avulsa", "Recurso"):
                self.assertNotIn(title, said, by)

    def test_an_epic_with_part_of_its_work_outside_milestones_has_no_forecast_and_says_why(self):
        outside = self.add(spec("Fora"))
        self.add(spec("Sozinho", "level: epic\n", f"\n## Tasks\n\n- [ ] S1 Fora — spec: #{outside}\n"))
        rows = {r["name"]: r for r in self.read(by="epic")["rows"]}
        row = rows["Sozinho"]
        self.assertEqual((row["due"], row["forecast"]), (None, None))
        self.assertIn("não está em marco", row["forecast_off"])
        self.assertEqual(row["command"], '/quenching-specs po ponha o épico "Sozinho" em um marco')

    def test_an_epic_partly_outside_milestones_shows_no_date_of_the_part_inside(self):
        outside = self.add(spec("Fora"))
        self.add(spec("Meio", "level: epic\n", f"\n## Tasks\n\n- [ ] S1 Dupla — spec: #{self.both}\n"
                                              f"- [ ] S2 Fora — spec: #{outside}\n"))
        row = next(r for r in self.read(by="epic")["rows"] if r["name"] == "Meio")
        self.assertEqual((row["due"], row["forecast"]), (None, None))
        self.assertIn("parte do que falta", row["forecast_off"])

    def test_an_epic_in_milestones_takes_the_latest_date_and_forecast_of_those_that_hold_it(self):
        cards = {m["id"]: m for m in self.panel.marcos(self.ctx, {})["milestones"]}
        row = next(r for r in self.read(by="epic")["rows"] if r["name"] == "Programa")
        self.assertEqual((row["id"], row["total"], row["done"]), (self.epic, 2, 0))
        self.assertEqual(row["due"], cards["primeiro"]["due"])
        self.assertEqual(row["forecast"]["date"], cards["primeiro"]["forecast"]["date"])

    def test_a_simulation_shows_each_milestone_before_and_after_and_asks_the_po(self):
        answer = self.deliveries.simulate(self.ctx, {"milestone": "segundo", "ahead": "1", "add": "3"})
        said = self.cli("forecast", "--what-if", "order=segundo", "--what-if", "add:segundo=3", "--seed", "1")
        worse = {r["id"]: r["worse"] for r in said["forecast"]["milestones"]}
        self.assertTrue(answer["ok"])
        self.assertEqual({r["id"]: r["worse"] for r in answer["rows"]}, worse)
        before = self.panel.marcos(self.ctx, {})["milestones"]
        for row in answer["rows"]:
            card = next(m for m in before if m["id"] == row["id"])
            if card["forecast"]:
                self.assertEqual(row["before"]["date"], card["forecast"]["date"])
        self.assertEqual(answer["command"], '/quenching-specs po passe o marco "Segunda data" à frente na fila; '
                                            'acrescente 3 specs ao marco "Segunda data"')

    def test_a_simulation_that_asks_nothing_or_names_no_milestone_refuses(self):
        for query, status in (({"milestone": "segundo"}, 422), ({"milestone": "nenhum", "ahead": "1"}, 404),
                              ({"milestone": "segundo", "add": "1001"}, 422), ({"milestone": "--x", "ahead": "1"}, 422),
                              ({"milestone": "segundo", "add": "²"}, 422)):
            with self.subTest(query=query), self.assertRaises(pm.Refused) as caught:
                self.deliveries.simulate(self.ctx, query)
            self.assertEqual(caught.exception.status, status)

    def test_a_bad_choice_or_date_refuses(self):
        for query in ({"by": "spec"}, {"since": "ontem"}, {"since": "2026-13-01"}, {"since": "20260101"}):
            with self.subTest(query=query), self.assertRaises(pm.Refused) as caught:
                self.read(**query)
            self.assertEqual(caught.exception.status, 422)


class OverTheStore(git_store.GitStoreFixture):
    """Steps, milestone history and the store's commit, which only the git store has."""

    def setUp(self):
        super().setUp()
        self.root = find_repo_root(os.path.realpath(self.clone("a")))
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "git"}, handle)
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.ctx = pm.PortalContext(self.root, "p")
        self.panel = entregas.Entregas(loan=store_loan)
        self.cli("milestone-set", "a", "--name=Primeiro", "--due=2099-01-10")
        self.cli("milestone-set", "b", "--name=Segundo", "--due=2099-02-10")
        self.cli("new", "historia", "--title", "Historia")
        self.story = str(self.cli("list", "--full")["specs"][-1]["id"])
        self.cli("milestone", self.story, "--add", "a")
        self.cli("milestone", self.story, "--add", "b")
        self.cli("step-set", "acesso", "--name=Liberar o acesso", "--depends-on=Infra", f"--add={self.story}")

    def cli(self, *argv):
        code, payload = store_loan.verb(self.root, list(argv))
        self.assertEqual(code, 0, payload)
        return payload

    def test_an_impediment_of_two_milestones_is_on_both_rows_and_once_on_top(self):
        data = self.panel.entregas(self.ctx, {})
        rows = {r["id"]: r for r in data["rows"]}
        for ident in ("a", "b"):
            self.assertEqual((rows[ident]["impediments"], rows[ident]["depends_on"]), (1, ["Infra"]))
        (waiting,) = data["waiting"]
        self.assertEqual((waiting["depends_on"], waiting["opened"]), ("Infra", today()))
        self.assertEqual([d["id"] for d in waiting["deliveries"]], ["a", "b"])

    def test_what_changed_lists_moved_dates_and_impediments_since_the_day(self):
        self.cli("milestone-set", "a", "--due=2099-03-10", "--why=Cliente adiou")
        found = self.panel.entregas(self.ctx, {"since": today()})["changes"]
        # declaring a milestone with a date is no date that moved
        self.assertEqual([(r["from"], r["to"], r["why"]) for r in found["moved"]],
                         [("2099-01-10", "2099-03-10", "Cliente adiou")])
        self.assertEqual([r["name"] for r in found["opened"]], ["Liberar o acesso"])
        self.cli("step-set", "acesso", "--done=Acesso liberado", "--by=human-in-context")
        self.cli("milestone-set", "b", f"--delivered={today()}")
        found = self.panel.entregas(self.ctx, {"since": today()})["changes"]
        self.assertEqual([r["name"] for r in found["closed"]], ["Liberar o acesso"])
        self.assertEqual([r["id"] for r in found["delivered"]], ["b"])
        later = self.panel.entregas(self.ctx, {"since": "2099-01-01"})["changes"]
        self.assertEqual(later, {"moved": [], "delivered": [], "opened": [], "closed": []})

    def test_reading_and_simulating_leave_the_store_at_the_same_commit(self):
        tip = self.remote_tip()
        for query in ({}, {"by": "epic"}, {"since": "2026-01-01"}):
            self.panel.entregas(self.ctx, query)
        self.panel.simulate(self.ctx, {"milestone": "b", "ahead": "1", "add": "2"})
        self.assertEqual(self.remote_tip(), tip)


if __name__ == "__main__":
    unittest.main()
