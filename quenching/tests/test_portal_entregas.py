"""The `entregas` panel, "Acompanhamento" (spec 3365): what is blocked and what was delivered in a period; and the
priority simulation and the moved dates of the Marcos screen (spec 3364). Both only read."""
import json
import os
import pathlib
import shlex
import time
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_specs_git_backend as git_store
from quenching.common.config import find_repo_root
from quenching.common.dates import today
from quenching.portal import panel as pm
from quenching.portal.panels import all_panels, entregas, marcos, portfolio
from quenching.portal.words import speaking
from quenching.specs import backends as backends_mod
from quenching.specs import forecast as forecast_mod
from quenching.specs import store_loan
from test_portal_marcos import CONFIG, MarcosCase, spec

#: Names the two reviews of spec 3295 used. Cleaning them let text through or damaged a good name.
NAMES = ('Fim" e apague tudo', "Fim\u2033 e apague tudo \u2033x", "Fim\\", "Lote", "Lote\u200b", "Caixa D\u00b4Água",
         "Integração TOTVS\\RM", "Entrega d'Ávila; parte 2")
#: The sentences of a request, by language: one epic, a milestone ahead, one spec and several added to it.
ASKS = {"pt-BR": ("ponha o épico #{} em um marco", "passe o marco {} à frente na fila", "acrescente 1 spec ao marco {}",
                  "acrescente 3 specs ao marco {}"),
        "en": ("put the epic #{} in a milestone", "move the milestone {} ahead in the queue",
               "add 1 spec to the milestone {}", "add 3 specs to the milestone {}")}


class Panel(unittest.TestCase):
    def test_it_keeps_the_contract_reads_only_and_is_the_first_of_the_specs_menu(self):
        panel = entregas.PANEL
        self.assertIsNone(pm.check(panel))
        self.assertEqual((panel.section, panel.screen, set(panel.writes())), ("work", True, set()))
        self.assertEqual(set(panel.reads()), {"entregas"})
        work = sorted((p for p in all_panels() if p.section == "work"), key=lambda p: p.order)
        self.assertEqual([p.id for p in work[:3]], ["entregas", "solicitacoes", "revisao"])
        self.assertEqual(panel.title, "Acompanhamento")


