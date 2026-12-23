"""The `okrs` panel (spec 2798): what `cq specs okrs` answers, joined to the spec behind each number, and the writes
that go through `okr-set` and `okr-link`. A temporary git store with a local bare remote; every name is invented."""
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_okrs as okr_tests
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import okrs
from quenching.specs import backends as backends_mod
from quenching.specs import roles, store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend

EPIC = "---\ntitle: Frente\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n- [ ] S1 Um — spec: #{a}\n"
VALUE = {"status": "valued", "value": "30", "unit": "min/mês", "basis": "measured", "evidence": "relatório X"}
TOKEN, PORT = "t0ken", 4321
HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN, "Origin": f"http://127.0.0.1:{PORT}",
           "Content-Type": "application/json"}


class Case(okr_tests.VerbFixture):
    def setUp(self):
        super().setUp()
        self.panel = okrs.Okrs(loan=store_loan)
        self.ctx = pm.PortalContext(self.path, "p")

    def fresh(self):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        store_loan._ANSWERS.clear()

    def spec(self, title="Alfa", phase="plans", text=None):
        path = GitBackend(self.path).create_spec(phase, text or f"---\ntitle: {title}\ndate: 2026-01-01\n---\n")
        self.fresh()
        return path.rsplit("/", 1)[1].split(".")[0]

    def read(self):
        self.fresh()
        return self.panel.okrs(self.ctx, {})

    def objective(self):
        return self.read()["objectives"][0]

    def write(self, name, body):
        self.fresh()
        return self.panel.writes()[name].run(self.ctx, body)

    def refused(self, status, code, name, body):
        tip = self.remote_tip()
        with self.assertRaises(pm.Refused) as caught:
            self.write(name, body)
        self.assertEqual((status, code), (caught.exception.status, caught.exception.code), caught.exception.message)
        self.assertEqual(tip, self.remote_tip())

    def declare(self):
        """One objective with a measure and a participation, both made by the screen."""
        self.write("objective", {"create": True, "name": "Cadastro rápido", "start": "2027-01-01",
                                 "end": "2027-06-30", "owner": "", "text": "", "state": "active"})
        for kr in ({"name": "Espera", "kind": "measure", "unit": "min/mês", "direction": "down", "combine": "sum",
                    "baseline": "400", "target": "100", "when": "encurta uma espera", "how": "minutos por mês"},
                   {"name": "Adesão", "kind": "participation", "target": "3", "when": "muda o cadastro",
                    "unit": "", "baseline": ""}):
            self.write("result", {**kr, "create": True, "objective": "cadastro-rapido",
                                  "version": self.objective()["version"]})

    def row(self, spec):
        return next(r for r in self.objective()["keyResults"][0]["contributions"] if r["spec"] == spec)

    def link(self, spec, *extra):
        self.fresh()
        code, said = self.cli("okr-link", spec, "cadastro-rapido", "espera", "--value", "30", "--unit", "min/mês",
                              "--basis", "measured", "--evidence", "relatório X", "--why", "parcela", *extra)
        self.assertEqual(0, code, said)


class Screen(Case):
    def test_an_empty_store_answers_no_objective(self):
        data = self.read()
        self.assertEqual(([], [], True), (data["objectives"], data["unreadable"], data["writable"]))

    def test_the_totals_are_the_verbs_and_each_row_carries_its_spec_and_epic(self):
        self.declare()
        one, two = self.spec("Um"), self.spec("Dois")
        epic = self.spec(text=EPIC.format(a=one))
        self.link(one)
        self.link(two, "--basis", "estimated")
        self.fresh()
        said = self.cli("okrs", "cadastro-rapido")[1]["okr"]["keyResults"]
        shown = self.objective()["keyResults"]
        self.assertEqual([r["totals"] for r in said], [r["totals"] for r in shown])
        self.assertEqual((30, 30), (shown[0]["totals"]["measured"], shown[0]["totals"]["estimated"]))
        first, last = shown[0]["contributions"]
        self.assertEqual((one, "Um", {"id": epic, "title": "Frente"}), (first["spec"], first["title"], first["epic"]))
        self.assertEqual((two, None, "triage"), (last["spec"], last["epic"], last["step"]))

    def test_an_abandoned_spec_and_an_unreadable_file_are_said(self):
        self.declare()
        gone = self.spec("Largada", "archive", "---\ntitle: Largada\ndate: 2026-01-01\noutcome: abandoned\n---\n")
        self.link(gone)
        broken = self.spec("Quebrada")
        self.fresh()
        GitBackend(self.path).write_artifact(broken, "okr.json", "{")
        data = self.read()
        row = self.row(gone)
        self.assertEqual(("abandoned", "dropped"), (row["left"], row["step"]))
        self.assertIsNone(data["objectives"][0]["keyResults"][0]["totals"]["measured"])
        self.assertEqual([int(broken)], [int(i) for i in data["unreadableContributions"]])


