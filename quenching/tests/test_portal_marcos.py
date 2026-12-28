"""The Marcos screen's data and the milestones the other listing screens show (spec 2760). Every count is checked
for parity with `cq specs milestones <id>`, the one computation of a milestone's scope."""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as git_store
from quenching.common.config import find_repo_root
from quenching.common.dates import today
from quenching.portal import panel as pm
from quenching.portal.panels import marcos, portfolio, tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import elements, store_loan
from quenching.specs.backends import git as git_backend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.cli import main
from quenching.specs.schema import canonical_headings
from test_specs_epics import archive

CONFIG = {"specs": {"milestones": [
    {"id": "primeiro", "name": "Primeira data", "due": "2099-01-10", "doneWhen": ["Uma coisa", "[x] Outra"]},
    {"id": "segundo", "name": "Segunda data", "due": "2099-02-20"},
    {"id": "vazio", "name": "Sem specs", "due": "2099-03-01"}]}}


def spec(title, extra="", tasks=""):
    return f"---\ntitle: {title}\ndate: 2026-01-01\n{extra}---\n\n## Problem\n\nx\n{tasks}"


def in_another_day(case):
    """Put the process, for the rest of `case`, in a zone whose day is not the UTC day."""
    if not hasattr(time, "tzset"):
        case.skipTest("the zone of a running process cannot be changed here")
    zone = "Etc/GMT-14" if datetime.now(timezone.utc).hour >= 12 else "Etc/GMT+12"
    case.addCleanup(time.tzset)
    patched = mock.patch.dict(os.environ, {"TZ": zone})
    patched.start()
    case.addCleanup(patched.stop)
    time.tzset()
    case.assertNotEqual(date.today(), datetime.now(timezone.utc).date())


def epics(data):
    """The epic rows of one `portfolio` answer."""
    return [r for r in data["rows"] if r["level"] == "epic"]


def outside(data):
    """The rows of one `portfolio` answer at the root that are no epic."""
    return [r for r in data["rows"] if r["parent"] is None and r["level"] != "epic"]


class MarcosCase(unittest.TestCase):
    """A feature with one story, a story that serves both milestones, one that the first needs and a loose one."""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-marcos-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump(CONFIG, handle)
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.base = self.add(spec("Base"))
        self.story = self.add(spec("Historia", f"dependsOn: [{self.base}]\n"))
        self.both = self.add(spec("Dupla", "milestones: [primeiro, segundo]\nworkItemType: defect\n"))
        self.loose = self.add(spec("Avulsa"))
        self.feature = self.add(spec("Recurso", "milestones: [primeiro]\n",
                                     f"\n## Tasks\n\n- [ ] S1 Historia — spec: #{self.story}\n"))
        self.epic = self.add(spec("Programa", "level: epic\n",
                                  f"\n## Tasks\n\n- [ ] S1 Recurso — spec: #{self.feature}\n"
                                  f"- [ ] S2 Dupla — spec: #{self.both}\n"))
        self.ctx = pm.PortalContext(self.root, "p")
        self.panel = portfolio.Portfolio(loan=store_loan)
        self.tasks = tarefas.Tarefas(loan=store_loan)

    def add(self, text):
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", self.root, *argv, "--json"])
        return json.loads(out.getvalue())


