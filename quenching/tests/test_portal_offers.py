"""What each filter offers, the same on the Board, the Portfólio and the Gantt, and a value it does not hold (spec 3326)."""
import json
import os
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal.panels import offers, portfolio, tarefas
from quenching.specs import store_loan
from test_portal_portfolio import CAPTURED, StoreCase

CONFIG = {"people": [{"id": "ana", "name": "Ana"}, {"id": "bia", "name": "Bia"}],
          "teams": [{"id": "core", "name": "Core"}], "projects": [{"id": "p1", "name": "Um", "epics": []}],
          "workItemTypes": {"bug": {"name": "Defeito", "description": "Broken."}},
          "milestones": [{"id": "m1", "name": "Marco", "due": "2099-01-01"}]}


class Offers(StoreCase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": CONFIG}, handle)
        self.backend.create_spec("plans", CAPTURED.format(title="Delta").replace(
            "\n---", "\nowner: ana\nteam: web\ntags: [ux]\nworkItemType: spike\n---", 1))
        self.delta = str(self.backend.list_specs("plans")[-1]["id"])
        self.tasks, self.folio = tarefas.Tarefas(loan=store_loan), portfolio.Portfolio(loan=store_loan)

    def reads(self, **query):
        return {"board": self.tasks.board(self.ctx, query), "portfolio": self.folio.portfolio(self.ctx, query),
                # the screen asks this read for the project alone and chooses the lines itself
                "gantt": self.folio.gantt(self.ctx, {k: v for k, v in query.items() if k == "project"})}

    def test_the_lists_come_from_every_open_spec_and_the_directory_whatever_the_filters(self):
        for query in ({}, {"team": "core", "owner": "ana"}, {"project": "p1"}):
            for name, data in self.reads(**query).items():
                with self.subTest(read=name, query=query):
                    held = {k: [o["name"] for o in v] for k, v in data["offers"].items()}
                    self.assertEqual((["Um"], ["Core", "web"], ["Ana", "Sem responsável"], ["Marco"], ["ux"]),
                                     tuple(held[k] for k in ("project", "team", "owner", "milestone", "tag")))
                    self.assertLessEqual({"Defeito", "Investigação"}, set(held["type"]))
                    self.assertEqual(self.epic, data["offers"]["epic"][0]["id"])

    def test_a_value_nobody_offers_filters_nothing_and_refuses_nothing(self):
        whole = self.reads()
        for name in ("project", "team", "owner", "type", "epic", "milestone", "tag"):
            for value in ("gone", "--clear", "../x", "999999"):
                for read, data in self.reads(**{name: value}).items():
                    with self.subTest(read=read, filter=name, value=value):
                        self.assertEqual({**whole[read], "filters": None}, {**data, "filters": None})

    def test_a_row_and_a_line_carry_the_ids_the_filters_compare(self):
        for rows in ({r["id"]: r for r in self.folio.portfolio(self.ctx, {})["rows"]}, self.folio.gantt(self.ctx, {})["items"]):
            found = {k: rows[self.delta][k] for k in ("person_id", "team_id", "type_id", "in_epics", "milestones", "tags")}
            self.assertEqual({"person_id": "ana", "team_id": "web", "type_id": "spike", "in_epics": [], "milestones": [],
                              "tags": ["ux"]}, found)
            self.assertEqual([self.epic], rows[self.alfa]["in_epics"])

    def test_nobody_is_offered_only_beside_a_name(self):
        found = offers.offered(lambda *_: {"projects": []}, self.ctx, [{"id": "1"}], {}, type("M", (), {"list": []}))
        self.assertEqual([], found["owner"])

    def test_an_epic_holds_a_spec_itself_or_through_a_feature(self):
        composites = {"1": [{"epic": "9", "level": "feature"}, {"epic": "5", "level": "release"}],
                      "9": [{"epic": "7", "level": "epic"}], "2": [{"epic": "8", "level": "epic"}]}
        self.assertEqual((["7"], ["7"], ["8"], []),
                         tuple(offers.epics_of(i, composites, {}) for i in ("1", "9", "2", "5")))


if __name__ == "__main__":
    unittest.main()
