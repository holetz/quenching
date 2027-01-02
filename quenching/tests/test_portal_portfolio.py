"""The `portfolio` panel of the project portal (spec 2693), ported from bricksmith's
`tests/unit/portal/test_portal_portfolio.py`.

Every read runs the real `cq specs` verbs in process (`quenching.specs.store_loan`) over a memory store, so the
portfolio and the Gantt are checked for parity with `status <epic>` and `schedule`."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import date
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import find_repo_root
from quenching.portal.panel import shown_reason
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import all_panels, portfolio, reading, tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands import read as read_cmd
from quenching.specs.commands.cli import main
from quenching.specs.parse.fields import set_frontmatter_key
from test_portal_honest_read import Refusing
from test_portal_marcos import epics, in_another_day, outside
from test_specs_epics import archive

CAPTURED = "---\ntitle: {title}\ndate: 2026-01-01\n---\n\n## Problem\n\nSomething is wrong.\n"
BLOCKED = CAPTURED + "\n## Tasks\n\n- [x] 1. first\n- [!] 2. second — blocked: needs a call\n"
EPIC = """---
title: Programa
date: 2026-01-01
level: epic
---

## Tasks

### 1. Primeira

- [ ] S1 Um — spec: #{a}
- [ ] S2 Dois — spec: #{b} — after: S1

### 2. Segunda

- [ ] S3 Três — spec: #{c} — after: S2
"""
BROKEN_EPIC = "---\ntitle: Vazio\ndate: 2026-01-01\nlevel: epic\n---\n\n## Problem\n\nSem membros.\n"
TOKEN, PORT = "t0ken", 4321
AUTH = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN}


EPIC_OF_ANOTHER = """---
title: Longe
date: 2026-01-01
level: epic
---

## Problem

x

## Tasks

