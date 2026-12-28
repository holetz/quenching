"""An archived story says the same on every screen that draws it: "unmerged" or "unread" by the verdict of its pull
request, never "done" by the archive alone (spec 3215)."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_portfolio as store
from quenching.portal.panels import marcos, portfolio, tarefas
from quenching.specs import store_loan
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands import read as read_cmd
from quenching.specs.parse.fields import set_frontmatter_key
from test_portal_honest_read import Refusing
from test_specs_epics import archive

PR = "{number: %s, url: u, date: 2026-01-01}"


class Archived(store.StoreCase):
    """Four archived stories, each in a milestone of its own: merged, unmerged, unread and one with no `pr`."""

    KINDS = ("merged", "unmerged", "unread", "bare")

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {
                "milestones": [{"id": k, "name": k, "due": "2099-01-01"} for k in (*self.KINDS, "both")],
                "projects": [{"id": "p", "name": "P", "milestones": list(self.KINDS)}]}}, handle)
        self.spec = {}
        for number, kind in enumerate(self.KINDS, 1):
            extra = f"date: 2026-01-01\nmilestones: [{kind}{', both' if kind in ('unmerged', 'unread') else ''}]"
            text = store.CAPTURED.format(title=kind.capitalize()).replace("date: 2026-01-01", extra)
            self.backend.create_spec("plans", text)
            spec = str(self.backend.list_specs("plans")[-1]["id"])
            self.cli("start", spec, "2026-01-05")
            self.cli("end", spec, "2026-01-20")
            if kind != "bare":
                info, _ = self.backend.read_spec(int(spec))
                self.backend.write_spec(info, set_frontmatter_key(info["text"], "pr", PR % number))
            archive(self.backend, int(spec), "done")
            self.spec[kind] = spec
        answers = {self.spec["merged"]: "MERGED", self.spec["unmerged"]: "OPEN"}
        self.asked = []

        def states(members, *_args, **_kwargs):
            self.asked.append(sorted(members))
            return {k: answers[k] for k in members if k in answers}

        for module in (epic_cmd, read_cmd):
            patched = mock.patch.object(module, "pr_states", states)
            patched.start()
            self.addCleanup(patched.stop)

    def marcos(self, ident, panel=None):
        return (panel or self.panel).marcos(self.ctx, {"id": ident})["selected"]


class MarcosAndProjeto(Archived):
    def test_marcos_says_the_verdict_and_counts_it_as_remaining(self):
        for kind, step, done in (("merged", "done", 1), ("unmerged", "unmerged", 0), ("unread", "unread", 0),
                                 ("bare", "done", 1)):
            with self.subTest(kind=kind):
                selected = self.marcos(kind)
                self.assertEqual([(self.spec[kind], step)], [(r["id"], r["step"]) for r in selected["rows"]])
                self.assertEqual((done, 1 - done), (selected["totals"]["done"], selected["totals"]["remaining"]))
                self.assertEqual("delivered" if done else None, (selected["situation"] or {}).get("key"))

    def test_the_verdicts_of_every_milestone_are_one_read_with_no_listing_of_the_store(self):
        reads = []

        class Watching:
            @staticmethod
            def verb(root, argv, stdin=None):
                reads.append(argv)
                return store_loan.verb(root, argv, stdin)

        marcos.Milestones(portfolio.Portfolio(loan=Watching())._verb, self.ctx,
                          portfolio.Portfolio(loan=store_loan)._verb(self.ctx, "config"))
        self.assertEqual([["verdicts", *sorted(self.spec.values())]], [a for a in reads if a[0] in ("verdicts", "list")])

    def test_a_milestone_with_an_unmerged_or_unread_story_asks_no_forecast_and_says_why(self):
        asked = []

        class Watching:
            @staticmethod
            def verb(root, argv, stdin=None):
                asked.extend(argv[2:3] if argv[0] == "forecast" else ())
                return store_loan.verb(root, argv, stdin)

        panel = portfolio.Portfolio(loan=Watching())
        for kind, why in (("unmerged", "há story com pull request sem merge."), ("unread", "há story ainda não lida."),
                          ("both", "há story com pull request sem merge e story ainda não lida."),
                          ("merged", None), ("bare", None)):
            with self.subTest(kind=kind):
                selected = self.marcos(kind, panel)
                self.assertEqual(why and "Sem previsão: " + why, selected["forecast_off"])
                self.assertIsNone(selected["forecast"])
        self.assertEqual([], asked)     # the others are delivered: no date is asked for them either

    def test_a_refused_read_leaves_them_unread(self):
        panel = portfolio.Portfolio(loan=Refusing(lambda argv: argv[:1] == ["verdicts"]))
        self.assertEqual(["unread"], [r["step"] for r in self.marcos("merged", panel)["rows"]])
        self.assertEqual(["done"], [r["step"] for r in self.marcos("bare", panel)["rows"]])     # it has no `pr`

    def test_projeto_says_the_same_in_its_totals_and_milestones(self):
        found = self.panel.projeto(self.ctx, {"id": "p"})
        selected = found["selected"]
        self.assertEqual({"total": 4, "done": 2, "remaining": 2, "blocked": 0}, selected["totals"])
        self.assertEqual({"merged": 1, "unmerged": 0, "unread": 0, "bare": 1, "both": 0},
                         {m["id"]: m["totals"]["done"] for m in selected["milestones"]})
        shown = [*selected["loose"], *(s for m in selected["milestones"] for s in m["specs"])]
        self.assertEqual({self.spec["unmerged"]: "unmerged", self.spec["unread"]: "unread"},
                         {s["id"]: s["state"] for s in shown})
        self.assertEqual(0, found["checking"])


class BoardSpecPageAndGantt(Archived):
    def board(self, refuse=False):
        events = [{"at": f"{tarefas.today()}T12:00:00Z", "spec": int(s), "kind": "archive"} for s in self.spec.values()]

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)
            pending_lookups = staticmethod(lambda: 2)

            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] == "activity":
                    return 0, {"count": len(events), "omitted": 0, "events": events}
                if refuse and argv[0] == "verdicts":
                    return 2, {"ok": False, "code": "sp-git-fetch", "message": "no"}
                return store_loan.verb(root, argv, stdin)

        return tarefas.Tarefas(loan=Feed())

    def done(self, panel):
        data = panel.board(self.ctx, {})
        lane, = (one for one in data["lanes"] if one["lane"] == "done")
        return data, lane, {c["id"]: c.get("verdict") for c in data["done"]}

    def test_the_board_keeps_the_card_with_its_word_and_out_of_the_done_counts(self):
        panel = self.board()
        data, lane, cards = self.done(panel)
        self.assertEqual({self.spec["merged"]: None, self.spec["unmerged"]: "unmerged",
                          self.spec["unread"]: "unread", self.spec["bare"]: None}, cards)
        self.assertEqual((2, True, 2), (lane["count"], lane["floor"], data["checking"]))
        metric, = (m for m in panel.summary(self.ctx).metrics if m.label == "Concluídas")
        self.assertEqual(("ao menos 2", "nos últimos 7 dias · consultando 2 PRs"), (metric.value, metric.text))

    def test_a_refused_read_leaves_every_looked_up_card_unread(self):
        _, lane, cards = self.done(self.board(refuse=True))
        self.assertEqual((1, ["unread"] * 3), (lane["count"], sorted(v for v in cards.values() if v)))

    def test_the_home_feed_calls_a_spec_done_only_when_merged_and_asks_only_for_what_it_shows(self):
        titles = {e.href.rsplit(":", 1)[1]: e.title for e in self.board().today(self.ctx)}
        self.assertEqual({self.spec["merged"]: "Spec concluída", self.spec["unmerged"]: "Spec arquivada sem merge",
                          self.spec["unread"]: "Spec arquivada, pull request não lido",
                          self.spec["bare"]: "Spec concluída"}, titles)
        self.asked.clear()
        with mock.patch.object(tarefas, "MAX_TODAY", 2):        # the two newest: no `pr`, and unread
            self.assertEqual(2, len(self.board().today(self.ctx)))
        self.assertEqual([[self.spec["unread"]]], self.asked)

    def test_the_spec_page_ends_its_trail_on_the_verdict(self):
        panel = tarefas.Tarefas(loan=store_loan)
        for kind, step, state, title in (("merged", "done", "done", "Concluída"),
                                         ("unmerged", "unmerged", "current", "Sem merge"),
                                         ("unread", "unread", "current", "Não lida"),
                                         ("bare", "done", "done", "Concluída")):
            with self.subTest(kind=kind):
                page = panel.spec(self.ctx, {"id": self.spec[kind]})
                self.assertEqual((step, state, title),
                                 (page["lane"], page["trail"][-1]["state"], page["trail"][-1]["title"]))
                (milestone,) = (m for m in page["milestones"] if m["id"] == kind)
                self.assertEqual(step not in ("done",), bool(milestone["forecast_off"]))

    def test_a_dependency_row_says_the_verdict(self):
        for kind in ("merged", "unmerged", "unread"):
            self.cli("depends", "--spec", self.alfa, "--add", self.spec[kind])
        page = tarefas.Tarefas(loan=store_loan).spec(self.ctx, {"id": self.alfa})
        self.assertEqual({self.spec["merged"]: "done", self.spec["unmerged"]: "unmerged",
                          self.spec["unread"]: "unread"}, {r["id"]: r["lane"] for r in page["depends_on"]})

    def test_a_loose_gantt_bar_says_the_verdict(self):
        found = self.panel.gantt(self.ctx, {})
        states = {b["id"]: b["state"] for b in found["bars"]}
        for kind, state in (("merged", "done"), ("unmerged", "unmerged"), ("unread", "unread"), ("bare", "done")):
            with self.subTest(kind=kind):
                self.assertEqual((state, state), (states[self.spec[kind]], found["items"][self.spec[kind]]["state"]))
        self.assertEqual(0, found["checking"])


if __name__ == "__main__":
    unittest.main()
