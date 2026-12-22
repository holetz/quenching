"""The portal's Deploy panel (`quenching.portal.panels.deploy`, spec 2694): the registry and the plan are the carriers
`cq deploy --json` prints, and only the plan the person confirmed by its `planId` is written, one at a time.
Ported from the modules and deploy cases of `test_specs_portal.py`."""
import json
import os
import pathlib
import shutil
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.version import VERSION
from quenching.deploy.cli import deploy_plan
from quenching.portal import deploy_data
from quenching.portal import server as srv
from quenching.portal.panels import all_panels, deploy
from quenching.specs.backends.memory import MemoryBackend

TOKEN = "t0ken"
PORT = 4321
HOST = {"Host": f"127.0.0.1:{PORT}"}
AUTH = {**HOST, "X-Quenching-Token": TOKEN}
ORIGIN = {"Origin": f"http://127.0.0.1:{PORT}"}
JSON = {**AUTH, **ORIGIN, "Content-Type": "application/json"}


class Case(unittest.TestCase):
    read_only = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-portal-deploy-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.manifest = pathlib.Path(self.tmp, ".agents", ".quenching-deploy.json")
        self.portal = srv.Portal(self.tmp, TOKEN, store=MemoryBackend(), read_only=self.read_only, port=PORT,
                                 panels=[deploy.PANEL])

    def get(self, target, headers=AUTH):
        status, _, raw = self.portal.handle("GET", target, headers)
        return status, json.loads(raw)

    def apply(self, data):
        status, _, raw = self.portal.handle("POST", "/api/panels/deploy/apply", JSON, json.dumps(data).encode())
        return status, json.loads(raw)

    def installed(self, version, modules):
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text(json.dumps({"version": version, "modules": modules}), encoding="utf-8")

    def plan(self, modules="quenching-specs"):
        status, body = self.get(f"/api/panels/deploy/plan?modules={modules}")
        self.assertEqual(status, 200)
        return body


class Modules(Case):
    def test_the_panel_is_registered_in_the_settings_section_with_its_screen(self):
        self.assertIn("deploy", [p.id for p in all_panels()])
        row = self.get("/api/shell")[1]["panels"][0]
        self.assertEqual((row["id"], row["section"], row["screen"], row["cli"]),
                         ("deploy", "settings", "/screens/deploy.js", "cq deploy --json"))
        self.assertEqual((row["reads"], row["writes"]), (["modules", "plan"], ["apply"]))

    def test_modules_lists_the_registry_with_the_versions_and_the_command(self):
        status, body = self.get("/api/panels/deploy/modules")
        self.assertEqual(status, 200)
        self.assertFalse(body["deployed"])
        self.assertIsNone(body["installedVersion"])
        self.assertIn("quenching-specs", [row["name"] for row in body["modules"]])
        self.assertEqual(set(body["modules"][0]), {"name", "short", "installed", "core", "packages", "skills"})
        self.assertTrue(body["command"].startswith("cq deploy --target ") and body["command"].endswith("--write"))

    def test_modules_reads_the_installed_set_from_the_targets_manifest(self):
        self.installed("0.0.1", ["quenching-git"])
        body = self.get("/api/panels/deploy/modules")[1]
        self.assertEqual((body["installedVersion"], body["installed"]), ("0.0.1", ["quenching-git"]))
        self.assertEqual([r["name"] for r in body["modules"] if r["installed"]], ["quenching-git"])

    def test_the_plan_is_the_function_the_terminal_prints_and_writes_nothing(self):
        body = self.plan("")
        want = deploy_plan(pathlib.Path(self.tmp))[1]
        self.assertEqual({k: v for k, v in body.items() if k not in ("planId", "versionJump")}, want)
        self.assertEqual(body["planId"], deploy_data.plan_id(want))
        self.assertEqual(body["versionJump"], {"from": None, "to": want["version"], "major": False})
        self.assertTrue(body["changes"] and body["written"] is False)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_plan_reads_the_chosen_modules_and_refuses_an_unknown_one(self):
        self.assertEqual(self.plan("quenching-specs,quenching-git")["modules"], ["quenching-specs", "quenching-git"])
        status, body = self.get("/api/panels/deploy/plan?modules=quenching-nope")
        self.assertEqual((status, body["code"], body["unknown"]), (400, "sp-deploy-bad-modules", ["quenching-nope"]))

    def test_the_reads_need_the_token(self):
        for route in ("modules", "plan"):
            with self.subTest(route=route):
                self.assertEqual(self.portal.handle("GET", f"/api/panels/deploy/{route}", HOST)[0], 401)