class Screen(MarcosCase):
    def test_the_counts_are_the_ones_the_verb_answers_in_every_screen(self):
        data = self.panel.marcos(self.ctx, {"id": "primeiro"})
        cards = {m["id"]: m for m in data["milestones"]}
        for ident in ("primeiro", "segundo"):
            self.assertEqual(cards[ident]["totals"], self.cli("milestones", ident)["totals"])
        gantt = {m["id"]: m for m in self.panel.gantt(self.ctx, {})["milestones"]}
        self.assertEqual(gantt["primeiro"]["totals"], cards["primeiro"]["totals"])
        board = self.tasks.board(self.ctx, {"milestone": "primeiro"})
        ids = {c["id"] for col in board["columns"] for c in col["cards"]}
        missing = {str(m["id"]) for m in self.cli("milestones", "primeiro")["missing"]}
        self.assertEqual(ids - {self.feature}, missing)

    def test_the_selected_milestone_says_why_each_story_is_there_and_what_it_shares(self):
        selected = self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"]
        rows = {r["id"]: r for r in selected["rows"]}
        self.assertEqual(set(rows), {self.story, self.both, self.base})
        self.assertEqual(rows[self.story]["why"], "Pela feature")
        self.assertEqual(rows[self.both]["why"], "Ligada direto")
        self.assertEqual(rows[self.base]["why"], f"Dependência: {self.story} precisa dela")
        self.assertEqual([m["id"] for m in rows[self.both]["also"]], ["segundo"])
        self.assertEqual([(s["spec"], s["holds"]) for s in selected["shared"]],
                         [(self.both, "Vale o prazo deste marco, que vem antes.")])
        self.assertEqual(selected["done_when"], [{"text": "Uma coisa", "done": False},
                                                 {"text": "Outra", "done": True}])
        self.assertIn("Feature · Recurso", rows[self.story]["place"])
        self.assertEqual(selected["epics"], 1)

    def test_a_story_of_two_milestones_is_in_both_and_names_the_other(self):
        selected = self.panel.marcos(self.ctx, {"id": "segundo"})["selected"]
        (row,) = selected["rows"]
        self.assertEqual((row["id"], [m["id"] for m in row["also"]]), (self.both, ["primeiro"]))
        self.assertEqual(selected["shared"][0]["holds"], "Vale o prazo do outro, que vem antes.")

    def test_a_store_with_no_history_states_no_forecast_and_no_on_time(self):
        selected = self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"]
        self.assertIsNone(selected["forecast"])
        self.assertIsNone(selected["situation"])
        self.assertIsNone(self.panel.marcos(self.ctx, {"id": "vazio"})["selected"]["situation"])

    def test_the_rows_come_by_date_the_undated_last_with_owner_and_projects(self):
        config = {"specs": {"people": [{"id": "ana", "name": "Ana"}], "milestones": [
            {"id": "sem-data", "name": "Sem data"}, {"id": "depois", "name": "Depois", "due": "2099-05-01"},
            {"id": "antes", "name": "Antes", "due": "2099-01-01", "owner": "ana"}]}}
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump(config, handle)
        projects = [{"id": "p1", "name": "Um", "milestones": ["antes"]}]
        real = self.panel._verb
        with mock.patch.object(self.panel, "_verb", lambda ctx, *argv: {"projects": projects}
                               if argv == ("projects",) else real(ctx, *argv)):
            data = self.panel.marcos(self.ctx, {})
        rows = data["milestones"]
        self.assertEqual([m["id"] for m in rows], ["antes", "depois", "sem-data"])
        self.assertEqual((rows[0]["owner"], rows[0]["projects"]), ("Ana", [{"id": "p1", "name": "Um"}]))
        self.assertEqual((rows[1]["owner"], rows[1]["projects"]), (None, []))
        self.assertIsNone(data["selected"])

    def test_each_row_carries_the_ids_of_its_epic_and_feature(self):
        rows = {r["id"]: r for r in self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"]["rows"]}
        self.assertEqual((rows[self.story]["epic_id"], rows[self.story]["feature_id"]), (self.epic, self.feature))
        self.assertEqual((rows[self.both]["epic_id"], rows[self.both]["feature_id"]), (self.epic, None))
        self.assertEqual((rows[self.base]["epic_id"], rows[self.base]["feature_id"]), (None, None))

    def test_an_unknown_milestone_is_a_404(self):
        with self.assertRaises(pm.Refused) as caught:
            self.panel.marcos(self.ctx, {"id": "nada"})
        self.assertEqual(caught.exception.status, 404)

    def test_the_situation_word_follows_the_totals_the_date_and_the_forecast(self):
        totals = {"total": 2, "done": 0, "remaining": 2, "blocked": 0}
        self.assertEqual(marcos.situation({"due": "2000-01-01"}, totals, None), "late")
        self.assertEqual(marcos.situation({"due": "2099-01-01"}, {**totals, "blocked": 1}, None), "risk")
        self.assertEqual(marcos.situation({"due": "2099-01-01"}, totals, {"risk": "on-track"}), "on-time")
        self.assertEqual(marcos.situation({}, {**totals, "remaining": 0}, None), "delivered")


class LocalDay(MarcosCase):
    def test_the_screen_and_the_situation_take_the_local_day_of_the_machine(self):
        in_another_day(self)
        today = date.today()
        self.assertEqual(self.panel.marcos(self.ctx, {"id": "primeiro"})["today"], today.isoformat())
        totals = {"total": 2, "done": 0, "remaining": 2, "blocked": 0}
        self.assertIsNone(marcos.situation({"due": today.isoformat()}, totals, None))
        self.assertEqual(marcos.situation({"due": (today - timedelta(days=1)).isoformat()}, totals, None), "late")

    def test_the_screen_and_the_verbs_agree_about_today(self):
        in_another_day(self)
        today, yesterday = date.today().isoformat(), (date.today() - timedelta(days=1)).isoformat()
        config = {"specs": {"milestones": [{"id": "primeiro", "due": yesterday},
                                           {"id": "segundo", "due": today}]}}
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump(config, handle)
        screen = self.panel.marcos(self.ctx, {"id": "primeiro"})
        cards = {m["id"]: m for m in screen["milestones"]}
        listed = {m["id"]: m for m in self.cli("milestones")["milestones"]}
        self.assertEqual((listed["primeiro"]["state"], listed["segundo"]["state"]), ("past", "open"))
        self.assertEqual(cards["primeiro"]["situation"]["key"], "late")
        self.assertNotEqual((cards["segundo"]["situation"] or {}).get("key"), "late")
        forecast = self.cli("forecast", "--milestone", "primeiro", "--seed", "1")
        ranked = self.cli("rank")
        self.assertEqual({screen["today"], forecast["day"], ranked["day"]}, {today})
        states = {r["id"]: (r["service"]["dueState"], r["service"]["daysToDue"]) for r in ranked["specs"]}
        self.assertEqual(states[int(self.both)], ("late", -1))


class Effort(MarcosCase):
    def test_the_totals_of_a_milestone_are_the_ones_the_verb_answers_and_are_read_apart(self):
        got = self.panel.reads()["effort-milestone"](self.ctx, {"id": "primeiro"})
        self.assertEqual(got["effort"], self.cli("milestones", "primeiro")["effort"])
        self.assertIsNone(got["effort"]["agent"]["minutes"])
        self.assertNotIn("effort", self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"])
        with self.assertRaises(pm.Refused) as caught:
            self.panel.reads()["effort-milestone"](self.ctx, {"id": "nenhum"})
        self.assertEqual(caught.exception.status, 404)


class Seals(MarcosCase):
    def test_the_portfolio_shows_the_next_milestone_and_the_level_of_what_is_outside_epics(self):
        data = self.panel.portfolio(self.ctx, {})
        (row,) = epics(data)
        self.assertEqual((row["next_milestone"]["id"], row["next_milestone"]["more"]), ("primeiro", 1))
        self.assertEqual(row["size"], {"features": 1, "stories": 2, "releases": 0})
        # The waves the row opens count what the row counts: the feature stands for its stories.
        self.assertEqual(sum(w["total"] for w in row["waves"]), sum(row["segments"].values()))
        self.assertEqual(sum(row["segments"].values()), 2)
        loose = {s["id"]: s for s in outside(data)}
        self.assertEqual(set(loose), {self.base, self.loose})
        self.assertEqual(loose[self.loose]["level"], "story")

    def test_the_epic_opens_its_features_and_keeps_the_stories_with_none_apart(self):
        data = self.tasks.epic(self.ctx, {"id": self.epic})
        (feature,) = data["features"]
        self.assertEqual([s["spec"] for s in feature["stories"]], [self.story])
        self.assertEqual([s["spec"] for s in data["loose_stories"]], [self.both])
        self.assertEqual([m["id"] for m in data["loose_stories"][0]["milestones"]], ["primeiro", "segundo"])

    def test_the_spec_view_names_the_milestone_its_due_comes_from(self):
        data = self.tasks.spec(self.ctx, {"id": self.story})
        self.assertEqual((data["due"], data["due_via"]), ("2099-01-10", "milestone"))
        self.assertEqual([(m["id"], m["why"]) for m in data["milestones"]], [("primeiro", "Pela feature")])
        self.assertEqual(data["epic"]["id"], self.epic)  # through the feature

    def test_the_spec_view_counts_each_task_commit_once(self):
        done = self.add(spec("Feita", "", "\n## Tasks\n\n### 1. A\n\n- [x] 1.1 um\n  - files: a\n  commit: abc1234\n"
                                            "- [x] 1.2 dois\n  - files: b\n  commit: abc1234\n"))
        self.assertEqual(self.tasks.spec(self.ctx, {"id": done})["commits"], 1)
        self.assertEqual(self.tasks.spec(self.ctx, {"id": self.loose})["commits"], 0)

    def test_a_story_with_no_feature_and_no_epic_is_on_every_listing(self):
        board = {c["id"] for col in self.tasks.board(self.ctx, {})["columns"] for c in col["cards"]}
        self.assertIn(self.loose, board)
        self.assertIn(self.loose, {s["id"] for s in outside(self.panel.portfolio(self.ctx, {}))})
        self.assertIn(self.loose, self.panel.gantt(self.ctx, {})["items"])


class NestedRows(MarcosCase):
    """One list of epics, features and stories, each under one parent (spec 3264)."""

    def rows(self):
        return {r["id"]: r for r in self.panel.portfolio(self.ctx, {})["rows"]}

    def test_every_open_spec_is_a_row_once_under_its_parent(self):
        data = self.panel.portfolio(self.ctx, {})
        self.assertEqual(sorted(r["id"] for r in data["rows"]),
                         sorted([self.base, self.story, self.both, self.loose, self.feature, self.epic]))
        rows = {r["id"]: r for r in data["rows"]}
        self.assertEqual({i: (r["level"], r["parent"]) for i, r in rows.items()},
                         {self.epic: ("epic", None), self.feature: ("feature", self.epic),
                          self.story: ("story", self.feature), self.both: ("story", self.epic),
                          self.base: ("story", None), self.loose: ("story", None)})
        seen = [r["id"] for r in data["rows"]]
        for spec_id, row in rows.items():
            if row["parent"]:
                self.assertLess(seen.index(row["parent"]), seen.index(spec_id))

    def test_a_feature_counts_its_stories_and_a_story_its_tasks_and_owner(self):
        self.cli("owner", self.story, "someone")
        rows = self.rows()
        self.assertEqual(sum(rows[self.feature]["segments"].values()), 1)
        self.assertEqual(rows[self.story]["tasks"], {"done": 0, "total": 0})
        self.assertEqual(rows[self.story]["owner"], str(self.cli("owner", self.story).get("owner") or ""))
        self.assertEqual(rows[self.story]["milestones"], ["primeiro"])
        self.assertEqual(rows[self.both]["milestones"], ["primeiro", "segundo"])

    def test_a_story_in_two_features_is_one_row_that_names_the_other(self):
        other = self.add(spec("Outro", tasks=f"\n## Tasks\n\n- [ ] S1 Historia — spec: #{self.story}\n"))
        row = self.rows()[self.story]
        self.assertEqual(sorted([row["parent"], *(a["id"] for a in row["also"])]), sorted([self.feature, other]))

    def test_a_release_is_no_parent(self):
        release = self.add(spec("Release 2026-12-01 #1", tasks=f"\n## Tasks\n\n- [ ] S1 Base — spec: #{self.base}\n"))
        rows = self.rows()
        self.assertEqual((rows[release]["level"], rows[self.base]["parent"]), ("release", None))


class Ids(unittest.TestCase):
    def test_the_portal_accepts_every_milestone_id_the_cli_accepts(self):
        for ident in ("Q3-2026", "a" * 61, "V1.0_x"):
            with self.subTest(ident):
                self.assertEqual(ident, marcos.milestone_id(ident))
        for ident in ("-x", "a b", "a" * 116, ""):
            with self.subTest(ident), self.assertRaises(pm.Refused):
                marcos.milestone_id(ident)


class EpicScreen(MarcosCase):
    def test_the_epic_names_its_teams_and_each_feature_its_criteria_and_dependencies(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**CONFIG["specs"], "teams": [{"id": "forja", "name": "Time Forja"}]}}, handle)
        self.cli("team", self.both, "forja")
        store_loan.verb(self.root, ["section", self.feature, "Validation", "--write"], "- [x] Pronta\n- Falta\n")
        self.cli("depends", "--spec", self.feature, "--add", self.loose)
        data = self.tasks.epic(self.ctx, {"id": self.epic})
        self.assertEqual([(t["name"], t["total"], t["done"]) for t in data["teams"]], [("Time Forja", 1, 0)])
        (feature,) = data["features"]
        self.assertEqual([d["id"] for d in feature["depends_on"]], sorted([self.base, self.loose]))  # its story needs base
        self.assertEqual(feature["criteria"], [{"done": True, "text": "Pronta"}, {"done": False, "text": "Falta"}])

    def test_the_new_story_and_the_new_feature_are_listed_by_their_parent(self):
        story = self.tasks.child_new(self.ctx, {"parent": self.feature, "title": "Mais uma", "problem": "x"})["spec"]
        feature = self.tasks.child_new(self.ctx, {"parent": self.epic, "kind": "feature", "title": "Outro recurso",
                                                  "story": "A primeira", "problem": "x"})["spec"]
        data = self.tasks.epic(self.ctx, {"id": self.epic})
        features = {f["spec"]: [s["spec"] for s in f["stories"]] for f in data["features"]}
        self.assertIn(story, features[self.feature])
        self.assertEqual(len(features[feature]), 1)


