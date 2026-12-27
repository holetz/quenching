"""`shared.dispatch` as the deploy writes it: the PreToolUse timeout the target declares, the
repository's own hook bodies joined to quenching's entry of their pair, and every path that leaves
the repository refused before anything is written."""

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

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy.cli import main as deploy_main  # noqa: E402

PY = ["/opt/py/bin/python3"]
BODY = "tools/hooks/deny-rm.py"
SHELLS = "Bash|PowerShell|bash|powershell"


class Dispatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)
        xdg = pathlib.Path(tempfile.mkdtemp(dir=tmp.name, prefix="xdg-"))
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg), "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.target), "--modules", "specs,git",
                                "--harness", "claude", *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def configure(self, dispatch):
        document = {"shared": {"mcp": {"command": PY}, "dispatch": dispatch}}
        path = self.target / ".agents/quenching.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def entries(self):
        doc = json.loads((self.target / ".claude/settings.json").read_text(encoding="utf-8"))
        return {(event, group["matcher"], hook.get("if")): hook
                for event, groups in doc["hooks"].items()
                for group in groups for hook in group["hooks"]}

    def test_without_the_block_pretooluse_waits_30_seconds_with_a_deadline_under_it(self):
        self.configure({})
        code, payload = self.deploy("--write")
        self.assertEqual(0, code, payload)
        entries = self.entries()
        hook = entries[("PreToolUse", SHELLS, None)]
        self.assertEqual(30, hook["timeout"])
        self.assertTrue(hook["command"].endswith(
            '" --deadline=25 --merged=PreToolUse deny-claude-coauthor warn-git-add-all guard-shell'),
            hook["command"])
        self.assertEqual([None], [rule for event, matcher, rule in entries
                                  if (event, matcher) == ("PreToolUse", SHELLS)])

    def test_the_declared_timeout_reaches_the_generated_settings(self):
        self.configure({"timeout": 45})
        self.assertEqual(0, self.deploy("--write")[0])
        hooks = self.entries()
        pre = hooks[("PreToolUse", SHELLS, None)]
        self.assertEqual(45, pre["timeout"])
        self.assertIn('" --deadline=40 ', pre["command"])
        start = hooks[("SessionStart", "startup|resume|clear|compact", None)]
        self.assertEqual(300, start["timeout"])
        self.assertEqual([], self.deploy("--check")[1]["changes"])

    def test_a_repository_body_joins_quenching_s_entry_of_its_pair(self):
        (self.target / BODY).parent.mkdir(parents=True)
        (self.target / BODY).write_text("def decide(raw):\n    return {}\n", encoding="utf-8")
        self.configure({"bodies": [
            {"path": BODY, "event": "PreToolUse", "matcher": "Bash|PowerShell|bash|powershell"},
            {"path": "tools/hooks/edit.py", "event": "PreToolUse", "matcher": "Edit",
             "timeout": 10}]})
        code, payload = self.deploy("--write")
        self.assertEqual(0, code, payload)
        hooks = self.entries()
        self.assertEqual({"PreToolUse", "SessionStart", "SubagentStop"},
                         {event for event, _, _ in hooks})
        # The body joins the one shell handler of its pair.
        pre = hooks[("PreToolUse", SHELLS, None)]
        self.assertTrue(pre["command"].endswith(f' guard-shell {BODY}'), pre["command"])
        edit = hooks[("PreToolUse", "Edit", None)]
        self.assertEqual(10, edit["timeout"])
        self.assertTrue(edit["command"].endswith('" --deadline=5 tools/hooks/edit.py'))
        self.assertTrue(any("tools/hooks/edit.py is not a file" in w for w in payload["warnings"]),
                        payload["warnings"])
        self.assertFalse((self.target / ".agents/quenching/assets/hooks/deny-rm.py").exists())
        self.assertEqual([], self.deploy("--check")[1]["changes"])

    def test_the_end_of_turn_events_get_a_handler_each(self):
        self.configure({"bodies": [
            {"path": BODY, "event": "PostToolUse", "matcher": "Edit|Write"},
            {"path": BODY, "event": "Stop", "matcher": ".*"},
            {"path": BODY, "event": "SubagentStop", "matcher": "quenching-spec-runner"}]})
        code, payload = self.deploy("--write")
        self.assertEqual(0, code, payload)
        hooks = self.entries()
        for event, matcher in (("PostToolUse", "Edit|Write"), ("Stop", ".*"),
                               ("SubagentStop", "quenching-spec-runner")):
            with self.subTest(event=event):
                self.assertTrue(hooks[(event, matcher, None)]["command"].endswith(
                    f'" --deadline=25 {BODY}'))
        self.assertEqual([], self.deploy("--check")[1]["changes"])

    def test_a_path_that_leaves_the_repository_is_refused_before_anything_is_written(self):
        for path in ("../outside.py", "/etc/x.py", "a/../../x.py", "C:/x.py", "a b.py",
                     "tools/x.sh"):
            with self.subTest(path=path):
                self.configure({"bodies": [{"path": path, "event": "PreToolUse",
                                            "matcher": "Bash"}]})
                code, payload = self.deploy("--write")
                self.assertEqual(2, code, payload)
                self.assertEqual("ct-deploy-dispatch", payload["code"])
                self.assertFalse((self.target / ".claude/settings.json").exists())

    def test_a_repository_body_with_if_joins_the_shared_handler_and_its_rules_go_to_the_sidecar(self):
        (self.target / BODY).parent.mkdir(parents=True)
        (self.target / BODY).write_text("def decide(raw):\n    return {}\n", encoding="utf-8")
        self.configure({"bodies": [{"path": BODY, "event": "PreToolUse", "matcher": "Bash",
                                    "if": ["Bash(pytest *)"]},
                                   {"path": BODY, "event": "PostToolUse", "matcher": "Bash",
                                    "if": ["Bash(*verify_repo.sh*)"]}]})
        code, payload = self.deploy("--write")
        self.assertEqual(0, code, payload)
        hooks = self.entries()
        self.assertTrue(hooks[("PreToolUse", SHELLS, None)]["command"].endswith(f" {BODY}"))
        self.assertNotIn(("PreToolUse", "Bash", "Bash(pytest *)"), hooks)
        # A pair of one rule keeps it: a call it does not name starts nothing.
        post = hooks[("PostToolUse", "Bash", "Bash(*verify_repo.sh*)")]
        self.assertNotIn("--merged", post["command"])
        rules = json.loads((self.target / ".agents/quenching/assets/hooks/rules.json")
                           .read_text(encoding="utf-8"))
        self.assertEqual({"PreToolUse": {BODY: {"if": ["Bash(pytest *)"], "tools": ["bash"]}}},
                         rules["dispatch"])
        self.assertEqual([], self.deploy("--check")[1]["changes"])

    def test_a_bad_if_is_refused_before_anything_is_written(self):
        pre = {"path": BODY, "event": "PreToolUse", "matcher": "Bash"}
        bad = [{**pre, "if": value} for value in (
            [], "Bash(git *)", [1], ["git *("], ["Bash(echo $HOME)"], ["Bash(echo `id`)"],
            ["Bash(echo %PATH%)"], ["Bash(echo !x)"], ['Bash(echo "x")'], ["Bash(a\nb)"])]
        bad.append({"path": BODY, "event": "SessionStart", "matcher": "startup",
                    "if": ["Bash(git *)"]})
        for body in bad:
            with self.subTest(body=body):
                self.configure({"bodies": [body]})
                code, payload = self.deploy("--write")
                self.assertEqual(2, code, payload)
                self.assertEqual("ct-deploy-dispatch", payload["code"])
                self.assertFalse((self.target / ".claude/settings.json").exists())

    def test_a_bad_event_timeout_or_key_is_refused(self):
        for dispatch in ({"timeout": 3}, {"timeout": True}, {"other": 1}, {"bodies": {}},
                         {"bodies": [{"path": BODY, "event": "Bogus", "matcher": "x"}]},
                         {"bodies": [{"path": BODY, "event": "Stop", "matcher": "x",
                                      "if": ["Bash(git *)"]}]},
                         {"bodies": [{"path": BODY, "event": "PreToolUse", "matcher": ""}]},
                         {"bodies": [{"path": BODY, "event": "PreToolUse", "matcher": "x",
                                      "timeout": 2}]}):
            with self.subTest(dispatch=dispatch):
                self.configure(dispatch)
                code, payload = self.deploy("--write")
                self.assertEqual(2, code, payload)
                self.assertEqual("ct-deploy-dispatch", payload["code"])


if __name__ == "__main__":
    unittest.main()