class Writes(Case):
    def test_the_screen_writes_the_element_the_cli_writes(self):
        self.declare()
        self.cli("okr-set", "o2", "--name", "Cadastro rápido", "--start", "2027-01-01", "--end", "2027-06-30")
        self.cli("okr-set", "o2", "--kr", json.dumps(
            {"id": "espera", "name": "Espera", "kind": "measure", "unit": "min/mês", "direction": "down",
             "combine": "sum", "baseline": 400, "target": 100, "when": "encurta uma espera",
             "how": "minutos por mês"}))
        self.fresh()
        shown, typed = (self.cli("okrs", i)[1]["okr"] for i in ("cadastro-rapido", "o2"))
        for key in ("name", "state", "period"):
            self.assertEqual(typed[key], shown[key])

        def plain(result):
            return {k: v for k, v in result.items() if k not in ("totals", "contributions")}

        self.assertEqual(plain(typed["keyResults"][0]), plain(shown["keyResults"][0]))

    def test_a_write_over_what_someone_else_wrote_is_409_and_writes_nothing(self):
        self.declare()
        seen = self.objective()["version"]
        self.cli("okr-set", "cadastro-rapido", "--name", "Outro nome")
        self.refused(409, "sp-okr-changed", "objective",
                     {"id": "cadastro-rapido", "name": "Meu", "version": seen})
        spec = self.spec()
        self.link(spec)
        held = self.row(spec)["version"]
        self.link(spec, "--value", "31")
        self.refused(409, "sp-okr-changed", "contribution",
                     {"spec": spec, "objective": "cadastro-rapido", "result": "espera", "version": held,
                      "motive": "revisão", **VALUE})

    def test_a_correction_and_a_retirement_keep_their_reason(self):
        self.declare()
        spec = self.spec()
        self.link(spec)
        body = {"spec": spec, "objective": "cadastro-rapido", "result": "espera", "version": self.row(spec)["version"]}
        self.refused(422, "sp-portal-bad-input", "contribution", {**body, **VALUE})
        self.write("contribution", {**body, **VALUE, "value": "12,5", "motive": "releitura"})
        self.assertEqual(12.5, self.row(spec)["value"])
        self.write("contribution", {**body, "version": self.row(spec)["version"], "remove": True, "motive": "engano"})
        self.assertEqual([], self.objective()["keyResults"][0]["contributions"])
        history = GitBackend(self.path).read_artifact(spec, "okr.json")
        self.assertIn("releitura", history)
        self.assertIn("engano", history)

    def test_free_text_passes_the_email_and_leak_barriers(self):
        self.declare()
        version = self.objective()["version"]
        base = {"id": "cadastro-rapido", "name": "Cadastro rápido", "version": version}
        self.refused(422, "sp-okr-invalid", "objective", {**base, "text": "falar com ana@exemplo.invalid"})
        secret = "AKIA" + "Q7ZK2MW9XRT4PLV3"                # a shape, not a key
        self.refused(422, "sp-leak", "objective", {**base, "text": secret})

    def test_read_only_refuses(self):
        self.ctx = pm.PortalContext(self.path, "p", read_only=True)
        self.refused(403, "sp-read-only", "objective", {"create": True, "name": "x"})

    def test_the_server_checks_the_role_of_each_write(self):
        config = os.path.join(self.path, ".agents")
        os.makedirs(config, exist_ok=True)
        with open(os.path.join(config, "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"people": [{"id": "bruno", "name": "Bruno", "roles": ["dev"]}]}}, handle)
        portal = srv.Portal(self.path, TOKEN, lender=store_loan, port=PORT, panels=[self.panel])
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "bruno"}):
            for name in ("objective", "result"):
                status, _, body = portal.handle("POST", f"/api/panels/okrs/{name}", HEADERS, b"{}")
                self.assertEqual((403, "sp-role-forbidden"), (status, json.loads(body)["code"]), name)
        self.assertEqual(("prioritize", "assign"), (roles.PORTAL_ACTIONS["objective"],
                                                    roles.PORTAL_ACTIONS["contribution"]))


if __name__ == "__main__":
    unittest.main()
