"""The `solicitacoes` panel and screen (spec 3362): one form, the table of every request and a detail that only reads.
The panel is driven through a real portal over a git store; the shipped screens run in node."""
import json
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest
import test_portal_revisao as revisao_tests
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import all_panels, solicitacoes, tarefas
from quenching.specs import store_loan
from quenching.specs.commands import requests as commands

TITLE = "Export the monthly table"


class Panel(unittest.TestCase):
    def test_it_keeps_the_contract_and_comes_right_after_the_deliveries(self):
        panel = solicitacoes.PANEL
        self.assertIsNone(pm.check(panel))
        self.assertEqual((panel.section, panel.screen, set(panel.writes())), ("work", True, {"send"}))
        send = panel.writes()["send"]
        self.assertEqual(("", "request", ("request",)), (send.action, send.opens, send.runs))     # no role covers asking
        ids = [p.id for p in all_panels()]
        self.assertEqual(ids.index("entregas") + 1, ids.index("solicitacoes"))


class Store(revisao_tests.Portal):
    def setUp(self):
        super().setUp()
        path = pathlib.Path(self.a, ".agents", "quenching.json")
        config = json.loads(path.read_text("utf-8"))
        config["specs"]["teams"] = [{"id": "core", "name": "Core", "members": ["bruno"]}]
        path.write_text(json.dumps(config), "utf-8")
        # The type catalogue is the store branch's, not this file's.
        catalogue = mock.patch.object(commands, "resolve_type_key", lambda cfg, key: (key, {}))
        catalogue.start()
        self.addCleanup(catalogue.stop)
        self.portal = srv.Portal(self.a, revisao_tests.TOKEN, lender=store_loan, port=revisao_tests.PORT,
                                 panels=[solicitacoes.Solicitacoes(loan=store_loan), tarefas.Tarefas(loan=store_loan)])

    def send(self, title=TITLE, actor="ana", **more):
        body = {"title": title, "today": "I copy it by hand.\n\nEvery month.", "need": "One button.", **more}
        return self.call("POST", "/api/panels/solicitacoes/send", body, actor=actor)

    def rows(self, **kw):
        status, data = self.call("GET", "/api/panels/solicitacoes/solicitacoes", **kw)
        self.assertEqual(200, status, data)
        return data["rows"]

    def spec(self, ident):
        status, data = self.call("GET", f"/api/panels/tarefas/spec?id={ident}")
        self.assertEqual(200, status, data)
        return data

    def triage(self, ident, *argv):
        code, got = self.run_cli(self.a, "triage", ident, *argv, "--json", actor="ana")
        self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()

class Requests(Store):
    def test_a_request_is_the_first_row_and_is_on_no_screen_of_open_work(self):
        status, first = self.send()
        self.assertEqual(200, status, first)
        status, second = self.send("A second one", actor="bruno", desired="2099-01-31")
        self.assertEqual(200, status, second)
        rows = self.rows()      # read again, as after a reload
        self.assertEqual([second["spec"], first["spec"]], [r["id"] for r in rows])
        self.assertEqual(("Bruno", "Core", "requested", None),
                         (rows[0]["by"], rows[0]["by_team"], rows[0]["situation"], rows[0]["step"]))
        status, board = self.call("GET", "/api/panels/tarefas/board")
        self.assertNotIn(second["spec"], [c["id"] for col in board["columns"] for c in col["cards"]])
        seen = self.spec(second["spec"])["request"]     # another person's request opens
        self.assertEqual(("Bruno", "I copy it by hand.\n\nEvery month.", "One button.", "2099-01-31"),
                         (seen["by"], seen["today"], seen["need"], seen["desired"]))

    def test_each_situation_is_read_with_what_it_says(self):
        ids = [self.send(f"Request {n}")[1]["spec"] for n in range(3)]
        self.triage(ids[0], "ask", "--question", "Which month?")
        self.triage(ids[1], "abandon", "--why", "It is already in the report.")
        self.triage(ids[2], "accept", "--type", "story", "--team", "core", "--owner", "bruno")
        rows = {r["id"]: r for r in self.rows()}
        self.assertEqual(["waiting-information", "abandoned", "accepted"], [rows[i]["situation"] for i in ids])
        self.assertEqual(("triage", "Core", "Bruno"), tuple(rows[ids[2]][k] for k in ("step", "team", "person")))
        self.assertEqual("Which month?", self.spec(ids[0])["request"]["question"])
        self.assertEqual("It is already in the report.", self.spec(ids[1])["request"]["reason"])
        accepted = self.spec(ids[2])["request"]
        self.assertEqual(["accepted"], [e["action"] for e in accepted["log"]])

    def test_the_same_form_sent_again_creates_no_second_request(self):
        first, again = self.send(form_key="one"), self.send(form_key="one")
        self.assertEqual(first, again)
        self.assertEqual(1, len(self.rows()))

    def test_a_refused_send_writes_nothing(self):
        for body in ({"title": "x", "need": ""}, {"title": "write to someone@example.com"},
                     {"title": "x", "desired": "tomorrow"}):
            status, data = self.send(**body)
            self.assertEqual(422, status, data)
        self.assertEqual([], self.rows())

    def test_a_read_only_portal_takes_no_request(self):
        self.portal.read_only = True
        status, data = self.send()
        self.assertEqual((403, "sp-read-only"), (status, data["code"]))


