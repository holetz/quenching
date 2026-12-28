"""The settings an extension declares (`quenching.portal.settings`, contract 1.3): judged at the mount, listed beside the
keys of quenching, written in `extensions.<name>` of the layers each one names, and read by the extension."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import extension as ex
from quenching.portal import host, server as srv
from quenching.portal.panels import configuracao
from quenching.specs.backends.memory import MemoryBackend

TOKEN, PORT = "t0ken", 4321
HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN, "Origin": f"http://127.0.0.1:{PORT}",
           "Content-Type": "application/json"}
COLUMNS = host.Setting("columns", "table", "Columns of the board", "In the order they are drawn.", "board", "Layout", fields=(
    host.SettingField("id", "Id", required=True), host.SettingField("title", "Title", required=True),
    host.SettingField("limit", "Limit", "number"),
    host.SettingField("tone", "Color", "choice", {"calm": "Calm", "hot": "Hot"})))
DENSITY = host.Setting("density", "enum", "Density", section="board", part="Layout", scopes=("project", "user"), default="wide",
                       choices={"wide": "Wide", "tight": "Tight"})
REFRESH = host.Setting("refresh", "integer", "Refresh", section="data", scopes=("user", "project", "local"), default=30,
                       minimum=5, unit="s")
SECTIONS = (host.SettingsSection("data", "Data", order=2), host.SettingsSection("board", "Board", "What the board shows.", 1))


def acme(*settings, **over):
    return ex.Extension(**{"name": "acme", "contract": "1.3", "settings": settings, "setting_sections": SECTIONS, **over})


FULL = acme(COLUMNS, DENSITY, REFRESH)


class Declaration(unittest.TestCase):
    def test_each_section_and_part_comes_in_its_order_with_its_words(self):
        found = ex.mount((FULL,), set()).settings
        self.assertEqual(["extension-acme-board", "extension-acme-data"], [s["id"] for s in found.sections])
        self.assertEqual([{"id": "part-1", "keys": ["extensions.acme.columns", "extensions.acme.density"]}],
                         found.sections[0]["parts"])
        self.assertEqual("Layout", found.words["sections"]["extension-acme-board"]["parts"]["part-1"]["title"])
        self.assertEqual({"calm": "Calm", "hot": "Hot"},
                         found.words["keys"]["extensions.acme.columns"]["fieldOptions"]["tone"])
        self.assertEqual({"unit": "s"}, found.layout["extensions.acme.refresh"])

    def test_a_setting_with_no_section_is_under_the_name_of_the_extension(self):
        found = ex.mount((acme(host.Setting("on", "boolean", "On"), setting_sections=()),), set()).settings
        self.assertEqual(("extension-acme", "acme"),
                         (found.sections[0]["id"], found.words["sections"]["extension-acme"]["title"]))

    def test_every_type_is_taken(self):
        more = {"enum": {"choices": {"a": "A"}}, "choices": {"choices": {"a": "A"}, "default": ["a"]},
                "table": {"fields": (host.SettingField("id", "Id"),), "default": [{"id": "x"}]},
                "color": {"default": "#1a7f5a"}, "list": {"default": ["a"]}}
        from quenching.portal.settings import TYPES
        for kind in TYPES:
            with self.subTest(type=kind):
                self.assertEqual(1, len(ex.mount((acme(host.Setting("x", kind, "X", **more.get(kind, {})), setting_sections=()),),
                                                 set()).settings.entries))

    def test_a_declaration_that_is_wrong_refuses_the_extension_and_names_the_setting(self):
        def one(**over):
            return host.Setting(**{"key": "x", "type": "string", "title": "X", **over})
        field = host.SettingField
        for wrong, said in ((one(key="a.b"), "a.b"), (one(type="blob"), "type"), (one(title=""), "title"),
                            (one(scopes=()), "scopes"), (one(scopes=("branch",)), "scopes"), (one(scopes=("user", "user")), "scopes"),
                            (one(type="enum"), "choices"), (one(choices={"a": "A"}), "choices"), (one(type="table"), "fields"),
                            (one(type="integer", default="3"), "default"), (one(minimum=3), "minimum"),
                            (one(type="table", fields=(field("id", "Id", "blob"),)), "kind"),
                            (one(type="table", fields=(field("a", "A"), field("a", "B"))), "repeats"),
                            (one(type="table", fields=(field("a", "A", "choice"),)), "options"),
                            (one(section="nowhere"), "section"), ("x", "setting")):
            with self.subTest(said=said, wrong=wrong), self.assertRaises(ex.HostRefused) as refused:
                ex.mount((acme(wrong, setting_sections=()),), set())
            self.assertEqual("sp-portal-extension", refused.exception.code)
            self.assertIn(said, refused.exception.message)
        for extension in (acme(one(), one(), setting_sections=()), acme(one()), acme(setting_sections=("x",))):
            with self.assertRaises(ex.HostRefused):
                ex.mount((extension,), set())

    def test_an_older_contract_has_no_settings(self):
        with self.assertRaises(ex.HostRefused) as refused:
            ex.mount((acme(REFRESH, contract="1.2"),), set())
        self.assertEqual("sp-portal-contract", refused.exception.code)


class Screen(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-portal-ext-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.user = pathlib.Path(self.tmp, "home", "config.json")
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user), "QUENCHING_AGENT": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.project = pathlib.Path(self.tmp, ".agents", "quenching.json")
        self.portal = srv.Portal(self.tmp, TOKEN, store=MemoryBackend(), port=PORT, panels=[configuracao.PANEL],
                                 extensions=[FULL])

    def ask(self, method, name, body=None):
        raw = b"" if body is None else json.dumps(body).encode()
        status, _, answer = self.portal.handle(method, f"/api/panels/configuracao/{name}", HEADERS, raw)
        return status, json.loads(answer)

    def write(self, *changes):
        body = {"changes": [{"action": "set", **item} for item in changes]}
        seen = self.ask("POST", "apply", body)[1]
        self.assertEqual([], seen["errors"], seen)
        return self.ask("POST", "apply", {**body, "confirm": True, "versions": {f["layer"]: f["version"] for f in seen["files"]}})

    def test_the_settings_come_after_the_keys_of_quenching(self):
        schema, guide = self.ask("GET", "schema")[1], self.ask("GET", "guide")[1]
        row = schema["keys"][-1]
        self.assertEqual(("extensions.acme.refresh", ["user", "project", "local"], 30), (row["key"], row["layers"], row["default"]))
        self.assertEqual({"value": 30, "source": "default", "path": None}, schema["values"]["extensions.acme.refresh"])
        self.assertEqual("extension-acme", guide["groups"][-1])
        self.assertEqual({row["key"] for row in schema["keys"]}, set(guide["keys"]))
        self.assertEqual("Board", guide["words"]["sections"]["extension-acme-board"]["title"])

    def test_each_setting_is_written_in_its_layers_and_the_last_one_wins(self):
        rows = [{"id": "todo", "title": "To do", "limit": 4, "tone": "calm", "kept": "as it is"}]
        status, body = self.write({"key": "extensions.acme.columns", "layer": "project", "value": rows},
                                  {"key": "extensions.acme.density", "layer": "project", "value": "tight"},
                                  {"key": "extensions.acme.density", "layer": "user", "value": "wide"},
                                  {"key": "extensions.acme.refresh", "layer": "local", "value": 10})
        self.assertEqual((200, ["user", "project", "local"]), (status, body["written"]))
        self.assertEqual({"acme": {"columns": rows, "density": "tight"}}, json.loads(self.project.read_text())["extensions"])
        schema = self.ask("GET", "schema")[1]
        self.assertEqual(("wide", "user"), (schema["values"]["extensions.acme.density"]["value"],
                                            schema["values"]["extensions.acme.density"]["source"]))
        self.assertEqual({"project": "tight", "user": "wide"}, schema["declared"]["extensions.acme.density"])
        self.assertEqual({"columns": rows, "density": "wide", "refresh": 10}, host.setting_values(self.tmp, FULL))

    def test_a_value_or_a_layer_the_setting_does_not_take_is_refused(self):
        for key, layer, value, code in (("columns", "project", [{"id": "a"}], "cq-config-value-invalid"),
                                        ("columns", "user", [], "cq-config-scope"), ("refresh", "project", 1, "cq-config-value-invalid"),
                                        ("columns", "branch", [], "cq-config-scope"), ("other", "project", 1, "cq-config-key-unknown")):
            with self.subTest(key=key, layer=layer):
                body = self.ask("POST", "apply", {"changes": [{"key": f"extensions.acme.{key}", "layer": layer,
                                                               "action": "set", "value": value}]})[1]
                self.assertEqual([code], [error["code"] for error in body["errors"]])

    def test_a_value_written_by_hand_that_does_not_fit_is_shown_and_not_in_force(self):
        self.project.parent.mkdir(parents=True)
        self.project.write_text(json.dumps({"extensions": {"acme": {"refresh": "soon", "density": "tight"}}}), encoding="utf-8")
        schema = self.ask("GET", "schema")[1]
        self.assertEqual({"project": "soon"}, schema["declared"]["extensions.acme.refresh"])
        self.assertEqual({"columns": None, "density": "tight", "refresh": 30}, host.setting_values(self.tmp, FULL))
        self.project.write_text("[1", encoding="utf-8")
        self.assertEqual({"columns": None, "density": "wide", "refresh": 30}, host.setting_values(self.tmp, FULL))


if __name__ == "__main__":
    unittest.main()
