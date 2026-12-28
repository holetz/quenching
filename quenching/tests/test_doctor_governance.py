"""`cq doctor` exits 1 when a declared git control or the OpenCode guard does not run in this clone,
and names the command that activates it (spec 2427)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import doctor, governance

SHIPPED = ".agents/quenching/assets/githooks"


class Governance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name, "repo")
        self.root.mkdir()
        empty = pathlib.Path(tmp.name, "gitconfig")
        empty.write_text("", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(empty),
                                             "GIT_CONFIG_NOSYSTEM": "1",
                                             "XDG_CONFIG_HOME": str(pathlib.Path(tmp.name, "xdg"))})
        patch.start()
        self.addCleanup(patch.stop)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def declare(self, **shared):
        path = self.root / ".agents" / "quenching.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"shared": shared}), encoding="utf-8")

    def manifest(self, harnesses):
        path = self.root / ".agents" / ".quenching-deploy.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"harnesses": harnesses}), encoding="utf-8")

    def activate(self):
        hook = self.root / SHIPPED / "pre-commit"
        hook.parent.mkdir(parents=True)
        hook.write_text("#!/bin/sh\n", encoding="utf-8")
        hook.chmod(0o755)
        subprocess.run(["git", "-C", str(self.root), "config", "core.hooksPath", SHIPPED],
                       check=True)

    def doctor(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = doctor.run(True, str(self.root))
        return code, json.loads(out.getvalue())

    def test_declared_and_core_hooks_path_absent_exits_1_with_the_command(self):
        self.declare(git={"protectBranches": True, "subjectPatterns": ["^x"]},
                     gitIdentity={"allowedEmails": ["a@b.c"]})
        code, payload = self.doctor()
        self.assertEqual(1, code)
        self.assertFalse(payload["ok"])
        found = payload["governance"]["findings"]
        self.assertEqual({"protectBranches", "subjectPatterns", "gitIdentity"},
                         {item["control"] for item in found})
        self.assertTrue(all(governance.HOOKS_COMMAND == item["command"] for item in found))
        self.assertTrue(payload["governance"]["declared"]["gitIdentity"])

    def test_declared_and_githooks_active_exits_0(self):
        self.declare(git={"protectBranches": True})
        self.activate()
        code, payload = self.doctor()
        self.assertEqual(0, code)
        self.assertTrue(payload["ok"])
        self.assertEqual([], payload["governance"]["findings"])
        self.assertTrue(payload["governance"]["active"]["githooks"])

    def test_a_declared_leak_block_with_the_hooks_off_is_a_finding(self):
        self.declare(git={"leakCheck": "block"})
        code, payload = self.doctor()
        self.assertEqual((1, ["leakCheck"]),
                         (code, [item["control"] for item in payload["governance"]["findings"]]))
        self.declare(git={"leakCheck": "warn"})
        self.assertEqual(0, self.doctor()[0])

    def test_a_file_that_cannot_be_read_declares_no_leak_check(self):
        self.declare()
        (self.root / ".agents" / "quenching.json").write_text("{", encoding="utf-8")
        code, payload = self.doctor()
        self.assertFalse(payload["governance"]["declared"]["leakCheck"])
        self.assertEqual([], payload["governance"]["findings"])
        self.assertEqual("block", governance.leak_mode(str(self.root))[0])

    def test_an_unreadable_file_leaves_the_controls_unknown_and_is_named(self):
        self.declare(gitIdentity={"allowedEmails": ["a@b.c"]})
        (self.root / ".agents" / "quenching.json").write_text("{", encoding="utf-8")
        report = governance.report(str(self.root))
        self.assertEqual([None] * 4, [report["declared"][key] for key, _ in governance.HOOK_CONTROLS])
        line = governance.lines(report)[0]
        self.assertIn(".agents/quenching.json cannot be read", line)
        self.assertIn("declared controls unknown", line)

    def test_nothing_declared_exits_0_with_no_finding(self):
        code, payload = self.doctor()
        self.assertEqual(0, code)
        self.assertEqual([], payload["governance"]["findings"])
        self.assertFalse(any(payload["governance"]["declared"].values()))

    def test_a_foreign_hooks_path_is_named_never_overwritten(self):
        self.declare(git={"subjectPatterns": ["^x"]})
        subprocess.run(["git", "-C", str(self.root), "config", "core.hooksPath", "own/hooks"],
                       check=True)
        code, payload = self.doctor()
        self.assertEqual(1, code)
        self.assertIn("own/hooks", payload["governance"]["findings"][0]["command"])
        self.assertNotIn("--write", payload["governance"]["findings"][0]["command"])

    def test_opencode_without_the_plugin_exits_1(self):
        self.manifest(["opencode"])
        code, payload = self.doctor()
        self.assertEqual(1, code)
        found = payload["governance"]["findings"]
        self.assertEqual(["opencode"], [item["control"] for item in found])
        self.assertEqual(governance.PLUGIN_COMMAND, found[0]["command"])
        self.assertFalse(payload["governance"]["active"]["guardPlugin"])

    def test_opencode_with_the_plugin_installed_exits_0(self):
        self.manifest(["opencode"])
        plugin = self.root / ".opencode" / "plugins" / "quenching-guard.ts"
        plugin.parent.mkdir(parents=True)
        plugin.write_text("export default {}\n", encoding="utf-8")
        code, payload = self.doctor()
        self.assertEqual(0, code)
        self.assertTrue(payload["governance"]["active"]["guardPlugin"])


if __name__ == "__main__":
    unittest.main()