class PartialWrites(MarcosCase):
    def specs(self):
        return {str(s["id"]) for s in self.cli("list")["specs"]}

    def test_a_problem_that_would_open_a_section_refuses_before_any_spec(self):
        before = self.specs()
        for body in ({"parent": self.epic, "title": "Uma", "problem": "## Outra"},
                     {"parent": self.epic, "kind": "feature", "title": "Uma", "story": "Duas", "problem": "## Outra"}):
            with self.assertRaises(pm.Refused):
                self.tasks.child_new(self.ctx, body)
        self.assertEqual(self.specs(), before)

    def test_a_failure_after_the_first_write_says_what_was_recorded(self):
        class NoLink:
            def __getattr__(self, name):
                return getattr(store_loan, name)

            def verb(self, root, argv, stdin=None):
                if argv[0] == "link":
                    return 2, {"ok": False, "code": "sp-x", "message": "recusado"}
                return store_loan.verb(root, argv, stdin)

        before = self.specs()
        with self.assertRaises(pm.Refused) as caught:
            tarefas.Tarefas(loan=NoLink()).child_new(self.ctx, {"parent": self.epic, "title": "Uma", "problem": "x"})
        (made,) = self.specs() - before
        self.assertIn(f"já gravado: a #{made}", caught.exception.message)

    def test_a_team_change_checks_every_choice_before_the_first_write(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**CONFIG["specs"], "teams": [{"id": "forja", "name": "Time Forja"}]}}, handle)
        with self.assertRaises(pm.Refused):
            self.panel.epic_team(self.ctx, {"specs": [self.epic, "9999"], "team": "forja",
                                            "shown": {self.epic: "", "9999": ""}})
        self.assertIsNone(self.cli("status", self.epic).get("team"))

    def test_a_team_change_over_a_stale_page_is_409_and_writes_nothing(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            teams = [{"id": "um", "name": "Um"}, {"id": "dois", "name": "Dois"}]
            json.dump({"specs": {**CONFIG["specs"], "teams": teams}}, handle)
        other = self.tasks.capture(self.ctx, {"title": "Outro programa", "problem": "x", "level": "epic"})["spec"]
        specs = [other, self.epic]
        page = {r["id"]: r["team_id"] for r in epics(self.panel.portfolio(self.ctx, {}))}
        self.cli("team", self.epic, "dois")                             # someone else, after the page
        for body, code in (({"shown": page}, "sp-team-changed"), ({}, "sp-team-shown-missing")):
            with self.subTest(code=code), self.assertRaises(pm.Refused) as caught:
                self.panel.epic_team(self.ctx, {"specs": specs, "team": "um", **body})
            self.assertEqual((409, code), (caught.exception.status, caught.exception.code))
        self.assertEqual("dois", self.cli("team", self.epic)["team"])
        self.assertIsNone(self.cli("team", other)["team"])
        for wrong in ([], "um", {other: 1, self.epic: ""}):
            with self.subTest(shown=wrong), self.assertRaises(pm.Refused) as caught:
                self.panel.epic_team(self.ctx, {"specs": specs, "team": "um", "shown": wrong})
            self.assertEqual(400, caught.exception.status)
        self.panel.epic_team(self.ctx, {"specs": specs, "team": "um", "shown": {other: "", self.epic: "dois"}})
        self.assertEqual("um", self.cli("team", self.epic)["team"])
        late = self.cli("team", self.epic, "dois", "--expect=dois")      # the race the verb itself closes
        self.assertEqual("sp-team-changed", late["code"])
        self.assertEqual("um", self.cli("team", self.epic)["team"])


class PortfolioWrites(MarcosCase):
    def test_a_new_epic_is_a_row_and_a_selection_changes_its_team(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**CONFIG["specs"], "teams": [{"id": "forja", "name": "Time Forja"}]}}, handle)
        made = self.tasks.capture(self.ctx, {"title": "Outro programa", "problem": "x", "level": "epic"})["spec"]
        self.panel.epic_team(self.ctx, {"specs": [made, self.epic], "team": "forja",
                                        "shown": {made: "", self.epic: ""}})
        data = self.panel.portfolio(self.ctx, {})
        self.assertEqual({r["id"]: r["team"] for r in epics(data)}, {made: "Time Forja", self.epic: "Time Forja"})
        self.assertEqual({r["id"]: r["next"]["text"] for r in epics(data)}[made], "")  # nothing to conclude
        for body in ({"specs": [], "team": "forja"}, {"specs": [made], "team": "nada"}):
            with self.assertRaises(pm.Refused):
                self.panel.epic_team(self.ctx, {**body, "shown": {made: "forja"}})