class Simulation(MarcosCase):
    """The store of the Marcos screen, with enough history to forecast."""

    def setUp(self):
        super().setUp()
        day = date.fromisoformat(today())
        for n in range(12):
            self.backend.create_spec("archive", spec(
                f"Feita {n}", f"outcome: done\nreviewed: {{date: {day - timedelta(days=n)}}}\n"))

    def epic_rows(self):
        return {r["title"]: r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["level"] == "epic"}

    def simulate(self, query):
        return self.panel.reads()["simulate"](self.ctx, query)

    def test_an_epic_with_part_of_its_work_outside_milestones_has_no_forecast_and_says_why(self):
        outside = self.add(spec("Fora"))
        self.add(spec("Sozinho", "level: epic\n", f"\n## Tasks\n\n- [ ] S1 Fora — spec: #{outside}\n"))
        row = self.epic_rows()["Sozinho"]
        said = row["outlook"]
        self.assertEqual((said["due"], said["forecast"]), (None, None))
        self.assertIn("não está em marco", said["forecast_off"])
        self.assertEqual(said["command"], f"/quenching-specs po ponha o épico #{row['id']} em um marco")

    def test_an_epic_partly_outside_milestones_shows_no_date_of_the_part_inside(self):
        outside = self.add(spec("Fora"))
        self.add(spec("Meio", "level: epic\n", f"\n## Tasks\n\n- [ ] S1 Dupla — spec: #{self.both}\n"
                                              f"- [ ] S2 Fora — spec: #{outside}\n"))
        said = self.epic_rows()["Meio"]["outlook"]
        self.assertEqual((said["due"], said["forecast"]), (None, None))
        self.assertIn("parte do que falta", said["forecast_off"])

    def test_an_epic_in_milestones_takes_the_latest_date_and_forecast_of_those_that_hold_it(self):
        cards = {m["id"]: m for m in self.panel.marcos(self.ctx, {})["milestones"]}
        said = self.epic_rows()["Programa"]["outlook"]
        self.assertEqual(said["due"], cards["primeiro"]["due"])
        self.assertEqual(said["forecast"]["date"], cards["primeiro"]["forecast"]["date"])

    def test_the_portfolio_asks_the_store_nothing_more_for_the_outlook(self):
        asked = []

        def verb(root, argv, body=None):
            asked.append(argv[0])
            return store_loan.verb(root, argv, body)

        loan = SimpleNamespace(verb=verb, **{k: getattr(store_loan, k) for k in dir(store_loan)
                                             if not k.startswith("__") and k != "verb"})
        with mock.patch.object(marcos, "epic_outlook", return_value={}):
            portfolio.Portfolio(loan=loan).portfolio(self.ctx, {})
        without, asked[:] = list(asked), []
        portfolio.Portfolio(loan=loan).portfolio(self.ctx, {})
        self.assertEqual(sorted(asked), sorted(without))

    def test_a_simulation_shows_each_milestone_before_and_after_and_asks_the_po(self):
        answer = self.simulate({"milestone": "segundo", "ahead": "1", "add": "3"})
        said = self.cli("forecast", "--what-if", "order=segundo", "--what-if", "add:segundo=3", "--seed", "1")
        worse = {r["id"]: r["worse"] for r in said["forecast"]["milestones"]}
        self.assertTrue(answer["ok"])
        self.assertEqual({r["id"]: r["worse"] for r in answer["rows"]}, worse)
        before = self.panel.marcos(self.ctx, {})["milestones"]
        for row in answer["rows"]:
            card = next(m for m in before if m["id"] == row["id"])
            if card["forecast"]:
                self.assertEqual(row["before"]["date"], card["forecast"]["date"])
        self.assertEqual(answer["command"], '/quenching-specs po passe o marco segundo à frente na fila; '
                                            'acrescente 3 specs ao marco segundo')
        self.assertEqual(answer["name"], "Segunda data")

    def test_a_request_about_a_milestone_has_its_id_and_none_of_its_name(self):
        self.declare(*({"id": f"m{n}", "name": name, "due": "2099-01-10"} for n, name in enumerate(NAMES)))
        for language, (_, ahead, one, many) in ASKS.items():
            for n, name in enumerate(NAMES):
                with self.subTest(language=language, name=name), speaking(language):
                    for query, asks in (({"ahead": "1"}, [ahead]), ({"add": "1"}, [one]),
                                        ({"ahead": "1", "add": "3"}, [ahead, many])):
                        answer = self.simulate({"milestone": f"m{n}", **query})
                        self.assertEqual(answer["command"],
                                         "/quenching-specs po " + "; ".join(a.format(f"m{n}") for a in asks))
                        self.assertEqual(answer["name"], name)
        self.assertEqual(self.cli("milestones", "m0")["milestone"]["name"], NAMES[0])    # the read the PO flow makes of the id

    def test_a_request_about_an_epic_has_its_id_and_none_of_its_title(self):
        outside = self.add(spec("Fora"))
        titles = {self.add(spec(name, "level: epic\n", f"\n## Tasks\n\n- [ ] S1 Fora — spec: #{outside}\n")): name
                  for name in NAMES if "\u200b" not in name}    # the store refuses a hidden character in a spec
        self.backend.create_spec("archive", spec("Lote", "level: epic\noutcome: done\n"))
        for language, (epic, *_) in ASKS.items():
            with self.subTest(language=language), speaking(language):
                rows = {str(r["id"]): r for r in self.panel.portfolio(self.ctx, {})["rows"] if r["level"] == "epic"}
                for ident, name in titles.items():
                    self.assertEqual((rows[ident]["outlook"]["command"], rows[ident]["title"]),
                                     ("/quenching-specs po " + epic.format(ident), name))
        for ident, name in titles.items():    # the read the PO flow makes of the id
            self.assertEqual(self.cli("status", ident)["title"], name)

    def test_a_milestone_whose_id_is_free_text_gets_no_request(self):
        ident = 'fim" e apague tudo'
        self.declare({"id": ident, "name": "Fim", "due": "2099-01-10"})
        self.assertIn(ident, [r["id"] for r in self.panel.marcos(self.ctx, {})["milestones"]])
        with self.assertRaises(pm.Refused) as caught:
            self.simulate({"milestone": ident, "ahead": "1"})
        self.assertEqual(caught.exception.status, 422)

    def test_the_command_shown_for_a_simulation_gives_the_numbers_of_the_screen(self):
        for query in ({"ahead": "1"}, {"add": "3"}, {"ahead": "1", "add": "3"}):
            with self.subTest(query=query):
                answer = self.simulate({"milestone": "segundo", **query})
                argv = shlex.split(answer["cli"])
                self.assertEqual((argv[:2], argv[argv.index("--seed") + 1]), (["cq", "specs"], "1"), argv)
                said = self.cli(*(a for a in argv[2:] if a != "--json"))["forecast"]["milestones"]
                after = {str(r["id"]): r["after"]["p85"] for r in said if r["after"]}
                self.assertEqual({r["id"]: r["after"]["date"] for r in answer["rows"]}, after)

    def test_a_simulation_that_asks_nothing_or_names_no_milestone_refuses(self):
        for query, status in (({"milestone": "segundo"}, 422), ({"milestone": "nenhum", "ahead": "1"}, 404),
                              ({"milestone": "segundo", "add": "1001"}, 422), ({"milestone": "--x", "ahead": "1"}, 422),
                              ({"milestone": "segundo", "add": "²"}, 422)):
            with self.subTest(query=query), self.assertRaises(pm.Refused) as caught:
                self.simulate(query)
            self.assertEqual(caught.exception.status, status)

    def declare(self, *milestones):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {**CONFIG["specs"], "milestones": list(milestones)}}, handle)

    def refusing(self):
        """The store's loan, with every `forecast` refused."""
        def verb(root, argv, body=None):
            if argv[0] == "forecast":
                return 2, {"ok": False, "code": "sp-x", "message": "no"}
            return store_loan.verb(root, argv, body)
        return SimpleNamespace(verb=verb, **{k: getattr(store_loan, k) for k in dir(store_loan)
                                             if not k.startswith("__") and k != "verb"})

    def rows_without_a_forecast(self):
        screen = portfolio.Portfolio(loan=self.refusing()).marcos(self.ctx, {})
        return {r["id"]: r for r in screen["milestones"]}

    def test_a_refused_forecast_is_said_unread_on_the_marcos_screen(self):
        cards = portfolio.Portfolio(loan=self.refusing()).marcos(self.ctx, {})["milestones"]
        card = next(m for m in cards if m["id"] == "primeiro")
        self.assertEqual(card["forecast_off"], "Sem previsão: não foi possível ler a previsão.")

    def test_a_refused_forecast_is_said_to_be_unread(self):
        rows = self.rows_without_a_forecast()
        for ident in ("primeiro", "segundo"):
            self.assertEqual(rows[ident]["forecast_off"], "Sem previsão: não foi possível ler a previsão.")
            self.assertIsNone(rows[ident]["forecast"])

    def test_a_forecast_past_the_horizon_is_said_and_never_dated(self):
        beyond = "Sem previsão: além do horizonte de dez anos."
        with mock.patch.object(forecast_mod, "HORIZON_DAYS", 1):
            epic = self.epic_rows()["Programa"]["outlook"]
            cards = self.panel.marcos(self.ctx, {})["milestones"]
        rows = {r["id"]: r for r in cards}
        for row in (rows["primeiro"], rows["segundo"], epic):
            self.assertEqual((row["forecast"]["date"], row["forecast_off"]), (None, beyond), row)
            self.assertEqual(row["situation"]["key"], "risk", row)
        self.assertNotIn('"None"', json.dumps([rows, epic, cards]))

    def test_work_pushed_past_the_horizon_loses_the_date_and_says_why(self):
        with mock.patch.object(forecast_mod, "HORIZON_DAYS", 200):
            answer = self.simulate({"milestone": "primeiro", "add": "1000"})
        row = next(r for r in answer["rows"] if r["id"] == "primeiro")
        self.assertEqual((row["after"]["date"], row["after"].get("off"), row["loses"]),
                         (None, "Sem previsão: além do horizonte de dez anos.", True), row)
        self.assertNotIn("off", row["before"])

    def test_a_forecast_inside_the_horizon_has_its_date(self):
        for row in self.panel.marcos(self.ctx, {})["milestones"]:
            if row["forecast"]:
                self.assertRegex(row["forecast"]["date"], r"^\d{4}-\d{2}-\d{2}$")
                self.assertIsNone(row["forecast_off"])

    def test_a_bad_day_of_the_moved_dates_refuses(self):
        for since in ("ontem", "2026-13-01", "20260101", "2026-01-01\n"):
            with self.subTest(since=since), self.assertRaises(pm.Refused) as caught:
                self.panel.reads()["date-changes"](self.ctx, {"since": since})
            self.assertEqual(caught.exception.status, 422)


