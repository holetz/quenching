"""The deploy carries the two opt-in OpenCode plugins in its payload and turns neither on."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import tree as deploy_tree
from quenching.deploy.cli import main as deploy_main

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parents[1]
PAYLOAD = ".agents/quenching/assets"
# What OpenCode answers for a plugin folder that has no `node_modules`.
HOST_PROVIDED = {"@opencode/plugin", "@opencode/plugin/rpc", "@opencode/plugin/tui",
                 "@opentui/solid", "solid-js"}


def imports(text: str) -> set[str]:
    found = set(re.findall(r"""^\s*(?:import|export|\})[^"'\n]*\bfrom\s*["']([^"'\n]+)["']""", text, re.M))
    found |= set(re.findall(r"""^\s*import\s*["']([^"'\n]+)["']""", text, re.M))
    found |= set(re.findall(r"""\b(?:import|require)\(\s*["']([^"'\n]+)["']""", text))
    return found | set(re.findall(r"@jsxImportSource\s+(\S+)", text))


class TheBands(unittest.TestCase):
    def deploy(self, target: pathlib.Path, *argv):
        out = io.StringIO()
        env = {"XDG_CONFIG_HOME": str(target / "xdg"), "OPENCODE_CONFIG": ""}
        with mock.patch.dict(os.environ, env), \
                mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(target), "--modules", "core", *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def target(self) -> pathlib.Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = pathlib.Path(tmp.name)
        subprocess.run(["git", "-C", str(target), "init", "-q"], check=True)
        return target

    def test_the_payload_holds_what_opencode_loads_and_the_licence_and_nothing_else(self):
        for name in deploy_tree.BANDS:
            with self.subTest(name=name):
                files = deploy_tree.band_plugin_files(deploy_tree.source_root(), name)
                for rel in ("package.json", "README.md", "LICENSE", "NOTICE.md", "src/index.ts",
                            "src/tui.tsx", "src/rpc.ts", "gui/plugin.toml", "gui/init.js"):
                    self.assertIn(rel, files)
                self.assertEqual([], [rel for rel in files if re.search(
                    r"node_modules|(^|/)tests?/|lock|tsconfig", rel)])
                exported = json.loads(files["package.json"][0])["exports"].values()
                self.assertEqual([], [path for path in exported if path[2:] not in files])

    def test_every_import_is_relative_builtin_or_answered_by_the_host(self):
        """The copy has no `node_modules`: any other import would stop the plugin from loading."""
        for name in deploy_tree.BANDS:
            files = deploy_tree.band_plugin_files(deploy_tree.source_root(), name)
            read = 0
            for rel, (data, _mode) in files.items():
                if not rel.endswith((".ts", ".tsx", ".js")):
                    continue
                for module in imports(data.decode("utf-8")):
                    read += 1
                    with self.subTest(file=f"{name}/{rel}", module=module):
                        if module.startswith("."):
                            folder = pathlib.PurePosixPath(rel).parent
                            self.assertIn(os.path.normpath(folder / module), files)
                        else:
                            self.assertTrue(module.startswith("node:") or module in HOST_PROVIDED)
            self.assertGreater(read, 5)

    def test_opencode_gets_both_in_the_payload_and_neither_is_turned_on(self):
        target = self.target()
        self.assertEqual(0, self.deploy(target, "--harness", "opencode", "--write")[0])
        for name in deploy_tree.BANDS:
            self.assertTrue((target / PAYLOAD / name / "src/index.ts").is_file())
        self.assertEqual(["quenching-guard"], os.listdir(target / ".opencode/plugins"))
        self.assertNotIn("plugins", json.loads((target / "opencode.json").read_text("utf-8")))
        code, report = self.deploy(target, "--check")
        self.assertEqual((0, []), (code, report["changes"]))
        stray = target / PAYLOAD / "opencode-quota/src/old.ts"
        stray.write_text("// left by an older version\n", encoding="utf-8")
        self.assertIn(f"{PAYLOAD}/opencode-quota/src/old.ts",
                      [change["path"] for change in self.deploy(target, "--check")[1]["changes"]])

    def test_another_harness_carries_neither(self):
        target = self.target()
        self.assertEqual(0, self.deploy(target, "--harness", "claude", "--write")[0])
        self.assertEqual([], list((target / PAYLOAD).glob("opencode-*")))

    def test_a_target_deploys_them_again_from_its_own_copy(self):
        target = self.target()
        self.deploy(target, "--harness", "opencode", "--write")
        vendored = target / ".agents/quenching"
        for name in deploy_tree.BANDS:
            self.assertEqual(deploy_tree.band_plugin_files(deploy_tree.source_root(), name),
                             deploy_tree.band_plugin_files(vendored, name))

    @unittest.skipUnless(shutil.which("uv"), "the wheel is built with uv")
    def test_the_wheel_carries_the_same_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            built = subprocess.run(["uv", "build", "--wheel", "--out-dir", tmp, str(PLUGIN_ROOT)],
                                   capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(0, built.returncode, built.stderr)
            with zipfile.ZipFile(next(pathlib.Path(tmp).glob("*.whl"))) as wheel:
                names = wheel.namelist()
        for name in deploy_tree.BANDS:
            prefix = f"quenching_plugin/assets/{name}/"
            self.assertEqual(
                sorted(deploy_tree.band_plugin_files(deploy_tree.source_root(), name)),
                sorted(entry[len(prefix):] for entry in names if entry.startswith(prefix)))


if __name__ == "__main__":
    unittest.main()