class Writes(MarcosCase):
    def test_linking_a_spec_to_a_milestone_runs_the_verb(self):
        self.panel.milestone_link(self.ctx, {"spec": self.loose, "milestone": "segundo"})
        self.assertIn(self.loose, {str(m["id"]) for m in self.cli("milestones", "segundo")["missing"]})

    def test_the_owner_of_the_selection_is_written_only_over_what_the_page_showed(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**CONFIG["specs"], "people": [{"id": "ana", "name": "Ana"}]}}, handle)
        body = {"specs": [self.loose, self.story], "owner": "ana", "shown": {self.loose: "", self.story: ""}}
        self.panel.owner(self.ctx, body)
        self.assertEqual(["ana", "ana"], [self.cli("owner", i)["owner"] for i in (self.loose, self.story)])
        with self.assertRaises(pm.Refused) as caught:
            self.panel.owner(self.ctx, body)
        self.assertEqual((409, "sp-owner-changed"), (caught.exception.status, caught.exception.code))
        self.panel.owner(self.ctx, {"specs": [self.loose], "owner": "", "shown": {self.loose: "ana"}})
        self.assertIsNone(self.cli("owner", self.loose)["owner"])
        self.assertEqual("sp-owner-changed", self.cli("owner", self.story, "ana", "--expect=")["code"])
        with self.assertRaises(pm.Refused):
            self.panel.owner(self.ctx, {"specs": [self.loose], "owner": "ninguem", "shown": {self.loose: ""}})

    def test_a_selection_goes_into_milestones_in_one_place_call(self):
        calls = []

        class Counting:
            @staticmethod
            def verb(root, argv, stdin=None):
                calls.append(argv)
                return 0, {"ok": True}

        portfolio.Portfolio(loan=Counting()).place(
            self.ctx, {"specs": [self.loose, self.story], "milestones": ["segundo", "vazio"], "projects": ["a", "b"]})
        (argv,) = calls
        rows = json.loads(argv[1].removeprefix("--batch="))
        self.assertEqual([(int(self.loose), ["segundo", "vazio"], ["a", "b"]),
                          (int(self.story), ["segundo", "vazio"], ["a", "b"])],
                         [(r["spec"], r["milestones"], r["projects"]) for r in rows])
        for body in ({"specs": [self.loose]}, {"specs": [], "milestones": ["segundo"]},
                     {"specs": [self.loose], "milestones": "segundo"}):
            with self.subTest(body=body), self.assertRaises(pm.Refused):
                self.panel.place(self.ctx, body)

    def test_a_bad_input_or_a_repeated_name_refuses_before_any_verb(self):
        for body, write in (({"name": "Primeiro", "due": "2099-01-01"}, self.panel.milestone_new),
                            ({"name": "Nova", "due": "amanhã"}, self.panel.milestone_new),
                            ({"milestone": "--remove", "due": "2099-01-01"}, self.panel.milestone_date),
                            ({"spec": "--all", "milestone": "primeiro"}, self.panel.milestone_link)):
            with self.assertRaises(pm.Refused):
                write(self.ctx, body)

    def test_read_only_refuses_every_write(self):
        ctx = pm.PortalContext(self.root, "p", read_only=True)
        for name, action in self.panel.writes().items():
            with self.subTest(write=name), self.assertRaises(pm.Refused) as caught:
                action.run(ctx, {})
            self.assertEqual(caught.exception.status, 403)


