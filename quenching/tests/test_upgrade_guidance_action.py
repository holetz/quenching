"""The 3177 action asks about its own key, and a target that recorded its first file settles."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import upgrade
from quenching.common.deploy import MANIFEST
from quenching.config.seed import seed_document
from quenching.deploy import upgrade as deploy_upgrade

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CQ = str(PLUGIN_ROOT / "assets" / "bin" / "cq")
ID = "3177-guidance-develop"
KEY = "shared.guidance.develop"
# The file 13.1.0 published: its checks are the whole `config check`.
PUBLISHED = {"version": "13.1.0", "title": "Remove shared.guidance.develop, a key no flow reads",
             "runner": "agent", "applies": {"cq": ["config", "check"], "yes": 1},
             "done": {"cq": ["config", "check"], "yes": 0}, "do": ["Remove the key."]}
DECLARES = {"shared": {"guidance": {"develop": "x"}}}
# A target without the key whose whole `config check` still finds something.
OTHER_FINDING = {"shared": {"nothing": 1}}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        self.target = self.tmp / "target"
        self.target.mkdir()
        self.env = {**os.environ, "XDG_CONFIG_HOME": str(self.tmp / "xdg"), "OPENCODE_CONFIG": ""}
        self.env.pop("QUENCHING_CONFIG_PROVIDER", None)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)

    def config(self, text) -> None:
        path = self.target / ".agents" / "quenching.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")

    def cq(self, launcher, *argv) -> tuple[int, dict]:
        done = subprocess.run([sys.executable, str(launcher), *argv, "--json"], cwd=self.target,
                              env=self.env, capture_output=True, text=True, encoding="utf-8",
                              timeout=300)
        return done.returncode, json.loads(done.stdout)


class OneKey(Base):
    def test_the_exit_says_only_whether_the_key_is_declared(self):
        self.assertEqual(1, self.cq(CQ, "config", "check", KEY)[0])          # no file
        for text, code in ((DECLARES, 0), ({"shared": {"guidance": {"develop": None}}}, 0),
                           (OTHER_FINDING, 1), ({}, 1), ("{", 2), ('{"shared": {}, "shared": {}}', 2)):
            with self.subTest(text=text):
                self.config(text)
                before = (self.target / ".agents/quenching.json").read_bytes()
                got, out = self.cq(CQ, "config", "check", KEY)
                self.assertEqual(code, got, out)
                self.assertEqual(before, (self.target / ".agents/quenching.json").read_bytes())


class Action(Base):
    def answer(self):
        return deploy_upgrade.answer(deploy_upgrade.load(PLUGIN_ROOT)[ID], self.target)[0]

    def test_it_is_pending_only_while_the_key_is_declared(self):
        for document, expected in ((OTHER_FINDING, upgrade.DONE),
                                   (seed_document(str(self.target)), upgrade.DONE),
                                   (DECLARES, upgrade.YES), ("{", upgrade.UNKNOWN)):
            with self.subTest(document=document):
                self.config(document)
                self.assertEqual(expected, self.answer())


class Published(Base):
    """A 13.1.0 target recorded the published file; its next deploy asks the corrected one."""

    def setUp(self):
        super().setUp()
        self.source = self.tmp / "source"
        shutil.copytree(PLUGIN_ROOT, self.source,
                        ignore=shutil.ignore_patterns("tests", "__pycache__", "upgrades"))
        (self.source / upgrade.ACTIONS_DIR).mkdir()

    def deploy(self, document: dict) -> list[str]:
        (self.source / upgrade.ACTIONS_DIR / f"{ID}.json").write_text(json.dumps(document))
        code, payload = self.cq(self.source / "assets/bin/cq", "deploy", "--target",
                                str(self.target), "--harness", "claude", "--write")
        self.assertEqual(0, code, payload)
        path = self.target / upgrade.PENDING_LIST
        return json.loads(path.read_text())["pending"] if path.exists() else []

    def recorded(self, config: dict) -> None:
        self.assertEqual([], self.deploy(PUBLISHED))
        manifest = self.target / MANIFEST
        document = json.loads(manifest.read_text())
        document["version"] = "12.2.0"
        manifest.write_text(json.dumps(document))
        self.config(config)
        self.assertEqual([ID], self.deploy(PUBLISHED))     # 12.2.0 → 13.1.0 records it

    def shipped(self) -> dict:
        return json.loads((PLUGIN_ROOT / upgrade.ACTIONS_DIR / f"{ID}.json").read_text("utf-8"))

    def test_a_target_without_the_key_settles_on_the_next_deploy(self):
        self.recorded(OTHER_FINDING)
        self.assertEqual([], self.deploy(self.shipped()))

    def test_a_target_with_the_key_keeps_it_until_its_printed_command_ran(self):
        self.recorded(DECLARES)
        self.assertEqual([ID], self.deploy(self.shipped()))
        launcher = pathlib.Path(".agents/quenching/bin/cq")
        step = self.shipped()["do"][0].split("`cq ", 1)[1].split("`", 1)[0].split()
        self.assertEqual(0, self.cq(launcher, *step)[0])
        code, out = self.cq(launcher, "deploy", "--settle-actions")
        self.assertEqual((0, [ID]), (code, out["settled"]), out)


if __name__ == "__main__":
    unittest.main()
