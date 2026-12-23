"""Who is asked before a `git push` or a branch deletion: only a session a person can answer. What
the commands are is the shared corpus's (`fixtures/hooks/cases.json`); this is the answer's shape."""

import importlib.util
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  (temp root and git isolation)

HOOK = pathlib.Path(__file__).resolve().parents[1] / "assets" / "hooks" / "guard-shell.py"
spec = importlib.util.spec_from_file_location("consent_guard_shell", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def answer(command, entrypoint="cli", **event):
    raw = {"tool_input": {"command": command}, "cwd": "/", "permission_mode": "default", **event}
    with mock.patch.dict(os.environ):
        os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
        if entrypoint is not None:
            os.environ["CLAUDE_CODE_ENTRYPOINT"] = entrypoint
        out = guard.decide(json.dumps({key: value for key, value in raw.items() if value is not None}))
    return out.get("hookSpecificOutput", {})


class Consent(unittest.TestCase):
    def assertDecision(self, expected, out):
        self.assertEqual(expected, out.get("permissionDecision"), out)

    def test_a_person_in_the_terminal_is_asked(self):
        for mode in ("default", "acceptEdits"):
            with self.subTest(mode=mode):
                self.assertDecision("ask", answer("git push", permission_mode=mode))

    def test_nobody_to_answer_is_denied_naming_the_flow_and_the_call(self):
        cases = {"bypass": {"permission_mode": "bypassPermissions"}, "auto": {"permission_mode": "auto"},
                 "dontAsk": {"permission_mode": "dontAsk"}, "plan": {"permission_mode": "plan"},
                 "no mode": {"permission_mode": None}, "subagent": {"agent_id": "a1"},
                 "headless": {"entrypoint": "sdk-cli"}, "sdk host": {"entrypoint": "sdk-ts"},
                 "no entrypoint": {"entrypoint": None}}
        for name, extra in cases.items():
            for command, call in (("git push", "/quenching-git push"), ("git branch -d x", "/quenching-git cleanup")):
                with self.subTest(name=name, command=command):
                    out = answer(command, **extra)
                    self.assertDecision("deny", out)
                    reason = out["permissionDecisionReason"]
                    for text in ("/quenching-git", call, "own terminal"):
                        self.assertIn(text, reason)

    def test_a_block_keeps_its_answer_in_every_session(self):
        for extra in ({}, {"permission_mode": "bypassPermissions"}):
            out = answer("git push --force && git branch -d x", **extra)
            self.assertDecision("deny", out)
            self.assertNotIn("cleanup", out["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
