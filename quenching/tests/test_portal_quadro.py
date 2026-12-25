"""The board of the portal (spec 3029): a filter nothing matches, the way to the decision queue and the groupings by
person and complexity. The shipped screen runs in node over the small DOM of `test_portal_honest_read`, drawn from
what the panel answers over a memory store."""
import shutil
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as store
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

    def test_the_count_of_decisions_is_a_link_to_the_queue(self):
        self.screen("""
const link = page.all((n) => n.attrs["data-count"] === "waits")[0];
assert.equal(link.localName, "a");
assert.equal(href(link), "#/tarefas/decide");
""")


if __name__ == "__main__":
    unittest.main()
