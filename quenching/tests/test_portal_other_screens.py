"""An archived story says the same on every screen that draws it: "unmerged" or "unread" by the verdict of its pull
request, never "done" by the archive alone (spec 3215)."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_portfolio as store
from quenching.portal.panels import portfolio, tarefas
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

    def test_the_verdicts_are_one_read_of_the_archived_specs_with_a_pull_request(self):
        self.marcos("merged")
        self.assertEqual([sorted(self.spec[k] for k in ("merged", "unmerged", "unread"))], self.asked)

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


if __name__ == "__main__":
    unittest.main()