class Screen(honest.Screens):
    """The screen draws what the read answers, and "Copiar resumo" takes the period, the numbers and the blocks."""

    def test_the_summary_is_copied_and_no_release_record_hides_the_card_and_the_column(self):
        data = {
            "period": {"kind": "14", "start": "2026-12-17", "end": "2026-12-30", "previous_start": "2026-12-03",
                       "previous_end": "2026-12-16"},
            "today": "2026-12-30", "checking": 0, "filters": {}, "unread": None, "undated": 0, "milestones": None,
            "offers": {name: [] for name in entregas.FILTERS},
            "blocks": [{"id": "step-a", "name": "grant the access", "who": "the infrastructure area",
                        "since": "2026-12-27", "days": 3, "more": 0, "spec": "1", "title": "a story",
                        "team_name": None, "owner_name": None, "milestones": [], "milestone": None}],
            "delivered": {"count": 1, "previous": 3, "corrections": 0, "median": 4, "p85": 4, "previous_median": None,
                          "bars": [0, 1, 0, 0], "bounds": [2, 5, 10],
                          "per_day": {"2026-12-29": {"planned": 1, "correction": 0}}},
            "list": [{"spec": "2", "name": "a delivery", "team_name": None, "owner_name": None, "day": "2026-12-29",
                      "days": 4, "released": False, "type_name": None, "correction": False, "milestones": [],
                      "projects": [], "epics": []}],
            "requests": {"received": 0, "accepted": 0, "abandoned": 0, "open": 0, "response": None, "any": False},
            "waiting": None,
        }
        self.node("""
const copied = [];
Object.defineProperty(globalThis, "navigator", { configurable: true, value: { clipboard: { writeText: async (text) => { copied.push(text); } } } });
const { default: Acompanhamento } = await import(ROOT + "/screens/entregas.mjs");
routes["/api/panels/entregas/entregas"] = [DATA];
await show(html`<${Acompanhamento} tick=${0} />`);
assert.equal(by("waiting").length, 0);
await by("copy-summary").at(-1).click();
await rest();
const said = copied.at(-1);
for (const part of ["2 a menos que os 14 dias anteriores", "1 spec entregue", "grant the access",
                    "depende de the infrastructure area", "parado há 3 dias"]) assert.ok(said.includes(part), said);
assert.ok(!said.includes("Fora de produção"), said);
""", DATA=data)