DATA = {"rows": [
    {"id": "7", "title": "Export", "type": "Story", "type_id": "story", "by": "Ana", "by_team": "", "date": "2099-01-02",
     "situation": "requested", "step": None, "team": None, "team_suggested": False, "person": None},
    {"id": "6", "title": "Fix the label", "type": None, "type_id": None, "by": "Bruno", "by_team": "Core",
     "date": "2099-01-01", "situation": "accepted", "step": "design", "team": "Core", "team_suggested": False,
     "person": "Bruno"},
], "teams": ["Core"], "types": [{"id": "story", "name": "Story"}], "subjects": [], "default_subject": "",
    "today": "2099-01-02", "me": "Ana", "writable": True, "cli": "cq specs list --json"}

SCREEN = """
const { default: Screen } = await import(ROOT + "/screens/solicitacoes.mjs");
const posted = [];
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => { if (init.method === "POST") posted.push(JSON.parse(init.body)); return answer(path, init); };
routes["/api/panels/solicitacoes/solicitacoes"] = [DATA];
await show(html`<${Screen} tick=${0} />`);
const fill = async (test, value) => { const node = by(test)[0]; node.value = value; const [type, run] = node.on.input; run.call(node, { type, target: node }); await rest(); };
const send = async () => { const form = page.all((n) => n.localName === "form")[0]; const [type, run] = form.on.submit; await run.call(form, { type, preventDefault() {} }); await rest(); };
"""


class Closed(honest.Screens):
    def test_a_portal_that_takes_no_request_offers_no_form(self):
        self.node(SCREEN + """
assert.equal(by("request-new").length, 0);
assert.match(words(), /Este portal não recebe solicitações/);
assert.match(words(), /Todas as solicitações/);
""", DATA={**DATA, "denied": {"solicitacoes/send": "quem o anfitrião do portal autorizar"}})