class Summary(Case):
    def state(self):
        return self.get("/api/shell")[1]

    def test_a_project_with_no_deploy_waits_for_one_in_the_inbox(self):
        shell = self.state()
        self.assertEqual((shell["panels"][0]["summary"]["state"], shell["panels"][0]["summary"]["waiting"]),
                         ("attention", 1))
        self.assertEqual([(i["panel"], i["href"]) for i in shell["inbox"]], [("deploy", "#/deploy")])

    def test_an_older_version_is_an_update_and_a_different_major_is_critical(self):
        major = int(VERSION.split(".")[0])
        self.installed(f"{major}.0.0" if VERSION != f"{major}.0.0" else f"{major}.0.1", ["quenching-specs"])
        self.assertEqual(self.state()["panels"][0]["summary"]["state"], "attention")
        self.manifest.write_text(json.dumps({"version": f"{major + 1}.0.0", "modules": ["quenching-specs"]}),
                                 encoding="utf-8")
        self.assertEqual(self.state()["panels"][0]["summary"]["state"], "critical")

    def test_a_project_at_the_sources_version_is_ok_with_nothing_waiting(self):
        self.installed(VERSION, ["quenching-specs"])
        shell = self.state()
        self.assertEqual((shell["panels"][0]["summary"]["state"], shell["inbox"]), ("ok", []))


class Apply(Case):
    def test_a_stale_plan_id_is_refused_with_the_new_plan_and_writes_nothing(self):
        status, body = self.apply({"modules": ["quenching-specs"], "planId": "0" * 64})
        self.assertEqual((status, body["code"]), (409, "sp-deploy-plan-changed"))
        self.assertEqual(body["plan"]["planId"], self.plan()["planId"])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_confirmed_plan_is_written_and_then_nothing_is_left_to_change(self):
        plan = self.plan()
        status, body = self.apply({"modules": ["quenching-specs"], "planId": plan["planId"]})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"] and body["written"])
        self.assertEqual(body["planId"], plan["planId"])
        self.assertTrue(self.manifest.is_file())
        self.assertEqual([c for c in self.plan()["changes"] if c["change"] != "unchanged"], [])
        self.assertEqual(self.get("/api/panels/deploy/modules")[1]["installed"], ["quenching-specs"])

    def test_a_second_deploy_while_one_runs_is_busy(self):
        plan = self.plan()
        self.assertTrue(deploy_data._DEPLOY_LOCK.acquire(blocking=False))
        try:
            status, body = self.apply({"modules": ["quenching-specs"], "planId": plan["planId"]})
        finally:
            deploy_data._DEPLOY_LOCK.release()
        self.assertEqual((status, body["code"]), (409, "sp-deploy-busy"))
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_write_keeps_every_post_gate_and_validates_its_input(self):
        data = json.dumps({"modules": [], "planId": "x"}).encode()
        self.assertEqual(self.portal.handle("POST", "/api/panels/deploy/apply",
                                            {**HOST, **ORIGIN, "Content-Type": "application/json"}, data)[0], 401)
        self.assertEqual(self.portal.handle("POST", "/api/panels/deploy/apply",
                                            {**AUTH, "Content-Type": "application/json"}, data)[0], 403)
        for payload, code in (({"modules": ["quenching-specs"]}, "sp-deploy-bad-plan"),
                              ({"modules": "x", "planId": "x"}, "sp-deploy-bad-modules"),
                              ({"modules": ["quenching-nope"], "planId": "x"}, "sp-deploy-bad-modules")):
            with self.subTest(payload=payload):
                status, body = self.apply(payload)
                self.assertEqual((status, body["code"]), (400, code))
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_old_portals_module_is_the_same_code_and_the_same_lock(self):
        from quenching.specs import portal_modules
        self.assertIs(portal_modules._DEPLOY_LOCK, deploy_data._DEPLOY_LOCK)
        self.assertIs(portal_modules.deploy_payload, deploy_data.deploy_payload)


class ReadOnly(Case):
    read_only = True

    def test_read_only_refuses_the_deploy_and_still_answers_the_reads(self):
        status, body = self.apply({"planId": "x"})
        self.assertEqual((status, body["code"]), (403, "sp-read-only"))
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertEqual(self.get("/api/panels/deploy/modules")[0], 200)


if __name__ == "__main__":
    unittest.main()
