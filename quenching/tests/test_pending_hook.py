"""`scripts/hooks/pending.py` — deploy and gate markers, and the single `Stop` block."""

import importlib.util
import json
import pathlib
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pending_hook", REPO / "scripts/hooks/pending.py")
pending = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pending)


class Pending(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        (self.root / ".git").mkdir()

    def call(self, name, **fields):
        return pending.decide(json.dumps({"hook_event_name": name, "cwd": str(self.root),
                                          **fields}))

    def edit(self, *parts):
        return self.call("PostToolUse", tool_name="Edit",
                         tool_input={"file_path": str(self.root.joinpath(*parts))})

    def shell(self, command):
        return self.call("PostToolUse", tool_name="Bash", tool_input={"command": command})

    def marker(self, name):
        return (self.root / ".quenching/hooks" / name).exists()

    def test_a_surface_edit_marks_deploy_and_gate_and_other_edits_only_the_gate(self):
        self.edit("docs", "a.md")
        self.assertEqual((False, True), (self.marker("deploy-pending"), self.marker("gate-pending")))
        self.edit("quenching", "skills", "x", "SKILL.md")
        self.assertTrue(self.marker("deploy-pending"))

    def test_the_markers_themselves_and_outside_paths_mark_nothing(self):
        self.edit(".quenching", "hooks", "gate-pending")
        self.call("PostToolUse", tool_name="Write", tool_input={"file_path": "/etc/hosts"})
        self.assertFalse(self.marker("gate-pending"))

    def test_a_successful_deploy_or_test_run_clears_its_marker(self):
        self.edit("quenching", "assets", "x.py")
        self.shell("python3 quenching/assets/bin/cq deploy --target . --check")
        self.assertTrue(self.marker("deploy-pending"))
        self.shell("python3 quenching/assets/bin/cq deploy --target . --write")
        self.assertFalse(self.marker("deploy-pending"))
        self.assertTrue(self.marker("gate-pending"))
        self.shell("python3 -m scripts.toolchain.test --affected")
        self.assertFalse(self.marker("gate-pending"))

    def test_stop_blocks_once_and_with_stop_hook_active_answers_nothing(self):
        self.assertEqual({}, self.call("Stop"))
        self.edit("quenching", "assets", "x.py")
        self.assertEqual({}, self.call("Stop", stop_hook_active=True))
        self.assertTrue(self.marker("gate-pending"))
        out = self.call("Stop")
        self.assertEqual("block", out["decision"])
        self.assertIn("cq deploy", out["reason"])
        self.assertIn("scripts.toolchain.test", out["reason"])
        self.assertEqual({}, self.call("Stop"))

    def test_garbage_and_no_repository_fail_open(self):
        self.assertEqual({}, pending.decide("not json"))
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        # no `.git` above a temp dir on the machines this runs on
        out = pending.decide(json.dumps({"hook_event_name": "Stop", "cwd": outside.name}))
        self.assertEqual({}, out)


if __name__ == "__main__":
    unittest.main()