class Screen(honest.Screens):
    def draw(self, body):
        self.node(SCREEN + body, DATA=DATA)

    def test_the_form_and_the_table_say_what_the_reference_says(self):
        self.draw("""
assert.match(words(), /Nova solicitação.*Título.*Tipo.*Assunto.*Não sei.*Prazo desejado \\(opcional\\).*O que acontece hoje.*O que você precisa/);
assert.match(words(), /Enviada como Ana\\. Todos com acesso ao portal podem ver o pedido\\./);
assert.match(words(), /Solicitação.*Tipo.*Solicitante.*Pedida em.*Situação.*Time e responsável/);
assert.match(words(), /Todas 2.*Solicitadas 1.*Aguardando informação 0.*Aceitas 1.*Abandonadas 0/);
assert.match(words(), /Espera análise/);
assert.match(words(), /Etapa: Desenho/);
assert.match(words(), /A definir/);
const pick = async (value) => { await by("request-situation")[0].all((n) => n.attrs["data-value"] === value)[0].click(); await rest(); };
await pick("accepted");
assert.match(words(), /1 de 2 solicitações/);
await pick("abandoned");
assert.match(words(), /Nenhuma solicitação com estes filtros\\./);
""")

    def test_a_missing_field_is_said_and_nothing_is_sent(self):
        self.draw("""
await send();
assert.match(words(), /Preencha o título, o que acontece hoje e o que você precisa\\./);
assert.equal(posted.length, 0);
""")

    def test_a_lost_or_refused_send_keeps_the_text_and_the_key(self):
        self.draw("""
routes["/api/panels/solicitacoes/send"] = ["cut", [500, { message: "o store quebrou" }], { spec: "8" }];
await fill("request-title", "Um pedido");
await fill("request-today", "hoje");
await fill("request-need", "preciso");
await send();
assert.match(words(), /Não se sabe se foi gravado/);
await send();
assert.match(words(), /o store quebrou/);
assert.equal(by("request-title")[0].value, "Um pedido");
await send();
assert.equal(new Set(posted.map((b) => b.form_key)).size, 1);
assert.match(words(), /Solicitação 8 enviada\\. Ela já está na lista\\./);
assert.equal(by("request-title")[0].value, "");
assert.equal(location.hash, "#/?d=spec:8");
""")


DETAIL = """
const { SpecDetail } = await import(ROOT + "/js/detail.mjs");
location.hash = "#/solicitacoes?d=spec:" + ID;
for (const [name, body] of Object.entries(PAYLOADS)) routes["/api/panels/" + name] = [body];
await show(html`<${SpecDetail} id=${ID} tick=${0} />`);
const writes = () => page.all((n) => ["form", "input", "select", "textarea"].includes(n.localName)
  || (n.localName === "button" && n.attrs.role !== "tab") || n.attrs["data-test"] === "detail-gantt" || n.attrs["data-test"] === "detail-menu");
const reads = () => { assert.deepEqual(writes().map((n) => n.localName + " " + n.text), []); assert.doesNotMatch(words(), /Esperando você|Trocar|Definir/); };
"""


class ReadOnly(Store):
    """The panel opened from the screen, in each situation, over what the store really answers."""

    def node(self, body, **given):
        honest.Screens.node(self, body, **given)

    def draw(self, ident, body, write_route=True):
        status, effort = self.call("GET", f"/api/panels/tarefas/effort?id={ident}")
        payloads = {"tarefas/spec": self.spec(ident), **({"tarefas/effort": effort} if status == 200 else {})}
        self.node(DETAIL + body, ID=ident, PAYLOADS=payloads)

    def test_a_request_shows_what_was_written_and_its_progress_and_writes_nothing(self):
        ids = [self.send(f"Request {n}")[1]["spec"] for n in range(3)]
        self.triage(ids[1], "ask", "--question", "Which month?")
        self.triage(ids[2], "abandon", "--why", "It is already in the report.")
        for ident, said in zip(ids, ("Solicitada", "Which month\\?", "It is already in the report")):
            with self.subTest(said=said):
                self.draw(ident, f"""
assert.match(words(), /SOLICITAÇÃO/);
assert.match(words(), /{said}/);
assert.match(words(), /O que acontece hoje.*I copy it by hand.*O que a pessoa precisa.*One button.*Andamento do pedido.*Solicitação aberta/);
reads();
""")

    def test_an_accepted_one_shows_the_spec_with_no_control_that_writes(self):
        ident = self.send()[1]["spec"]
        self.triage(ident, "accept", "--type", "story", "--team", "core")
        self.draw(ident, """
assert.match(words(), /Andamento do pedido.*Aceita/);
for (const name of ["overview", "tasks", "team", "notes", "impact", "document"]) {
  await page.all((n) => n.attrs["data-tab"] === name)[0].click();
  await rest();
  reads();
}
""")


if __name__ == "__main__":
    unittest.main()
