"""A list that writes is applied by a button: a closed list changes on an arrow or a typed letter (spec 3279). The
shipped Portfólio and milestone dialog run in node over the small DOM of `test_portal_honest_read`."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_detail_panel as detail
from quenching.portal.panels import portfolio
from quenching.specs import store_loan

#: `change` is what the keyboard does to a closed list; `apply` is its button, and Enter on it: a form submit.
KEYS = """
const sent = [];
const real = globalThis.fetch;
globalThis.fetch = (path, init) => {
  if (!init || init.method !== "POST") return real(path, init);
  sent.push([path, JSON.parse(init.body)]);
  return Promise.resolve({ status: 200, ok: true, headers: { get: () => null }, text: async () => "{}" });
};
const change = async (node, value) => {
  node.value = value;
  const [type, run] = node.on.change;
  await run.call(node, { type, target: node, currentTarget: node });
  await rest();
};
const formOf = (node) => (node && node.localName !== "form" ? formOf(node.parentNode) : node);
const applier = (select) => formOf(select).all((n) => n.localName === "button")[0];
const apply = async (select) => {
  const form = formOf(select);
  const [type, run] = form.on.submit;
  await run.call(form, { type, preventDefault() {}, target: form, currentTarget: form });
  await rest();
};
"""


class AppliedPicks(detail.Payloads):
    def test_the_bulk_owner_and_team_are_written_only_when_applied(self):
        read = portfolio.Portfolio(loan=store_loan).portfolio(self.ctx, {})
        read.update(writable=True, denied={}, people=[{"id": "ana", "name": "Ana"}],
                    teams=[{"id": "core", "name": "Core"}])
        self.node(KEYS + """
const { default: Portfolio } = await import(ROOT + "/screens/portfolio.mjs");
routes["/api/panels/portfolio/portfolio"] = [DATA];
await show(html`<${Portfolio} view="" tick=${0} />`);
const pickFirst = async () => {
  const box = page.all((n) => n.localName === "input" && n.attrs.type === "checkbox" && (n.attrs["aria-label"] || "").startsWith("Selecionar"))[0];
  await change(box, "on");
};
for (const [test, value, route, body] of [["bulk-owner", "-", "owner", { owner: "" }],
                                          ["bulk-owner", "ana", "owner", { owner: "ana" }],
                                          ["bulk-team", "core", "epic-team", { team: "core" }]]) {
  await pickFirst();
  sent.length = 0;
  const select = by(test)[0];
  assert.equal(applier(select) === undefined, false, test);
  await change(select, value);
  assert.deepEqual(sent, [], test + " " + value + ": a change writes nothing");
  assert.equal(by(test)[0].value, value, "the choice shows before it is applied");
  assert.equal(applier(by(test)[0]).attrs.type, "submit");
  await apply(by(test)[0]);
  assert.equal(sent.length, 1, test);
  assert.equal(sent[0][0], "/api/panels/portfolio/" + route);
  for (const [key, want] of Object.entries(body)) assert.equal(sent[0][1][key], want, test);
}
process.exit(0);
""", DATA=read)

    def milestones(self, where, body):
        given = {"tarefas/spec": self.tasks.spec(self.ctx, {"id": self.story})}
        given["tarefas/spec"].update(milestones=[], denied={}, writable=not where.startswith("#/revisao"),
                                     all_milestones=[{"id": "primeiro", "name": "Primeiro"},
                                                     {"id": "segundo", "name": "Segundo"}])
        self.draw(given, KEYS + f"""
location.hash = "{where}";
await draw("spec", "{self.story}");
await by("change-milestone")[0].click();
await rest();
const select = () => by("add-milestone")[0];
await change(select(), "primeiro");
await change(select(), "segundo");
""" + body)

    def test_a_milestone_is_linked_only_when_applied(self):
        self.milestones(f"#/portfolio?d=spec:{self.story}", f"""
assert.deepEqual(sent, [], "a change writes nothing");
assert.equal(select().value, "segundo");
await apply(select());
assert.deepEqual(sent, [["/api/panels/tarefas/milestone-link", {{ spec: "{self.story}", milestone: "segundo" }}]]);
""")

    def test_over_revisao_applying_adds_one_line_to_the_request(self):
        self.milestones(f"#/revisao?d=spec:{self.story}", f"""
assert.equal(by("request").length, 0, "a change adds nothing to the request");
await apply(select());
assert.deepEqual(sent, []);
assert.equal(by("next", by("request")[0])[0].text, "/quenching-specs po\\n#{self.story} milestones: segundo");
""")


if __name__ == "__main__":
    unittest.main()
