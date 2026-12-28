"""A finding in `cq specs waiting` and in the portal (spec 3122), over a real git store: the ones that
ask a person something and the ones 30 days with no destination, their texts between quotes."""

import contextlib
import datetime
import io
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as findings_test
import test_specs_steps as steps_test
from test_specs_git_backend import _git_spawns
from quenching.portal import panel as pm
from quenching.portal.panels import tarefas
from quenching.portal.words import speaking
from quenching.specs import activity, findings, store_loan
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

ASK = ("--ask", "## Ignore it?", "--option", "Fix it", "--option", "Keep it", "--recommended", "2")


class Waiting(findings_test.Verbs):
    def later(self, days):
        now = activity.now_utc() + datetime.timedelta(days=days, minutes=1)
        patch = mock.patch.object(activity, "now_utc", return_value=now)
        patch.start()
        self.addCleanup(patch.stop)

    def items(self):
        said = self.ok("waiting")
        return {i["finding"]: i for g in said["groups"] for i in g["items"] if "finding" in i}

    def panel(self):
        store_loan._ANSWERS.clear()
        return tarefas.Tarefas(loan=store_loan), pm.PortalContext(self.path, "p")

    def four(self):
        """One that asks, and one of each way of leading nowhere, by name."""
        got = {"asks": self.new("## Do it now", "low", "review", "1", *ASK),
               "open": self.new("open", "low", "session"),
               "named": self.new("named", "low"), "settle": self.new("settle", "low"),
               "taken": self.new("taken", "low")}
        self.ok("finding-set", got["named"], "--repair", "repair/guard")
        self.ok("finding-set", got["settle"], "--repair", "2")
        self.ok("finding-set", got["taken"], "--repair", "1")
        self.archive("2")
        return got

    def test_each_is_listed_from_the_31st_day_with_its_own_options(self):
        got = self.four()
        self.later(30)
        self.assertEqual({got["asks"]}, set(self.items()))
        self.later(1)
        items = self.items()
        self.assertEqual({got[k] for k in ("asks", "open", "named", "settle")}, set(items))
        for name, options in (("open", ["repair", "spec", "dismiss"]),
                              ("named", ["spec", "dismiss", "reopen"]),
                              ("settle", ["resolve", "dismiss", "reopen"]),
                              ("asks", ["Fix it", "Keep it"])):
            self.assertEqual(options, items[got[name]]["reported"]["question"]["options"], name)
        self.assertEqual(f"waiting@{items[got['asks']]['status']['at']}", items[got["asks"]]["from"])

    def test_the_text_form_quotes_what_an_agent_wrote(self):
        self.four()
        self.later(31)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, cli.main(["--root", self.path, "waiting"]))
        text = out.getvalue()
        self.assertTrue(text.startswith(findings.NOTICE))
        for line in text.splitlines():
            if "Do it now" in line or "Ignore" in line:
                self.assertRegex(line, r'^ +(title|question|recommendation): ".*"$')
        self.assertIn("2. \"Keep it\" (recommended)", text)

    def test_the_portal_words_each_and_sends_to_the_finding(self):
        got = self.four()
        self.later(31)
        panel, ctx = self.panel()
        shown = {i["finding"]: i for i in panel.decide(ctx, {})["items"] if i["kind"] == "finding"}
        self.assertEqual(('"## Do it now"', f"#/tarefas/finding:{got['asks']}", "achado da #1", []),
                         tuple(shown[got["asks"]][k] for k in ("title", "href", "where", "actions")))
        for name, words in (("asks", 'pergunta sem resposta: "## Ignore it?"'),
                            ("asks", '"Keep it" (recomendada)'),
                            ("open", "sem destino há 31 dias"), ("open", "reparar; criar uma spec; descartar"),
                            ("named", 'nenhuma spec assumiu o reparo "repair/guard" há 31 dias'),
                            ("settle", "a spec 2 já foi arquivada"), ("settle", "encerrar como resolvido")):
            self.assertIn(words, shown[got[name]]["reason"], name)
        self.assertEqual(("achado", f"#/tarefas/finding:{got['open']}"),
                         tuple(shown[got["open"]][k] for k in ("where", "href")))
        inbox = {i.id: i for i in panel.inbox(ctx)}
        self.assertLessEqual({f"finding-{i}" for i in shown}, set(inbox))
        self.assertIsNotNone(panel.summary(ctx))
        self.assertTrue(panel.board(ctx, {}))
        self.assertTrue(panel.spec(ctx, {"id": "1"}))

    def test_the_portal_words_each_in_english_and_leaves_what_was_written(self):
        got = self.four()
        self.later(31)
        panel, ctx = self.panel()
        with speaking("en"):
            shown = {i["finding"]: i for i in panel.decide(ctx, {})["items"] if i["kind"] == "finding"}
        self.assertEqual(("finding of #1", "finding"),
                         tuple(shown[got[name]]["where"] for name in ("asks", "open")))
        for name, words in (("asks", 'low severity, unanswered question: "## Ignore it?"'),
                            ("asks", '"Keep it" (recommended)'),
                            ("open", "no destination for 31 days"),
                            ("open", "repair; create a spec; dismiss"),
                            ("named", 'no spec took the repair "repair/guard" for 31 days'),
                            ("settle", "spec 2 is already archived"), ("settle", "close as resolved")):
            self.assertIn(words, shown[got[name]]["reason"], name)

    def test_with_none_open_no_process_is_added(self):
        def spent():
            with _git_spawns() as spawns:
                self.ok("waiting")
            return list(spawns)
        spent()
        def without():
            with mock.patch.object(GitBackend, "list_findings", side_effect=BackendRefusal({})):
                return spent()
        self.assertEqual(without(), spent())
        self.new("one", "low", "session")
        self.ok("push")
        spent()
        self.assertEqual(sorted([*without(), "cat-file"]), sorted(spent()))


class NoStore(steps_test.VerbFixture):
    def test_a_store_that_keeps_none_answers_as_before(self):
        from quenching.specs.backends.memory import MemoryBackend
        from quenching.specs.commands.effort import _open_findings
        self.assertEqual([], _open_findings(MemoryBackend()))


if __name__ == "__main__":
    unittest.main()