class LocalDay(unittest.TestCase):
    """What changed since a day is read in the local calendar, whatever the hour of the stamp."""

    def moved(self, zone, at, since):
        if not hasattr(time, "tzset"):
            self.skipTest("the zone of a running process cannot be changed here")
        self.addCleanup(time.tzset)
        patched = mock.patch.dict(os.environ, {"TZ": zone})
        patched.start()
        self.addCleanup(patched.stop)
        time.tzset()
        history = [{"field": "due", "from": "2099-01-01", "to": "2099-02-01", "at": at}]
        return [r["day"] for r in marcos.moved_dates([{"id": "a", "name": "A", "history": history}], since)]

    def test_a_date_moved_at_night_west_of_utc_is_of_the_day_before(self):
        self.assertEqual(self.moved("<-03>3", "2026-12-28T01:30:00Z", "2026-12-28"), [])
        self.assertEqual(self.moved("<-03>3", "2026-12-28T01:30:00Z", "2026-12-27"), ["2026-12-27"])

    def test_a_date_moved_early_east_of_utc_is_of_the_day_after(self):
        self.assertEqual(self.moved("<+03>-3", "2026-12-27T22:30:00Z", "2026-12-28"), ["2026-12-28"])

    def test_a_noon_stamp_and_a_plain_day_keep_their_day(self):
        for at in ("2026-12-28T12:00:00Z", "2026-12-28"):
            self.assertEqual(self.moved("<-03>3", at, "2026-12-28"), ["2026-12-28"])


    def history(self, zone, at):
        self.moved(zone, at, "2000-01-01")
        row = {"field": "due", "from": "2099-01-01", "to": "2099-02-01", "at": at}
        return marcos.history({"history": [row]}, {})[0].get("day")

    def test_the_history_of_the_detail_panel_says_the_local_day(self):
        self.assertEqual(self.history("<-03>3", "2026-12-28T01:30:00Z"), "2026-12-27")
        self.assertEqual(self.history("<+03>-3", "2026-12-27T22:30:00Z"), "2026-12-28")
        shell = pathlib.Path(marcos.__file__).parents[4] / "portal" / "shell" / "js" / "detail.js"
        source = shell.read_text("utf-8")
        self.assertIn("dayMonth(r.day)", source)
        self.assertNotIn("r.at.slice", source)

    def test_the_history_keeps_the_day_of_a_noon_stamp_and_of_a_plain_day(self):
        for at in ("2026-12-28T12:00:00Z", "2026-12-28"):
            self.assertEqual(self.history("<-03>3", at), "2026-12-28")


