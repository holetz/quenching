"""Python bytecode is never a skill's content."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.components.commands import bridge
from quenching.components.commands.cli import main as components_main
from quenching.deploy.cli import main as deploy_main

SKILL = "---\nname: tool\ndescription: A tool.\n---\n# Body\n"
COPIES = (".agents/skills/tool", ".claude/skills/tool")


class _Target(unittest.TestCase):
    def setUp(self):
        for name in ("target", "xdg"):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            setattr(self, name, pathlib.Path(os.path.realpath(tmp.name)))
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True, capture_output=True)
        for patch in (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.xdg),
                                                   "OPENCODE_CONFIG": ""}),
                      mock.patch("quenching.deploy.cli._precompile", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def _run(self, main, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main([*argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def deploy(self, *argv):
        return self._run(deploy_main, ["--target", str(self.target), *argv])

    def bridge(self, *argv):
        return self._run(components_main, ["bridge", "--target", str(self.target), *argv])

    def put(self, rel, text):
        path = self.target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def skill(self):
        self.put(".agents/skills/tool/SKILL.md", SKILL)
        self.put(".agents/skills/tool/scripts/main.py", "import util\n")
        self.put(".agents/skills/tool/scripts/util.py", "X = 1\n")

    def run_copies(self):
        env = {key: value for key, value in os.environ.items()
               if key not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
        for folder in COPIES:
            subprocess.run([sys.executable, str(self.target / folder / "scripts/main.py")],
                           check=True, env=env)
            self.assertTrue(list((self.target / folder / "scripts/__pycache__").glob("util.*.pyc")))

    def ok(self, result):
        self.assertEqual(0, result[0], result[1])
        return result[1]

    def record(self, rel):
        """What an older version left: a `.pyc` copied and recorded, rewritten by Python since."""
        self.put(f".claude/skills/{rel}", "rewritten since\n")
        path = self.target / bridge.MANIFEST
        document = json.loads(path.read_text(encoding="utf-8"))
        document["files"][rel] = "0" * 64
        path.write_text(json.dumps(document), encoding="utf-8")


class BridgeBytecode(_Target):
    def setUp(self):
        super().setUp()
        self.skill()
        self.ok(self.bridge("--write"))

    def test_running_both_copies_leaves_the_bridge_clean(self):
        self.run_copies()
        self.ok(self.bridge("--check"))
        self.ok(self.bridge("--write"))
        self.ok(self.bridge("--check"))
        self.assertNotIn(".pyc", (self.target / bridge.MANIFEST).read_text(encoding="utf-8"))

    def test_a_recorded_pyc_leaves_on_the_next_write(self):
        rel = "tool/scripts/__pycache__/util.cpython-300.pyc"
        self.record(rel)
        self.ok(self.bridge("--write"))
        self.assertFalse((self.target / ".claude/skills" / rel).parent.exists())
        self.ok(self.bridge("--check"))

    def test_a_retired_skill_takes_its_bytecode_and_leaves_the_persons(self):
        self.run_copies()
        shutil.rmtree(self.target / ".agents/skills/tool")
        self.ok(self.bridge("--write"))
        self.assertFalse((self.target / ".claude/skills/tool").exists())

        self.skill()
        self.ok(self.bridge("--write"))
        self.put(".claude/skills/tool/scripts/mine.py", "")
        kept = self.put(".claude/skills/tool/scripts/__pycache__/mine.cpython-300.pyc", "")
        self.run_copies()
        shutil.rmtree(self.target / ".agents/skills/tool")
        self.ok(self.bridge("--write"))
        self.assertEqual([kept], list(kept.parent.iterdir()))


class DeployBytecode(_Target):
    def setUp(self):
        super().setUp()
        self.skill()
        self.ok(self.deploy("--modules", "core", "--write"))

    def test_running_both_copies_leaves_the_deploy_clean(self):
        self.run_copies()
        self.ok(self.deploy("--check"))
        self.ok(self.bridge("--check"))
        self.ok(self.deploy("--write"))
        self.ok(self.bridge("--write"))
        self.ok(self.deploy("--check"))
        self.ok(self.bridge("--check"))

    def test_a_recorded_pyc_leaves_on_the_next_write(self):
        rel = "tool/scripts/__pycache__/util.cpython-300.pyc"
        self.record(rel)
        self.ok(self.deploy("--write"))
        self.assertFalse((self.target / ".claude/skills" / rel).exists())
        self.ok(self.deploy("--check"))

    def test_a_retired_skill_and_the_removal_take_the_copy_folder(self):
        self.run_copies()
        shutil.rmtree(self.target / ".agents/skills/tool")
        self.ok(self.deploy("--write"))
        self.assertFalse((self.target / ".claude/skills/tool").exists())

        self.skill()
        self.ok(self.deploy("--write"))
        self.run_copies()
        self.ok(self.deploy("--remove", "--write"))
        self.assertFalse((self.target / ".claude/skills/tool").exists())


if __name__ == "__main__":
    unittest.main()
