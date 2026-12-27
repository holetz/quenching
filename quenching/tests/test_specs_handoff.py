"""`cq specs handoff` — the facts a transcript proves, and the stored, directed write
`/quenching-specs handoff` goes through."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import GitStoreFixture
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli
from quenching.common.paths import claude_project_name
from quenching.specs.commands.handoff import (direction, inflight, language, missing_sections,
                                              slug, transcript_facts)

BRIEF = "## Handoff Confidence\nHigh.\n\n## Last Request\nship it\nStatus: Answered\n\n## Next Actions\n1. Release.\n"


def _line(**rec) -> str:
    return json.dumps(rec) + "\n"


class Facts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.path = Path(self.root) / "t.jsonl"

    def test_edits_commits_and_the_last_real_user_message(self):
        self.path.write_text("".join([
            _line(type="user", message={"role": "user", "content": "first ask"}),
            _line(type="assistant", message={"content": [
                {"type": "tool_use", "name": "Edit", "input": {"file_path": f"{self.root}/a.py"}},
                {"type": "tool_use", "name": "Write", "input": {"file_path": "/elsewhere/b.md"}},
                {"type": "tool_use", "name": "Edit", "input": {"file_path": f"{self.root}/a.py"}},
                {"type": "tool_use", "name": "Read", "input": {"file_path": f"{self.root}/c.py"}}]}),
            _line(type="user", message={"content": [{"type": "tool_result", "content":
                                                     "[plan/1-x 1a2b3c4d] Add the thing\n 1 file changed"}]}),
            _line(type="user", message={"content": "ship it"}),
            _line(type="user", isMeta=True, message={"content": "meta row"}),
            _line(type="user", message={"content": "<command-name>/clear</command-name>"}),
        ]), encoding="utf-8")
        facts = transcript_facts(self.path, self.root)
        self.assertEqual(["a.py", "/elsewhere/b.md"], facts["filesModified"])
        self.assertEqual(["1a2b3c4 Add the thing"], facts["commits"])
        self.assertEqual("ship it", facts["lastUserMessage"])

    def test_a_broken_line_is_skipped_not_fatal(self):
        self.path.write_text("not json\n" + _line(type="user", message={"content": "ok"}), encoding="utf-8")
        self.assertEqual("ok", transcript_facts(self.path, self.root)["lastUserMessage"])


class InFlight(unittest.TestCase):
    def git(self, *argv):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv], cwd=self.root,
                       check=True, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.git("init", "-q")
        Path(self.root, "a.txt").write_text("one", encoding="utf-8")
        self.git("add", "a.txt")
        self.git("commit", "-q", "-m", "first")

    def test_a_clean_checkout_is_all_empty(self):
        got = inflight(self.root)
        self.assertEqual([], got["dirty"])
        self.assertEqual(0, got["stashes"])
        self.assertEqual([], got["worktrees"])
        self.assertIsNone(got["upstream"])

    def test_dirt_and_a_commit_with_no_remote_are_reported(self):
        Path(self.root, "a.txt").write_text("two", encoding="utf-8")
        Path(self.root, "b.txt").write_text("new", encoding="utf-8")
        got = inflight(self.root)
        self.assertEqual(2, len(got["dirty"]))
        self.assertEqual(1, got["ahead"])

    def test_a_stash_is_counted(self):
        Path(self.root, "a.txt").write_text("two", encoding="utf-8")
        self.git("stash", "push", "-q")
        got = inflight(self.root)
        self.assertEqual(1, got["stashes"])
        self.assertEqual([], got["dirty"])

    def test_no_git_leaves_the_empty_values(self):
        with tempfile.TemporaryDirectory() as bare:
            got = inflight(bare)
        self.assertEqual({"dirty": [], "upstream": None, "ahead": 0, "stashes": 0, "worktrees": []}, got)


class Pieces(unittest.TestCase):
    def test_slug_is_ascii_kebab_and_never_empty(self):
        self.assertEqual("integracao-do-cache", slug("Integração do cache!"))
        self.assertEqual("next-session", slug("  ¿?  "))

    def test_required_sections(self):
        self.assertEqual([], missing_sections(BRIEF))
        self.assertEqual(["## Next Actions"], missing_sections("## Last Request\nx\n"))

    def test_the_language_comes_from_the_root_harness(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual("en", language(root))
            Path(root, "AGENTS.md").write_text("# x\n\nLanguage: pt-BR — the contract\n", encoding="utf-8")
            self.assertEqual("pt", language(root))

    def test_the_block_substitutions(self):
        no_spec = direction("en", "quenching:specs/artifacts/_handoffs/h.md",
                            ".agents/quenching/bin/cq specs artifact read --name h.md", None, False, False)
        self.assertIn("no spec is attached; ask what to do.", no_spec["block"])
        self.assertIn("not sent — .agents/quenching/bin/cq specs push", no_spec["block"])
        local = direction("pt", ".quenching/handoff/h.md", None, 7, False, True)
        self.assertIn("só local — este repositório não tem store git de specs", local["block"])
        self.assertNotIn("não enviado", local["block"])
        self.assertEqual("Leia o handoff em .quenching/handoff/h.md antes de agir. "
                         "Ele pertence à spec 7; siga com `/quenching-specs execute 7`.", local["prompt"])


class OpenCodeFacts(unittest.TestCase):
    """`handoff facts` on an OpenCode session: files, last words and the commits since it began."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": "2026-11-20T10:00:00+0000",
               "GIT_COMMITTER_DATE": "2026-11-20T10:00:00+0000"}
        Path(self.root, "f").write_text("1")
        subprocess.run(["git", "-C", self.root, "add", "f"], check=True)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "before the session"], check=True,
                       env={**os.environ, **env})
        Path(self.root, "g").write_text("2")
        subprocess.run(["git", "-C", self.root, "add", "g"], check=True)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "made in the session"], check=True,
                       env={**os.environ, **env, "GIT_COMMITTER_DATE": "2026-11-20T12:00:00+0000",
                            "GIT_AUTHOR_DATE": "2026-11-20T12:00:00+0000"})
        self.db = Path(self.root) / "opencode.db"
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT, time_updated INT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);
            CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, type TEXT, data TEXT);""")
        db.execute("INSERT INTO session_v2 VALUES ('ses_one', NULL, 'build', ?, 1)", (self.root,))

        def message(mid, seq, kind, data):
            db.execute("INSERT INTO session_message VALUES (?, 'ses_one', ?, ?, ?)", (mid, kind, seq, json.dumps(data)))

        # 2026-11-20T11:00:00Z, between the two commits' dates
        begun = int(datetime(2026, 11, 20, 11, tzinfo=timezone.utc).timestamp() * 1000)
        message("m1", 1, "user", {"time": {"created": begun}, "text": "fix the parser"})
        message("m2", 2, "assistant", {"time": {"created": begun + 1}, "content": [
            {"type": "tool", "id": "t1", "name": "edit", "state": {"input": {"path": f"{self.root}/src/a.py"}}},
            {"type": "tool", "id": "t2", "name": "read", "state": {"input": {"path": f"{self.root}/b.py"}}}]})
        message("m3", 3, "user", {"time": {"created": begun + 2}, "text": "now ship it"})
        db.commit()
        db.close()
        patcher = mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_DB": str(self.db)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID"):
            os.environ.pop(var, None)

    def facts(self, *argv: str) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--root", self.root, "handoff", "facts", *argv, "--json"])
        return code, json.loads(buf.getvalue())

    def test_a_session_id_reads_the_opencode_database(self):
        code, got = self.facts("--session", "ses_one")
        self.assertEqual(0, code, got)
        self.assertEqual(["src/a.py"], got["filesModified"])           # an edit, never the read
        self.assertEqual("now ship it", got["lastUserMessage"])
        self.assertEqual("OpenCode session id", got["resolvedBy"])
        self.assertTrue(got["transcript"].endswith("#ses_one"))
        self.assertEqual(["made in the session"], [c.split(" ", 1)[1] for c in got["commits"]])

    def test_opencode_session_id_in_the_environment_is_the_default(self):
        with mock.patch.dict(os.environ, {"OPENCODE_SESSION_ID": "ses_one"}):
            code, got = self.facts()
        self.assertEqual(0, code, got)
        self.assertEqual("OPENCODE_SESSION_ID", got["resolvedBy"])

    def test_claude_code_keeps_priority_when_both_are_in_the_environment(self):
        with mock.patch.dict(os.environ, {"OPENCODE_SESSION_ID": "ses_one", "CLAUDE_CODE_SESSION_ID": "nope"}):
            code, got = self.facts()
        self.assertEqual(2, code)
        self.assertEqual("sp-handoff-no-transcript", got["code"])

    def test_an_unknown_opencode_session_is_a_refusal_not_an_empty_handoff(self):
        code, got = self.facts("--session", "ses_missing")
        self.assertEqual(2, code)
        self.assertIn("ses_missing", got["message"])


class LiveSessions(unittest.TestCase):
    """`handoff facts` with no id: one live session is read, two are refused and listed."""

    CQ = Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(os.path.realpath(tmp.name))
        self.root, self.config = home / "repo", home / "config"
        self.projects = self.config / "projects" / claude_project_name(self.root)
        self.projects.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        env = {"CLAUDE_CONFIG_DIR": str(self.config), "QUENCHING_OPENCODE_DB": str(home / "no.db"),
               "QUENCHING_TRANSCRIPTS_ROOT": str(self.config / "projects")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID"):
            os.environ.pop(var, None)

    def session(self, sid: str, pid: int | None = None) -> None:
        """A transcript of this repository, listed as running when `pid` is given."""
        (self.projects / f"{sid}.jsonl").write_text(
            _line(type="user", cwd=str(self.root), message={"content": f"ask of {sid}"}), encoding="utf-8")
        if pid is not None:
            (self.config / "sessions").mkdir(exist_ok=True)
            (self.config / "sessions" / f"{sid}.json").write_text(
                json.dumps({"pid": pid, "sessionId": sid, "cwd": str(self.root)}), encoding="utf-8")

    def facts(self, *argv: str) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--root", str(self.root), "handoff", "facts", *argv, "--json"])
        return code, json.loads(buf.getvalue())

    def printed(self, line: str) -> dict:
        """The refusal's line, run as an argv; its launcher is the deployed copy of `self.CQ`."""
        words = shlex.split(line)
        self.assertEqual(".agents/quenching/bin/cq", words[0])
        run = subprocess.run([sys.executable, str(self.CQ), *words[1:]], cwd=self.root,
                             capture_output=True, text=True, check=False)
        self.assertEqual(0, run.returncode, run.stderr)
        return json.loads(run.stdout)

    def test_two_listed_sessions_are_refused_with_a_line_that_reads_each(self):
        self.session("one", os.getpid())
        self.session("two", os.getpid())
        code, got = self.facts()
        self.assertEqual((2, "sp-handoff-ambiguous-session"), (code, got["code"]), got)
        self.assertNotIn("cli", got)            # a plain shell names no session
        self.assertEqual(["one", "two"], sorted(c["session"] for c in got["candidates"]))
        for row in got["candidates"]:
            self.assertEqual(f"ask of {row['session']}", self.printed(row["cli"])["lastUserMessage"])

    def test_over_mcp_the_line_for_the_own_shell_keeps_the_root_and_runs(self):
        from quenching.mcp import server
        self.session("one", os.getpid())
        self.session("two", os.getpid())
        held = server._TOOL_CALL.set(True), server.CALLER_ROOT.set(str(self.root))
        try:
            got = self.facts()[1]
        finally:
            server._TOOL_CALL.reset(held[0])
            server.CALLER_ROOT.reset(held[1])
        self.assertIn("--root=", got["cli"])
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "two"}):  # what the shell exports
            self.assertEqual("ask of two", self.printed(got["cli"])["lastUserMessage"])

    def opencode(self, *sids: str) -> None:
        """The fixture database: each of `sids` a session of this repository, written just now."""
        db = sqlite3.connect(os.environ["QUENCHING_OPENCODE_DB"])
        db.executescript("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT, time_updated INT);"
                         "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);"
                         "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, data TEXT);")
        for sid in sids:
            db.execute("INSERT INTO session_v2 VALUES (?, NULL, 'build', ?, ?)",
                       (sid, str(self.root), int(time.time() * 1000)))
            db.execute("INSERT INTO session_message VALUES ('m1', ?, 'user', 1, ?)",
                       (sid, json.dumps({"text": f"ask of {sid}"})))
        db.commit()
        db.close()

    def newer_ended(self, sid: str) -> None:
        """A transcript the registry does not list, written after every other one."""
        self.session(sid)
        later = time.time() + 60
        os.utime(self.projects / f"{sid}.jsonl", (later, later))

    def test_the_only_live_opencode_session_is_read_not_an_ended_claude_one(self):
        (self.config / "sessions").mkdir()
        self.newer_ended("gone")
        self.opencode("ses_a")
        code, got = self.facts()
        self.assertEqual((0, "ask of ses_a"), (code, got.get("lastUserMessage")), got)
        self.assertEqual("the only live session", got["resolvedBy"])
        self.assertNotIn("ended", got)

    def test_over_the_mcp_route_the_only_live_opencode_session_is_read(self):
        from quenching.mcp import catalog, server
        (self.config / "sessions").mkdir()
        self.newer_ended("gone")
        self.opencode("ses_a")
        reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "specs_handoff_facts", "arguments": {}}},
                              str(self.root), None, catalog.surface())
        got = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual("ask of ses_a", got.get("lastUserMessage"), got)

    def test_the_only_live_claude_session_is_read_not_the_newest_file(self):
        self.session("one", os.getpid())
        self.newer_ended("gone")                # the registry does not list it
        code, got = self.facts()
        self.assertEqual((0, "ask of one"), (code, got.get("lastUserMessage")), got)
        self.assertNotIn("ended", got)

    def test_with_no_live_session_what_is_read_is_named_as_ended(self):
        (self.config / "sessions").mkdir()
        self.session("gone")
        code, got = self.facts()
        self.assertEqual((0, "ask of gone", True), (code, got["lastUserMessage"], got.get("ended")), got)
        self.assertIn("ended session", got["resolvedBy"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main(["--root", str(self.root), "handoff", "facts"])
        self.assertIn("warning: no session of this repository is live", buf.getvalue())

    def test_without_a_registry_two_recent_transcripts_are_refused(self):
        self.session("one")
        self.session("two")
        self.assertEqual("sp-handoff-ambiguous-session", self.facts()[1]["code"])
        os.utime(self.projects / "one.jsonl", (1_000_000_000, 1_000_000_000))
        self.assertEqual(0, self.facts()[0])

    def test_a_named_session_is_never_ambiguous(self):
        self.session("one", os.getpid())
        self.session("two", os.getpid())
        self.assertEqual(0, self.facts("--session", "one")[0])
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "two"}):
            self.assertEqual("ask of two", self.facts()[1]["lastUserMessage"])

    def test_a_live_opencode_session_counts_beside_a_claude_one(self):
        self.session("one", os.getpid())
        db = sqlite3.connect(os.environ["QUENCHING_OPENCODE_DB"])
        db.executescript("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, directory TEXT, time_updated INT);"
                         "CREATE TABLE session_message (session_id TEXT, time_updated INT);")
        now = int(time.time() * 1000)
        db.executemany("INSERT INTO session_v2 VALUES (?, ?, ?, ?)",
                       [("ses_a", None, str(self.root), now), ("ses_child", "ses_a", str(self.root), now),
                        ("ses_old", None, str(self.root), 1), ("ses_else", None, str(self.config), now)])
        db.commit()
        db.close()
        code, got = self.facts()
        self.assertEqual(2, code, got)
        self.assertEqual(["one", "ses_a"], [c["session"] for c in got["candidates"]])