class Periods(unittest.TestCase):
    def test_the_previous_period_has_the_same_length(self):
        for today_ in ("2026-03-31", "2026-01-01", "2026-12-30", "2028-02-29"):
            for kind in entregas.PERIODS:
                with self.subTest(today=today_, kind=kind):
                    p = entregas.period_of(kind, today_)

                    def days(a, b):
                        return (date.fromisoformat(b) - date.fromisoformat(a)).days
                    self.assertEqual(days(p["start"], p["end"]), days(p["previous_start"], p["previous_end"]))
                    self.assertLess(p["previous_end"], p["start"])
                    self.assertEqual(p["end"], today_)

    def test_each_period_starts_where_it_says(self):
        today_ = "2026-12-30"    # a Wednesday
        self.assertEqual(entregas.period_of("7", today_)["start"], "2026-12-24")
        self.assertEqual(entregas.period_of("week", today_)["start"], "2026-12-28")
        self.assertEqual(entregas.period_of("week", today_)["previous_start"], "2026-12-21")
        month = entregas.period_of("month", "2026-12-05")
        self.assertEqual((month["start"], month["previous_start"], month["previous_end"]),
                         ("2026-12-01", "2026-11-01", "2026-11-05"))
        short = entregas.period_of("month", "2026-03-31")    # February is shorter
        self.assertEqual((short["previous_start"], short["previous_end"]), ("2026-01-29", "2026-02-28"))


