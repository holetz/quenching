"""Python bytecode is never a skill's content, and the bridge marker alone is no edit."""
from __future__ import annotations

import contextlib
import hashlib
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
from quenching.deploy import cli as deploy_cli
from quenching.deploy.cli import main as deploy_main

SKILL = "---\nname: tool\ndescription: A tool.\n---\n# Body\n"
COPIES = (".agents/skills/tool", ".claude/skills/tool")
NOTE = "tool/scripts/__pycache__/notes.md"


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

    def record(self, rel, digest="0" * 64):
        """What an older version left: a file copied and recorded, changed since by default."""
        self.put(f".claude/skills/{rel}", "rewritten since\n")
        path = self.target / bridge.MANIFEST
        document = json.loads(path.read_text(encoding="utf-8"))
        document["files"][rel] = digest
        path.write_text(json.dumps(document), encoding="utf-8")

    def record_note(self, edited):
        """A file under `__pycache__` that is no bytecode, as an older version copied it."""
        self.put(f".agents/skills/{NOTE}", "rewritten since\n")
        self.record(NOTE, hashlib.sha256(b"rewritten since\n").hexdigest())
        copy = self.target / ".claude/skills" / NOTE
        if edited:
            copy.write_text("mine\n", encoding="utf-8")
        return copy

    def a_folder_named_like_bytecode(self):
        folder = self.target / ".claude/skills/tool/scripts/__pycache__/util.cpython-300.pyc"
        folder.mkdir(parents=True)
        (self.target / ".agents/skills/tool/scripts/util.py").unlink()
        return folder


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


    def test_an_edited_note_under_pycache_is_left_and_no_longer_recorded(self):
        copy = self.record_note(edited=True)
        self.ok(self.bridge("--write"))
        self.assertEqual("mine\n", copy.read_text(encoding="utf-8"))
        self.assertNotIn(NOTE, (self.target / bridge.MANIFEST).read_text(encoding="utf-8"))
        self.ok(self.bridge("--check"))

    def test_an_unedited_note_under_pycache_leaves(self):
        copy = self.record_note(edited=False)
        self.ok(self.bridge("--write"))
        self.assertFalse(copy.parent.exists())

    def test_a_folder_named_like_bytecode_stays(self):
        folder = self.a_folder_named_like_bytecode()
        self.ok(self.bridge("--write"))
        self.assertTrue(folder.is_dir())
        self.ok(self.bridge("--check"))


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


    def test_an_edited_note_under_pycache_is_still_an_edit(self):
        copy = self.record_note(edited=True)
        code, payload = self.deploy("--check")
        self.assertIn({"path": f".claude/skills/{NOTE}", "change": "edited"}, payload["changes"])
        self.assertEqual(1, code)
        code, payload = self.deploy("--write")
        self.assertEqual((2, "ct-deploy-edited"), (code, payload["code"]))
        self.ok(self.deploy("--remove", "--write"))
        self.assertEqual("mine\n", copy.read_text(encoding="utf-8"))

    def test_force_discards_an_edited_note_under_pycache(self):
        for argv in (("--write", "--force"), ("--remove", "--write", "--force")):
            with self.subTest(argv=argv):
                self.ok(self.deploy("--write"))
                copy = self.record_note(edited=True)
                self.ok(self.deploy(*argv))
                self.assertFalse(copy.exists())

    def test_an_unedited_note_under_pycache_leaves(self):
        copy = self.record_note(edited=False)
        self.ok(self.deploy("--write"))
        self.assertFalse(copy.parent.exists())
        self.ok(self.deploy("--check"))

    def test_a_folder_named_like_bytecode_stays(self):
        folder = self.a_folder_named_like_bytecode()
        self.ok(self.deploy("--write"))
        self.assertTrue(folder.is_dir())


class BridgeMarker(_Target):
    def setUp(self):
        super().setUp()
        self.ok(self.deploy("--modules", "core", "--write"))
        manifest = json.loads((self.target / deploy_cli.MANIFEST).read_text(encoding="utf-8"))
        self.name = manifest["skills"][0]
        self.source = self.target / f".agents/skills/{self.name}/SKILL.md"

    def marked(self):
        return bridge.with_marker(self.source.read_text(encoding="utf-8"), self.name)

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_the_same_file_remedy_leads_to_a_run_that_works(self):
        marked = self.marked()
        shutil.rmtree(self.target / ".claude/skills")
        (self.target / ".claude/skills").symlink_to("../.agents/skills")
        self.source.write_text(marked, encoding="utf-8")  # the older version wrote through it
        code, payload = self.deploy("--write")
        self.assertEqual((2, "ct-deploy-same-file"), (code, payload["code"]))
        (self.target / ".claude/skills").unlink()
        self.ok(self.deploy("--write"))
        self.ok(self.deploy("--check"))
        self.assertNotIn(bridge.marker(self.name), self.source.read_text(encoding="utf-8"))

    def test_a_vendored_run_drops_the_marker_too(self):
        self.source.write_text(self.marked(), encoding="utf-8")
        payload = self.target / ".agents/quenching"
        with mock.patch("quenching.deploy.tree.source_root", return_value=payload):
            self.ok(self.deploy("--write"))
        self.assertNotIn(bridge.marker(self.name), self.source.read_text(encoding="utf-8"))
        copy = self.target / f".claude/skills/{self.name}/SKILL.md"
        self.assertEqual(1, copy.read_text(encoding="utf-8").count(bridge.marker(self.name)))

    def test_any_other_difference_is_still_an_edit(self):
        original = self.source.read_text(encoding="utf-8")
        line = bridge.marker(self.name) + "\n"
        for text in (self.marked() + "mine\n", original + line, original + "mine\n",
                     self.marked().replace(line, line * 2)):
            with self.subTest(text=text[-80:]):
                self.source.write_text(text, encoding="utf-8")
                code, payload = self.deploy("--write")
                self.assertEqual((2, "ct-deploy-edited"), (code, payload["code"]))


if __name__ == "__main__":
    unittest.main()