class Releases(MarcosCase):
    """A release is a composition of its own level (spec 2814): no screen counts it as a story or a feature."""

    def numbers(self):
        (row,) = epics(self.panel.portfolio(self.ctx, {}))
        epic = self.tasks.epic(self.ctx, {"id": self.epic})
        return (row["size"]["features"], row["size"]["stories"], row["segments"],
                [w["total"] for w in row["waves"]], [f["spec"] for f in epic["features"]],
                [s["spec"] for s in epic["loose_stories"]], epic["teams"],
                self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"]["totals"])

    def test_a_release_changes_no_story_or_feature_count_and_keeps_its_own_label(self):
        before = self.numbers()
        shipped = self.add(spec("Entregue"))
        release = self.add(spec("Release 2026-12-01 #1", "milestones: [primeiro]\n",
                                f"\n## Tasks\n\n- [ ] S1 Entregue — spec: #{shipped}\n"))
        alone = self.add(spec("Release 2026-12-02 #2", tasks=f"\n## Tasks\n\n- [ ] S1 Base — spec: #{self.base}\n"))
        self.cli("link", "add", self.epic, release)
        after = self.numbers()
        # The story the release ships joins the milestone's scope; the release itself does not.
        self.assertEqual(after[:-1], before[:-1])
        self.assertEqual(after[-1]["total"], before[-1]["total"] + 1)
        (row,) = epics(self.panel.portfolio(self.ctx, {}))
        self.assertEqual(row["size"]["releases"], 1)
        self.assertEqual([s["spec"] for s in self.tasks.epic(self.ctx, {"id": self.epic})["releases"]], [release])
        loose = {s["id"]: s["level"] for s in outside(self.panel.portfolio(self.ctx, {}))}
        self.assertEqual(loose[alone], "release")

    def test_a_release_listed_by_a_feature_counts_nowhere_and_keeps_its_label(self):
        before = self.numbers()
        release = self.add(spec("Release 2026-12-01 #1", tasks=f"\n## Tasks\n\n- [ ] S1 Base — spec: #{self.base}\n"))
        self.cli("link", "add", self.feature, release)
        self.assertEqual(self.numbers()[:-1], before[:-1])
        (row,) = epics(self.panel.portfolio(self.ctx, {}))
        self.assertEqual((row["size"]["releases"], row["open_releases"]), (1, 1))
        (feature,) = self.tasks.epic(self.ctx, {"id": self.epic})["features"]
        self.assertEqual({s["spec"]: s["level"] for s in feature["stories"]},
                         {self.story: "story", release: "release"})
        self.assertEqual(feature["progress"], {"done": 0, "total": 1})

    def test_a_blocked_release_puts_its_epic_at_risk_direct_or_under_a_feature(self):
        for parent in (self.epic, self.feature):
            with self.subTest(parent=parent):
                self.setUp()
                parent = self.epic if parent == self.epic else self.feature
                release = self.add(spec("Release 2026-12-01 #1", tasks=(
                    f"\n## Tasks\n\n- [ ] S1 Base — spec: #{self.base}\n- [!] 2. subir — blocked: x\n")))
                self.cli("link", "add", parent, release)
                (row,) = epics(self.panel.portfolio(self.ctx, {}))
                self.assertEqual(row["health"], "risk")

    def test_a_ready_release_and_its_person_stay_in_the_command_and_the_teams(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**CONFIG["specs"], "teams": [{"id": "t", "name": "Time", "members": []}]}}, handle)
        body = "".join(f"## {h}\n\n{f'- [ ] S1 Base — spec: #{self.base}' if h == 'Tasks' else h}\n\n"
                       for h in canonical_headings())
        release = self.add(f"---\ntitle: Release 2026-12-01 #1\ndate: 2026-01-01\nteam: t\n---\n\n{body}")
        self.cli("link", "add", self.epic, release)
        data = self.tasks.epic(self.ctx, {"id": self.epic})
        self.assertIn(release, data["command"].split())
        self.assertEqual([(t["name"], t["total"], t["releases"]) for t in data["teams"]], [("Time", 0, 1)])