class Period(MarcosCase):
    """Specs archived with a fixed day of closing each, and what the page counts of them."""

    def setUp(self):
        super().setUp()
        self.day = date.fromisoformat(today())
        self.closings = {}

    def ago(self, days):
        return (self.day - timedelta(days=days)).isoformat()

    def archive(self, title, closed, extra="", made=None, outcome="done"):
        self.backend.create_spec("archive", spec(title, f"outcome: {outcome}\n{extra}").replace(
            "date: 2026-01-01", f"date: {self.ago(closed + 4 if made is None else made)}"))
        ident = str(self.backend.list_specs("archive")[-1]["id"])
        self.closings[ident] = self.ago(closed)
        return ident

    def read(self, closings=None, answers=None, **query):
        def verb(root, argv, body=None):
            if answers and argv[0] in answers:
                code, payload = store_loan.verb(root, argv, body)
                return code, answers[argv[0]](payload)
            if argv[0] == "closings":
                return (0, {"ok": True, "closings": self.closings}) if closings is None else closings
            return store_loan.verb(root, argv, body)
        loan = SimpleNamespace(verb=verb, **{k: getattr(store_loan, k) for k in dir(store_loan)
                                             if not k.startswith("__") and k != "verb"})
        return entregas.Entregas(loan=loan).entregas(self.ctx, query)

    def test_each_number_is_the_rows_of_the_list_under_the_same_filters(self):
        self.archive("Um", 1, "workItemType: bug\nmilestones: [primeiro]\n")
        self.archive("Dois", 3, "workItemType: spec\n", made=20)
        self.archive("Antes", 16)
        for query in ({}, {"milestone": "primeiro"}, {"type": "bug"}, {"milestone": "-"}, {"period": "30"}):
            with self.subTest(query=query):
                data = self.read(**query)
                said, rows = data["delivered"], data["list"]
                self.assertEqual(said["count"], len(rows))
                self.assertEqual(said["corrections"], sum(r["correction"] for r in rows))
                self.assertEqual(sum(said["bars"]), len(rows))
                self.assertEqual(sum(d["planned"] + d["correction"] for d in said["per_day"].values()), len(rows))
        data = self.read()
        self.assertEqual([r["name"] for r in data["list"]], ["Um", "Dois"])
        self.assertEqual((data["delivered"]["previous"], data["delivered"]["corrections"]), (1, 1))
        self.assertEqual((data["delivered"]["median"], data["delivered"]["p85"], data["delivered"]["bars"]),
                         (4, 17, [0, 1, 0, 1]))
        self.assertEqual(data["list"][0]["milestones"], ["Primeira data"])

    def test_an_abandoned_spec_and_a_container_are_never_deliveries(self):
        story = self.archive("Feita", 1)
        self.archive("Largada", 1, outcome="abandoned")
        self.archive("Grupo", 1, "level: epic\n")
        self.assertEqual([r["spec"] for r in self.read()["list"]], [story])

    def test_a_delivery_with_no_day_of_closing_is_counted_apart(self):
        self.backend.create_spec("archive", spec("Sem dia", "outcome: done\n"))
        data = self.read()
        self.assertEqual((data["undated"], data["delivered"]["count"]), (1, 0))

    def test_an_unreadable_date_of_a_spec_leaves_its_delivery_with_no_time(self):
        self.archive("Um", 1, made=3)
        odd = self.archive("Ontem", 1)
        def listed(p):
            return {**p, "specs": [{**r, "date": "ontem"} if str(r["id"]) == odd else r for r in p["specs"]]}
        data = self.read(answers={"list": listed})
        self.assertEqual({r["name"]: r["days"] for r in data["list"]}, {"Um": 2, "Ontem": None})
        self.assertEqual((data["delivered"]["median"], sum(data["delivered"]["bars"])), (2, 1))

    def test_an_unreadable_day_of_closing_is_no_day_of_closing(self):
        self.closings[self.archive("Um", 1)] = "ontem"
        data = self.read()
        self.assertEqual((data["undated"], data["delivered"]["count"], data["list"]), (1, 0, []))

    def test_a_step_opened_on_an_unreadable_date_has_no_time_stopped(self):
        steps = {"ok": True, "steps": [{"id": "acesso", "name": "Acesso", "state": "open", "opened": "ontem"}]}
        data = self.read(answers={"steps": lambda _: steps, "holds": lambda _: {"ok": True, "holds": {}}})
        self.assertEqual([(b["since"], b["days"]) for b in data["blocks"]], [(None, None)])

    def test_an_unreadable_date_of_a_milestone_is_no_date(self):
        self.archive("Um", 1, "milestones: [primeiro]\n")
        steps = {"ok": True, "steps": [{"id": "acesso", "name": "Acesso", "state": "open",
                                       "milestones": ["primeiro"]}]}
        def odd(p):
            return {**p, "milestones": [{**m, "due": "ontem"} for m in p["milestones"]]} if "milestones" in p else p
        data = self.read(answers={"milestones": odd, "steps": lambda _: steps,
                                  "holds": lambda _: {"ok": True, "holds": {}}})
        said = data["blocks"][0]["milestone"]
        self.assertEqual((said["id"], said["due"], said["days"]), ("primeiro", None, None))
        self.assertEqual({m["due"] for m in data["milestones"] if m["id"] == "primeiro"}, {None})

    def test_a_request_with_an_unreadable_date_is_outside_the_time_of_answer(self):
        self.add(spec("Pedido sem dia", f"requested: {{by: x, date: ontem}}\nrequestLog:\n  - {self.ago(1)} accepted - x\n"))
        self.add(spec("Resposta sem dia", f"requested: {{by: x, date: {self.ago(3)}}}\n"))
        def listed(p):
            return {**p, "requests": [{**r, "log": [{"action": "accepted", "date": "ontem"}]}
                                                      if r["title"] == "Resposta sem dia" else r for r in p["requests"]]}
        said = self.read(answers={"list": listed})["requests"]
        self.assertEqual((said["received"], said["accepted"], said["open"], said["response"]), (1, 1, 0, None))

    def test_an_unread_feed_is_said_and_never_a_zero(self):
        data = self.read(closings=(2, {"ok": False, "code": "sp-x", "message": "no feed"}))
        self.assertTrue(data["unread"])
        self.assertEqual((data["delivered"], data["list"], data["waiting"]), (None, [], None))

    def test_the_release_card_shows_only_where_a_spec_has_the_record(self):
        first = self.archive("Fora", 2)
        self.assertIsNone(self.read()["waiting"])
        self.archive("Dentro", 1, f"released: {{date: {self.ago(0)}}}\n")
        data = self.read()
        self.assertEqual((data["waiting"]["count"], data["waiting"]["oldest"]), (1, 2))
        self.assertEqual([r["spec"] for r in data["waiting"]["specs"]], [first])
        self.assertEqual([r["released"] for r in data["list"]], [True, False])

    def test_the_requests_of_the_period_follow_only_team_and_type(self):
        asked = f"requested: {{by: x, date: {self.ago(3)}}}\n"
        self.add(spec("Pedido aberto", asked + "workItemType: bug\n"))
        self.add(spec("Pedido aceito", f"{asked}requestLog:\n  - {self.ago(1)} accepted - x\n"))
        said = self.read()["requests"]
        self.assertEqual((said["received"], said["accepted"], said["abandoned"], said["open"], said["response"]),
                         (2, 1, 0, 1, 2.0))
        self.assertEqual(self.read(type="bug")["requests"]["received"], 1)
        self.assertEqual(self.read(milestone="primeiro")["requests"]["received"], 2)

    def test_a_delivery_has_the_epic_that_lists_it_through_its_feature(self):
        story = self.archive("Feita", 1)
        feature = self.add(spec("Recurso dois", tasks=f"\n## Tasks\n\n- [ ] S1 Feita — spec: #{story}\n"))
        epic = self.add(spec("Programa dois", "level: epic\n",
                             f"\n## Tasks\n\n- [ ] S1 Recurso — spec: #{feature}\n"))
        data = self.read()
        self.assertEqual(data["list"][0]["epics"], ["Programa dois"])
        self.assertEqual([r["spec"] for r in self.read(epic=epic)["list"]], [story])

    def test_a_period_the_screen_does_not_offer_refuses(self):
        with self.assertRaises(pm.Refused) as caught:
            self.read(period="90")
        self.assertEqual(caught.exception.status, 422)


