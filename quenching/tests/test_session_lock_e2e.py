"""The slot lock names the session, and the guard that reads the lock denies the primary checkout.

End to end through the real path, never a hand-written lock: `acquire` (the CLI and the MCP tool)
writes the lock, and `guard-edits.py` reads it as the deployment does (a process, stdin JSON).
The unit tests wrote the lock by hand and so missed a lock that named `-`."""
from __future__ import annotations

import argparse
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

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.common import sessionid
from quenching.git import slots
from quenching.mcp import cli as mcp_cli, server
from quenching.specs import claims

PLUGIN = pathlib.Path(__file__).resolve().parent.parent
CQ = str(PLUGIN / "assets" / "bin" / "cq")
GUARD = str(PLUGIN / "assets" / "hooks" / "guard-edits.py")
UUID = "0b6f2c1e-1111-2222-3333-444455556666"
IDS = sessionid.SESSION_ENVS


def _git(cwd, *args):
    return subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


def _clean_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in IDS}
    env.update(extra)
    return env


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        origin = os.path.join(self.base, "origin.git")
        _git(self.base, "init", "-q", "--bare", "-b", "main", origin)
        self.main = os.path.join(self.base, "repo")
        _git(self.base, "init", "-q", "-b", "main", self.main)
        with open(os.path.join(self.main, "a.txt"), "w") as fh:
            fh.write("a")
        _git(self.main, "add", "a.txt")
        _git(self.main, "commit", "-q", "-m", "init")
        _git(self.main, "remote", "add", "origin", origin)
        _git(self.main, "push", "-q", "origin", "main")

    def lock_of(self, path: str) -> str:
        git_dir = _git(path, "rev-parse", "--absolute-git-dir").strip()
        with open(os.path.join(git_dir, "locked"), encoding="utf-8") as fh:
            return fh.read()

    def edit_primary(self, session: str | None) -> dict:
        event = {"tool_name": "Edit", "cwd": self.main, "tool_input": {
            "file_path": os.path.join(self.main, "a.txt"), "old_string": "a", "new_string": "b"}}
        if session is not None:
            event["session_id"] = session
        done = subprocess.run([sys.executable, GUARD], input=json.dumps(event), text=True,
                              capture_output=True, encoding="utf-8", cwd=self.main)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def acquire_cli(self, **env) -> dict:
        done = subprocess.run([sys.executable, CQ, "git", "worktree", "acquire", "--branch",
                               "plan/1-a", "--base", "main", "--no-setup", "--json"],
                              cwd=self.main, capture_output=True, text=True, encoding="utf-8",
                              env=_clean_env(**env))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return json.loads(done.stdout)


class AcquireThenTheGuard(Repo):
    def test_a_claude_session_is_named_in_the_lock_and_denied_the_primary(self):
        out = self.acquire_cli(CLAUDE_CODE_SESSION_ID=UUID)
        self.assertEqual(UUID, slots.parse_reason(self.lock_of(out["path"]))["session"])
        self.assertNotIn("sessionWarning", out)
        denied = self.edit_primary(UUID)["hookSpecificOutput"]
        self.assertEqual("deny", denied["permissionDecision"])
        self.assertEqual({}, self.edit_primary("another-session"))

    def test_an_opencode_session_wins_over_the_claude_ones(self):
        out = self.acquire_cli(OPENCODE_SESSION_ID="ses_oc", CLAUDE_CODE_SESSION_ID=UUID,
                               CLAUDE_SESSION_ID="legacy")
        self.assertEqual("ses_oc", slots.parse_reason(self.lock_of(out["path"]))["session"])

    def test_no_session_writes_a_dash_warns_and_the_guard_stays_inert(self):
        out = self.acquire_cli()
        self.assertEqual("-", slots.parse_reason(self.lock_of(out["path"]))["session"])
        self.assertIn("inert", out["sessionWarning"])
        self.assertEqual({}, self.edit_primary("-"))
        self.assertEqual([out["path"]], [i["path"] for i in slots.inert_locks(self.main)])

    def test_doctor_lists_the_slot_whose_lock_names_no_session(self):
        out = self.acquire_cli()
        done = subprocess.run([sys.executable, CQ, "doctor", "--root", self.main, "--json"],
                              capture_output=True, text=True, encoding="utf-8", env=_clean_env())
        report = json.loads(done.stdout)
        self.assertEqual([out["path"]], [i["path"] for i in report["slotLocks"]["inert"]])


class TheMcpTool(Repo):
    def call(self, **arguments) -> dict:
        surface = mcp_cli.surface(only={"git"})
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "git_write", "arguments": {"verb": "worktree_acquire", "branch": "plan/1-a",
                                               "base": "main", "no_setup": True,
                                               "root": self.main, **arguments}}}
        with mock.patch.dict(os.environ, _clean_env(), clear=True):
            reply = server.handle(message, self.main, None, surface)
        return json.loads(reply["result"]["content"][0]["text"])

    def test_the_server_without_the_id_loses_it_and_says_so(self):
        out = self.call()
        self.assertEqual("-", slots.parse_reason(self.lock_of(out["path"]))["session"])
        self.assertIn("inert", out["sessionWarning"])

    def test_the_id_the_caller_passes_reaches_the_lock_and_the_guard(self):
        out = self.call(session=UUID)
        self.assertEqual(UUID, slots.parse_reason(self.lock_of(out["path"]))["session"])
        self.assertEqual("deny", self.edit_primary(UUID)["hookSpecificOutput"]["permissionDecision"])


class TheOrder(unittest.TestCase):
    def test_explicit_then_opencode_then_claude_code_then_claude(self):
        env = {"OPENCODE_SESSION_ID": "o", "CLAUDE_CODE_SESSION_ID": "c", "CLAUDE_SESSION_ID": "l"}
        with mock.patch.dict(os.environ, env, clear=False):
            self.assertEqual("x", sessionid.current_session("x"))
            self.assertEqual("o", sessionid.current_session())
            self.assertEqual("o", claims.session_id())
        with mock.patch.dict(os.environ, _clean_env(CLAUDE_CODE_SESSION_ID="c",
                                                    CLAUDE_SESSION_ID="l"), clear=True):
            self.assertEqual("c", slots.parse_reason(slots.lock_reason("1", None))["session"])
            self.assertEqual("c", claims.session_id())
        with mock.patch.dict(os.environ, _clean_env(CLAUDE_SESSION_ID="l"), clear=True):
            self.assertEqual("l", claims.session_id())
        with mock.patch.dict(os.environ, _clean_env(), clear=True):
            self.assertIsNone(sessionid.current_session())
            self.assertEqual("-", claims.session_id())
            self.assertEqual("-", slots.parse_reason(slots.lock_reason("1", None))["session"])


if __name__ == "__main__":
    unittest.main()
