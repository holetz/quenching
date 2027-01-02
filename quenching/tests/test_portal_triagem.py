"""The Triagem screen and the triage of the request panel opened from it (spec 3363): the shipped modules run in node."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_honest_read as honest

SCREEN = """
const { default: Screen } = await import(ROOT + "/screens/revisao.mjs");
const posted = [];
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => { if (init && init.method === "POST") posted.push([path, JSON.parse(init.body)]); return answer(path, init); };
const row = (id, over = {}) => ({ id, title: "Export " + id, type: "Story", type_id: "story", team: "Core", person: null, step: null,
  milestones: [], projects: [], ...over });
const items = { requests: [row("1", { by: "Ana", by_team: "Core", date: "2030-01-05", desired: "2030-02-01", situation: "requested", need: "One button." })],
  questions: [{ ...row("2"), key: "n1", note: "n1", kind: "spec", subject: "question", text: "Which month?", author: "Ana", agent: false, at: "2030-01-04T10:00:00Z", step: "design" },
    { ...row("3"), key: "3:0", note: null, kind: "spec", subject: "open-decision", text: "One file or two?", author: null, agent: false, at: "", step: "design" }],
  missing: [row("4", { milestones: ["One", "Two"], missing: ["dates", "owner"], step: "triage" }), row("5", { team: null, missing: ["place"] })],
  kept: true, writable: true, agent: false, skipped: 0 };
routes["/api/panels/revisao/items"] = [items];
routes["/api/panels/revisao/options"] = [{ types: [["story", "Story"]], teams: [["core", "Core"]], people: [["ana", "Ana"]], milestones: [["m1", "One"]] }];
await show(html`<${Screen} tick=${0} view="" />`);
const tab = async (id) => { await page.all((n) => n.attrs["data-tab"] === id)[0].click(); await rest(); };
const group = async (id) => { await by("group-by")[0].all((n) => n.attrs["data-value"] === id)[0].click(); await rest(); };
const decide = async (action) => { await page.all((n) => n.attrs["data-triage"] === action)[0].click(); await rest(); };
const send = async () => { const form = page.all((n) => n.localName === "form")[0]; const [type, run] = form.on.submit; await run.call(form, { type, preventDefault() {} }); await rest(); };
const write = async (value) => { const node = by("triage-text")[0]; node.value = value; const [type, run] = node.on.input; run.call(node, { type, target: node }); await rest(); };
const groups = () => by("group").map((n) => n.attrs["data-group"]);
"""


class Triagem(honest.Screens):
    def draw(self, body):
        self.node(SCREEN + body)

    def test_the_three_tabs_say_what_the_reference_says(self):
        self.draw("""
assert.match(words(), /Triagem.*Ver todas as solicitações.*Solicitações 1.*Perguntas e decisões 2.*Dados faltantes 2/);
assert.match(words(), /Agrupar por.*Responsável.*Time.*Tipo.*Marco.*Projeto/);
assert.match(words(), /Até ser aceita, uma solicitação fica fora do Board/);
assert.match(words(), /Solicitada.*Export 1/);
assert.match(words(), /Pedida por Ana/);
assert.match(words(), /05.01.2030/);
assert.match(words(), /time sugerido: Core/);
assert.match(words(), /prazo desejado/);
assert.match(words(), /One button/);
assert.match(words(), /Aceitar.*Pedir informação.*Abandonar/);
assert.doesNotMatch(words(), /Ajuda do PO|po news/);
await tab("questions");
assert.match(words(), /Pergunta.*Feita por Ana, 04\\.01\\.2030 · etapa Desenho · responsável a definir.*Which month\\?.*Responder/);
assert.match(words(), /Decisão em aberto.*Registrada no documento da spec.*One file or two\\?/);
await tab("missing");
assert.match(words(), /O que falta.*Capturada.*Responsável a definir · sem projeto.*Falta: início e fim.*Falta: responsável.*Completar/);
""")

    def test_a_spec_of_two_milestones_is_in_both_groups_and_counted_once(self):
        self.draw("""
await tab("missing");
assert.deepEqual(groups(), ["Core", "Sem time"]);
await group("milestone");
assert.deepEqual(groups(), ["One", "Two", "Sem marco"]);
assert.match(words(), /Dados faltantes 2/);
for (const [id, none] of [["owner", "Sem responsável"], ["project", "Sem projeto"]]) {
  await group(id);
  assert.deepEqual(groups(), [none]);
  assert.match(words(), /2 specs/);
}
await group("type");
assert.deepEqual(groups(), ["Story"]);
""")

    def test_a_refused_decision_keeps_the_row_and_what_was_typed(self):
        self.draw("""