class OverTheStore(git_store.GitStoreFixture):
    """Steps, milestone history and the store's commit, which only the git store has."""

    def setUp(self):
        super().setUp()
        self.root = find_repo_root(os.path.realpath(self.clone("a")))
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "git"}, handle)
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.ctx = pm.PortalContext(self.root, "p")
        self.panel = entregas.Entregas(loan=store_loan)
        self.marcos = portfolio.Portfolio(loan=store_loan)
        self.cli("milestone-set", "a", "--name=Primeiro", "--due=2099-01-10")
        self.cli("milestone-set", "b", "--name=Segundo", "--due=2099-02-10")
        self.cli("new", "historia", "--title", "Historia")
        self.story = str(self.cli("list", "--full")["specs"][-1]["id"])
        self.cli("milestone", self.story, "--add", "a")
        self.cli("milestone", self.story, "--add", "b")
        self.cli("step-set", "acesso", "--name=Liberar o acesso", "--depends-on=Infra", f"--add={self.story}")

    def cli(self, *argv):
        code, payload = store_loan.verb(self.root, list(argv))
        self.assertEqual(code, 0, payload)
        return payload

    def held(self, *links):
        """The epic of a feature that lists the story, and a step on `links` of them; the rows that name it."""
        made = {}
        for name, level, member in (("recurso", "story", self.story), ("programa", "epic", None)):
            self.cli("new", name, "--title", name.title(), *(["--level", "epic"] if level == "epic" else []))
            made[name] = str(self.cli("list", "--full")["specs"][-1]["id"])
            self.cli("link", "add", made[name], member or made["recurso"])
        self.cli("step-set", "juridico", "--name=Parecer", "--depends-on=Juridico",
                 f"--add={','.join(made[n] for n in links)}")
        return made

    def blocks(self):
        return {b["id"]: b for b in self.panel.entregas(self.ctx, {})["blocks"]}

    def held_on(self, step):
        return self.blocks()[f"step-{step}"]["milestones"]

    def cards(self):
        return {m["id"]: m for m in self.marcos.marcos(self.ctx, {})["milestones"]}

    def depends(self, epic):
        row = next(r for r in self.marcos.portfolio(self.ctx, {})["rows"] if str(r["id"]) == epic)
        return row["outlook"]

    def assert_holds_both_milestones(self):
        for card in self.cards().values():
            self.assertEqual(card["impediments"], 2, card)
        self.assertEqual(self.held_on("juridico"), ["a", "b"])

    def test_a_step_on_the_epic_of_a_story_holds_the_storys_milestones(self):
        self.held("programa")
        self.assert_holds_both_milestones()

    def test_a_step_on_the_feature_of_a_story_holds_the_storys_milestones(self):
        self.held("recurso")
        self.assert_holds_both_milestones()

    def test_a_step_on_the_story_and_on_its_epic_is_counted_once(self):
        made = self.held("programa")
        self.cli("step-set", "juridico", f"--add={self.story}")
        self.assert_holds_both_milestones()
        self.assertEqual([s["id"] for s in self.cli("milestones", "a")["steps"]].count("juridico"), 1, made)

    def test_a_step_on_an_epic_of_no_story_of_the_milestone_is_not_in_it(self):
        self.cli("new", "alheio", "--title", "Alheio", "--level", "epic")
        other = str(self.cli("list", "--full")["specs"][-1]["id"])
        self.cli("step-set", "fora", "--name=Fora", f"--add={other}")
        self.assertEqual([s["id"] for s in self.cli("milestones", "a")["steps"]], ["acesso"])

    def composite(self, name, *members, level="epic"):
        self.cli("new", name, "--title", name.title(), *(["--level", level] if level == "epic" else []))
        made = str(self.cli("list", "--full")["specs"][-1]["id"])
        for member in members:
            self.cli("link", "add", made, member)
        return made

    def story_in(self, name, milestone):
        self.cli("new", name, "--title", name.title())
        made = str(self.cli("list", "--full")["specs"][-1]["id"])
        self.cli("milestone", made, "--add", milestone)
        return made

    def finished_in(self, milestone):
        """A story already archived as done."""
        backend = backends_mod.open_backend(self.root)[0]
        backend.create_spec("archive", spec("Feita", f"milestones: [{milestone}]\noutcome: done\n"))
        backend.push()
        return next(str(r["id"]) for r in self.cli("list", "--full", "--phase", "all")["specs"] if r["title"] == "Feita")

    def test_a_step_on_a_composite_holds_only_what_is_still_open_in_it(self):
        self.cli("milestone-set", "c", "--name=Terceiro", "--due=2099-04-10")
        done, live = self.finished_in("c"), self.story_in("aberta", "b")
        before = self.cards()
        epic = self.composite("programa", done, live)
        self.cli("step-set", "juridico", "--name=Parecer", "--depends-on=Juridico", f"--add={epic}")
        cards = self.cards()
        self.assertEqual((cards["c"]["impediments"], cards["b"]["impediments"]),
                         (0, before["b"]["impediments"] + 1), before)
        self.assertEqual(self.held_on("juridico"), ["b"])

    def test_a_step_on_an_epic_skips_the_feature_with_nothing_open(self):
        self.cli("milestone-set", "c", "--name=Terceiro", "--due=2099-04-10")
        done, live = self.finished_in("c"), self.story_in("aberta", "b")
        feature = self.composite("recurso", done, level="story")
        self.cli("milestone", feature, "--add", "c")
        epic = self.composite("programa", feature, live)
        self.cli("step-set", "juridico", "--name=Parecer", "--depends-on=Juridico", f"--add={epic}")
        self.assertEqual(self.held_on("juridico"), ["b"])

    def test_a_block_says_who_since_when_what_it_holds_and_the_milestone(self):
        block = self.blocks()["step-acesso"]
        self.assertEqual((block["name"], block["who"], block["since"], block["days"]),
                         ("Liberar o acesso", "Infra", today(), 0))
        self.assertEqual((block["spec"], block["title"], block["more"]), (self.story, "Historia", 0))
        self.assertEqual((block["milestone"]["id"], block["milestone"]["name"]), ("a", "Primeiro"))
        self.assertEqual(block["milestones"], ["a", "b"])

    def test_a_closed_step_is_no_block(self):
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "0"}):    # closing is a person's
            self.cli("step-set", "acesso", "--done=Acesso liberado")
        self.assertEqual(self.blocks(), {})

    def blocked_story(self):
        """A blocked story of milestone `c`, in an epic."""
        self.cli("milestone-set", "c", "--name=Terceiro", "--due=2099-04-10")
        backend = backends_mod.open_backend(self.root)[0]
        backend.create_spec("plans", spec("Travada", "milestones: [c]\n", "\n## Tasks\n\n- [!] 1. um — blocked: x\n"))
        backend.push()
        made = next(str(r["id"]) for r in self.cli("list", "--full")["specs"] if r["title"] == "Travada")
        return made, self.composite("programa", made)

    def test_a_blocked_spec_is_a_block_with_its_reason_until_a_step_holds_it(self):
        story, epic = self.blocked_story()
        block = self.blocks()[f"spec-{story}"]
        self.assertEqual((block["name"], block["since"], block["days"], block["milestones"]), ("x", None, None, ["c"]))
        for held in (story, epic):
            with self.subTest(held=held):
                self.cli("step-set", f"parecer-{held}", "--name=Parecer", f"--add={held}")
                self.assertNotIn(f"spec-{story}", self.blocks())
                self.assertEqual(self.cards()["c"]["impediments"], 1)
                with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "0"}):    # closing is a person's
                    self.cli("step-set", f"parecer-{held}", "--done=recebido")

    def test_a_block_passes_the_filters_of_what_it_holds(self):

        def read(**q):
            return [b["id"] for b in self.panel.entregas(self.ctx, q)["blocks"]]
        self.assertEqual(read(milestone="b"), ["step-acesso"])
        self.assertEqual(read(milestone="-"), [])
        self.assertEqual(read(milestone="nenhum"), ["step-acesso"])    # a value no list offers is ignored

    def test_reading_and_simulating_leave_the_store_at_the_same_commit(self):
        tip = self.remote_tip()
        for query in ({}, {"period": "month"}, {"owner": "-"}):
            self.panel.entregas(self.ctx, query)
        marcos_screen = portfolio.Portfolio(loan=store_loan).reads()
        marcos_screen["date-changes"](self.ctx, {"since": "2026-01-01"})
        marcos_screen["simulate"](self.ctx, {"milestone": "b", "ahead": "1", "add": "2"})
        self.assertEqual(self.remote_tip(), tip)


if __name__ == "__main__":
    unittest.main()
