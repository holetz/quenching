"""The board of the portal (spec 3029): a filter nothing matches, the way to the decision queue and the groupings by
person and complexity. The shipped screen runs in node over the small DOM of `test_portal_honest_read`, drawn from
what the panel answers over a memory store."""
import json
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as store
from quenching.portal.panels import tarefas
from quenching.specs import store_loan
from test_portal_honest_read import Screens

BOARD = """
const { default: Tarefas } = await import(ROOT + "/screens/tarefas.mjs");
routes["/api/panels/tarefas/board"] = [data];
await show(html`<${Tarefas} view="board" tick=${0} project="p" />`);
const press = async (test) => { await test.click(); await rest(); };
const group = (id) => press(page.all((n) => n.attrs["data-value"] === id)[0]);
const type = async (value) => {
  const [name, run] = by("filter-text")[0].on.input;
  run.call(by("filter-text")[0], { type: name, target: { value }, currentTarget: { value } });
  await rest();
};
const href = (n) => n.attrs.href || n.href;
const columns = () => by("column").map((c) => [c.all((n) => n.localName === "h2")[0].text.trim(),
  by("card", c).map((card) => card.attrs["data-id"])]);
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Quadro(store.StoreCase, Screens):
    def screen(self, body: str, data: dict | None = None) -> None:
        self.node(BOARD + body, data=data or self.board())

    def test_a_filter_nothing_matches_says_so_in_every_grouping_and_clears(self):
        self.screen("""
for (const id of ["fila", "step", "feature", "milestone", "team"]) {
  await group(id);
  await type("zzz");
  assert.match(words(), /Nenhuma spec combina com o filtro/, id);
  assert.doesNotMatch(words(), /Nenhuma spec aberta|nesta etapa/, id);
  await press(button("Limpar filtro"));
  assert.doesNotMatch(words(), /combina com o filtro/, id);
  assert.ok(by("card").length, id);
}
""")

    def test_over_an_incomplete_read_it_speaks_only_of_what_was_read(self):
        self.screen("""
await type("zzz");
assert.match(words(), /Nenhuma spec lida combina com o filtro/);
await press(page.all((n) => n.attrs["data-count"] === "claimed")[0]);
assert.doesNotMatch(words(), /0 cartões/);
""", {**self.board(), "partial": True})

    def test_person_and_complexity_group_with_the_unknown_last_and_a_floor_when_partial(self):
        self.cli("record", self.alfa, "priority", "--set=complexity=xhigh")
        self.cli("record", self.beta, "priority", "--set=complexity=low")
        self.backend.create_spec("plans", store.CAPTURED.format(title="Delta").replace("date:", "owner: ana\ndate:"))
        delta = str(self.backend.list_specs("plans")[-1]["id"])
        data = self.board()
        body = """
await group("person");
assert.deepEqual(columns(), [["ana", [ids.delta]], ["Sem pessoa", want.nobody]]);
await group("complexity");
assert.deepEqual(columns(), [["Baixa", [ids.beta]], ["Muito alta", [ids.alfa]], ["Sem complexidade", want.unsized]]);
"""
        ids = {"alfa": self.alfa, "beta": self.beta, "delta": delta}
        order = [c for lane in data["lanes"] for c in lane["cards"]]
        want = {"nobody": [c for c in order if c != delta], "unsized": [c for c in order if c not in (self.alfa, self.beta)]}
        given = f"const ids = {json.dumps(ids)};\nconst want = {json.dumps(want)};\n"
        self.screen(given + body, data)
        self.screen("""
await group("complexity");
assert.ok(by("column").every((c) => /ao menos \\d/.test(c.text)));
""", {**data, "partial": True})

    def test_a_concluded_card_carries_its_complexity(self):
        self.cli("record", self.alfa, "priority", "--set=complexity=medium")
        store_loan.verb(self.root, ["section", self.alfa, "Outcome", "--write"], "Done.\n")
        self.assertTrue(self.cli("promote", self.alfa, "--to", "archive", "--outcome", "done", "--force")["ok"])
        feed = {"events": [{"at": f"{tarefas.today()}T00:00:00Z", "spec": int(self.alfa), "kind": "archive"}]}

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                return (0, feed) if argv[0] == "activity" else store_loan.verb(root, argv, stdin)

        done = tarefas.Tarefas(loan=Feed()).board(self.ctx, {})["done"]
        self.assertEqual([(c["id"], c["complexity"]) for c in done], [(self.alfa, "medium")])

    def test_the_count_of_decisions_is_a_link_to_the_queue(self):
        self.screen("""
const link = page.all((n) => n.attrs["data-count"] === "waits")[0];
assert.equal(link.localName, "a");
assert.equal(href(link), "#/tarefas/decide");
""")


if __name__ == "__main__":
    unittest.main()
