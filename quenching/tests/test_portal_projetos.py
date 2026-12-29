"""The Projeto screen's data and the project filter of the listing screens (spec 2790). Every count is checked for
parity with `cq specs projects <id>` and `cq specs milestones <id>`."""
import json
import os
import time
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_marcos as fixture
from quenching.portal import panel as pm
from quenching.specs import store_loan


class ProjectCase(fixture.MarcosCase):
    """The milestone fixture, with a project over the epic and a second one over the loose spec alone."""

    def setUp(self):
        super().setUp()
        projects = [{"id": "programa", "name": "Programa novo", "goal": "Entregar", "epics": [self.epic]},
                    {"id": "solto", "name": "Só a avulsa", "specs": [self.loose]}]
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**fixture.CONFIG["specs"], "projects": projects}}, handle)

    def read(self, ident="programa"):
        return self.panel.projeto(self.ctx, {"id": ident})["selected"]


class Screen(ProjectCase):
    def test_the_counts_are_the_ones_the_verbs_answer(self):
        data = self.read()
        self.assertEqual(data["totals"], self.cli("projects", "programa")["totals"])
        self.assertEqual([m["id"] for m in data["milestones"]], ["primeiro", "segundo"])
        for milestone in data["milestones"]:
            with self.subTest(milestone=milestone["id"]):
                verb = self.cli("milestones", milestone["id"])
                self.assertEqual(milestone["totals"], verb["totals"])
                self.assertEqual(sorted(s["id"] for s in milestone["specs"]),
                                 sorted(str(m["id"]) for m in verb["missing"] if str(m["id"]) != self.feature))
                self.assertEqual(milestone["outside"], 0)

    def test_a_store_with_no_date_lists_the_specs_of_each_milestone_and_draws_no_bar(self):
        data = self.read()
        listed = [s for m in data["milestones"] for s in m["specs"]] + data["loose"]
        self.assertTrue(listed)
        self.assertEqual({(s["start"], s["end"]) for s in listed}, {(None, None)})
        self.assertEqual({c["id"]: c["level"] for c in data["composites"]},
                         {self.epic: "epic", self.feature: "feature"})

    def test_a_dated_spec_carries_its_span_and_a_spec_of_no_milestone_stands_apart(self):
        self.cli("start", self.both, "2099-01-01")
        self.cli("end", self.both, "2099-01-05")
        row = next(s for m in self.read()["milestones"] for s in m["specs"] if s["id"] == self.both)
        self.assertEqual((row["start"], row["end"]), ("2099-01-01", "2099-01-05"))
        alone = self.read("solto")
        self.assertEqual(([m["id"] for m in alone["milestones"]], [s["id"] for s in alone["loose"]]),
                         ([], [self.loose]))

    def test_the_human_steps_of_the_project_stand_apart_from_its_specs(self):
        before = self.read()
        self.backend.read_refusal, self.backend.element_refusals = None, {}
        rows = [{"id": "regra", "name": "Definir a regra", "due": "2099-01-02", "specs": [self.both]},
                {"id": "inicio", "name": "Combinar o início", "projects": ["programa"],
                 "closed": {"outcome": "done", "by": "ana", "date": "2098-12-01", "result": "em janeiro"}},
                {"id": "alheia", "name": "De outra spec", "specs": [self.loose]}]
        self.backend.read_elements = lambda kind: (rows if kind == "step" else [], [])
        data = self.read()
        self.assertEqual([("regra", "open", "2099-01-02"), ("inicio", "done", "2098-12-01")],
                         [(s["id"], s["state"], s["day"]) for s in data["steps"]])
        self.assertEqual("em janeiro", data["steps"][1]["result"])
        self.assertEqual((before["totals"], before["loose"]), (data["totals"], data["loose"]))
        self.assertEqual({"regra", "inicio"}, {s["id"] for s in self.panel.gantt(
            self.ctx, {"project": "programa"})["steps"]})

    def test_the_first_active_project_opens_and_a_store_with_none_says_so(self):
        self.assertEqual(self.panel.projeto(self.ctx, {})["selected"]["id"], "programa")
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump(fixture.CONFIG, handle)
        data = self.panel.projeto(self.ctx, {})
        self.assertEqual((data["projects"], data["selected"]), ([], None))

    def test_an_unknown_project_or_a_flag_for_an_id_is_a_404(self):
        for ident in ("nada", "--add"):
            with self.subTest(ident=ident), self.assertRaises(pm.Refused) as caught:
                self.read(ident)
            self.assertEqual(caught.exception.status, 404)

    def test_the_read_stays_within_its_time(self):
        for n in range(30):
            self.add(fixture.spec(f"Mais {n}", "milestones: [primeiro]\n"))
        started = time.process_time()      # this process's CPU: another gate's load is not the read's
        self.read()
        self.assertLess(time.process_time() - started, 10.0)


class CaptureFields(ProjectCase):
    def test_the_read_offers_the_subjects_a_capture_in_the_project_asks(self):
        read = self.panel.projeto(self.ctx, {})
        board = self.tasks.board(self.ctx, {})
        self.assertEqual((read["subjects"], read["default_subject"]), (board["subjects"], board["default_subject"]))


