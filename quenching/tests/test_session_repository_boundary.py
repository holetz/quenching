"""With no session id, the automatic choice never leaves the current repository.

Every transcript and database here is a fixture under a temporary directory that is also HOME."""
import contextlib
import io
import json
import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session.commands.cli import build_parser
from quenching.session.transcript import encode_cwd

SELECTORS = ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID",
             "COPILOT_HOME", "QUENCHING_COPILOT_HOME", "XDG_DATA_HOME")


class Fixture(unittest.TestCase):
    """`<home>/above/repo` is the repository; `<home>/above` holds another conversation."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name).resolve()
        self.projects = self.home / "projects"
        self.projects.mkdir()
        self.above = self.home / "above"
        self.repo = self.above / "repo"
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / "src" / "deep").mkdir(parents=True)
        self.db = self.home / "opencode.db"
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "QUENCHING_TRANSCRIPTS_ROOT": str(self.projects), "QUENCHING_OPENCODE_DB": str(self.db)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in SELECTORS:
            os.environ.pop(name, None)
        self.addCleanup(os.chdir, os.getcwd())

    def transcript(self, cwd, sid, command):
        """One session of `cwd`, with a subagent that spent tokens."""
        project = self.projects / encode_cwd(cwd)
        project.mkdir(exist_ok=True)
        (project / f"{sid}.jsonl").write_text(json.dumps(
            {"type": "assistant", "uuid": sid, "attributionSkill": command, "message": {
                "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "x"}}]}}) + "\n",
            encoding="utf-8")
        sub = project / sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(json.dumps(
            {"type": "assistant", "timestamp": "2026-12-01T10:00:00Z", "message": {
                "id": sid, "model": "opus", "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n",
            encoding="utf-8")

    def worktree(self, path):
        """A linked worktree of `repo` at `path`, as git writes it."""
        gitdir = self.repo / ".git" / "worktrees" / path.name
        gitdir.mkdir(parents=True)
        (gitdir / "commondir").write_text("../..\n", encoding="utf-8")
        path.mkdir(parents=True)
        (path / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
        return path

    def run_in(self, cwd, *argv):
        os.chdir(cwd)
        args = build_parser().parse_args([*argv, "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = args.func(args)
        return code, json.loads(out.getvalue())

    def digested(self, cwd, *argv):
        code, payload = self.run_in(cwd, "digest", *argv)
        self.assertNotEqual(2, code, payload)
        return [c["command"] for c in payload["commands"]]

    def refused(self, cwd, verb="digest"):
        code, payload = self.run_in(cwd, verb)
        self.assertEqual((2, "se-no-transcript"), (code, payload.get("code")), payload)
        return payload["message"]


class ClaudeBoundary(Fixture):
    def test_a_conversation_above_the_repository_is_never_the_default(self):
        self.transcript(self.above, "other", "other:cmd")
        for cwd in (self.repo, self.repo / "src" / "deep"):
            for verb in ("digest", "list", "cost"):
                with self.subTest(cwd=cwd.name, verb=verb):
                    self.assertIn("pass the session id", self.refused(cwd, verb))

    def test_a_subdirectory_still_reads_the_session_of_its_repository(self):
        self.transcript(self.above, "other", "other:cmd")
        self.transcript(self.repo, "mine", "my:cmd")
        self.assertEqual(["my:cmd"], self.digested(self.repo / "src" / "deep"))

    def test_the_explicit_id_still_reads_any_session(self):
        self.transcript(self.above, "other", "other:cmd")
        self.transcript(self.home / "elsewhere", "far", "far:cmd")
        self.assertEqual(["other:cmd"], self.digested(self.repo, "other"))
        self.assertEqual(["far:cmd"], self.digested(self.repo, "far"))

    def test_the_explicit_id_keeps_the_nearest_of_two_homonyms(self):
        self.transcript(self.above, "same", "above:cmd")
        self.transcript(self.home / "elsewhere", "same", "far:cmd")
        self.assertEqual(["above:cmd"], self.digested(self.repo, "same"))

    def test_a_worktree_inside_the_main_checkout_reads_its_session(self):
        inner = self.worktree(self.repo / ".claude" / "worktrees" / "wt")
        self.transcript(self.repo, "mine", "my:cmd")
        self.assertEqual(["my:cmd"], self.digested(inner))

    def test_what_lies_between_the_worktree_and_the_main_checkout_is_not_read(self):
        other = self.repo / "vendor"
        inner = self.worktree(other / "wt")
        self.transcript(other, "other", "other:cmd")
        self.refused(inner)

    def test_a_sibling_worktree_never_reads_the_directory_they_share(self):
        sibling = self.worktree(self.above / "repo-slot-1")
        self.transcript(self.above, "other", "other:cmd")
        self.refused(sibling)

    def test_outside_a_repository_only_the_exact_directory_counts(self):
        plain = self.home / "plain" / "sub"
        plain.mkdir(parents=True)
        self.transcript(plain.parent, "other", "other:cmd")
        self.refused(plain)
        self.transcript(plain, "mine", "my:cmd")
        self.assertEqual(["my:cmd"], self.digested(plain))


if __name__ == "__main__":
    unittest.main()
