"""What each filter offers, the same on the Board, the Portfólio and the Gantt, and a value it does not hold (spec 3326)."""
import json
import os
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal.panels import offers, portfolio, tarefas
from quenching.specs import store_loan
from test_portal_honest_read import Refusing
from test_portal_portfolio import CAPTURED, StoreCase
from test_specs_epics import archive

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
                    self.assertEqual((["Um"], ["Core", "web"], ["Ana", "Bia", "Sem responsável"], ["Marco"], ["ux"]),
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

    def concluded(self, fields="owner: caio\nteam: old\nworkItemType: chore\ntags: [legacy]", title="Feita"):
        self.backend.create_spec("plans", CAPTURED.format(title=title).replace("\n---", f"\n{fields}\n---", 1))
        ident = str(self.backend.list_specs("plans")[-1]["id"])
        archive(self.backend, int(ident))
        return ident

    def feed(self, *closed, refuse=()):
        """The loan with an activity feed that says `closed` were archived today, refusing the verbs of `refuse`."""
        events = [{"at": f"{tarefas.today()}T12:00:00Z", "spec": int(i), "kind": "archive"} for i in closed]

        class Feed(Refusing):
            def verb(self, root, argv, stdin=None):
                if argv[0] == "activity" and "activity" not in refuse:
                    return 0, {"count": len(events), "omitted": 0, "events": events}
                return super().verb(root, argv, stdin)
        loan = Feed(lambda argv: argv[0] in refuse)
        self.tasks, self.folio = tarefas.Tarefas(loan=loan), portfolio.Portfolio(loan=loan)

    VALUES = {"owner": "caio", "team": "old", "type": "chore", "tag": "legacy"}

    def test_the_gantt_offers_what_only_a_concluded_spec_has(self):
        self.concluded()
        for done in ("1", "0"):
            held = self.folio.gantt(self.ctx, {"done": done})["offers"]
            for name, value in self.VALUES.items():
                with self.subTest(done=done, filter=name):
                    self.assertIn(value, [o["id"] for o in held[name]])

    def test_the_board_offers_what_only_a_concluded_card_has_and_the_filter_applies(self):
        ident = self.concluded()
        self.feed(ident)
        self.assertEqual([ident], [c["id"] for c in self.tasks.board(self.ctx, {})["done"]])
        for name, value in self.VALUES.items():
            with self.subTest(filter=name):
                data = self.tasks.board(self.ctx, {name: value})
                self.assertIn(value, [o["id"] for o in data["offers"][name]])
                self.assertEqual((value, 0, []), (data["filters"][name], data["shown"], data["done"]))

    def test_a_read_that_brings_no_concluded_spec_does_not_offer_its_values(self):
        self.concluded()
        self.feed()     # none of them is a card of the Board
        reads = self.reads()
        for read in ("board", "portfolio"):
            for name, value in self.VALUES.items():
                with self.subTest(read=read, filter=name):
                    self.assertNotIn(value, [o["id"] for o in reads[read]["offers"][name]])

    def test_a_declared_person_with_no_spec_is_offered_and_the_filter_applies(self):
        for read, data in self.reads(owner="bia").items():
            with self.subTest(read=read):
                self.assertIn("bia", [o["id"] for o in data["offers"]["owner"]])
        self.assertEqual(0, self.tasks.board(self.ctx, {"owner": "bia"})["shown"])

    def epic_of(self, title, outcome=None):
        """An epic that lists the open Delta, archived with `outcome`."""
        self.backend.create_spec("plans", CAPTURED.format(title=title).replace("\n---", "\nlevel: epic\n---", 1)
                                 + f"\n## Tasks\n\n### 1. O\n\n- [ ] S1 Delta — spec: #{self.delta}\n")
        epic = str(self.backend.list_specs("plans")[-1]["id"])
        if outcome:
            archive(self.backend, int(epic), outcome)
        return epic

    def not_offered(self, epic):
        for read, data in self.reads(epic=epic).items():
            with self.subTest(read=read):
                self.assertNotIn(epic, [o["id"] for o in data["offers"]["epic"]])
        self.assertIn(self.delta, [c["id"] for col in self.tasks.board(self.ctx, {"epic": epic})["columns"]
                                   for c in col["cards"]])

    def test_a_concluded_epic_of_an_open_spec_is_not_offered(self):
        self.not_offered(self.epic_of("Pronto", "done"))

    def test_an_abandoned_epic_is_not_offered_beside_the_open_one(self):
        old, new = self.epic_of("Velho", "abandoned"), self.epic_of("Novo")
        self.not_offered(old)
        for read, data in self.reads().items():
            with self.subTest(read=read):
                self.assertIn({"id": new, "name": "Novo"}, data["offers"]["epic"])

    def test_the_gantt_offers_no_value_only_a_concluded_epic_has(self):
        self.concluded("level: epic\nowner: caio\nteam: old\ntags: [legacy]")
        held = self.folio.gantt(self.ctx, {"done": "1"})["offers"]
        for name in ("owner", "team", "tag"):
            with self.subTest(filter=name):
                self.assertNotIn(self.VALUES[name], [o["id"] for o in held[name]])

    def test_the_type_of_an_epic_is_offered_only_on_the_portfolio(self):
        self.backend.create_spec("plans", CAPTURED.format(title="Tipado").replace(
            "\n---", "\nlevel: epic\nworkItemType: epic\n---", 1))
        self.assertEqual({"board": False, "portfolio": True, "gantt": False}, {
            read: "epic" in [o["id"] for o in data["offers"]["type"]] for read, data in self.reads().items()})


if __name__ == "__main__":
    unittest.main()