class Effort(ProjectCase):
    def test_the_totals_of_a_project_are_the_ones_the_verb_answers_and_are_read_apart(self):
        got = self.panel.reads()["effort-project"](self.ctx, {"id": "programa"})
        self.assertEqual(got["effort"], self.cli("projects", "programa")["effort"])
        self.assertNotIn("effort", self.read())
        with self.assertRaises(pm.Refused) as caught:
            self.panel.reads()["effort-project"](self.ctx, {"id": "nenhum"})
        self.assertEqual(caught.exception.status, 404)


class Detail(ProjectCase):
    def test_the_finished_stories_of_a_project_are_answered_apart_from_what_is_missing(self):
        self.assertEqual([], self.read()["done"])
        store_loan.verb(self.root, ["section", self.both, "Outcome", "--write"], "x\n")
        self.assertTrue(self.cli("promote", self.both, "--to", "archive", "--outcome", "done", "--force")["ok"])
        data = self.read()
        self.assertEqual([self.both], [s["id"] for s in data["done"]])
        self.assertNotIn(self.both, [s["id"] for m in data["milestones"] for s in m["specs"]])


class Abandoned(ProjectCase):
    def test_a_project_keeps_the_stories_of_an_abandoned_feature_in_their_epic(self):
        store_loan.verb(self.root, ["section", self.feature, "Outcome", "--write"], "x\n")
        self.assertTrue(self.cli("promote", self.feature, "--to", "archive", "--outcome", "abandoned", "--force")["ok"])
        self.assertIn(self.story, {str(s["id"]) for s in self.cli("projects", "programa")["specs"]})
        items = self.panel.gantt(self.ctx, {"project": "programa"})["items"]
        self.assertEqual(items[self.story]["features"], [self.feature])
        self.assertEqual(items[self.feature]["state"], "dropped")

    def test_a_story_moved_to_a_feature_outside_the_project_does_not_come_back_to_the_epic(self):
        home = self.add(fixture.spec("Novo lar", tasks=f"\n## Tasks\n\n- [ ] S1 Historia — spec: #{self.story}\n"))
        store_loan.verb(self.root, ["section", self.feature, "Outcome", "--write"], "x\n")
        self.assertTrue(self.cli("promote", self.feature, "--to", "archive", "--outcome", "abandoned", "--force")["ok"])
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            project = {"id": "programa", "name": "P", "epics": [self.epic], "specs": [self.story]}
            json.dump({"specs": {**fixture.CONFIG["specs"], "projects": [project]}}, handle)
        items = self.panel.gantt(self.ctx, {"project": "programa"})["items"]
        self.assertNotIn(home, items)
        self.assertEqual(items[self.story]["features"], [home])


    def test_a_story_a_live_epic_lists_brings_back_no_abandoned_holder(self):
        other = self.add(fixture.spec("Outro programa", "level: epic\n",
                                      f"\n## Tasks\n\n- [ ] S1 Historia — spec: #{self.story}\n"))
        store_loan.verb(self.root, ["section", self.feature, "Outcome", "--write"], "x\n")
        self.assertTrue(self.cli("promote", self.feature, "--to", "archive", "--outcome", "abandoned", "--force")["ok"])
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            project = {"id": "programa", "name": "P", "epics": [other]}
            json.dump({"specs": {**fixture.CONFIG["specs"], "projects": [project]}}, handle)
        data = self.panel.gantt(self.ctx, {"project": "programa"})
        self.assertIn(self.story, data["items"])
        self.assertNotIn(self.feature, data["items"])
        self.assertNotIn(self.epic, [e["id"] for e in data["epics"]])


class Filter(ProjectCase):
    def test_every_listing_narrows_to_the_specs_of_the_project(self):
        scope = {str(s["id"]) for s in self.cli("projects", "solto")["specs"]}
        portfolio = self.panel.portfolio(self.ctx, {"project": "solto"})
        self.assertEqual({r["id"] for r in portfolio["rows"]}, scope)
        board = self.tasks.board(self.ctx, {"project": "solto"})
        self.assertEqual({c["id"] for col in board["columns"] for c in col["cards"]}, scope)
        gantt = self.panel.gantt(self.ctx, {"project": "solto"})
        self.assertEqual((set(gantt["items"]), gantt["milestones"], gantt["epics"]), (scope, [], []))
        whole = self.panel.portfolio(self.ctx, {"project": "programa"})
        self.assertEqual({r["id"]: r.get("context", False) for r in whole["rows"]},
                         {r: False for r in (self.epic, self.feature, self.story, self.both, self.base)})
        for data in (portfolio, board, gantt):
            self.assertEqual([p["id"] for p in data["offers"]["project"]], ["programa", "solto"])

    def test_projects_are_a_read_whose_answer_may_be_kept(self):
        self.assertIn("projects", store_loan._READS)


if __name__ == "__main__":
    unittest.main()
