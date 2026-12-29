"""A target several versions behind, from its deploy to an empty pending list.

The source is a copy of the plugin carrying a test action set; the target is deployed by it, and
everything after that runs the target's own deployed `cq`."""
from __future__ import annotations

import json
import os
import pathlib
import shlex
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

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECK = ["config", "check"]  # 0 with every seeded key, 1 while some are missing
WHILE_KEYS_ARE_MISSING = {"applies": {"cq": CHECK, "yes": 1}, "done": {"cq": CHECK, "yes": 0}}


def action(version, runner="agent", **extra) -> dict:
    needs = {"run": ["config", "init", "--write"]} if runner == "command" \
        else {"do": [f"Fill the configuration ({version})"]}
    return {"version": version, "title": f"Change of {version}", "runner": runner,
            **WHILE_KEYS_ARE_MISSING, **needs, **extra}


SHIPPED = {
    "100-before": action("0.9.0"),
    "101-command": action("2.0.0", "command"),
    "102-replaced": action("3.0.0"),
    "103-replacement": action("4.0.0", replaces=["102-replaced"]),
    "104-not-applicable": action("5.0.0", applies={"cq": CHECK, "yes": 0}),
    "105-already-done": action("5.0.0", applies={"cq": CHECK, "yes": 1},
                               done={"cq": CHECK, "yes": 1}),
    "106-person": action("next", "person"),
    "107-later": action("999999.0.0"),
}


class Journey(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.source, self.target = root / "source", root / "target"
        shutil.copytree(PLUGIN_ROOT, self.source,
                        ignore=shutil.ignore_patterns("tests", "__pycache__", "upgrades"))
        self.target.mkdir()
        self.env = {**os.environ, "XDG_CONFIG_HOME": str(root / "xdg"), "OPENCODE_CONFIG": ""}
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)

    def cq(self, launcher: pathlib.Path, *argv) -> tuple[int, dict]:
        done = subprocess.run([sys.executable, str(launcher), *argv, "--json"], cwd=self.target,
                              env=self.env, capture_output=True, text=True, encoding="utf-8",
                              timeout=300)
        return done.returncode, json.loads(done.stdout)

    def from_source(self, *argv):
        return self.cq(self.source / "assets/bin/cq", "deploy", "--target", str(self.target),
                       "--harness", "claude", *argv)

    def deployed(self, *argv):
        return self.cq(pathlib.Path(".agents/quenching/bin/cq"), *argv)

    def config(self, document: dict) -> None:
        (self.target / ".agents/quenching.json").write_text(json.dumps(document))

    def listed(self):
        return list(upgrade.read_pending(self.target).ids) or None

    def test_skipped_versions_are_listed_once_and_settled_after_an_interruption(self):
        code, payload = self.from_source("--write")
        self.assertEqual((code, payload["upgrade"]["actions"], self.listed()), (0, [], None))
        self.config({})
        manifest = self.target / MANIFEST
        document = json.loads(manifest.read_text())
        document["version"] = "1.0.0"
        manifest.write_text(json.dumps(document))
        folder = self.source / upgrade.ACTIONS_DIR
        folder.mkdir()
        for name, shipped in SHIPPED.items():
            (folder / f"{name}.json").write_text(json.dumps(shipped))

        code, payload = self.from_source("--write")
        self.assertEqual(code, 0, payload)
        expected = ["101-command", "103-replacement", "106-person"]
        self.assertEqual([item["id"] for item in payload["upgrade"]["actions"]], expected)
        self.assertEqual(self.listed(), expected)

        code, payload = self.deployed("deploy", "--actions")
        self.assertEqual(code, 1, payload)
        found = payload["upgrade"]["actions"]
        self.assertEqual([item["id"] for item in found], expected)
        code, doctor = self.deployed("doctor")
        self.assertEqual([item["id"] for item in doctor["upgradeActions"]["pending"]], expected)

        # The printed line runs as printed; its refusal leaves the action pending.
        line = shlex.split(found[0]["command"], posix=os.name != "nt")
        self.assertEqual(self.cq(pathlib.Path(line[0]), *line[1:])[0], 2)
        # Interrupted half way: some keys written, the work not finished.
        self.config({"backend": "git"})
        self.assertEqual(self.deployed("deploy", "--settle-actions")[1]["settled"], [])
        self.assertEqual(self.listed(), expected)

        self.config(seed_document(str(self.target)))
        code, payload = self.deployed("deploy", "--settle-actions")
        self.assertEqual((code, payload["settled"]), (0, expected))
        self.assertEqual(self.deployed("deploy", "--actions")[0], 0)
        self.assertEqual(self.from_source("--write")[0], 0)
        self.assertEqual(self.listed(), None)


if __name__ == "__main__":
    unittest.main()
