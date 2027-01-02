"""The panel contract of the new portal (`quenching.portal.panel`, spec 2691)."""
import contextlib
import io
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import panel as pm
from quenching.portal import words


class Tiny(pm.Panel):
    id = "tiny"
    title = "Tiny"
    section = "work"
    screen = True
    source = "the store"
    cli = "cq specs list"

    def reads(self):
        return {"b": lambda ctx, q: 1, "a": lambda ctx, q: 2}

    def writes(self):
        return {"note": pm.Action(lambda ctx, body: {}, action="capture")}


class Contract(unittest.TestCase):
    def test_the_heaviest_state_wins_and_none_is_ok(self):
        self.assertEqual(pm.heaviest([]), "ok")
        self.assertEqual(pm.heaviest(["ok", "attention", "running"]), "attention")
        self.assertEqual(pm.weight("nonsense"), pm.weight("unknown"))

    def test_a_summary_refuses_an_unknown_state_and_a_negative_count(self):
        with self.assertRaises(ValueError):
            pm.Summary("great")
        with self.assertRaises(ValueError):
            pm.Summary("ok", waiting=-1)
        self.assertEqual(pm.Summary("attention", 2, "two").payload()["waiting"], 2)

    def test_an_action_names_a_role_policy_action(self):
        with self.assertRaises(ValueError):
            pm.Action(lambda ctx, body: None, action="operator")
        from quenching.specs import roles
        self.assertEqual(pm.ACTIONS, roles.ACTIONS)
        self.assertEqual(pm.HOST_WRITES, (*roles.ACTIONS, roles.REQUEST, "rank"))       # `rank` has no effect
        self.assertEqual((pm.REQUEST, ("request",)), (roles.REQUEST, pm.Action(print, "", opens="request").needs({})))
        for wrong in ({"action": "capture", "opens": "request"}, {"action": "", "opens": "capture"}):
            with self.assertRaises(ValueError):
                pm.Action(print, **wrong)

    def test_an_empty_action_is_a_write_the_role_policy_does_not_cover(self):
        self.assertEqual(pm.Action(lambda ctx, body: None, action="").action, "")

    def test_describe_lists_reads_and_writes_sorted_and_the_screen_route(self):
        described = Tiny().describe()
        self.assertEqual((described["reads"], described["writes"], described["screen"]),
                         (["a", "b"], ["note"], "/screens/tiny.js"))
        self.assertEqual(pm.check(Tiny()), None)

    def test_a_panel_without_links_is_one_entry_of_the_navigation(self):
        self.assertEqual(Tiny().describe()["links"], [{"view": "", "title": "Tiny", "icon": "panel"}])

        class Two(Tiny):
            links = (pm.Link("", "Um", "board"), pm.Link("b", "Dois", "gantt"))
        self.assertEqual([link["view"] for link in Two().describe()["links"]], ["", "b"])

    def test_the_metrics_and_the_events_are_plain_json(self):
        metric = pm.Metric("Specs", "4", "decisões suas", source="cq specs rank", bar=(("ok", 2),), waits=True)
        self.assertEqual(pm.Summary("ok", metrics=(metric,)).payload()["metrics"][0]["value"], "4")
        self.assertEqual(pm.Event("2026-01-01T00:00:00Z", "Spec aprovada").payload()["state"], "unknown")
        self.assertEqual(Tiny().today(pm.PortalContext("/tmp", "p")), [])

    def test_check_names_what_breaks_the_contract(self):
        class Bad(pm.Panel):
            id, title, section = "Bad", "Bad", "work"
        self.assertIn("lower-case", pm.check(Bad()))
        Bad.id, Bad.section = "bad", "engineering"
        self.assertIn("section must be one of", pm.check(Bad()))
        Bad.section, Bad.title = "work", ""
        self.assertIn("no title", pm.check(Bad()))
        self.assertIn("is not a", pm.check(object()))

    def test_an_inbox_item_is_plain_json(self):
        item = pm.InboxItem("tiny", "1", "One", action={"label": "Aprovar", "write": "approve"})
        self.assertEqual(item.payload()["action"]["write"], "approve")

    def test_a_refusal_carries_status_code_and_message(self):
        refused = pm.Refused(409, "sp-stale", words.tr("the spec changed"))
        self.assertEqual((refused.status, refused.code, str(refused)), (409, "sp-stale", "the spec changed"))

    def test_a_refusal_carries_extra_body_fields(self):
        refused = pm.Refused(409, "sp-x", words.tr("no"), {"remedy": "do y"})
        self.assertEqual(refused.extra, {"remedy": "do y"})

    def test_words_the_portal_did_not_write_are_printed_and_hidden_with_their_extra(self):
        with contextlib.redirect_stderr(io.StringIO()) as out:
            refused = pm.Refused(409, "sp-x", "fatal: https://forge.example/x.git",
                                 {"remedy": "https://forge.example/x.git", "created": ["1"]})
        self.assertEqual(("o store recusou o pedido; o detalhe está no terminal do portal", {"created": ["1"]}),
                         (refused.message, refused.extra))
        self.assertIn("forge.example", out.getvalue())
        self.assertEqual(pm.Refused(400, "sp-x", "no").extra, {})

    def test_the_contract_never_imports_another_pillar(self):
        source = pm.__file__
        with open(source, encoding="utf-8") as stream:
            text = stream.read()
        self.assertNotIn("quenching.specs", text.replace("quenching.specs.roles.ACTIONS", ""))


if __name__ == "__main__":
    unittest.main()