- [ ] S1 Fora — spec: owner/other#5
"""


class StoreCase(unittest.TestCase):
    """Three specs with dates (one blocked) under an epic, a second epic with no members, and one undated spec."""

    STORE = MemoryBackend

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-portfolio-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        self.backend = self.STORE()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for text in (CAPTURED.format(title="Alfa"), CAPTURED.format(title="Beta"),
                     BLOCKED.format(title="Gama")):
            self.backend.create_spec("plans", text)
        self.alfa, self.beta, self.gama = (str(s["id"]) for s in self.backend.list_specs("plans"))
        self.backend.create_spec("plans", EPIC.format(a=self.alfa, b=self.beta, c=self.gama))
        self.backend.create_spec("plans", BROKEN_EPIC)
        self.backend.create_spec("plans", CAPTURED.format(title="Solta"))
        self.epic, self.empty, self.loose = (str(s["id"]) for s in self.backend.list_specs("plans")[-3:])
        self.cli("start", self.alfa, "2026-01-05")
        self.cli("end", self.alfa, "2026-01-20")
        self.cli("start", self.beta, "2026-01-10")
        self.cli("target", self.beta, "2026-02-01")
        self.cli("target", self.gama, "2026-03-01")
        self.cli("depends", "--spec", self.beta, "--add", self.alfa)
        self.panel = portfolio.Portfolio(loan=store_loan)
        self.ctx = pm.PortalContext(self.root, "p")

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", self.root, *argv, "--json"])
        return json.loads(out.getvalue())


class Contract(StoreCase):
    def test_the_panel_keeps_the_contract_and_is_mounted_in_trabalho_after_tarefas(self):
        self.assertIsNone(pm.check(self.panel))
        self.assertEqual((self.panel.id, self.panel.section, self.panel.screen), ("portfolio", "work", True))
        ids = [p.id for p in all_panels()]
        self.assertLess(ids.index("tarefas"), ids.index("portfolio"))

    def test_the_panel_writes_only_milestones_and_links_each_under_its_role_action(self):
        self.assertEqual({k: a.action for k, a in self.panel.writes().items()},
                         {"milestone-new": "prioritize", "milestone-date": "prioritize", "milestone-link": "plan",
                          "milestone-owner": "prioritize",
                          "place": "plan", "epic-team": "scope", "owner": "scope",
                          "project-new": "plan", "project-edit": "plan", "project-link": "plan",
                          "project-remove": "plan"})
        self.assertEqual(set(self.panel.reads()), {"portfolio", "gantt", "marcos", "projeto", "effort-milestone",
                                                   "effort-project", "projects", "project-form", "date-changes", "simulate"})

    def test_without_the_store_loan_the_panel_is_unavailable(self):
        self.assertTrue(portfolio.Portfolio(loan=object()).available(self.ctx))
        self.assertIsNone(self.panel.available(self.ctx))


class PlaceElsewhere(StoreCase):
    def test_a_spec_of_another_repository_is_a_422_and_nothing_is_written(self):
        asked = []

        class Loan:
            def verb(self, root, argv, stdin=None):
                asked.append(argv[0])
                return store_loan.verb(root, argv, stdin)

        for chosen in (["acme/secret#1"], [self.alfa, "acme/secret#1"]):
            with self.subTest(specs=chosen):
                with self.assertRaises(pm.Refused) as refused:
                    portfolio.Portfolio(loan=Loan()).place(self.ctx, {"specs": chosen, "milestones": ["m1"]})
                self.assertEqual((422, "sp-portal-bad-input"), (refused.exception.status, refused.exception.code))
        self.assertNotIn("place", asked)


class Portfolio(StoreCase):
    def test_every_open_epic_is_a_row_with_the_progress_of_its_status(self):
        data = self.panel.portfolio(self.ctx, {})
        rows = {r["id"]: r for r in epics(data)}
        self.assertEqual(set(rows), {self.epic, self.empty})
        comp = self.cli("status", self.epic)["composition"]
        row = rows[self.epic]
        self.assertEqual(row["progress"], {k: comp["progress"][k] for k in ("done", "total", "blocked", "ready")})
        self.assertEqual([w["title"] for w in row["waves"]], ["Primeira", "Segunda"])  # no heading number
        self.assertEqual([w["total"] for w in row["waves"]], [2, 1])
        self.assertEqual(sum(row["mix"].values()), 3)
        self.assertEqual(row["dates"], {"start": "2026-01-05", "end": "2026-03-01"})

    def test_a_member_blocked_by_its_stage_or_by_a_wait_is_at_risk_with_the_reason_in_words(self):
        row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == self.epic)
        reasons = {m["spec"]: m["reason"] for m in row["at_risk"]}
        self.assertEqual(reasons[self.gama], "bloqueado por S2")
        self.assertIn(self.beta, reasons)

    def test_a_row_carries_its_segments_health_goal_and_next_step(self):
        row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == self.epic)
        self.assertEqual(row["segments"], {"done": 0, "build": 0, "design": 2, "blocked": 1})
        self.assertEqual(sum(sum(w["segments"].values()) for w in row["waves"]), 3)
        self.assertEqual((row["health"], row["due"], row["due_is"]), ("late", "2026-01-20", "member"))
        self.assertEqual(row["next"], {"text": "Definir Um", "spec": self.alfa})

    def test_the_specs_outside_every_epic_are_rows_at_the_root(self):
        data = self.panel.portfolio(self.ctx, {})
        self.assertEqual([(s["id"], s["lane"], s["tasks"]) for s in outside(data)],
                         [(self.loose, "triage", {"done": 0, "total": 0})])

    def test_a_wave_is_named_without_the_number_of_its_heading(self):
        for heading, name in (("2. Onda 2 — Telas", "Telas"), ("2. Telas", "Telas"), ("Onda 2 - Telas", "Telas"),
                              ("2. Onda 2 — telas", "Telas"), ("2. 3", "Onda 2"), ("2. Onda 2", "Onda 2"), ("", "Onda 2"), (None, "Onda 2")):
            with self.subTest(heading=heading):
                self.assertEqual(reading.wave_title(heading, 2), name)

    def test_an_indicator_without_history_is_left_out(self):
        self.assertEqual([i["label"] for i in self.panel.portfolio(self.ctx, {})["indicators"]], ["Espera por decisão"])

    def test_the_history_is_read_once_for_many_pages(self):
        calls = []

        class Counting:
            @staticmethod
            def verb(root, argv, stdin=None):
                calls.append(argv[0])
                return store_loan.verb(root, argv, stdin)

        panel = portfolio.Portfolio(loan=Counting())
        panel.portfolio(self.ctx, {})
        panel.portfolio(self.ctx, {})
        self.assertEqual(calls.count("flow"), 1)

    def test_a_declared_epic_with_no_member_is_a_row_with_nothing_in_it(self):
        row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == self.empty)
        self.assertEqual((row["error"], row["waves"], row["dates"], row["progress"]["total"]),
                         (None, [], None, 0))

    def test_the_summary_counts_the_epics_and_the_members_at_risk_in_pt_br(self):
        summary = self.panel.summary(self.ctx)
        risk = sum(len(r["at_risk"]) for r in epics(self.panel.portfolio(self.ctx, {})))
        self.assertEqual((summary.state, summary.waiting), ("attention", risk))
        self.assertIn("2 épicos", summary.text)


class CountsOfARow(StoreCase):
    """A row counts what the epic page counts (spec 3232)."""

    def add(self, text):
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def row(self, epic):
        return next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == epic)

    def test_the_story_total_is_the_one_the_progress_counts(self):
        # the store's index does not list a story it does not hold: only the feature's composition does
        feature = self.add("---\ntitle: F\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                           f"- [ ] S1 Um — spec: #{self.alfa}\n- [ ] S2 Sumida — spec: #999\n")
        epic = self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] S1 F — spec: #{feature}\n")
        row = self.row(epic)
        self.assertEqual((2, 2), (sum(row["segments"].values()), row["size"]["stories"]))

    def test_the_next_milestone_is_the_one_of_an_unfinished_spec(self):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"milestones": [{"id": "cedo", "name": "Cedo", "due": "2099-01-01"},
                                                {"id": "tarde", "name": "Tarde", "due": "2099-02-01"}]}}, handle)
        done = self.add("---\ntitle: Feita\ndate: 2026-01-01\nmilestones: [cedo]\n---\n\n## Problem\n\nx\n")
        ahead = self.add("---\ntitle: Falta\ndate: 2026-01-01\nmilestones: [tarde]\n---\n\n## Problem\n\nx\n")
        epic = self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] S1 Feita — spec: #{done}\n- [ ] S2 Falta — spec: #{ahead}\n")
        archive(self.backend, int(done))
        row = self.row(epic)
        self.assertEqual(("tarde", 0), (row["next_milestone"]["id"], row["next_milestone"]["more"]))


class OpenBlock(StoreCase):
    def test_every_screen_says_an_open_block(self):
        self.cli("start", self.loose, "2026-01-05")
        self.cli("discover", self.loose, "blocked: a person decides")
        loose, = outside(self.panel.portfolio(self.ctx, {}))
        bar, = (b for b in self.panel.gantt(self.ctx, {})["bars"] if b["id"] == self.loose)
        detail = tarefas.Tarefas(loan=store_loan).spec(self.ctx, {"id": self.loose})
        self.assertEqual(("blocked", "blocked", "blocked"), (loose["lane"], bar["state"], detail["lane"]))


class Unread(StoreCase):
    """A member of a store that does not answer is said to be unread, never a story to define."""

    def test_the_row_and_the_epic_say_the_member_was_not_read(self):
        self.backend.create_spec("plans", EPIC_OF_ANOTHER)
        epic = str(self.backend.list_specs("plans")[-1]["id"])
        self.assertEqual("unreadable", self.cli("status", epic)["composition"]["items"][0]["status"])
        row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == epic)
        self.assertEqual((1, 0), (row["segments"].get("unread"), row["segments"]["design"]))
        self.assertEqual({"text": "Sem leitura: Fora", "spec": ""}, row["next"])
        seen = tarefas.Tarefas(loan=store_loan).epic(self.ctx, {"id": epic})
        self.assertEqual(["unread"], [s["lane"] for s in seen["loose_stories"]])
        progress, = (m for m in self.panel.summary(self.ctx).metrics if m.label == "Avanço dos épicos")
        self.assertRegex(progress.text, r"^\? de \d+ stories concluídas · 1 não lida$")
        self.assertEqual("?", progress.value)

    def test_the_home_number_is_a_floor_without_an_epic_that_was_not_read(self):
        def progress(refuse):
            metrics = portfolio.Portfolio(loan=Refusing(refuse)).summary(self.ctx).metrics
            return next(m for m in metrics if m.label == "Avanço dos épicos")

        whole = progress(lambda argv: False)
        self.assertEqual(("0%", "", "0 de 3 stories concluídas", (("done", 0), ("todo", 3), ("unknown", 0))),
                         (whole.value, whole.unit, whole.text, whole.bar))
        lost = progress(lambda argv: argv[:2] == ["status", self.empty])
        self.assertEqual(("?", "nos épicos lidos", "? de ao menos 3 stories concluídas · 1 épico não lido", ()),
                         (lost.value, lost.unit, lost.text, lost.bar))


    def test_the_summary_is_partial_only_when_an_epic_or_a_member_was_not_read(self):
        def summary(refuse):
            return portfolio.Portfolio(loan=Refusing(refuse)).summary(self.ctx)

        self.assertFalse(summary(lambda argv: False).partial)
        self.assertTrue(summary(lambda argv: argv[:2] == ["status", self.empty]).partial)
        self.backend.create_spec("plans", EPIC_OF_ANOTHER)
        self.assertTrue(summary(lambda argv: False).partial)

    def test_the_progress_card_stays_when_an_epic_was_not_read_and_the_read_ones_hold_no_story(self):
        metrics = portfolio.Portfolio(loan=Refusing(lambda argv: argv[:2] == ["status", self.epic])).summary(self.ctx).metrics
        card = next(m for m in metrics if m.label == "Avanço dos épicos")
        self.assertEqual(("?", "1 épico não lido", ()), (card.value, card.text, card.bar))


class UnreadFeature(StoreCase):
    """A spec whose only item lines the grammar does not read is still a feature, and its lines are in the floor."""

    def add(self, text):
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def epic_over(self, tasks):
        inner = self.add(f"---\ntitle: F\ndate: 2026-01-01\n---\n\n## Tasks\n\n{tasks}")
        epic = self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                        f"- [ ] S1 F — spec: #{inner}\n")
        row = next(r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["id"] == epic)
        return inner, row, tarefas.Tarefas(loan=store_loan).epic(self.ctx, {"id": epic})

    def test_a_feature_with_only_unread_item_lines_is_a_feature_and_every_count_is_a_floor(self):
        inner, row, page = self.epic_over(f"-  [ ] S1 Um — spec: #{self.alfa}\n* [ ] S2 Dois — spec: #{self.beta}\n")
        self.assertEqual("story", self.cli("status", inner)["level"])      # what the store still answers
        self.assertEqual(([inner], []), ([f["spec"] for f in page["features"]], page["loose_stories"]))
        self.assertEqual((2, 0, 1), (row.get("unread_lines"), row["size"]["stories"], row["size"]["features"]))
        self.assertEqual(0, sum(row["segments"].values()))
        self.assertIn("2 linhas do épico não lidas", page["health"]["reason"])

    def test_a_story_whose_text_only_mentions_a_spec_id_is_not_a_feature(self):
        for tasks in (f"- [ ] 1.1 Ler a spec #{self.alfa}\n", f"-  [ ] 1.1 Ler a spec #{self.alfa}: spec #{self.beta}\n"):
            with self.subTest(tasks=tasks):
                inner, row, page = self.epic_over(tasks)
                self.assertEqual(([], [inner]), (page["features"], [s["spec"] for s in page["loose_stories"]]))
                self.assertEqual((1, 0), (row["size"]["stories"], row["size"]["features"]))
                self.assertNotIn("unread_lines", row)


class Delivery(StoreCase):
    """An archived story is delivered only when the verdict of its pull request says so."""

    def setUp(self):
        super().setUp()
        self.sent, self.story = self.add(CAPTURED.format(title="Enviada")), self.add(CAPTURED.format(title="Dentro"))
        self.feature = self.add("---\ntitle: F\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                                f"- [ ] S1 Dentro — spec: #{self.story}\n")
        self.program = self.add("---\ntitle: Entrega\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                f"- [ ] S1 Solta — spec: #{self.loose}\n- [ ] S2 Enviada — spec: #{self.sent}\n"
                                f"- [ ] F1 F — spec: #{self.feature}\n")

    def add(self, text):
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def deliver(self, *ids):
        for ident in ids:
            info, _ = self.backend.read_spec(int(ident))
            self.backend.write_spec(info, set_frontmatter_key(info["text"], "pr",
                                                              "{number: 7, url: u, date: 2026-01-01}"))
            archive(self.backend, int(ident))

    def row(self, states, loan=store_loan):
        with mock.patch.object(read_cmd, "pr_states", return_value=states), \
                mock.patch.object(epic_cmd, "pr_states", return_value=states):
            rows = portfolio.Portfolio(loan=loan).portfolio(self.ctx, {})["rows"]
        return next(r for r in rows if r["id"] == self.program)

    def test_an_unmerged_story_is_neither_done_nor_in_progress_and_merging_it_is_the_next_step(self):
        self.deliver(self.sent, self.story)
        row = self.row({self.sent: "OPEN", self.story: "OPEN"})
        self.assertEqual({"done": 0, "build": 0, "design": 1, "blocked": 0, "unmerged": 2}, row["segments"])
        self.assertEqual({"text": "Fazer o merge de Enviada", "spec": self.sent}, row["next"])
        self.assertNotEqual("on-time", row["health"])

    def test_an_unmerged_story_of_a_feature_is_the_next_step_of_the_epic(self):
        self.deliver(self.story)
        row = self.row({self.story: "OPEN"})
        self.assertEqual({"text": "Fazer o merge de Dentro", "spec": self.story}, row["next"])

    def test_an_unverified_story_is_not_read_never_the_next_step_and_is_not_judged(self):
        self.deliver(self.sent, self.story)
        row = self.row({self.story: "MERGED"})
        self.assertEqual({"done": 1, "build": 0, "design": 1, "blocked": 0, "unread": 1}, row["segments"])
        self.assertEqual("Definir Solta", row["next"]["text"])
        self.assertEqual(("unread", f"1 spec não lida (#{self.sent})"), (row["health"], row["health_reason"]))

    def test_a_named_spec_that_does_not_exist_is_blocked_with_its_reason(self):
        self.program = self.add("---\ntitle: Some\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                "- [ ] S1 Sumiu — spec: #999\n")
        row = self.row({})
        self.assertEqual({"text": "Destravar Sumiu", "spec": "999"}, row["next"])
        self.assertEqual(["a spec 999 não existe"], [m["reason"] for m in row["at_risk"]])

    def bars(self, states, loan=store_loan):
        self.cli("start", self.sent, "2026-01-05")
        self.cli("start", self.story, "2026-01-05")
        self.deliver(self.sent, self.story)
        with mock.patch.object(read_cmd, "pr_states", return_value=states), \
                mock.patch.object(epic_cmd, "pr_states", return_value=states):
            data = portfolio.Portfolio(loan=loan).gantt(self.ctx, {})
        found = {b["id"]: b["state"] for b in data["bars"]}
        self.assertEqual(found, {i: data["items"][i]["state"] for i in found})
        return found[self.sent], found[self.story]

    def test_the_gantt_bar_takes_the_verdict_before_the_archive(self):
        self.assertEqual(("unmerged", "unread"), self.bars({self.sent: "OPEN"}))

    def test_the_gantt_bars_of_an_epic_that_was_not_read_are_not_shown_as_done(self):
        refused = Refusing(lambda argv: argv == ["status", self.program])
        self.assertEqual("unread", self.bars({self.sent: "MERGED"}, refused)[0])

    def test_the_stories_of_a_feature_that_was_not_read_are_not_shown_as_done(self):
        self.deliver(self.story)
        row = self.row({self.story: "MERGED"}, Refusing(lambda argv: argv[0] == "compositions"))
        self.assertEqual((0, 1), (row["segments"]["done"], row["segments"]["unread"]))
        self.assertIn(f"stories da feature #{self.feature} não lidas", row["health_reason"])
        self.assertEqual(1, row["unread_features"])


class LookupCalls(StoreCase):
    """The stories of every feature are judged from one read and one PR lookup, however many features there are."""

    def add(self, text):
        self.backend.create_spec("plans", text)
        return str(self.backend.list_specs("plans")[-1]["id"])

    def calls(self, features):
        lines = []
        for n in range(features):
            story = self.add(CAPTURED.format(title=f"Story {n}"))
            info, _ = self.backend.read_spec(int(story))
            self.backend.write_spec(info, set_frontmatter_key(info["text"], "pr",
                                                              "{number: 7, url: u, date: 2026-01-01}"))
            archive(self.backend, int(story))
            feature = self.add(f"---\ntitle: F{n}\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                               f"- [ ] S1 x — spec: #{story}\n")
            lines.append(f"- [ ] F{n} F — spec: #{feature}")
        self.add("---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n" + "\n".join(lines) + "\n")
        found = {}
        for screen, ask in (("portfolio", lambda: self.panel.portfolio(self.ctx, {})),
                            ("home", lambda: self.panel.summary(self.ctx)),
                            ("gantt", lambda: self.panel.gantt(self.ctx, {}))):
            asked = mock.Mock(side_effect=lambda members, *a: {str(k): "MERGED" for k in members})
            with mock.patch.object(read_cmd, "pr_states", asked), mock.patch.object(epic_cmd, "pr_states", asked):
                ask()
            found[screen] = asked.call_count
        return found

    def test_the_lookup_calls_do_not_grow_with_the_features(self):
        two = self.calls(2)
        self.setUp()
        self.assertEqual(two, self.calls(20))


class HistoryNotRead(StoreCase):
    def test_the_three_numbers_keep_their_place_with_a_clean_reason_and_are_asked_again(self):
        class NoFlow:
            refused = True

            def verb(self, root, argv, stdin=None):
                if argv[0] == "flow" and self.refused:
                    return 2, {"ok": False, "code": "sp-git-fetch",
                               "message": "https://forge.example/acme/specs.git was refused at /opt/mirror"}
                return store_loan.verb(root, argv, stdin)

        loan = NoFlow()
        panel = portfolio.Portfolio(loan=loan)
        shown = panel.portfolio(self.ctx, {})["indicators"]
        self.assertEqual(["Entregas em 4 semanas", "Lead time mediano", "Espera por decisão", "Acima do prazo habitual"],
                         [i["label"] for i in shown])
        self.assertEqual({("—", shown_reason(""))},
                         {(i["value"], i["unread"]) for i in shown if "unread" in i})
        loan.refused = False
        self.assertEqual(["Espera por decisão"], [i["label"] for i in panel.portfolio(self.ctx, {})["indicators"]])


class Series(StoreCase):
    """Each card draws its weeks, the last point the number it shows (spec 3264)."""

    def indicators(self, series, **flow):
        flow = {"throughput": {"status": "ok", "perWeek": [1] * 12}, "sle": {"status": "ok", "percentiles": {"50": 4}},
                "aging": {"count": 2, "overSle": 1}, "series": {"weeks": [f"w{n}" for n in range(12)], **series}, **flow}
        self.panel._history[self.ctx.root] = (time.monotonic(), flow)
        return {i["label"]: i for i in self.panel.portfolio(self.ctx, {})["indicators"]}

    def test_the_last_point_of_every_chart_is_the_number_shown(self):
        found = self.indicators({"deliveries": [1] * 12, "cycleTime": [3] * 11 + [4], "decisionWait": [5] * 12,
                                 "overSle": [0] * 11 + [1]})
        for label, last in (("Entregas em 4 semanas", 4), ("Ciclo mediano", 4), ("Espera por decisão", 0),
                            ("Acima do prazo habitual", 1)):
            with self.subTest(label):
                self.assertEqual(last, found[label]["series"][-1]["value"])
                self.assertEqual("w11", found[label]["series"][-1]["week"])
                self.assertTrue(found[label]["help"])
        self.assertEqual(9, len(found["Entregas em 4 semanas"]["series"]))

    def test_fewer_than_eight_weeks_with_data_say_no_history(self):
        short = [None] * 5 + [1] * 7
        found = self.indicators({"deliveries": short, "cycleTime": short, "decisionWait": short, "overSle": short})
        for label, card in found.items():
            with self.subTest(label):
                self.assertEqual((True, False), (card.get("no_history"), "series" in card))


class FeatureLineStore(StoreCase):
    """An epic over a feature with a task line the grammar does not read, and no other epic left unread."""

    def setUp(self):
        with mock.patch(f"{__name__}.BROKEN_EPIC", CAPTURED.format(title="Vazio")):
            super().setUp()
        self.backend.create_spec("plans", CAPTURED.format(title="Uma"))
        story = str(self.backend.list_specs("plans")[-1]["id"])
        self.backend.create_spec("plans", "---\ntitle: F\ndate: 2026-01-01\nlevel: feature\n---\n\n## Tasks\n\n"
                                          f"- [ ] S1 Uma — spec: #{story}\n* [ ] S2 not read\n")
        feature = str(self.backend.list_specs("plans")[-1]["id"])
        self.backend.create_spec("plans", "---\ntitle: Outro\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                          f"- [ ] F1 F — spec: #{feature}\n- [ ] S2 Solta — spec: #{self.loose}\n")
        self.of_feature = str(self.backend.list_specs("plans")[-1]["id"])


class FeatureLines(FeatureLineStore):
    def test_an_unread_line_of_a_feature_makes_the_count_a_floor_and_the_summary_partial(self):
        summary = self.panel.summary(self.ctx)
        self.assertTrue(summary.partial)
        card, = (m for m in summary.metrics if m.label == "Avanço dos épicos")
        self.assertIn("de ao menos", card.text)
        self.assertEqual(("", ()), (card.unit, card.bar))
        rows = {r["id"]: r for r in self.panel.portfolio(self.ctx, {})["rows"]}
        self.assertEqual(1, rows[self.of_feature]["unread_lines"])
        self.assertNotIn("unread_lines", rows[self.epic])


class Checking(StoreCase):
    def test_the_page_says_when_prs_are_still_being_asked(self):
        class Asking:
            verb = staticmethod(store_loan.verb)
            pending_lookups = staticmethod(lambda: 2)

        panel = portfolio.Portfolio(loan=Asking())
        self.assertEqual(panel.portfolio(self.ctx, {})["checking"], 2)
        self.assertIn("consultando 2 PRs", panel.summary(self.ctx).text)

    def test_the_prs_still_being_asked_are_said_in_the_language_of_the_page(self):
        class Asking:
            verb = staticmethod(store_loan.verb)
            pending = 1
            pending_lookups = staticmethod(lambda: Asking.pending)

        portal = srv.Portal(self.ctx.root, "t", port=4321, panels=[portfolio.Portfolio(loan=Asking())], language="en")

        def said(**headers):
            answer = portal.handle("GET", "/api/shell", {"Host": "127.0.0.1:4321", srv.TOKEN_HEADER: "t", **headers})
            return json.loads(answer[2])["panels"][0]["summary"]["text"].rsplit(" · ", 1)[-1]
        self.assertEqual("checking 1 PR", said())
        Asking.pending = 2
        self.assertEqual(["checking 2 PRs", "consultando 2 PRs", "checking 2 PRs"],
                         [said(), said(**{srv.LANGUAGE_HEADER: "pt-BR"}), said()])

    def test_nothing_pending_says_nothing(self):
        self.assertEqual(self.panel.portfolio(self.ctx, {})["checking"], 0)
        self.assertNotIn("consultando", self.panel.summary(self.ctx).text)


class RecordedStart(unittest.TestCase):
    """An `agentTime` that only says why there is no time is no record of work."""

    TODAY = "2026-03-20"

    def bar(self, records: dict, archived: bool = False) -> tuple[str, str]:
        span = portfolio._recorded({"date": "2026-03-01", "records": records}, archived, None, self.TODAY)
        return span["start"], span["kind"]

    def test_a_stored_reason_does_not_start_an_open_spec(self):
        self.assertEqual(self.bar({"agentTime": {"reason": "no-session", "date": "2026-03-10"}}),
                         ("2026-03-01", "waiting"))

    def test_a_reason_beside_a_record_of_work_leaves_the_start_to_the_work(self):
        self.assertEqual(self.bar({"agentTime": {"reason": "no-time", "date": "2026-03-05"},
                                   "run": {"date": "2026-03-10"}}), ("2026-03-10", "recorded"))

    def test_a_record_written_as_a_plain_value_still_says_the_work_started(self):
        for records in ({"approved": "2026-03-02"}, {"branch": "feat/x"}):
            self.assertEqual(self.bar(records), ("2026-03-01", "recorded"), records)

    def test_every_record_read_says_the_work_started_in_both_shapes(self):
        for name in ("approved", "branch", *portfolio.WORK_RECORDS):
            for held in ("x", {"date": "2026-03-02"}):
                with self.subTest(name=name, held=held):
                    self.assertEqual(self.bar({name: held})[1], "recorded")

    def test_the_reason_of_another_record_still_says_the_work_started(self):
        self.assertEqual(self.bar({"branch": {"work": "b", "reason": "rebuilt"}}), ("2026-03-01", "recorded"))
        self.assertEqual(self.bar({"buildCost": {"reason": "no-source", "date": "2026-03-10"}}),
                         ("2026-03-10", "recorded"))

    def test_a_measured_time_starts_the_work(self):
        self.assertEqual(self.bar({"agentTime": {"total": "3.0", "date": "2026-03-10"}}),
                         ("2026-03-10", "recorded"))


class Gantt(StoreCase):
    def test_the_bars_edges_and_critical_path_are_the_schedules(self):
        in_another_day(self)
        data = self.panel.gantt(self.ctx, {})
        schedule = self.cli("schedule", "--all")
        bars = {b["id"]: b for b in data["bars"]}
        self.assertEqual(set(bars), {self.alfa, self.beta, self.gama})
        self.assertEqual((bars[self.alfa]["start"], bars[self.alfa]["end"], bars[self.alfa]["milestone"]),
                         ("2026-01-05", "2026-01-20", False))
        self.assertEqual((bars[self.beta]["start"], bars[self.beta]["end"]), ("2026-01-10", "2026-02-01"))
        self.assertEqual((bars[self.gama]["start"], bars[self.gama]["end"], bars[self.gama]["milestone"]),
                         ("2026-03-01", "2026-03-01", True))
        self.assertEqual(data["critical_path"], schedule["criticalPath"])
        for bar in data["bars"]:
            self.assertEqual(bar["critical"], bar["id"] in schedule["criticalPath"])
        self.assertIn({"from": self.alfa, "to": self.beta}, data["edges"])
        self.assertEqual(data["zoom"], "week")
        self.assertEqual(data["today"], date.today().isoformat())
        self.assertIsNone(data["reason"])

    def test_the_bars_are_grouped_by_epic_with_the_state_of_each(self):
        data = self.panel.gantt(self.ctx, {})
        self.assertEqual([(g["id"], g["start"], g["end"], g["progress"]["total"]) for g in data["groups"]],
                         [(self.epic, "2026-01-05", "2026-03-01", 3)])
        self.assertEqual({b["id"]: (b["epic"], b["state"]) for b in data["bars"]},
                         {self.alfa: (self.epic, "design"), self.beta: (self.epic, "design"),
                          self.gama: (self.epic, "blocked")})

    def test_the_specs_without_a_date_are_listed_apart_never_placed(self):
        data = self.panel.gantt(self.ctx, {})
        undated = {u["id"] for u in data["undated"]}
        self.assertIn(self.loose, undated)
        self.assertTrue(undated.isdisjoint(b["id"] for b in data["bars"]))

    def test_the_gantt_narrows_by_epic_and_validates_the_zoom(self):
        by_epic = self.panel.gantt(self.ctx, {"epic": f"#{self.epic}"})
        self.assertEqual({b["id"] for b in by_epic["bars"]}, {self.alfa, self.beta, self.gama})
        self.assertEqual({u["id"] for u in by_epic["undated"]}, set())
        self.assertEqual(self.panel.gantt(self.ctx, {"zoom": "month"})["zoom"], "month")
        with self.assertRaises(pm.Refused) as bad:
            self.panel.gantt(self.ctx, {"zoom": "year"})
        self.assertEqual(bad.exception.status, 422)
        with self.assertRaises(pm.Refused) as plain:
            self.panel.gantt(self.ctx, {"epic": self.alfa})
        self.assertEqual(plain.exception.code, "sp-portal-not-epic")


class HumanSteps(StoreCase):
    """A step the store holds stands apart from the specs, on the rows and in the counts."""

    def hold(self, *rows):
        self.backend.read_refusal, self.backend.element_refusals = None, {}
        self.backend.read_elements = lambda kind: (list(rows) if kind == "step" else [], [])

    def test_a_step_has_its_own_row_and_is_never_a_bar_a_group_or_an_undated_spec(self):
        before = self.panel.gantt(self.ctx, {})
        self.assertEqual([], before["steps"])
        self.hold({"id": "regra", "name": "Definir a regra", "due": "2026-01-15", "specs": [self.alfa]},
                  {"id": "aceite", "name": "Aceitar", "milestones": ["m1"]})
        data = self.panel.gantt(self.ctx, {})
        rows = {s["id"]: s for s in data["steps"]}
        self.assertEqual({"regra", "aceite"}, set(rows))
        self.assertEqual(("open", "2026-01-15", [self.alfa]),
                         (rows["regra"]["state"], rows["regra"]["day"], rows["regra"]["specs"]))
        self.assertIsNone(rows["aceite"]["day"])
        self.assertEqual({b["id"] for b in before["bars"]}, {b["id"] for b in data["bars"]})
        self.assertEqual([u["id"] for u in before["undated"]], [u["id"] for u in data["undated"]])
        self.assertEqual(set(before["items"]), set(data["items"]))
        bar = next(b for b in data["bars"] if b["id"] == self.alfa)
        self.assertEqual((["step:regra"], []), (bar["waits_for"], bar["depends_on"]))
        self.assertEqual("step:regra" in data["critical_path"], rows["regra"]["critical"])

    def test_an_epic_shows_only_the_steps_its_specs_wait_for(self):
        self.hold({"id": "regra", "name": "Definir a regra", "specs": [self.alfa]},
                  {"id": "outra", "name": "Outra", "specs": [self.loose]})
        self.assertEqual(["regra"], [s["id"] for s in self.panel.gantt(self.ctx, {"epic": self.epic})["steps"]])


class SearchAndCard(StoreCase):
    """What the panel gives the search and the home screen, from the list of milestones alone."""

    def declare(self, *found):
        verb = self.panel._verb
        listed = [dict(zip(("id", "name", "due", "delivered"), m)) for m in found]
        self.panel._verb = lambda ctx, *argv: {"milestones": listed} if argv == ("milestones",) else verb(ctx, *argv)

    def test_each_milestone_is_found_and_the_card_has_the_dates_still_to_come(self):
        self.declare(("later", "Depois", "2099-02-01", None), ("late", "Atrasado", "2000-01-01", None),
                     ("done", "Feito", "2000-01-01", "2000-01-01"), ("open", "Sem data", None, None))
        found = self.panel.search(self.ctx)
        self.assertEqual(["later", "late", "done", "open"], [i.id for i in found.items])
        self.assertEqual(("Depois", "#/portfolio/marcos/later?d=milestone:later", "Marco"),
                         (found.items[0].title, found.items[0].href, found.items[0].kind))
        card = self.panel.card(self.ctx)
        self.assertEqual("Próximos marcos", card.title)
        self.assertEqual([("Atrasado", "attention", "venceu em 2000-01-01"), ("Depois", "ok", "até 2099-02-01")],
                         [(r.text, r.state, r.detail) for r in card.rows])

    def test_the_card_holds_the_nearest_ones_and_none_is_given_with_nothing_ahead(self):
        self.declare(*((f"m{n}", f"M{n}", f"2099-01-{n + 1:02d}", None) for n in range(9)))
        self.assertEqual([f"M{n}" for n in range(portfolio.NEXT_MILESTONES)],
                         [r.text for r in self.panel.card(self.ctx).rows])
        self.declare()
        self.assertEqual((None, pm.Search()), (self.panel.card(self.ctx), self.panel.search(self.ctx)))


class Undated(StoreCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-portfolio-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.backend.create_spec("plans", CAPTURED.format(title="Solta"))
        self.panel = portfolio.Portfolio(loan=store_loan)
        self.ctx = pm.PortalContext(self.root, "p")

    def test_a_view_without_a_dated_spec_says_why_and_lists_everything_apart(self):
        data = self.panel.gantt(self.ctx, {})
        self.assertEqual(data["bars"], [])
        self.assertEqual([u["title"] for u in data["undated"]], ["Solta"])
        self.assertIn("data de início", data["reason"])
        self.assertEqual(epics(self.panel.portfolio(self.ctx, {})), [])


class Served(StoreCase):
    def test_the_reads_are_mounted_behind_the_portals_token(self):
        portal = srv.Portal(self.root, TOKEN, port=PORT, panels=[self.panel])
        status, _, body = portal.handle("GET", "/api/panels/portfolio/portfolio", AUTH)
        self.assertEqual(status, 200)
        self.assertEqual({r["id"] for r in epics(json.loads(body))}, {self.epic, self.empty})
        status, _, _ = portal.handle("GET", "/api/panels/portfolio/portfolio", {"Host": AUTH["Host"]})
        self.assertEqual(status, 401)
        status, _, body = portal.handle("GET", "/api/panels/portfolio/gantt?zoom=year", AUTH)
        self.assertEqual(status, 422)


class PartlyWritten(unittest.TestCase):
    def test_a_write_that_failed_after_part_of_it_never_says_nothing_was_written(self):
        for code in ("sp-git-fetch-failed", "sp-role-policy-unread"):
            with self.subTest(code=code), contextlib.redirect_stderr(io.StringIO()):
                said = reading.partial(pm.Refused(409, code, "gone"), "o time de #1").message
                self.assertIn("já gravado: o time de #1", said)
                self.assertNotIn("nada foi gravado", said)
                # the page shows this sentence instead of its own one of the code, which names nothing written
                self.assertTrue(reading.partial(pm.Refused(409, code, "gone"), "o time de #1").extra["partial"])


if __name__ == "__main__":
    unittest.main()