class Abandoned(MarcosCase):
    """An abandoned spec was not delivered and is no longer to be (spec 2840): it leaves the totals."""

    def close(self, spec_id, outcome):
        store_loan.verb(self.root, ["section", spec_id, "Outcome", "--write"], "x\n")
        answer = self.cli("promote", spec_id, "--to", "archive", "--outcome", outcome, "--force")
        self.assertTrue(answer.get("ok"), answer)

    def test_a_feature_with_one_delivered_and_one_abandoned_story_is_complete(self):
        gone = self.add(spec("Desistida", "milestones: [primeiro]\n"))
        self.cli("link", "add", self.feature, gone)
        direct = self.add(spec("Direta"))
        self.cli("link", "add", self.epic, direct)
        self.close(self.story, "done")
        self.close(gone, "abandoned")
        self.close(direct, "abandoned")

        (row,) = epics(self.panel.portfolio(self.ctx, {}))
        self.assertEqual(row["segments"], {"done": 1, "build": 0, "design": 1, "blocked": 0})
        self.assertEqual([w["total"] for w in row["waves"]], [2])
        self.assertEqual((row["size"]["features"], row["size"]["stories"]), (1, 2))

        epic = self.tasks.epic(self.ctx, {"id": self.epic})
        (feature,) = epic["features"]
        self.assertEqual(feature["progress"], {"done": 1, "total": 1})
        self.assertEqual({s["spec"]: s["dropped"] for s in feature["stories"]}, {self.story: False, gone: True})
        self.assertEqual({s["spec"]: s["dropped"] for s in epic["loose_stories"]},
                         {self.both: False, direct: True})

        gantt = self.panel.gantt(self.ctx, {})["items"]
        states = {i: gantt[i]["state"] for i in (self.story, gone, direct) if i in gantt}
        self.assertEqual(states.pop(self.story), "done")
        self.assertEqual(set(states.values()), {"dropped"})

        totals = self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"]["totals"]
        self.assertEqual(totals, self.cli("milestones", "primeiro")["totals"])
        left = self.cli("forecast", "--milestone", "primeiro", "--seed", "1")["target"]["items"]
        self.assertEqual(left, totals["remaining"])

    def test_an_abandoned_feature_keeps_its_stories_in_the_milestone(self):
        live = self.add(spec("Viva"))
        self.cli("link", "add", self.feature, live)
        self.close(self.story, "done")
        self.close(self.feature, "abandoned")

        own = {str(r["id"]) for r in self.cli("milestones", "primeiro")["specs"]}
        self.assertFalse({self.story, live} & own, "the abandoned feature's own link brings nothing")
        self.assertEqual(self.panel.marcos(self.ctx, {"id": "primeiro"})["selected"]["totals"],
                         self.cli("milestones", "primeiro")["totals"])
        self.cli("milestone", self.epic, "--add", "primeiro")

        answer = self.cli("milestones", "primeiro")
        rows = {str(r["id"]) for r in answer["specs"]}
        self.assertLessEqual({self.story, live}, rows)
        self.assertNotIn(self.feature, rows)
        (row,) = epics(self.panel.portfolio(self.ctx, {}))
        self.assertEqual((row["segments"]["done"], sum(row["segments"].values())), (1, 3))

        self.assertEqual(self.tasks.spec(self.ctx, {"id": self.feature})["lane"], "dropped")
        self.assertEqual(self.tasks.spec(self.ctx, {"id": self.feature})["trail"][-1]["title"], "Abandonada")

    def test_a_story_moved_to_a_live_feature_leaves_the_abandoned_one(self):
        home = self.add(spec("Novo lar", tasks=f"\n## Tasks\n\n- [ ] S1 Historia — spec: #{self.story}\n"))
        self.close(self.feature, "abandoned")
        self.cli("milestone", self.epic, "--add", "primeiro")

        self.assertNotIn(self.story, {str(r["id"]) for r in self.cli("milestones", "primeiro")["specs"]})
        data = self.panel.portfolio(self.ctx, {})
        (row,) = epics(data)
        self.assertEqual(sum(row["segments"].values()), 1)
        self.assertIn(home, {s["id"] for s in outside(data)})
        (feature,) = self.tasks.epic(self.ctx, {"id": self.epic})["features"]
        self.assertEqual(feature["stories"], [])

    def test_a_release_or_an_autopilot_composite_is_no_new_home(self):
        for title, delivered, closed in (("Release 2026-12-01", True, False), ("Release 2026-12-01", True, True),
                                         ("Release 2026-12-01", False, False), ("Release 2026-12-01", False, True),
                                         ("Autopilot 2026-12-01 — rodada 3", False, False)):
            with self.subTest(title=title, delivered=delivered, closed=closed):
                self.setUp()
                lister = self.add(spec(title, tasks=f"\n## Tasks\n\n- [ ] S1 Historia — spec: #{self.story}\n"))
                if delivered:
                    self.close(self.story, "done")
                if closed:
                    self.close(lister, "done")
                self.close(self.feature, "abandoned")
                self.cli("milestone", self.epic, "--add", "primeiro")

                self.assertIn(self.story, {str(r["id"]) for r in self.cli("milestones", "primeiro")["specs"]})
                left = self.cli("forecast", "--milestone", "primeiro", "--seed", "1")["target"]["items"]
                self.assertEqual(left, self.cli("milestones", "primeiro")["totals"]["remaining"])
                (row,) = epics(self.panel.portfolio(self.ctx, {}))
                self.assertEqual((row["segments"]["done"], sum(row["segments"].values())), (int(delivered), 2))
                (feature,) = self.tasks.epic(self.ctx, {"id": self.epic})["features"]
                self.assertEqual([s["spec"] for s in feature["stories"]], [self.story])
                self.assertIn(self.feature, self.panel.gantt(self.ctx, {})["items"][self.story]["features"])

    def test_an_abandoned_dependency_is_not_shown_as_concluded(self):
        self.close(self.base, "abandoned")
        (dep,) = self.tasks.spec(self.ctx, {"id": self.story})["depends_on"]
        self.assertEqual((dep["id"], dep["lane"]), (self.base, "dropped"))

    def test_a_loose_feature_does_not_count_its_abandoned_story(self):
        gone = self.add(spec("Desistida"))
        other = self.add(spec("Solta", tasks=f"\n## Tasks\n\n- [ ] S1 Um — spec: #{gone}\n"))
        self.close(gone, "abandoned")
        loose = {s["id"]: s for s in outside(self.panel.portfolio(self.ctx, {}))}
        self.assertEqual(sum(loose[other]["segments"].values()), 0)


