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
from quenching.session.worktrees import same_repository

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
        main = project / f"{sid}.jsonl"
        main.write_text(json.dumps({"type": "system", "cwd": str(cwd)}) + "\n"
                        + main.read_text(encoding="utf-8"), encoding="utf-8")
        sub = project / sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(json.dumps(
            {"type": "assistant", "timestamp": "2026-12-01T10:00:00Z", "message": {
                "id": sid, "model": "opus", "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n",
            encoding="utf-8")

    def started_in(self, cwd, sid, where):
        """Rewrite where the session in `cwd`'s folder says it started; None records nothing."""
        path = self.projects / encode_cwd(cwd) / f"{sid}.jsonl"
        rest = path.read_text(encoding="utf-8").split("\n", 1)[1]
        head = {"type": "system"} if where is None else {"type": "system", "cwd": str(where)}
        path.write_text(json.dumps(head) + "\n" + rest, encoding="utf-8")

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


class SharedFolder(Fixture):
    """`a.b` and `a/b` are two repositories whose transcripts Claude Code keeps in one folder."""

    def setUp(self):
        super().setUp()
        self.dotted, self.nested = self.home / "a.b", self.home / "a" / "b"
        for repo in (self.dotted, self.nested):
            (repo / ".git").mkdir(parents=True)
        self.assertEqual(encode_cwd(self.dotted), encode_cwd(self.nested))

    def handoff(self, root):
        from quenching.specs.commands import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", str(root), "handoff", "facts", "--json"])
        return code, json.loads(out.getvalue())

    def age(self, cwd, sid, when):
        os.utime(self.projects / encode_cwd(cwd) / f"{sid}.jsonl", (when, when))

    def test_the_other_repository_alone_is_no_transcript(self):
        self.transcript(self.nested, "other", "other:cmd")
        for verb in ("digest", "list", "cost"):
            with self.subTest(verb=verb):
                self.assertIn("pass the session id", self.refused(self.dotted, verb))
        for extra in ((), ("--inflow",)):
            with self.subTest(verb="cache", extra=extra):
                code, payload = self.run_in(self.dotted, "cache", "--harness", "claude", *extra)
                self.assertEqual((2, "se-no-usage"), (code, payload.get("code")), payload)
                self.assertIn("pass the session id", payload["unavailable"]["claude"])
        with self.subTest(verb="handoff facts"):
            code, payload = self.handoff(self.dotted)
            self.assertEqual((2, "sp-handoff-no-transcript"), (code, payload.get("code")), payload)
            self.assertIn("pass the session id", payload["message"])

    def test_the_own_session_is_found_behind_a_newer_one_of_the_other(self):
        self.transcript(self.dotted, "mine", "my:cmd")
        self.transcript(self.nested, "other", "other:cmd")
        self.age(self.dotted, "mine", 1_000_000_000)
        self.assertEqual(["my:cmd"], self.digested(self.dotted))
        code, payload = self.run_in(self.dotted, "cost")
        self.assertEqual(0, code, payload)
        self.assertIn("mine", payload["subagents"])
        _, payload = self.run_in(self.dotted, "cache", "--harness", "claude")
        self.assertEqual([1], [row["sessions"] for row in payload["rows"]])
        code, payload = self.handoff(self.dotted)
        self.assertEqual(0, code, payload)
        self.assertTrue(payload["transcript"].endswith("mine.jsonl"))

    def test_the_skill_usage_counts_only_the_own_sessions(self):
        from quenching.components.commands.cli import collect_skill_use
        self.transcript(self.dotted, "mine", "my:cmd")
        self.transcript(self.nested, "other", "other:cmd")
        self.assertEqual(1, collect_skill_use(str(self.dotted))[1]["claude"])

    def test_a_transcript_that_names_no_directory_is_not_chosen(self):
        self.transcript(self.dotted, "mute", "mute:cmd")
        self.started_in(self.dotted, "mute", None)
        self.assertIn("pass the session id", self.refused(self.dotted))
        self.assertEqual(["mute:cmd"], self.digested(self.dotted, "mute"))

    def test_the_explicit_id_still_reads_the_other_repository(self):
        self.transcript(self.nested, "other", "other:cmd")
        self.assertEqual(["other:cmd"], self.digested(self.dotted, "other"))
        _, payload = self.run_in(self.dotted, "cache", "--harness", "claude", "--session", "other")
        self.assertEqual([1], [row["sessions"] for row in payload["rows"]])

    def test_a_shared_folder_does_not_hide_the_session_of_the_checkout(self):
        sub = self.repo / "x.y"
        sub.mkdir()
        self.transcript(self.repo, "mine", "my:cmd")
        self.transcript(sub, "other", "other:cmd")
        (self.repo / "x" / "y" / ".git").mkdir(parents=True)
        self.started_in(sub, "other", self.repo / "x" / "y")
        self.assertEqual(["my:cmd"], self.digested(sub))

    def test_the_session_that_started_elsewhere_in_the_repository_is_its_own(self):
        linked = self.worktree(self.home / "linked")
        alias = self.home / "alias"
        try:
            alias.symlink_to(self.repo, target_is_directory=True)
        except OSError:
            alias = self.repo
        self.transcript(self.repo, "mine", "my:cmd")
        for where in (self.repo / "src" / "deep", linked, alias, alias / "src"):
            with self.subTest(where=where.name):
                self.started_in(self.repo, "mine", where)
                self.assertEqual(["my:cmd"], self.digested(self.repo))
                self.assertEqual(["my:cmd"], self.digested(alias / "src"))

    def test_entering_another_repository_later_does_not_disown_the_session(self):
        self.transcript(self.repo, "mine", "my:cmd")
        with (self.projects / encode_cwd(self.repo) / "mine.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "system", "cwd": str(self.dotted)}) + "\n")
        self.assertEqual(["my:cmd"], self.digested(self.repo))

    def test_names_that_differ_only_in_case_do_not_hide_each_other(self):
        upper, lower = self.home / "Case", self.home / "case"
        (upper / ".git").mkdir(parents=True)
        if lower.exists():
            self.skipTest("case-insensitive file system")
        (lower / ".git").mkdir(parents=True)
        self.transcript(upper, "up", "up:cmd")
        self.transcript(lower, "low", "low:cmd")
        self.assertEqual(["up:cmd"], self.digested(upper))
        self.assertEqual(["low:cmd"], self.digested(lower))


class DatabaseBoundary(Fixture):
    """OpenCode and Copilot look beneath the directory, where another repository may be nested."""

    def setUp(self):
        super().setUp()
        self.nested = self.repo / "vendor" / "lib"
        (self.nested / ".git").mkdir(parents=True)

    def opencode(self, *rows):
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT, time_updated INT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);
            CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, type TEXT, data TEXT);""")
        for when, (sid, cwd) in enumerate(rows):
            db.execute("INSERT INTO session_v2 VALUES (?, NULL, 'build', ?, ?)", (sid, str(cwd), when))
            db.execute("INSERT INTO session_message VALUES (?, ?, 'assistant', 1, ?)", (sid, sid, json.dumps(
                {"time": {"created": 1}, "content": [
                    {"type": "tool", "id": sid, "name": "skill", "state": {"input": {"id": f"cmd-{sid}"}}}]})))
        db.commit()
        db.close()

    def copilot(self, *rows):
        from quenching.session import copilot
        home = self.home / "copilot"
        home.mkdir()
        db = sqlite3.connect(home / copilot.STORE)
        db.execute("CREATE TABLE sessions (id TEXT, cwd TEXT, created_at TEXT, updated_at TEXT)")
        db.execute("CREATE TABLE assistant_usage_events (id INTEGER)")
        for day, (sid, cwd) in enumerate(rows, 1):
            stamp = f"2026-12-0{day}T10:00:00Z"
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (sid, str(cwd), stamp, stamp))
        db.commit()
        db.close()
        return copilot, home

    def test_opencode_skips_a_newer_session_of_a_nested_repository(self):
        self.opencode(("ses_mine", self.repo / "src"), ("ses_other", self.nested))
        self.assertEqual(["cmd-ses_mine"], self.digested(self.repo))
        self.assertEqual(["cmd-ses_other"], self.digested(self.repo, "ses_other"))

    def test_opencode_with_only_a_nested_repository_is_no_transcript(self):
        self.opencode(("ses_other", self.nested))
        self.assertIn("pass the session id", self.refused(self.repo))

    def test_opencode_outside_a_repository_reads_no_repository_beneath(self):
        self.opencode(("ses_other", self.repo))
        self.refused(self.above)

    def test_an_unreadable_git_file_is_never_the_default_and_never_a_traceback(self):
        nested = self.repo / "unreadable"
        nested.mkdir()
        for content in (b"gitdir: /x/proje\xe7o/.git/worktrees/v\n", b"gitdir: /a\0b\n"):
            (nested / ".git").write_bytes(content)
            with self.subTest(content):
                self.assertFalse(same_repository(nested, self.repo))
                self.assertFalse(same_repository(self.repo, nested))
                self.assertTrue(same_repository(self.repo / "src", self.repo))

    def test_opencode_keeps_a_worktree_of_the_same_repository(self):
        self.opencode(("ses_wt", self.worktree(self.repo / ".claude" / "worktrees" / "wt")))
        self.assertEqual(["cmd-ses_wt"], self.digested(self.repo))

    def test_copilot_skips_a_newer_session_of_a_nested_repository(self):
        copilot, home = self.copilot(("mine", self.repo / "src"), ("other", self.nested))
        self.assertEqual("mine", copilot.resolve(home, None, self.repo)[0])
        self.assertEqual("other", copilot.resolve(home, "other", self.repo)[0])

    def test_a_copilot_client_with_only_a_nested_repository_leaves_the_answer_to_claude(self):
        _, home = self.copilot(("other", self.nested))
        self.transcript(self.repo, "mine", "my:cmd")
        os.environ["COPILOT_HOME"] = str(home)
        code, payload = self.run_in(self.repo, "cost")
        self.assertEqual(0, code, payload)
        self.assertIn("mine", payload["subagents"])


if __name__ == "__main__":
    unittest.main()