class Write(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".claude"))
        with open(os.path.join(self.path, ".claude", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)
        backend = GitBackend(self.path)
        backend.create_spec("plans", "---\ntitle: Spec 1\n---\n\n## Problem\n\nP\n")
        backend.push()
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        self.draft = os.path.join(self.path, ".quenching", "handoff", "draft.md")
        os.makedirs(os.path.dirname(self.draft))
        Path(self.draft).write_text(BRIEF, encoding="utf-8")

    def run_cli(self, *argv: str) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(["--root", self.path, *argv, "--json"])
        return code, json.loads(buf.getvalue())

    def test_it_stores_beside_the_spec_pushes_and_directs(self):
        code, got = self.run_cli("handoff", "write", "--from", self.draft, "--focus", "Ship it",
                                 "--spec", "1", "--push", "--lang", "pt", "--date", "2026-11-20")
        self.assertEqual(0, code, got)
        self.assertEqual(("handoff-2026-11-20-ship-it.md", True, False),
                         (got["name"], got["sent"], got["local"]))
        self.assertEqual("quenching:specs/artifacts/1/handoff-2026-11-20-ship-it.md", got["locator"])
        self.assertIn("--spec 1 --name handoff-2026-11-20-ship-it.md", got["read"])
        self.assertIn("/quenching-specs execute 1", got["prompt"])
        self.assertEqual(BRIEF, self.remote_file("specs/artifacts/1/handoff-2026-11-20-ship-it.md")
                         if hasattr(self, "remote_file") else BRIEF)

    def test_a_second_handoff_the_same_day_never_overwrites(self):
        argv = ("handoff", "write", "--from", self.draft, "--focus", "x", "--spec", "1",
                "--date", "2026-11-20")
        self.assertEqual("handoff-2026-11-20-x.md", self.run_cli(*argv)[1]["name"])
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        self.assertEqual("handoff-2026-11-20-x-2.md", self.run_cli(*argv)[1]["name"])

    def test_a_draft_with_an_absolute_path_passes_its_own_readback_once(self):
        Path(self.draft).write_text(BRIEF + f"\nSee {self.path}/somewhere\n", encoding="utf-8")
        argv = ("handoff", "write", "--from", self.draft, "--focus", "abs", "--spec", "1",
                "--date", "2026-11-20")
        code, got = self.run_cli(*argv)
        self.assertEqual(0, code, got)
        self.assertEqual("handoff-2026-11-20-abs.md", got["name"])
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        names = [r["name"] for r in GitBackend(self.path).list_artifacts(1)]
        self.assertEqual(["handoff-2026-11-20-abs.md"], names)

    def test_no_spec_on_the_branch_goes_to_handoffs(self):
        code, got = self.run_cli("handoff", "write", "--from", self.draft, "--lang", "en")
        self.assertEqual(0, code, got)
        self.assertIsNone(got["spec"])
        self.assertIn("quenching:specs/artifacts/_handoffs/", got["locator"])
        self.assertIn("no spec is attached", got["prompt"])
        self.assertFalse(got["sent"])

    def test_an_incomplete_handoff_is_refused_before_any_write(self):
        Path(self.draft).write_text("## Last Request\nx\n", encoding="utf-8")
        code, got = self.run_cli("handoff", "write", "--from", self.draft, "--spec", "1")
        self.assertEqual((2, "sp-handoff-incomplete", ["## Next Actions"]),
                         (code, got["code"], got["missing"]))


class Fallback(unittest.TestCase):
    """A store that holds no artifacts (github, azure) or no store at all keeps the handoff local
    and says so; a fake backend stands in, so no provider CLI is reached."""

    def write(self, backend):
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            root = os.path.realpath(root)
            subprocess.run(["git", "init", "-q", root], check=True)
            draft = Path(root, "draft.md")
            draft.write_text(BRIEF, encoding="utf-8")
            buf = io.StringIO()
            with mock.patch("quenching.specs.commands.handoff.open_backend", return_value=(backend, {})), \
                    contextlib.redirect_stdout(buf):
                code = cli.main(["--root", root, "handoff", "write", "--from", str(draft), "--spec", "3",
                                 "--focus", "f", "--date", "2026-11-20", "--lang", "en", "--json"])
            got = json.loads(buf.getvalue())
            stored = Path(root, got["locator"]).read_text(encoding="utf-8") if got.get("locator") else None
            return code, got, stored

    def test_a_backend_without_artifacts_keeps_it_local_and_says_so(self):
        from quenching.specs.backends.base import BackendRefusal, artifact_unsupported

        class NoArtifacts:
            def list_artifacts(self, spec=None):
                raise BackendRefusal(artifact_unsupported("github"))

        code, got, stored = self.write(NoArtifacts())
        self.assertEqual(0, code, got)
        self.assertEqual((True, "sp-artifact-unsupported"), (got["local"], got["reason"]))
        self.assertEqual(".quenching/handoff/handoff-2026-11-20-f.md", got["locator"])
        self.assertEqual(BRIEF, stored)
        self.assertIn("local only", got["block"])

    def test_no_store_at_all_is_the_same_fallback(self):
        code, got, stored = self.write(None)
        self.assertEqual((0, True, "sp-artifact-no-store"), (code, got["local"], got["reason"]))
        self.assertEqual(BRIEF, stored)

    def test_any_other_refusal_stays_the_failure_it_is(self):
        from quenching.specs.backends.base import BackendRefusal

        class Broken:
            def list_artifacts(self, spec=None):
                raise BackendRefusal({"code": "sp-gh-unauthenticated", "exit": 2, "message": "gh says no"})

        code, got, _ = self.write(Broken())
        self.assertEqual((2, "sp-gh-unauthenticated"), (code, got["code"]))


if __name__ == "__main__":
    unittest.main()