class Leadership(git_store.GitStoreFixture):
    """Order, reason, history and impediments over the git store, the only one that holds milestone elements."""

    def setUp(self):
        super().setUp()
        self.root = find_repo_root(os.path.realpath(self.clone("a")))
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "git"}, handle)
        self.ctx = pm.PortalContext(self.root, "p")
        self.panel = portfolio.Portfolio(loan=store_loan)
        self.cli("milestone-set", "a", "--name=Primeiro", "--due=2099-01-10")
        self.cli("milestone-set", "b", "--name=Segundo", "--due=2099-02-10", "--motive=O contrato vence")

    def cli(self, *argv):
        code, payload = store_loan.verb(self.root, list(argv))
        self.assertEqual(code, 0, payload)
        return payload

    def read(self, ident="a"):
        return self.panel.marcos(self.ctx, {"id": ident})

    def test_the_cards_follow_the_date_and_the_portal_writes_no_order(self):
        self.cli("milestone-order", "b,a")
        data = self.read()
        self.assertEqual([m["id"] for m in data["milestones"]], ["a", "b"])
        self.assertNotIn("version", data)
        self.assertNotIn("order", data["milestones"][0])
        self.assertNotIn("milestone-order", self.panel.writes())

    def other_clone(self):
        """A second writer on the same remote, whose writes this clone has not fetched."""
        root = find_repo_root(os.path.realpath(self.clone("b")))
        os.makedirs(os.path.join(root, ".agents"), exist_ok=True)
        shutil.copy(os.path.join(self.root, ".agents", "quenching.json"), os.path.join(root, ".agents"))

        def run(*argv):
            code, payload = store_loan.verb(root, list(argv))
            self.assertEqual(code, 0, payload)
        return run

    def remote_element(self, ident):
        return json.loads(self.remote_file(elements.element_path("milestone", ident)))

    def test_a_date_that_lost_the_race_to_another_clone_is_a_409_and_writes_nothing(self):
        other = self.other_clone()
        was = self.read()["selected"]["due"]
        other("milestone-set", "a", "--due=2099-05-05", "--why=Cliente adiou")
        tip = self.remote_tip()
        with self.assertRaises(pm.Refused) as caught:
            self.panel.milestone_date(self.ctx, {"milestone": "a", "due": "2099-03-01", "why": "x", "was": was})
        self.assertEqual((caught.exception.status, caught.exception.code), (409, "sp-portal-date-changed"))
        self.assertEqual(self.remote_tip(), tip)
        self.assertEqual(self.remote_element("a")["due"], "2099-05-05")

    def test_the_cli_without_an_expected_value_still_writes_over_a_newer_store(self):
        other = self.other_clone()
        self.read()
        other("milestone-order", "b,a")
        self.cli("milestone-order", "a,b")
        self.assertEqual([self.remote_element(i)["order"] for i in ("a", "b")], [1, 2])

    def verb(self, *argv):
        return store_loan.verb(self.root, list(argv))

    def test_a_due_that_is_no_date_can_still_be_given_one(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "git", "specs": {"milestones": [{"id": "torto", "due": "soon"}]}}, handle)
        backends_mod._BACKEND_CACHE.clear()
        self.assertFalse(self.read("torto")["selected"]["due"])
        self.panel.milestone_date(self.ctx, {"milestone": "torto", "due": "2099-03-01", "why": "x", "was": ""})
        self.assertEqual(self.remote_element("torto")["due"], "2099-03-01")

    def test_a_stale_screen_sending_its_own_date_again_is_a_409_and_is_then_reloaded(self):
        other = self.other_clone()
        was = self.read()["selected"]["due"]
        other("milestone-set", "a", "--due=2099-05-05", "--why=Cliente adiou")
        with self.assertRaises(pm.Refused) as caught:
            self.panel.milestone_date(self.ctx, {"milestone": "a", "due": was, "why": "x", "was": was})
        self.assertEqual((caught.exception.status, caught.exception.code), (409, "sp-portal-date-changed"))
        self.assertEqual(self.read()["selected"]["due"], "2099-05-05")

    def test_the_owner_is_written_and_a_stale_screen_is_a_409(self):
        def owner(**given):
            return self.panel.milestone_owner(self.ctx, {"milestone": "a", "owner": "", "was": "", **given})

        self.cli("milestone-set", "a", "--owner=zoe")
        shown = self.read()["selected"]
        self.assertEqual(shown["owner_id"], "zoe")
        owner(was="zoe")
        self.assertFalse(self.read()["selected"]["owner_id"])
        other = self.other_clone()
        other("milestone-set", "a", "--owner=eva")
        with self.assertRaises(pm.Refused) as caught:
            owner(was="")
        self.assertEqual((caught.exception.status, caught.exception.code), (409, "sp-portal-owner-changed"))
        self.assertEqual(self.remote_element("a")["owner"], "eva")
        with self.assertRaises(pm.Refused) as caught:
            owner(owner="nobody", was="eva")
        self.assertEqual(caught.exception.status, 422)

    def test_a_malformed_or_idle_expectation_says_so_instead_of_a_lost_race(self):
        tip = self.remote_tip()
        for argv, expected in ((("milestone-order", "b,a", "--expect-order=a"), "sp-bad-scalar"),
                               (("milestone-order", "b,a", "--expect-order=a:x"), "sp-bad-scalar"),
                               (("milestone-set", "a", "--due=2099-03-01", "--expect-due=soon"), "sp-bad-due"),
                               (("milestone-set", "a", "--expect-due=2099-01-10"), "sp-scope-conflict")):
            with self.subTest(argv=argv):
                code, payload = self.verb(*argv)
                self.assertEqual((code, payload.get("code")), (2, expected), payload)
        self.assertEqual(self.remote_tip(), tip)

    @unittest.skipIf(os.name == "nt", "the hanging remote is a shell command")
    def test_a_remote_that_hangs_refuses_the_expecting_writes_soon_and_writes_nothing(self):
        was = self.read()["selected"]["due"]
        tip = self.remote_tip()
        # The remote answers only after `hold` is gone (60 s at most), and then leaves `answered`:
        # a write that waited for it is seen by that file, not by a clock.
        parked = tempfile.mkdtemp(prefix="quenching-remote-")
        self.addCleanup(shutil.rmtree, parked, True)
        hold, answered = os.path.join(parked, "hold"), os.path.join(parked, "answered")
        open(hold, "w").close()
        script = (f"i=0; while [ $i -lt 600 ] && [ -e {shlex.quote(hold)} ]; do sleep 0.1; i=$((i+1)); "
                  f"done; : > {shlex.quote(answered)}; false")
        subprocess.run(["git", "-C", self.root, "config", "remote.origin.uploadpack", script], check=True)
        for argv in (("milestone-set", "a", f"--due={was}", f"--expect-due={was}"),
                     ("project-set", "p", "--name=P", "--add-milestones=a")):
            with self.subTest(argv=argv), mock.patch.object(git_backend, "FRESH_FETCH_S", 1):
                code, payload = self.verb(*argv)
                self.assertFalse(os.path.exists(answered), "the write waited for the hanging remote")
                self.assertEqual((code, payload.get("code")), (2, "sp-git-fetch-failed"), payload)
        self.assertEqual(self.remote_tip(), tip)

    def test_a_project_links_a_milestone_another_clone_just_declared(self):
        other = self.other_clone()
        self.read()
        other("milestone-set", "novo", "--name=Novo", "--due=2099-07-07")
        code, payload = self.verb("project-set", "p", "--name=P", "--add-milestones=novo")
        self.assertEqual(code, 0, payload)

    def test_a_project_refuses_a_milestone_another_clone_just_removed(self):
        other = self.other_clone()
        self.read()
        other("milestone-set", "b", "--remove")
        code, payload = self.verb("project-set", "p", "--name=P", "--add-milestones=b")
        self.assertEqual((code, payload.get("code")), (2, "sp-unknown-milestone"), payload)

    def test_the_text_of_a_new_milestone_says_it_was_created(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--root", self.root, "milestone-set", "c", "--due=2099-08-08"])
        self.assertIn("created", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--root", self.root, "milestone-set", "c", "--due=2099-09-09"])
        self.assertNotIn("created", out.getvalue())

    def test_a_lost_race_of_the_store_is_a_409(self):
        class Lost:
            def __getattr__(self, name):
                return getattr(store_loan, name)

            def verb(self, root, argv, stdin=None):
                if argv[0] == "milestone-set":
                    return 2, {"ok": False, "code": "sp-git-stale-write", "message": "mudou"}
                return store_loan.verb(root, argv, stdin)

        with self.assertRaises(pm.Refused) as caught:
            portfolio.Portfolio(loan=Lost()).milestone_date(
                self.ctx, {"milestone": "a", "due": "2099-03-01", "why": "x", "was": "2099-01-10"})
        self.assertEqual(caught.exception.status, 409)

    def test_a_new_date_needs_a_reason_and_the_history_shows_the_old_one(self):
        with self.assertRaises(pm.Refused):
            self.panel.milestone_date(self.ctx, {"milestone": "a", "due": "2099-03-01"})
        self.panel.milestone_date(self.ctx, {"milestone": "a", "due": "2099-03-01", "why": "Fornecedor atrasou",
                                             "was": "2099-01-10"})
        newest = self.read()["selected"]["history"][0]
        self.assertEqual((newest["label"], newest["from"], newest["to"], newest["why"]),
                         ("Data", "2099-01-10", "2099-03-01", "Fornecedor atrasou"))
        self.assertEqual(newest["who"], "fixture")

    def test_what_impedes_a_milestone_is_what_the_verb_answers(self):
        backend = backends_mod.open_backend(self.root)[0]
        backend.create_spec("plans", spec("Travada", "milestones: [a]\n",
                                          "\n## Tasks\n\n- [!] 1. um — blocked: x\n"))
        data = self.read()
        verb = self.cli("milestones", "a")["impediments"]
        self.assertEqual([(i["spec"], i["why"]) for i in data["selected"]["impediments"]],
                         [(str(i["id"]), i["why"]) for i in verb])
        self.assertEqual(len(verb), 1)
        self.assertEqual({m["id"]: m["impediments"] for m in data["milestones"]}, {"a": 1, "b": 0})

    def test_the_count_is_blocked_stories_and_open_steps_and_not_the_order_between_specs(self):
        backend = backends_mod.open_backend(self.root)[0]
        backend.create_spec("plans", spec("Primeira", "milestones: [a]\n"))
        first = self.cli("list")["specs"][0]["id"]
        backend.create_spec("plans", spec("Segunda", f"milestones: [a]\ndependsOn: [{first}]\n"))
        backend.create_spec("plans", spec("Travada", "milestones: [a]\n",
                                          "\n## Tasks\n\n- [!] 1. um — blocked: x\n"))
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "0"}):
            self.cli("step-set", "acesso", "--name=Liberar", "--add-milestones=a", "--depends-on=Área de redes")
            self.cli("step-set", "feito", "--name=Feito", "--add-milestones=a")
            self.cli("step-set", "feito", "--done=aprovado")
        data = self.read()
        self.assertEqual(sorted(i["why"] for i in data["selected"]["impediments"]), ["blocked", "dependency"])
        self.assertEqual({m["id"]: m["impediments"] for m in data["milestones"]}, {"a": 2, "b": 0})
        (stuck,) = (i["spec"] for i in data["selected"]["impediments"] if i["why"] == "blocked")
        (task,) = tarefas.Tarefas(loan=store_loan).spec(self.ctx, {"id": stuck})["tasks"]
        self.assertEqual((task["blocked"], "blocked: x" in task["text"]), (True, True))
        steps = {s["id"]: (s["state"], s["dependsOn"]) for s in data["selected"]["steps"]}
        self.assertEqual(steps, {"acesso": ("open", "Área de redes"), "feito": ("done", None)})


