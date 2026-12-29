"""What each filter offers, the same on the Board, the Portfólio and the Gantt, and a value it does not hold (spec 3326)."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal.panel import Refused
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
        found = offers.offered(lambda *_: {"projects": []}, self.ctx, [{"id": "1"}], {}, type("M", (), {"list": [], "whole": True}))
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

    #: A value of each filter that nobody has.
    MISSING = {"project": "p9", "team": "gone", "owner": "zeca", "type": "gone", "epic": "999999", "milestone": "m9", "tag": "gone"}
    PLAIN = [name for name in MISSING if name != "project"]     # a project in force is resolved, and refuses
    NOTICE = {"storeRead": {"code": "sp-store-read-refused", "refusal": "sp-git-fetch-failed", "message": "x"}}

    def said(self, change):
        """`store_loan.verb` with each answer passed through `change(argv, payload)`."""
        real = store_loan.verb

        def verb(root, argv, stdin=None):
            code, payload = real(root, argv, stdin)
            return change(argv, payload) or (code, payload)
        return mock.patch.object(store_loan, "verb", verb)

    def screens(self):
        return (("board", self.tasks.board), ("portfolio", self.folio.portfolio), ("gantt", self.folio.gantt))

    def kept(self):
        """On the three reads every missing value stays in force, and none turns into the whole list."""
        for name, read in self.screens():
            data = read(self.ctx, {})
            with self.subTest(read=name):
                self.assertIs(True, data["offers"].get("unread"))
                self.assertEqual({**self.MISSING, "project": ""}, offers.taken({**self.MISSING, "project": ""}, data["offers"]))
        for name in self.PLAIN:
            with self.subTest(board=name):
                data = self.tasks.board(self.ctx, {name: self.MISSING[name]})
                self.assertEqual((self.MISSING[name], 0), (data["filters"][name], data["shown"]))

    def project_refuses(self, *said, code="sp-element-unreadable", value="p9"):
        for name, read in self.screens():
            with self.subTest(read=name, project=value), self.assertRaises(Refused) as caught:
                read(self.ctx, {"project": value})
            self.assertEqual(code, caught.exception.code)
            for words in said:
                self.assertIn(words, caught.exception.message)

    def test_a_refused_fetch_keeps_every_filter_on_the_three_reads(self):
        with self.said(lambda argv, payload: (0, {**payload, **self.NOTICE}) if payload.get("ok") is not False else None):
            self.kept()
            self.project_refuses("não pôde ser lido", "pode existir")

    def test_each_read_of_the_lists_that_fails_alone_keeps_every_filter(self):
        """Each source by itself, in each way its verb says it was not read whole."""
        issue = {"code": "sp-element-unreadable", "id": "m7", "key": "milestones"}
        rows = lambda payload: [{**payload["specs"][0], "unreadable": "sp-git-read"}, *payload["specs"][1:]]  # noqa: E731
        ways = {"storeRead": lambda payload: self.NOTICE}
        only = [(argv, "storeRead", ways["storeRead"]) for argv in (*offers.READS, ("milestones",), ("milestones", "m1"))]
        only += [(("projects",), "unreadable", lambda payload: {"unreadable": ["p7"]}),
                 (("list", "--full"), "row", lambda payload: {"specs": rows(payload)}),
                 (("list", "--full", "--phase", "all"), "row", lambda payload: {"specs": rows(payload)}),
                 (("config",), "milestone", lambda payload: {"planIssues": [issue]}),
                 (("config",), "refused", lambda payload: {"planIssues": [{**issue, "code": "sp-store-read-refused"}]}),
                 (("config",), "directory", lambda payload: {"directoryIssues": [{"code": "sp-directory-malformed", "key": "people"}]}),
                 (("config",), "branch", lambda payload: {"configUnread": {"code": "sp-role-policy-unread"}}),
                 (("config",), "file", lambda payload: {"unparseable": "line 1"})]
        for source, way, change in only:
            with self.subTest(source=source, way=way), \
                    self.said(lambda argv, payload: (0, {**payload, **change(payload)}) if tuple(argv) == source else None):
                self.kept()

    def test_the_schedule_of_the_gantt_and_the_activity_of_the_board_count_too(self):
        with self.said(lambda argv, payload: (0, {**payload, **self.NOTICE}) if argv[0] == "schedule" else None):
            self.assertIs(True, self.folio.gantt(self.ctx, {})["offers"].get("unread"))
        for way in (self.NOTICE, {"skipped": 1}):
            said = {"count": 0, "omitted": 0, "events": [], **way}
            with self.subTest(way=way), self.said(lambda argv, payload: (0, said) if argv[0] == "activity" else None):
                data = self.tasks.board(self.ctx, {"owner": "caio"})
                self.assertEqual((True, "caio", 0), (data["offers"].get("unread"), data["filters"]["owner"], data["shown"]))

    def test_the_activity_of_the_board_that_is_refused_keeps_every_filter(self):
        self.feed(refuse=("activity",))
        for name in self.PLAIN:
            with self.subTest(filter=name):
                data = self.tasks.board(self.ctx, {name: self.MISSING[name]})
                self.assertEqual((True, self.MISSING[name], 0), (data["offers"].get("unread"), data["filters"][name], data["shown"]))

    def test_a_store_that_keeps_no_activity_was_read_whole(self):
        said = (2, {"ok": False, "code": "sp-activity-unsupported", "message": "x"})
        with self.said(lambda argv, payload: said if argv[0] == "activity" else None):
            data = self.tasks.board(self.ctx, {"owner": "zeca"})
        self.assertEqual((None, ""), (data["offers"].get("unread"), data["filters"]["owner"]))

    def test_the_other_reads_of_the_lists_refuse_the_whole_screen(self):
        for source in ("config", "milestones", "list"):
            self.feed(refuse=(source,))
            for name, read in self.screens():
                with self.subTest(source=source, read=name), self.assertRaises(Refused):
                    read(self.ctx, {"owner": "zeca"})

    def test_a_whole_read_says_nothing_of_it_and_a_value_nobody_has_is_not_in_force(self):
        self.feed()
        for name, read in self.screens():
            with self.subTest(read=name):
                held = read(self.ctx, {})["offers"]
                self.assertNotIn("unread", held)
                self.assertEqual(dict.fromkeys(self.MISSING, ""), offers.taken(self.MISSING, held))

    def test_a_refused_read_of_the_projects_refuses_a_project_and_keeps_the_others(self):
        whole = self.reads(team="web")
        self.feed(refuse=("projects",))
        for value in ("p1", "gone"):
            self.project_refuses(code="sp-git-read", value=value)
        self.kept()
        for read, data in self.reads(team="web").items():
            with self.subTest(read=read):
                self.assertEqual([], data["offers"]["project"])
                self.assertEqual(whole[read].get("shown"), data.get("shown"))

    def test_a_project_beside_one_that_could_not_be_read_may_exist_and_the_ones_read_still_filter(self):
        with self.said(lambda argv, payload: (0, {**payload, "unreadable": ["p9"]}) if argv == ["projects"] else None):
            for value in ("p9", "gone"):
                self.project_refuses("não pôde ser lido", value=value)
            for name, read in self.screens():
                with self.subTest(read=name):
                    self.assertEqual("p1", read(self.ctx, {"project": "p1"})["filters"]["project"])

    def test_an_epic_that_is_not_in_the_list_shows_what_the_index_says_it_lists(self):
        epic = self.epic_of("Pronto", "done")
        with self.said(lambda argv, payload: (0, {**payload, **self.NOTICE}) if argv == ["config"] else None):
            data = self.tasks.board(self.ctx, {"epic": epic})
        self.assertEqual((epic, True), (data["filters"]["epic"], data["partial"]))
        self.assertEqual([self.delta], [c["id"] for col in data["columns"] for c in col["cards"]])


if __name__ == "__main__":
    unittest.main()
