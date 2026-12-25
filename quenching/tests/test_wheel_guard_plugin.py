"""The wheel carries the `quenching-guard` plugin: a deploy through it writes the clone's tree (spec 3011)."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parents[1]
MANIFEST = ".agents/.quenching-deploy.json"
PLUGIN = ".opencode/plugins/quenching-guard"
FROM_WHEEL = ["-c", "import sys; from quenching_plugin.launch import cq; sys.exit(cq())"]
FROM_CLONE = [str(PLUGIN_ROOT / "assets" / "bin" / "cq")]


@unittest.skipUnless(shutil.which("uv"), "the wheel is built with uv")
class WheelDeploy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = pathlib.Path(tmp.name)
        built = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(cls.root / "dist"),
                                str(PLUGIN_ROOT)], capture_output=True, text=True, encoding="utf-8")
        if built.returncode:
            raise AssertionError(built.stderr)
        cls.site = cls.root / "site"
        with zipfile.ZipFile(next((cls.root / "dist").glob("*.whl"))) as wheel:
            wheel.extractall(cls.site)

    def target(self, name: str) -> pathlib.Path:
        target = self.root / self.id() / name
        target.mkdir(parents=True)
        subprocess.run(["git", "-C", str(target), "init", "-q"], check=True)
        return target

    def deploy(self, source: list[str], target: pathlib.Path) -> None:
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.root / "xdg"), "OPENCODE_CONFIG": "",
               "PYTHONPATH": str(self.site) if source is FROM_WHEEL else ""}
        done = subprocess.run([sys.executable, *source, "deploy", "--target", str(target),
                               "--modules", "all", "--write", "--json"], cwd=self.root, env=env,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def tree(self, target: pathlib.Path) -> dict[str, bytes]:
        files = {}
        for path in target.rglob("*"):
            rel = path.relative_to(target).as_posix()
            if path.is_file() and not rel.startswith(".git/") and "__pycache__" not in path.parts:
                files[rel] = path.read_bytes()
        # Only a git checkout records the commit it deployed from.
        manifest = json.loads(files[MANIFEST])
        manifest.pop("sourceCommit", None)
        files[MANIFEST] = json.dumps(manifest, sort_keys=True).encode()
        return files

    def test_the_wheel_writes_the_tree_the_clone_writes(self):
        clone, wheel = self.target("clone"), self.target("wheel")
        self.deploy(FROM_CLONE, clone)
        self.deploy(FROM_WHEEL, wheel)
        expected, found = self.tree(clone), self.tree(wheel)
        self.assertIn(f"{PLUGIN}/src/index.ts", expected)
        self.assertEqual(sorted(expected), sorted(found))
        self.assertEqual([], [rel for rel in expected if expected[rel] != found[rel]])

    def test_the_wheel_over_a_clone_deploy_keeps_the_plugin(self):
        target = self.target("over")
        self.deploy(FROM_CLONE, target)
        before = sorted(rel for rel in self.tree(target) if "guard" in rel)
        self.deploy(FROM_WHEEL, target)
        self.assertEqual(before, sorted(rel for rel in self.tree(target) if "guard" in rel))


if __name__ == "__main__":
    unittest.main()