class QueueForecast(MarcosCase):
    """The date of a milestone counts what the queue puts ahead of it, not only its own stories (spec 3274)."""

    def setUp(self):
        super().setUp()
        self.declare((3, 4))
        day = date.fromisoformat(today())
        for n in range(12):
            self.backend.create_spec("archive", spec(
                f"Feita {n}", f"outcome: done\nreviewed: {{date: {day - timedelta(days=n)}}}\n"))
        for n in range(2):
            self.add(spec(f"Depois {n}", "milestones: [segundo]\n"))
        self.asked = []
        outer = self

        class Watching:
            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] == "forecast":
                    outer.asked.append(tuple(argv))
                return store_loan.verb(root, argv, stdin)

        self.panel = portfolio.Portfolio(loan=Watching())

    def declare(self, days, *extra):
        """`primeiro` and `segundo` due that many days from today."""
        day = date.fromisoformat(today())
        rows = [{"id": i, "name": i, "due": str(day + timedelta(days=n))}
                for i, n in zip(("primeiro", "segundo"), days)]
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"milestones": rows + list(extra)}}, handle)

    def cards(self):
        return {m["id"]: m for m in self.panel.marcos(self.ctx, {})["milestones"]}

    def test_each_milestone_reads_its_place_in_the_queue_from_one_call(self):
        cards = self.cards()
        self.assertEqual([("forecast", "--what-if", "", "--seed", "1")], self.asked)
        queue = self.cli("forecast", "--what-if", "", "--seed", "1")["forecast"]["milestones"]
        self.assertEqual({r["id"]: {"date": r["before"]["p85"], "risk": r["before"]["risk"],
                                    "chance": round(r["before"]["probabilityByDue"] * 100)} for r in queue},
                         {i: m["forecast"] for i, m in cards.items()})
        alone = self.cli("forecast", "--milestone", "segundo", "--seed", "1")["forecast"]
        self.assertEqual("on-track", alone["risk"])
        self.assertGreater(cards["segundo"]["forecast"]["date"], alone["percentiles"]["85"]["date"])

    def test_a_chance_under_the_bar_in_the_queue_is_at_risk(self):
        card = self.cards()["segundo"]
        self.assertLess(card["forecast"]["chance"], 85)
        self.assertEqual("risk", card["situation"]["key"])

    def test_no_read_is_made_when_no_milestone_needs_a_date(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"milestones": [
                {"id": "primeiro", "name": "Sem data"}, {"id": "segundo", "name": "Feito", "due": "2099-01-01",
                                                         "delivered": today()},
                {"id": "vazio", "name": "Sem specs", "due": "2099-01-01"}]}}, handle)
        self.assertEqual([None] * 3, [m["forecast"] for m in self.cards().values()])
        self.assertEqual([], self.asked)

    def test_a_refused_read_writes_no_date_and_the_screen_opens(self):
        class Refusing:
            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] == "forecast":
                    return 2, {"ok": False, "code": "sp-git-fetch-failed", "message": "x"}
                return store_loan.verb(root, argv, stdin)

        self.panel = portfolio.Portfolio(loan=Refusing())
        self.assertEqual([None, None], [m["forecast"] for m in self.cards().values()])


class HomeCard(MarcosCase):
    """The card of Início keeps a milestone only while it has something left, as Marcos says of it (spec 3232)."""

    def test_a_milestone_whose_stories_are_all_delivered_leaves_the_card(self):
        archive(self.backend, int(self.both))      # the one story of `segundo`
        cards = {m["id"]: m for m in self.panel.marcos(self.ctx, {"id": "segundo"})["milestones"]}
        self.assertEqual(cards["segundo"]["totals"]["remaining"], 0)
        self.assertEqual([r.text for r in self.panel.card(self.ctx).rows], ["Primeira data", "Sem specs"])

    def test_only_the_scopes_of_the_nearest_dates_are_read(self):
        asked = []

        class Counting:
            @staticmethod
            def verb(root, argv, stdin=None):
                asked.append(tuple(argv))
                return store_loan.verb(root, argv, stdin)

        with mock.patch.object(portfolio, "NEXT_MILESTONES", 1):
            portfolio.Portfolio(loan=Counting()).card(self.ctx)
        self.assertEqual([a for a in asked if a[0] in ("milestones", "scopes") and len(a) > 1], [("scopes", "primeiro")])


if __name__ == "__main__":
    unittest.main()
