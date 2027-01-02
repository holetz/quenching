"""The portal's project writes and the reads its dialogs ask (spec 3255), over a temporary git store: every write is a
`project-set`, through the server, so the role policy, `--read-only` and `form_key` are the ones a browser meets."""
import io
import json
import shutil
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_extension_shell as extension_shell
from _environment import environment, hold_environment
import test_portal_honest_read as honest
import test_portal_narrow as narrow
import test_specs_okrs as okrs
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import portfolio, tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend

TOKEN, PORT = "t" * 24, 8765
HEADERS = {"Host": f"127.0.0.1:{PORT}", "Origin": f"http://127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN, "Content-Type": "application/json"}


class Portal(okrs.VerbFixture):
    """An epic holding one story, a loose spec, a milestone, and two people."""

    def setUp(self):
        super().setUp()
        hold_environment(self, {"QUENCHING_ACTOR": "ana", "QUENCHING_AGENT": "0"})
        self.fresh_stores()
        self.path = self._repo("p", {"people": [{"id": "ana", "name": "Ana", "roles": ["po"]},
                                                {"id": "bia", "name": "Bia", "roles": ["dev"]}]})
        self.inside, self.epic, self.loose = (self.spec(n) for n in ("dentro", "epico", "solta"))
        for argv in (["level", self.epic, "epic"], ["link", "add", self.epic, self.inside],
                     ["milestone-set", "m1", "--name", "Marco um"]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        self.serve()

    def serve(self, **options):
        self.portal = srv.Portal(self.path, TOKEN, lender=store_loan, port=PORT,
                                 panels=[portfolio.Portfolio(loan=store_loan), tarefas.Tarefas(loan=store_loan)],
                                 **options)

    def fresh_stores(self):
        store_loan._ANSWERS.clear()
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()

    def spec(self, name: str) -> str:
        with mock.patch("sys.stdin", io.StringIO("")):
            code, said = self.cli("new", name)
        self.assertEqual(0, code, said)
        return str(said["id"])

    def call(self, method, route, body=None, actor="ana"):
        with environment({"QUENCHING_ACTOR": actor, "QUENCHING_AGENT": "0"}):
            self.fresh_stores()
            status, _, raw = self.portal.handle(method, route, HEADERS,
                                                b"" if body is None else json.dumps(body).encode())
        return status, json.loads(raw)

    def get(self, read, panel="portfolio", **kw):
        status, data = self.call("GET", f"/api/panels/{panel}/{read}", **kw)
        self.assertEqual(200, status, data)
        return data

    def post(self, write, body, panel="portfolio", **kw):
        return self.call("POST", f"/api/panels/{panel}/{write}", body, **kw)

    def project(self, ident="programa-novo"):
        self.fresh_stores()
        return self.cli("projects", ident)[1]["project"]

    def make(self, **fields):
        status, data = self.post("project-new", {"name": "Programa Novo", "form_key": "k1", **fields})
        self.assertEqual(200, status, data)
        return data

    @staticmethod
    def seen(**fields):
        return {"name": "Programa Novo", "goal": None, "owner": None, "state": "active", **fields}


class Creation(Portal):
    def test_an_email_in_the_name_or_the_goal_is_refused_naming_the_field(self):
        for fields, word in (({"goal": "falar com ana@example.com"}, "Objetivo"), ({"name": "Programa ana@example.com"}, "Nome")):
            status, data = self.post("project-new", {"name": "Programa Novo", "form_key": "k1", **fields})
            self.assertEqual((422, "sp-project-email"), (status, data["code"]), data)
            self.assertIn(f"o campo {word} tem um e-mail", data["message"])
            self.assertNotIn("example.com", data["message"])

    def test_a_creation_links_what_was_picked_and_is_said_by_the_screen(self):
        self.assertEqual({"ok": True, "project": "programa-novo"}, self.make(goal="Entregar", owner="ana", epics=[self.epic],
                                                                 specs=[self.loose], milestones=["m1"]))
        held = self.project()
        self.assertEqual(([self.epic], [self.loose], ["m1"], "ana", "Entregar", "active"),
                         (held["epics"], held["specs"], held["milestones"], held["owner"], held["goal"],
                          held["state"]))
        chosen = self.get("projeto?id=programa-novo")["selected"]
        self.assertEqual(("ana", "Ana"), (chosen["owner_id"], chosen["owner"]))
        self.assertEqual({"epics": [{"id": self.epic, "title": "epico"}],
                          "specs": [{"id": self.loose, "title": "solta"}],
                          "milestones": [{"id": "m1", "title": "Marco um"}]}, chosen["linked"])

    def test_the_same_form_sent_again_creates_one_and_a_name_in_use_is_refused_and_named(self):
        body = {"name": "Programa Novo", "form_key": "k1"}
        first = self.post("project-new", body)
        self.assertEqual(first, self.post("project-new", body))
        status, data = self.post("project-new", {"name": "Programa  novo!", "goal": "outro", "form_key": "k2"})
        self.assertEqual((409, "sp-project-exists"), (status, data["code"]), data)
        self.assertIn("programa-novo", data["error"])
        self.assertIsNone(self.project().get("goal"))

    def test_what_is_wrong_writes_nothing(self):
        for body, status in (({"name": " "}, 422), ({"name": "!!"}, 422), ({"name": "n", "owner": "zeca"}, 404),
                             ({"name": "n", "specs": ["999"]}, 404), ({"name": "n", "milestones": ["nada"]}, 404),
                             ({"name": "n", "specs": "1"}, 422), ({"name": "n", "epics": ["--add"]}, 422)):
            got, data = self.post("project-new", body)
            self.assertEqual(status, got, (body, data))
        self.assertEqual([], self.cli("projects")[1]["projects"])

    def test_a_secret_is_refused_by_the_field_and_not_written(self):
        status, data = self.post("project-new", {"name": "n", "goal": "ghp_" + "a1B2" * 9})
        self.assertEqual((422, "sp-leak"), (status, data["code"]), data)
        self.assertIn("Objetivo", data["error"])
        self.assertNotIn("ghp_", data["error"])


class Editing(Portal):
    def test_a_change_writes_what_moved_and_keeps_the_reason(self):
        self.make()
        status, data = self.post("project-edit", {"project": "programa-novo", "name": "Programa Novo",
                                                  "goal": "Entregar", "owner": "bia", "state": "paused",
                                                  "why": "férias", "was": self.seen()})
        self.assertEqual(200, status, data)
        held = self.project()
        self.assertEqual(("Entregar", "bia", "paused"), (held["goal"], held["owner"], held["state"]))
        self.assertEqual({"férias"}, {r["why"] for r in held["history"] if r["field"] == "state" and r["from"]})

    def test_a_screen_out_of_date_writes_nothing_and_shows_the_current_value(self):
        self.make()
        self.assertEqual(0, self.cli("project-set", "programa-novo", "--name", "Outro nome")[0])
        status, data = self.post("project-edit", {"project": "programa-novo", "name": "O meu", "goal": "",
                                                  "owner": "", "state": "active", "was": self.seen()})
        self.assertEqual((409, "sp-project-changed", "Outro nome"),
                         (status, data["code"], data["current"]["name"]), data)
        self.assertIn("Outro nome", data["error"])
        self.assertEqual("Outro nome", self.project()["name"])

    def test_no_change_and_no_shown_value_and_an_unknown_project(self):
        self.make()
        same = {"project": "programa-novo", "name": "Programa Novo", "goal": "", "owner": "", "state": "active",
                "was": self.seen()}
        self.assertEqual((200, True), (lambda s, d: (s, d.get("unchanged")))(*self.post("project-edit", same)))
        self.assertEqual(409, self.post("project-edit", {**same, "was": None})[0])
        self.assertEqual(404, self.post("project-edit", {**same, "project": "nada"})[0])


class Linking(Portal):
    def test_a_spec_the_epic_reaches_is_said_and_not_linked_twice(self):
        self.make(epics=[self.epic])
        status, data = self.post("project-link", {"project": "programa-novo", "add": [self.inside, self.loose]})
        self.assertEqual(200, status, data)
        self.assertEqual(([self.loose], [{"spec": self.inside, "via": "epic", "because": self.epic}]),
                         (data["added"], data["already"]), data)
        self.assertEqual([self.loose], self.project()["specs"])
        status, data = self.post("project-link", {"project": "programa-novo", "remove": [self.inside, self.loose]},
                                 panel="tarefas")
        self.assertEqual(([self.loose], [self.inside]), (data["removed"], [r["spec"] for r in data["kept"]]), data)
        self.assertFalse(self.project().get("specs"))

    def test_the_dialog_is_told_where_each_spec_already_is_and_what_it_may_link(self):
        self.make(epics=[self.epic])
        self.assertEqual(0, self.cli("project-set", "programa-novo", "--state", "paused")[0])
        (held,) = self.get(f"project-holding?specs={self.inside},{self.epic},{self.loose}", panel="tarefas")["projects"]
        self.assertEqual("paused", held["state"])
        self.assertEqual({self.inside: ("epic", False), self.epic: ("direct", True)},
                         {k: (v["via"], v["direct"]) for k, v in held["holds"].items()})
        form = self.get("project-form")
        self.assertEqual([self.epic], [r["id"] for r in form["epics"]])
        self.assertEqual({self.inside, self.loose}, {r["id"] for r in form["specs"]})
        self.assertEqual(["ana", "bia"], [p["id"] for p in form["people"]])

    def test_the_list_answers_progress_with_the_active_ones_first(self):
        self.make(epics=[self.epic])
        self.post("project-new", {"name": "Antigo"})
        self.assertEqual(0, self.cli("project-set", "antigo", "--state", "done")[0])
        listed = self.get("projects")["projects"]
        self.assertEqual(["programa-novo", "antigo"], [p["id"] for p in listed])
        self.assertEqual(self.cli("projects", "programa-novo")[1]["totals"], listed[0]["totals"])


class Removal(Portal):
    def test_only_a_project_that_links_nothing_is_removed(self):
        self.make(specs=[self.loose], milestones=["m1"])
        body = {"project": "programa-novo", "was": self.seen()}
        status, data = self.post("project-remove", body)
        self.assertEqual((409, "sp-project-linked"), (status, data["code"]), data)
        self.assertIn("m1", data["error"])
        self.assertIn("pause", data["error"])
        self.post("project-link", {"project": "programa-novo", "remove": [self.loose], "remove_milestones": ["m1"]})
        status, data = self.post("project-remove", body)
        self.assertEqual((200, True), (status, data.get("removed")), data)
        self.fresh_stores()
        self.assertEqual([], self.cli("projects")[1]["projects"])
        self.assertEqual(404, self.post("project-remove", body)[0])


class Gates(Portal):
    def test_a_read_only_portal_refuses_every_write(self):
        self.make()
        self.serve(read_only=True)
        for write in ("project-new", "project-edit", "project-link", "project-remove"):
            self.assertEqual(403, self.post(write, {"name": "x", "project": "programa-novo"})[0], write)

    def test_the_role_policy_of_plan_refuses_and_the_screen_is_told(self):
        self.make()
        GitBackend(self.path).write_config({"rolePolicy": {"mode": "enforce"}})
        GitBackend(self.path).push()
        denied = self.get("projeto", actor="bia")["denied"]
        for write in ("portfolio/project-new", "portfolio/project-edit", "portfolio/project-link",
                      "portfolio/project-remove", "tarefas/project-link"):
            self.assertIn(write, denied)
        status, data = self.post("project-link", {"project": "programa-novo", "add": [self.loose]}, actor="bia")
        self.assertEqual(403, status, data)
        status, data = self.post("capture", {"title": "T", "problem": "p", "project": "programa-novo"},
                                 panel="tarefas", actor="bia")
        self.assertEqual(403, status, data)
        self.fresh_stores()
        self.assertEqual(3, len(self.cli("list")[1]["specs"]), "nothing was created")


class Capture(Portal):
    def body(self, **fields):
        return {"title": "Nova", "problem": "Algo", "project": "programa-novo", "form_key": "c1", **fields}

    def test_a_capture_may_start_in_the_project_and_sent_twice_is_one(self):
        self.make()
        status, data = self.post("capture", self.body(), panel="tarefas")
        self.assertEqual((200, "programa-novo"), (status, data.get("project")), data)
        self.assertEqual(data, self.post("capture", self.body(), panel="tarefas")[1])
        self.assertEqual([data["spec"]], self.project()["specs"])

    def test_an_unknown_project_creates_nothing(self):
        status, data = self.post("capture", self.body(project="nada"), panel="tarefas")
        self.assertEqual(404, status, data)
        self.fresh_stores()
        self.assertEqual(3, len(self.cli("list")[1]["specs"]))

    def test_a_link_that_fails_after_the_creation_says_the_spec_exists(self):
        self.make()
        real = tarefas.Tarefas._retried

        def refused(panel, ctx, argv):
            if argv[0] == "project-set":
                return 2, {"ok": False, "code": "sp-git-push-failed", "message": "no"}
            return real(panel, ctx, argv)

        with mock.patch.object(tarefas.Tarefas, "_retried", refused):
            status, data = self.post("capture", self.body(), panel="tarefas")
        self.assertNotEqual(200, status, data)
        (made,) = data["created"]
        self.assertIn(f"#{made}", data["error"])
        self.assertEqual(data, self.post("capture", self.body(), panel="tarefas")[1])
        self.fresh_stores()
        self.assertEqual(4, len(self.cli("list")[1]["specs"]))


class MilestoneInProject(Portal):
    def body(self, **fields):
        return {"name": "Entrega", "due": "2099-05-01", "project": "programa-novo", "form_key": "m1", **fields}

    def declared(self):
        self.fresh_stores()
        return [m["id"] for m in self.cli("milestones")[1]["milestones"]]

    def test_a_milestone_is_born_linked_and_the_same_form_sent_again_creates_one(self):
        self.make()
        status, data = self.post("milestone-new", self.body())
        self.assertEqual((200, "entrega", "programa-novo"), (status, data.get("milestone"), data.get("project")), data)
        self.assertEqual((status, data), self.post("milestone-new", self.body()))
        self.assertEqual(["entrega"], self.project()["milestones"])
        self.assertEqual(["entrega", "m1"], sorted(self.declared()))

    def test_an_unknown_project_and_a_person_who_may_not_link_create_nothing(self):
        self.make()
        self.assertEqual(404, self.post("milestone-new", self.body(project="nada"))[0])
        GitBackend(self.path).write_config({"rolePolicy": {"mode": "enforce", "actions": {"prioritize": ["po", "dev"]}}})
        GitBackend(self.path).push()
        status, data = self.post("milestone-new", self.body(), actor="bia")
        self.assertEqual(403, status, data)
        self.assertEqual(["m1"], self.declared())

    def test_a_link_that_fails_after_the_creation_says_the_milestone_exists(self):
        self.make()
        real = tarefas.Tarefas._retried

        def refused(panel, ctx, argv):
            if argv[0] == "project-set":
                return 2, {"ok": False, "code": "sp-git-push-failed", "message": "no"}
            return real(panel, ctx, argv)

        with mock.patch.object(tarefas.Tarefas, "_retried", refused):
            status, data = self.post("milestone-new", self.body())
        self.assertNotEqual(200, status, data)
        self.assertEqual(["entrega"], data["created"])
        self.assertIn("`entrega`", data["error"])
        self.assertEqual(data, self.post("milestone-new", self.body())[1])
        self.assertEqual(["entrega", "m1"], sorted(self.declared()))
        self.assertEqual([], self.project().get("milestones") or [])


class RemovedProject(Portal):
    def gone(self, write, body):
        """`write` sent from a screen whose project another run removes between the read and the store write."""
        real = tarefas.Tarefas._retried

        def removed_first(panel, ctx, argv):
            self.assertEqual(0, self.cli("project-set", "programa-novo", "--remove-project")[0])
            return real(panel, ctx, argv)

        with mock.patch.object(tarefas.Tarefas, "_retried", removed_first):
            return self.post(write, body)

    def test_a_link_never_creates_a_project_and_the_person_is_told_it_was_removed(self):
        self.make()
        status, data = self.gone("project-link", {"project": "programa-novo", "add": [self.loose]})
        self.assertEqual((404, "sp-project-removed"), (status, data["code"]), data)
        self.assertIn("foi removido", data["error"])
        self.fresh_stores()
        self.assertEqual([], self.cli("projects")[1]["projects"])

    def test_an_edit_of_a_project_already_removed_says_so(self):
        self.make()
        self.assertEqual(0, self.cli("project-set", "programa-novo", "--remove-project")[0])
        status, data = self.post("project-edit", {"project": "programa-novo", "name": "n", "state": "active",
                                                  "was": self.seen()})
        self.assertEqual((404, "sp-project-removed"), (status, data["code"]), data)


class GoneStep(Portal):
    def test_a_step_that_names_a_removed_project_says_it_no_longer_exists_and_opens_no_empty_screen(self):
        self.make()
        self.assertEqual(0, self.cli("step-set", "s1", "--name", "Passo", "--add-projects", "programa-novo")[0])
        panel = tarefas.Tarefas(loan=store_loan)
        ctx = pm.PortalContext(self.path, "p")

        def seen():
            self.fresh_stores()
            (item,) = [i for i in panel.inbox(ctx) if i.id == "step-s1"]
            (row,) = [i for i in panel.decide(ctx, {})["items"] if i["id"] == "step-s1"]
            return item.href, item.text.split(" · ")[0], row["href"], row["where"]

        href = "#/portfolio/projeto/programa-novo?d=project:programa-novo"
        self.assertEqual((href, "projeto programa-novo espera", href, "projeto programa-novo espera"), seen())
        # what a removal that lost the race with the step's link leaves
        self.fresh_stores()
        GitBackend(self.path).update_element("project", "programa-novo", lambda _current, _specs: (None, None))
        said = "o projeto programa-novo não existe mais"
        self.assertEqual(("#/tarefas", said, "#/tarefas", said), seen())

    def test_a_step_that_also_holds_a_spec_names_the_removed_project_beside_it(self):
        wait = {"step": "s1", "specs": ["12"], "projects": ["saiu", "fica"]}
        self.assertEqual(("#12 espera · o projeto saiu não existe mais", "#/tarefas?d=spec:12"),
                         tarefas._where(wait, {"fica"}))
        self.assertEqual("#12 espera", tarefas._where(wait, None)[0])


#: A shell module of its own with every write it sends kept in `sent`, and a read of `id=p2` held until `release`.
SENT = """
const real = globalThis.fetch;
const sent = [];
let release = null;
globalThis.fetch = async (path, init) => {
  if (path.includes("id=p2")) await new Promise((done) => { release = done; });
  if (init.method === "POST") sent.push(JSON.parse(init.body));
  return real(path, init);
};
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Screens(Portal, honest.Screens):
    def test_the_remove_dialog_takes_the_current_values_and_sends_them_next(self):
        self.node(SENT + """
const kit = await import(ROOT + "/js/kit.mjs");
const current = { name: "Outro nome", goal: null, owner: null, state: "active" };
routes["/api/panels/portfolio/project-remove"] = [[409, { code: "sp-project-changed", error: "mudou", current }], { ok: true }];
let done = 0;
const project = { id: "p1", name: "Um", goal: null, owner_id: null, state: "active" };
await show(html`<${kit.RemoveDialog} project=${project} onClose=${() => {}} onStale=${() => {}} onDone=${() => done++} />`);
const send = async () => {
  const form = page.all((n) => n.localName === "form")[0];
  const [type, run] = form.on.submit;
  await run.call(form, { type, preventDefault() {} });
  await rest();
};
await send();
assert.match(words(), /Remover Outro nome/);
await send();
assert.deepEqual(sent.map((s) => s.was.name), ["Um", "Outro nome"]);
assert.equal(done, 1);
""")

    def test_an_active_project_creates_inside_it_and_a_paused_one_says_why_not(self):
        self.assertEqual(200, self.post("project-new", {"name": "p1"})[0])
        active = self.get("projeto?id=p1")
        paused = json.loads(json.dumps(active))
        paused["selected"]["state"] = "paused"
        self.node(narrow.FRAME + extension_shell.HOST + SENT + """
const [active, paused] = ANSWERS;
routes["/api/panels/portfolio/projeto"] = [active];
routes["/api/panels/portfolio/milestone-new"] = [[502, { error: "ficou fora do projeto", created: ["entrega"] }]];
routes["/api/panels/portfolio/project-link"] = [{ ok: true }];
routes["/api/panels/portfolio/projects"] = [{ projects: [] }];
const all = shell(tarefas(), { ...panel("portfolio", "Portfólio", [["projeto", "Projeto"]]), screen: ROOT + "/screens/portfolio.mjs" });
location.hash = "#/portfolio/projeto/p1";
await open(all);
await rest(200);
assert.ok(one("project-story"), said());
one("project-milestone").click();
await rest();
const form = tagged("form")[0];
const type = (name, value) => { const at = form.all((n) => n.attrs.name === name)[0]; at.value = value; const [kind, run] = at.on.input; run.call(at, { type: kind, target: at }); };
type("name", "Entrega");
type("due", "2099-05-01");
await rest();
const [kind, run] = form.on.submit;
await run.call(form, { type: kind, preventDefault() {} });
await rest(200);
assert.equal(sent[0].project, "p1");
assert.ok(sent[0].form_key, "no form key");
one("milestone-relink").click();
await rest(200);
assert.deepEqual(sent[1], { project: "p1", add_milestones: ["entrega"] });
assert.match(one("project-notice").text, /entrega/);
routes["/api/panels/portfolio/projeto"] = [paused];
await go("#/portfolio/projeto");
await rest(200);
assert.ok(!one("project-story") && !one("project-milestone"), "a paused project offers creation");
assert.match(one("project-closed").text, /pausado/);
process.exit(0);
""".replace("ANSWERS", json.dumps([active, {**paused, "asked": ""}])))

    def test_no_button_acts_on_a_project_the_address_does_not_name(self):
        self.assertEqual(200, self.post("project-new", {"name": "p1"})[0])
        self.assertEqual(200, self.post("project-new", {"name": "p2"})[0])
        answers = [self.get("projeto?id=" + ident) for ident in ("p1", "p2")]
        self.node(narrow.FRAME + extension_shell.HOST + SENT + """
const [first, second] = ANSWERS;
routes["/api/panels/portfolio/projeto"] = [first, second];
const all = shell(tarefas(), { ...panel("portfolio", "Portfólio", [["projeto", "Projeto"]]), screen: ROOT + "/screens/portfolio.mjs" });
location.hash = "#/portfolio/projeto/p1";
await open(all);
await rest(200);
const buttons = () => ["project-edit", "project-pause", "project-conclude", "project-link-open", "project-remove-open"].filter(one);
assert.equal(buttons().length, 5, said());
await go("#/portfolio/projeto/p2");
assert.ok(release, "p2 was not asked");
assert.deepEqual(buttons(), [], "the previous project is drawn with its buttons");
assert.ok(one("loading"), said());
release();
await rest(200);
assert.equal(buttons().length, 5, said());
assert.match(one("project-head").text, /p2/);
process.exit(0);
""".replace("ANSWERS", json.dumps(answers)))

    def test_a_write_answered_after_a_move_leaves_the_next_project_drawn(self):
        self.assertEqual(200, self.post("project-new", {"name": "p1", "specs": [self.loose]})[0])
        self.assertEqual(200, self.post("project-new", {"name": "p2"})[0])
        answers = [self.get("projeto?id=" + ident) for ident in ("p1", "p2")]
        self.node(narrow.FRAME + extension_shell.HOST + """
const [first, second] = ANSWERS;
let answer = null;
const real = globalThis.fetch;
globalThis.fetch = async (path, init) => {
  if (init.method === "POST") await new Promise((done) => { answer = done; });
  else if (path.includes("/portfolio/projeto?")) routes["/api/panels/portfolio/projeto"] = [path.includes("id=p2") ? second : first];
  return real(path, init);
};
routes["/api/panels/portfolio/project-link"] = [{ ok: true }];
routes["/api/panels/portfolio/projects"] = [LIST];
const all = shell(tarefas(), { ...panel("portfolio", "Portfólio", [["projeto", "Projeto"]]), screen: ROOT + "/screens/portfolio.mjs" });
location.hash = "#/portfolio/projeto/p1";
await open(all);
await rest(200);
button("Desligar", one("project-links")).click();
await rest();
assert.ok(answer, "the write was not sent");
await go("#/portfolio/projeto/p2");
await rest(200);
assert.match(one("project-head").text, /p2/);
answer();
await rest(300);
assert.ok(!one("loading"), said());
assert.match(one("project-head").text, /p2/);
process.exit(0);
""".replace("ANSWERS", json.dumps(answers))
                  .replace("LIST", json.dumps(self.get("projects"))))


if __name__ == "__main__":
    unittest.main()
