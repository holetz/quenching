"""`cq config unset` removes an unregistered key the chosen layer declares, and nothing else."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CQ = str(PLUGIN_ROOT / "assets" / "bin" / "cq")
ACTION = PLUGIN_ROOT / "assets" / "upgrades" / "3177-guidance-develop.json"


class Unset(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name) / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)
        self.env = {**os.environ, "XDG_CONFIG_HOME": str(pathlib.Path(tmp.name) / "xdg")}
        self.env.pop("QUENCHING_CONFIG_PROVIDER", None)

    def path(self, layer: str) -> pathlib.Path:
        name = "quenching.local.json" if layer == "local" else "quenching.json"
        return self.root / ".agents" / name

    def declare(self, document: dict, layer: str = "project") -> None:
        self.path(layer).parent.mkdir(exist_ok=True)
        self.path(layer).write_text(json.dumps(document), encoding="utf-8")

    def document(self, layer: str = "project") -> dict:
        return json.loads(self.path(layer).read_text(encoding="utf-8"))

    def config(self, *argv) -> tuple[int, dict]:
        done = subprocess.run([sys.executable, CQ, "config", *argv, "--json"], cwd=self.root,
                              env=self.env, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, json.loads(done.stdout)

    def test_the_command_the_upgrade_action_prints_works(self):
        step = json.loads(ACTION.read_text(encoding="utf-8"))["do"][0]
        command = step.split("`cq config ", 1)[1].split("`", 1)[0].split()
        self.declare({"shared": {"guidance": {"develop": "x", "execute": "y"}}})
        code, out = self.config(*command)
        self.assertEqual((0, True, "x"), (code, out.get("changed"), out.get("previous")), out)
        self.assertEqual({"shared": {"guidance": {"execute": "y"}}}, self.document())

    def test_a_mistyped_key_is_renamed(self):
        self.declare({"shared": {"autonomy": {"maxWorker": 3}, "components": {"usageWindowDays": 9}}})
        self.assertEqual(0, self.config("set", "shared.autonomy.maxWorkers", "3", "--layer", "project")[0])
        code, out = self.config("unset", "shared.autonomy.maxWorker", "--layer", "project")
        self.assertEqual(0, code, out)
        self.assertEqual({"shared": {"autonomy": {"maxWorkers": 3},
                                     "components": {"usageWindowDays": 9}}}, self.document())

    def test_the_local_layer_loses_only_its_own_key(self):
        self.declare({"shared": {"nothing": 1}})
        self.declare({"shared": {"nothing": {"a": 2}, "other": 3}}, "local")
        code, out = self.config("unset", "shared.nothing", "--layer", "local")
        self.assertEqual(0, code, out)
        self.assertEqual({"shared": {"other": 3}}, self.document("local"))
        self.assertEqual({"shared": {"nothing": 1}}, self.document())

    def test_a_key_the_layer_does_not_declare_stays_refused(self):
        self.declare({"shared": {"nothing": 1}})
        before = self.path("project").read_bytes()
        for argv in (("shared.absent", "project"), ("shared.nothing.deeper.still", "project"),
                     ("shared.nothing", "local")):
            with self.subTest(argv=argv):
                code, out = self.config("unset", argv[0], "--layer", argv[1])
                self.assertEqual(2, code, out)
                self.assertIn(out["code"], ("cq-config-key-unknown", "cq-config-path-not-object"))
        self.assertEqual(before, self.path("project").read_bytes())

    def test_a_block_holding_registered_keys_stays_refused(self):
        self.declare({"shared": {"autonomy": {"maxWorkers": 3, "nothing": 1}}})
        before = self.path("project").read_bytes()
        for key in ("shared", "shared.autonomy"):
            with self.subTest(key=key):
                code, out = self.config("unset", key, "--layer", "project")
                self.assertEqual((2, "cq-config-key-unknown"), (code, out["code"]), out)
        self.assertEqual(before, self.path("project").read_bytes())

    def test_a_block_the_code_reads_without_naming_stays_refused(self):
        document = {"specs": {"store": {"git": {"remote": "origin"}}},
                    "shared": {"hooks": {"after": ["x"]}},
                    "proof": {"cost": {"scopes": {"close": "make"}}},
                    "permissions": {"allow": ["x"]}}
        self.declare(document)
        self.declare({"specs": document["specs"], "permissions": document["permissions"]}, "local")
        before = [self.path(layer).read_bytes() for layer in ("project", "local")]
        for key in ("specs.store", "specs.store.git", "shared.hooks.after", "proof.cost.scopes.close",
                    "permissions", "permissions.allow"):
            for layer in ("project", "local"):
                with self.subTest(key=key, layer=layer):
                    code, out = self.config("unset", key, "--layer", layer)
                    self.assertEqual((2, "cq-config-key-unknown"), (code, out["code"]), out)
        self.assertEqual(before, [self.path(layer).read_bytes() for layer in ("project", "local")])

    def test_a_block_of_reported_leaves_goes_whole(self):
        self.declare({"shared": {"nothing": {"a": 1, "b": {"c": 2}}, "other": 3}})
        code, out = self.config("unset", "shared.nothing", "--layer", "project")
        self.assertEqual(0, code, out)
        self.assertEqual({"shared": {"other": 3}}, self.document())

    def test_set_stays_refused(self):
        self.declare({"shared": {"nothing": 1}})
        code, out = self.config("set", "shared.nothing", "2", "--layer", "project")
        self.assertEqual((2, "cq-config-key-unknown"), (code, out["code"]), out)

    def test_a_mistyped_private_key_is_not_echoed(self):
        self.declare({"shared": {"denyListFile": "/home/someone/names"}})
        code, out = self.config("unset", "shared.denyListFile", "--layer", "project")
        self.assertEqual((0, "(private)"), (code, out["previous"]), out)


if __name__ == "__main__":
    unittest.main()
