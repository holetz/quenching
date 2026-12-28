"""The `integration` layer: registered, applied by its plugin, and selectable end to end.

The plugin is exercised with fake items for the unit of the decision, and once against the real
suite with `--collect-only`: a marker that does not reach collection would make the affected run
silently larger than promised, which is the failure this file is here to catch.
"""

from __future__ import annotations

import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import tomllib
import unittest
from types import SimpleNamespace

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import layers  # noqa: E402

TESTS_DIR = pathlib.Path(__file__).resolve().parent
HAS_PYTEST = importlib.util.find_spec("pytest") is not None
# Run with `-S`, so no installed package is importable. `None` in `sys.modules` then makes the import
# of a standard module Windows lacks fail too. What the standard library itself needs of them on this
# platform (`shutil` imports `posix`) is loaded first.
LOAD_AS_WINDOWS = """
import shutil, subprocess, sys, tempfile, unittest, unittest.mock
sys.modules.update(dict.fromkeys(("crypt", "curses", "fcntl", "grp", "nis", "ossaudiodev", "posix",
                                  "pty", "pwd", "readline", "resource", "spwd", "syslog",
                                  "termios", "tty")))
loader = unittest.TestLoader()
loader.discover(sys.argv[1], pattern="test_toolchain_*.py")
sys.exit("\\n".join(loader.errors) or 0)
"""


class Marker(unittest.TestCase):
    def test_it_is_registered_as_a_marker(self):
        config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        markers = config["tool"]["pytest"]["ini_options"]["markers"]
        self.assertTrue(any(entry.startswith("integration:") for entry in markers), markers)

    @unittest.skipUnless(HAS_PYTEST, "the hook imports pytest")
    def test_only_the_listed_modules_get_the_marker(self):
        marked: list[str] = []

        def item(name: str):
            return SimpleNamespace(path=pathlib.Path("tests") / name,
                                   add_marker=lambda marker, name=name: marked.append(name))

        layers.pytest_collection_modifyitems(
            None, [item("test_git.py"), item("test_toolchain_layers.py"), item("test_deploy.py")])
        self.assertEqual(["test_git.py", "test_deploy.py"], marked)

    def test_the_listed_modules_all_exist(self):
        for name in sorted(layers.INTEGRATION_MODULES):
            with self.subTest(name=name):
                self.assertTrue((TESTS_DIR / name).is_file())

    @unittest.skipUnless(HAS_PYTEST, "pytest is not installed in this interpreter")
    def test_collection_selects_only_the_listed_modules(self):
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "quenching/tests", "-q", "--collect-only",
             "-p", "scripts.toolchain.layers", "-m", "integration"],
            cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        collected = [line.split("::")[0] for line in proc.stdout.splitlines() if "::" in line]
        self.assertTrue(collected, "no test collected under the integration marker")
        names = {pathlib.Path(path).name for path in collected}
        self.assertEqual(set(layers.INTEGRATION_MODULES), names)


class LoadsOnTheWindowsJob(unittest.TestCase):
    """The Windows job of the full gate installs nothing and has no POSIX modules. The guard lives
    here because the selector runs this file on any change in the test folder."""

    def load(self, folder: pathlib.Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-S", "-c", LOAD_AS_WINDOWS, str(folder)],
                              cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8",
                              timeout=300)

    def test_every_toolchain_test_loads(self):
        done = self.load(TESTS_DIR)
        self.assertEqual(0, done.returncode, done.stderr)

    def test_a_package_or_a_posix_module_is_caught(self):
        for module in ("coverage", "fcntl"):
            with self.subTest(module=module), tempfile.TemporaryDirectory() as folder:
                probe = pathlib.Path(folder) / "test_toolchain_probe.py"
                probe.write_text(f"import {module}\n", encoding="utf-8")
                done = self.load(probe.parent)
                self.assertNotEqual(0, done.returncode)
                self.assertIn(module, done.stderr)


class ProseReadersStayLight(unittest.TestCase):
    """A prose cut of the git front reaches its phrase readers in the `--affected` run (spec 2622):
    they live in `test_git_prose.py`, outside the deferred layer, not in `test_git.py`."""

    PROSE = ("quenching/skills/quenching-git/references/commit-incremental.md",
             "quenching/skills/quenching-git/references/branch.md",
             "quenching/skills/quenching-git/references/pr-create.md",
             "quenching/skills/quenching-git/references/cleanup.md",
             "quenching/agents/spec-verifier.md",
             "quenching/agents/spec-reviewer.md",
             "quenching/skills/quenching-specs/references/conclude.md")

    def test_a_git_prose_change_selects_its_readers_outside_the_integration_layer(self):
        from scripts.toolchain import affected
        self.assertNotIn("test_git_prose.py", layers.INTEGRATION_MODULES)
        for path in self.PROSE:
            with self.subTest(path=path):
                got = affected.select(REPO_ROOT, files=[path])
                self.assertFalse(got.complete)
                light = {test for test in got.tests
                         if pathlib.Path(test).name not in layers.INTEGRATION_MODULES}
                self.assertIn("quenching/tests/test_git_prose.py", light)


if __name__ == "__main__":
    unittest.main()
