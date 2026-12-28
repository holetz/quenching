"""The portal's Configuração panel (`quenching.portal.panels.configuracao`, spec 2694): the read is the carrier
`cq config schema --values` prints, and the write is `cq config set|unset` with a preview before the confirmation.
Ported from the settings cases of `test_specs_portal.py`."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.config import guide, layers, schema_payload
from quenching.portal import server as srv
from quenching.portal.panels import all_panels, configuracao
from quenching.specs.backends.memory import MemoryBackend

TOKEN = "t0ken"
PORT = 4321
HOST = {"Host": f"127.0.0.1:{PORT}"}
AUTH = {**HOST, "X-Quenching-Token": TOKEN}
JSON = {**AUTH, "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}
KEY = "shared.ci.enforce"


class Case(unittest.TestCase):
    read_only = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-portal-cfg-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.project = pathlib.Path(self.tmp, ".agents", "quenching.json")
        self.local = pathlib.Path(self.tmp, ".agents", "quenching.local.json")
        self.portal = srv.Portal(self.tmp, TOKEN, store=MemoryBackend(), read_only=self.read_only, port=PORT,
                                 panels=[configuracao.PANEL])

    def get(self, target):
        status, _, raw = self.portal.handle("GET", target, AUTH)
        return status, json.loads(raw)

    def set(self, **data):
        body = {"key": KEY, "layer": "project", "value": "off", **data}
        if body.get("confirm") is True and "expected" not in body:     # as the screen does: what its preview showed
            body["expected"] = self.post({**body, "confirm": False})[1].get("previous")
        return self.post(body)

    def post(self, body):
        status, _, raw = self.portal.handle("POST", "/api/panels/configuracao/set", JSON, json.dumps(body).encode())
        return status, json.loads(raw)


class Read(Case):
    def test_the_panel_is_registered_in_the_settings_section_with_its_screen(self):
        self.assertIn("configuracao", [p.id for p in all_panels()])
        shell = self.get("/api/shell")[1]
        row = shell["panels"][0]
        self.assertEqual((row["id"], row["section"], row["screen"], row["cli"]),
                         ("configuracao", "settings", "/screens/configuracao.js", "cq config schema --values"))
        self.assertEqual((row["summary"]["state"], row["reads"], row["writes"]), ("ok", ["guide", "schema"], ["apply", "set"]))
        self.assertRegex(row["summary"]["text"], r"^\d+ chaves$")

    def test_the_brand_in_force_shows_its_value_and_its_layer(self):
        self.assertEqual(self.set(key="shared.portal.brand.accent", value="#9c5a00", confirm=True)[0], 200)
        values = self.get("/api/panels/configuracao/schema?key=shared.portal")[1]["values"]
        self.assertEqual((values["shared.portal.brand.accent"]["value"], values["shared.portal.brand.accent"]["source"]),
                         ("#9c5a00", "repository"))
        self.assertIsNone(values["shared.portal.brand.logo"]["value"])
        self.assertEqual(self.set(key="shared.portal.brand.accent", value="red")[0], 400)

    def test_the_read_is_the_function_the_terminal_prints(self):
        want, _ = schema_payload(self.tmp, None, None, values=True)
        status, body = self.get("/api/panels/configuracao/schema")
        self.assertEqual((status, body), (200, want))
        self.assertEqual(set(body["values"][body["keys"][0]["key"]]), {"value", "source", "path"})

    def test_the_filters_narrow_and_an_unknown_category_is_refused(self):
        status, body = self.get("/api/panels/configuracao/schema?category=autonomy&key=shared.autonomy")
        self.assertEqual(status, 200)
        self.assertTrue(body["keys"] and all(k["key"].startswith("shared.autonomy") for k in body["keys"]))
        status, body = self.get("/api/panels/configuracao/schema?category=zz")
        self.assertEqual((status, body["code"]), (404, "cq-config-category-unknown"))

    def test_the_read_and_the_write_need_the_token(self):
        self.assertEqual(self.portal.handle("GET", "/api/panels/configuracao/schema", HOST)[0], 401)
        headers = {**HOST, "Origin": JSON["Origin"], "Content-Type": "application/json"}
        self.assertEqual(self.portal.handle("POST", "/api/panels/configuracao/set", headers, b"{}")[0], 401)


class Write(Case):
    def test_the_weekly_load_is_saved_and_one_beyond_a_week_is_refused(self):
        for bad in (0, 169):
            self.assertEqual(400, self.set(key="specs.weeklyHours", value=bad, confirm=True)[0], bad)
        status, body = self.set(key="specs.weeklyHours", value=36, confirm=True)
        self.assertEqual(200, status, body)
        self.assertEqual(36, json.loads(self.project.read_text())["specs"]["weeklyHours"])

    def test_without_confirm_it_answers_the_preview_and_writes_nothing(self):
        status, body = self.set()
        self.assertEqual(status, 200, body)
        self.assertTrue(body["dryRun"] and body["changed"])
        self.assertEqual((body["previous"], body["value"]), (None, "off"))
        self.assertFalse(self.project.exists())

    def test_confirm_writes_the_layer_and_the_read_returns_it(self):
        status, body = self.set(confirm=True)
        self.assertEqual(status, 200, body)
        self.assertNotIn("dryRun", body)
        self.assertEqual(json.loads(self.project.read_text())["shared"]["ci"]["enforce"], "off")
        row = self.get(f"/api/panels/configuracao/schema?key={KEY}")[1]["values"][KEY]
        self.assertEqual((row["value"], row["source"]), ("off", "repository"))
        status, body = self.set(action="unset", confirm=True)
        self.assertEqual((status, body["changed"]), (200, True))
        self.assertNotIn("enforce", self.project.read_text())

    def test_a_value_changed_after_the_preview_is_not_overwritten(self):
        seen = self.set()[1]["previous"]
        self.project.parent.mkdir(parents=True, exist_ok=True)
        self.project.write_text(json.dumps({"shared": {"ci": {"enforce": "block"}}}), encoding="utf-8")
        held = self.project.read_text(encoding="utf-8")
        for action in ("set", "unset"):
            status, body = self.set(action=action, confirm=True, expected=seen)
            self.assertEqual((409, "cq-config-changed"), (status, body["code"]), body)
            self.assertIn("block", body["message"])
        self.assertEqual(held, self.project.read_text(encoding="utf-8"))
        self.assertEqual(200, self.set(confirm=True, expected="block")[0])

    def test_a_confirmation_without_the_shown_value_or_with_another_type_writes_nothing(self):
        status, body = self.post({"key": KEY, "layer": "project", "action": "set", "value": "off", "confirm": True})
        self.assertEqual((409, "sp-settings-version-missing"), (status, body["code"]))
        self.assertEqual(409, self.set(confirm=True, expected=False)[0])
        self.assertFalse(self.project.exists())

    def test_the_local_layer_takes_a_machine_key_and_refuses_a_project_key(self):
        status, body = self.set(key="shared.cache.costStyle", layer="local", value="times", confirm=True)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(self.local.read_text())["shared"]["cache"]["costStyle"], "times")
        status, body = self.set(layer="local", confirm=True)
        self.assertEqual((status, body["code"]), (400, "cq-config-scope-project"))

    def test_a_private_key_stays_out_of_the_layers_the_team_shares(self):
        data = {"key": "shared.denylistFile", "value": "~/terms.txt"}
        for confirm in (False, True):
            status, body = self.set(**data, layer="project", confirm=confirm)
            self.assertEqual((status, body["code"]), (400, "cq-config-scope-private"))
        self.assertFalse(self.project.exists())
        self.assertEqual(self.set(**data, layer="local", confirm=True)[0], 200)
        row = self.get("/api/panels/configuracao/schema?key=shared.denylistFile")[1]["keys"][0]
        self.assertEqual(["user", "local"], row["layers"])

    def test_bad_requests_are_refused_and_touch_no_file(self):
        cases = [({"layer": "user"}, "sp-settings-bad-layer"), ({"value": "nope"}, "cq-config-value-invalid"),
                 ({"key": "no.such.key"}, "cq-config-key-unknown"), ({"key": ""}, "sp-settings-bad-input"),
                 ({"action": "drop"}, "sp-settings-bad-input")]
        for extra, code in cases:
            with self.subTest(extra=extra):
                status, body = self.set(confirm=True, **extra)
                self.assertEqual((status, body["code"]), (400, code))
        self.assertFalse(self.project.exists())

    def test_an_unreadable_layer_file_is_a_conflict_and_stays_as_it_was(self):
        self.project.parent.mkdir(parents=True)
        self.project.write_text("[1]")
        status, body = self.set(confirm=True)
        self.assertEqual((status, body["code"]), (409, "cq-config-unparseable"))
        self.assertEqual(self.project.read_text(), "[1]")

    def test_a_refusal_says_what_to_correct_in_one_sentence_of_the_portal(self):
        self.project.parent.mkdir(parents=True)
        self.project.write_text("[1]")
        body = self.set(confirm=True)[1]
        self.assertEqual(("a configuração não foi gravada: confira a chave, o valor, a camada e o arquivo; o detalhe está "
                          "no terminal do portal", "fix the file by hand; set never rewrites a file it cannot read"),
                         (body["message"], body.get("remedy")))


class Guide(Case):
    def test_the_screen_gets_the_place_the_editor_and_the_words_of_each_key(self):
        status, body = self.get("/api/panels/configuracao/guide")
        self.assertEqual(200, status, body)
        self.assertEqual({"groups", "sections", "keys", "words"}, set(body))
        self.assertEqual({row["key"] for row in self.get("/api/panels/configuracao/schema")[1]["keys"]},
                         set(body["words"]["keys"]))
        self.assertEqual(guide.words("pt-BR"), body["words"])
        status, _, raw = self.portal.handle("GET", "/api/panels/configuracao/guide", {**AUTH, "X-Quenching-Language": "en"})
        self.assertEqual(guide.words("en"), json.loads(raw)["words"])


class Apply(Case):
    def setUp(self):
        super().setUp()
        self.user = pathlib.Path(self.tmp, "home", "config.json")
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user), "QUENCHING_AGENT": "0"})
        env.start()
        self.addCleanup(env.stop)

    def apply(self, *changes, **data):
        body = {"changes": [{"action": "set", **item} for item in changes], **data}
        status, _, raw = self.portal.handle("POST", "/api/panels/configuracao/apply", JSON, json.dumps(body).encode())
        return status, json.loads(raw)

    def confirm(self, *changes):
        seen = self.apply(*changes)[1]
        return self.apply(*changes, confirm=True, versions={file["layer"]: file["version"] for file in seen["files"]})

    TWO = ({"key": KEY, "layer": "project", "value": "off"}, {"key": "shared.autonomy.merge", "layer": "user", "value": "never"})

    def test_the_review_shows_the_lines_of_each_file_and_writes_nothing(self):
        status, body = self.apply(*self.TWO)
        self.assertEqual((200, True, []), (status, body["dryRun"], body["errors"]), body)
        self.assertEqual([("user", True), ("project", True)], [(file["layer"], file["new"]) for file in body["files"]])
        self.assertIn({"op": "+", "text": '      "enforce": "off"'}, body["files"][1]["lines"])
        self.assertFalse(self.project.exists() or self.user.exists())

    def test_the_confirmation_writes_every_file_and_the_read_returns_each_layer(self):
        self.assertEqual((200, ["user", "project"]), (lambda s, b: (s, b["written"]))(*self.confirm(*self.TWO)))
        schema = self.get("/api/panels/configuracao/schema")[1]
        self.assertEqual({"project": "off"}, schema["declared"][KEY])
        self.assertEqual("user", schema["values"]["shared.autonomy.merge"]["source"])
        status, body = self.confirm({"key": KEY, "layer": "project", "action": "unset"},
                                    {"key": "specs.subjects", "layer": "project",
                                     "value": {"core": {"name": "Core", "description": "the library"}}})
        self.assertEqual((200, ["project"]), (status, body["written"]))
        self.assertEqual({"specs": {"subjects": {"core": {"name": "Core", "description": "the library"}}}},
                         json.loads(self.project.read_text()))

    def test_each_change_that_is_not_accepted_says_why_and_no_file_is_written(self):
        wrong = ({"key": KEY, "layer": "project", "value": "nope"}, {"key": KEY, "layer": "local", "value": "off"},
                 {"key": "specs.subjects", "layer": "project", "value": {"core": {"name": "Core"}}},
                 {"key": "specs.tagCatalog", "layer": "branch", "value": {"a": "x"}})
        status, body = self.apply(*wrong)
        self.assertEqual(200, status, body)
        self.assertEqual(["cq-config-value-invalid", "cq-config-scope-project", "cq-config-value-invalid",
                          "cq-config-no-branch"], [error["code"] for error in body["errors"]])
        self.assertEqual("Este valor não cabe nesta configuração.", body["errors"][2]["message"])
        self.assertIn("description", body["errors"][2]["detail"])
        self.assertEqual(400, self.apply(*wrong, confirm=True, versions={})[0])
        self.assertFalse(self.project.exists() or self.local.exists())

    def test_a_file_that_changed_after_the_review_keeps_every_layer_as_it_was(self):
        seen = {file["layer"]: file["version"] for file in self.apply(*self.TWO)[1]["files"]}
        self.assertEqual("sp-settings-version-missing", self.apply(*self.TWO, confirm=True)[1]["code"])
        self.project.parent.mkdir(parents=True, exist_ok=True)
        self.project.write_text('{"backend": "git"}', encoding="utf-8")
        status, body = self.apply(*self.TWO, confirm=True, versions=seen)
        self.assertEqual((409, "cq-config-changed"), (status, body["code"]))
        self.assertEqual("A camada projeto mudou depois da revisão, e nada foi gravado. Revise de novo.", body["message"])
        self.assertEqual('{"backend": "git"}', self.project.read_text())
        self.assertFalse(self.user.exists())

    def test_a_write_that_stops_halfway_says_what_is_on_disk(self):
        real = layers.save
        def failing(root, layer):
            if layer.name == "project":
                raise PermissionError(13, "denied", str(self.project))
            real(root, layer)
        with mock.patch.object(layers, "save", failing):
            status, body = self.confirm(*self.TWO)
        self.assertEqual((409, ["user"]), (status, body["changed"]))
        self.assertTrue(body["message"].startswith("Gravado em usuário; a camada projeto não foi gravada: "), body)
        self.assertNotIn(self.tmp, json.dumps(body))
        self.assertTrue(self.user.exists())

    def test_a_request_with_no_list_of_changes_is_refused(self):
        for changes in ([], None, ["x"], [{"key": KEY, "layer": "project", "action": "set"}], [dict(self.TWO[0], action="set")] * 2):
            status, _, raw = self.portal.handle("POST", "/api/panels/configuracao/apply", JSON,
                                                json.dumps({"changes": changes}).encode())
            self.assertEqual((400, "sp-settings-bad-input"), (status, json.loads(raw)["code"]))
        self.assertEqual("sp-settings-bad-layer", self.apply({"key": KEY, "layer": "zz", "value": "off"})[1]["code"])


class ReadOnly(Case):
    read_only = True

    def test_read_only_refuses_the_write_and_still_answers_the_read(self):
        status, body = self.set(confirm=True)
        self.assertEqual((status, body["code"]), (403, "sp-read-only"))
        self.assertFalse(os.path.exists(self.project))
        self.assertEqual(self.get("/api/panels/configuracao/schema")[0], 200)


if __name__ == "__main__":
    unittest.main()