routes["/api/panels/revisao/triage"] = [[409, { code: "sp-request-decided", message: "já decidido" }], { spec: "1", action: "abandoned" }];
await decide("abandon");
await send();
assert.match(words(), /Escreva o motivo para abandonar\\./);
assert.equal(posted.length, 0);
await write("o relatório já diz");
await send();
assert.match(words(), /já decidido/);
assert.equal(by("triage-text")[0].value, "o relatório já diz");
assert.match(words(), /Export 1/);
await send();
assert.deepEqual([posted[1][0], posted[1][1].decision, posted[1][1].why], ["/api/panels/revisao/triage", "abandon", "o relatório já diz"]);
assert.match(words(), /Solicitação 1 abandonada\\. O motivo ficou registrado\\./);
""")

    def test_an_accept_offers_the_suggested_type_and_team(self):
        self.draw("""
routes["/api/panels/revisao/triage"] = [{ spec: "1", action: "accepted" }];
await decide("accept");
assert.match(words(), /Aceitar solicitação.*Ela entra no Board como Capturada.*Tipo.*Time.*Responsável.*Marco \\(opcional\\)/);
await send();
assert.deepEqual([posted[0][1].type, posted[0][1].team, posted[0][1].owner, posted[0][1].milestone], ["story", "core", "", ""]);
assert.match(words(), /Solicitação 1 aceita para Core\\./);
""")

    def test_an_accept_with_no_team_chosen_asks_for_it_and_sends_nothing(self):
        self.draw("""
routes["/api/panels/revisao/options"] = [{ types: [["story", "Story"]], teams: [["web", "Web"]], people: [], milestones: [] }];
routes["/api/panels/revisao/triage"] = [{ spec: "1", action: "accepted" }];
await decide("accept");
assert.match(words(), /Time Escolha o time/);
assert.doesNotMatch(words(), /Escolha o time\\./);
await send();
assert.match(words(), /Escolha o time\\./);
assert.equal(posted.length, 0);
const team = by("triage-team")[0];
team.value = "web";
const [type, run] = team.on.change || team.on.input;
run.call(team, { type, target: team });
await rest();
assert.doesNotMatch(words(), /Escolha o time\\./);
await send();
assert.equal(posted[0][1].team, "web");
assert.match(words(), /Solicitação 1 aceita para Web\\./);
""")

    def test_an_accept_with_no_teams_declared_is_sent_without_one(self):
        self.draw("""
routes["/api/panels/revisao/options"] = [{ types: [["story", "Story"]], teams: [], people: [], milestones: [] }];
routes["/api/panels/revisao/triage"] = [{ spec: "1", action: "accepted" }];
await decide("accept");
assert.equal(by("triage-team").length, 0);
await send();
assert.equal(posted[0][1].team, "");
assert.match(words(), /Solicitação 1 aceita\\./);
""")

    def test_an_open_choice_is_answered_with_the_command_and_nothing_is_sent(self):
        self.draw("""
await tab("questions");
await by("triage-answer")[1].click();
await rest();
assert.match(words(), /\\/quenching-specs develop 3/);
assert.equal(posted.length, 0);
""")


class RequestPanel(honest.Screens):
    DETAIL = """
const { SpecDetail } = await import(ROOT + "/js/detail.mjs");
const day = { writable: true };
const request = { by: "Ana", date: "2030-01-05", desired: null, situation: SITUATION, question: null, reason: null, today: "t", need: "n", log: [] };
routes["/api/panels/tarefas/spec"] = [{ ...day, id: "1", title: "Export", type_id: "story", type: "Story", team: "Core", subject: "", level: "story", request }];
location.hash = HASH;
await show(html`<${SpecDetail} id="1" tick=${0} />`);
"""

    def test_the_actions_are_there_when_opened_from_triagem_and_only_while_it_waits(self):
        for where, situation, shown in (("#/revisao?d=spec:1", "requested", 3), ("#/revisao?d=spec:1", "abandoned", 0),
                                        ("#/solicitacoes?d=spec:1", "requested", 0), ("#/tarefas?d=spec:1", "requested", 0)):
            with self.subTest(where=where, situation=situation):
                self.node(self.DETAIL + f"""
assert.equal(page.all((n) => n.attrs["data-triage"]).length, {shown});
""", HASH=where, SITUATION=situation)


if __name__ == "__main__":
    unittest.main()
