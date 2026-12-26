"""`scripts/hooks/pending.py` — deploy and gate markers, and the single `Stop` block."""

import _paths  # noqa: F401
import fnmatch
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
        for scope in ("quenching/tests/test_git.py", "--affected"):
            with self.subTest(scope=scope):
                self.edit("quenching", "assets", "x.py")
                self.shell(f"python3 -m scripts.toolchain.test {scope}")
                self.assertFalse(self.marker("gate-pending"))

    def declared_rules(self):
        bodies = json.loads((REPO / ".agents/quenching.json").read_text(encoding="utf-8"))
        declared = [b for b in bodies["shared"]["dispatch"]["bodies"]
                    if b["path"] == "scripts/hooks/pending.py" and b["event"] == "PostToolUse"]
        shell = [b for b in declared if "Bash" in b["matcher"].split("|")]
        self.assertEqual(["Bash"], [b["matcher"] for b in shell], declared)
        # `fnmatch` stands in for the harness's `*` wildcard over the whole (sub)command.
        patterns = [rule[len("Bash("):-1] for rule in shell[0]["if"]]
        return lambda command: any(fnmatch.fnmatchcase(command, p) for p in patterns)

    def test_the_deploy_rule_covers_every_launcher_and_spacing_the_body_clears(self):
        matches = self.declared_rules()
        launchers = ("cq", "cq.cmd", ".agents/quenching/bin/cq", ".agents/quenching/bin/cq.cmd",
                     "python3 quenching/assets/bin/cq", "py -3 .agents/quenching/bin/cq")
        gaps = (" ", "  ", "\t", " --root . ")
        tails = (" --write", " --target . --write", "\t--write")
        for launcher in launchers:
            for gap in gaps:
                for tail in tails:
                    command = f"{launcher}{gap}deploy{tail}"
                    with self.subTest(command=command):
                        self.assertTrue(pending.DEPLOYED.search(command))
                        self.assertTrue(matches(command))
        for command in ("cq deploy --check", "cq.cmd deploy --target . --check"):
            with self.subTest(command=command):
                self.assertFalse(pending.DEPLOYED.search(command))
                self.assertFalse(matches(command))

    def test_stop_no_longer_charges_a_deploy_done_through_any_launcher(self):
        matches = self.declared_rules()

        def harness(command):  # the body runs only when a declared rule matches
            if matches(command):
                self.shell(command)

        for command in (".agents/quenching/bin/cq.cmd deploy --target . --write",
                        "cq.cmd deploy --write",
                        "python3 quenching/assets/bin/cq  deploy --target . --write",
                        "cq deploy\t--write"):
            with self.subTest(command=command):
                self.edit("quenching", "skills", "x", "SKILL.md")
                harness(command)
                harness("python3 -m scripts.toolchain.test --affected")
                self.assertEqual({}, self.call("Stop"))

    def test_the_declared_bash_rules_cover_every_command_the_body_clears(self):
        matches = self.declared_rules()
        for command in ("python3 quenching/assets/bin/cq deploy --target . --write",
                        ".agents/quenching/bin/cq deploy --write",
                        "cd /x && cq deploy --target . --write",
                        "python3 -m scripts.toolchain.test --affected",
                        "python3 -m scripts.toolchain.test quenching/tests/test_git.py",
                        "QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh"):
            with self.subTest(command=command):
                self.assertTrue(pending.DEPLOYED.search(command) or pending.TESTED.search(command))
                self.assertTrue(matches(command))
        for command in ("ls -la", "git status --short", "echo cq deploy", "python3 -m pytest"):
            with self.subTest(command=command):
                self.assertFalse(matches(command))

    def test_stop_blocks_once_and_with_stop_hook_active_answers_nothing(self):
        self.assertEqual({}, self.call("Stop"))
        self.edit("quenching", "assets", "x.py")
        self.assertEqual({}, self.call("Stop", stop_hook_active=True))
        self.assertTrue(self.marker("gate-pending"))
        out = self.call("Stop")
        self.assertEqual("block", out["decision"])
        self.assertIn("cq deploy", out["reason"])
        self.assertIn("scripts.toolchain.test <path>", out["reason"])
        self.assertIn("--affected", out["reason"])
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
