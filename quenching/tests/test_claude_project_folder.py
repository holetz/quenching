"""The folder Claude Code gives a directory, and the readers that look for it by that name.

The expected names were measured on Claude Code 2.1.347 with a disposable HOME and no network."""
import _paths  # noqa: F401
import contextlib
import io
import json
import os
import pathlib
import unittest

from test_session_repository_boundary import Fixture  # its import puts the package on the path
from quenching.common import paths
from quenching.session.live import read_live
from quenching.session.transcript import encode_cwd, resolve_transcript
from quenching.session.worktrees import session_slug


class Name(unittest.TestCase):
    def test_every_character_outside_ascii_letters_and_digits_is_a_dash(self):
        for path, name in (("/w/meu_app", "-w-meu-app"), ("/w/com espaço", "-w-com-espa-o"),
                           ("/w/a.b-c", "-w-a-b-c"), ("/w/emo\U0001f600ji", "-w-emo--ji"),
                           ("/w/nfde\u0301", "-w-nfde-"), ("c:\\w\\app", "c--w-app"),
                           ("/w/x٣²", "-w-x--")):
            with self.subTest(path):
                self.assertEqual(paths.claude_project_name(path), name)
                self.assertEqual((encode_cwd(path), session_slug(path)), (name, name))

    def test_a_long_name_is_cut_at_200_and_gets_the_hash_of_the_client(self):
        whole = "/tmp/cqmi8wmttjr/w/" + "T" * 181
        self.assertEqual(paths.claude_project_name(whole), "-tmp-cqmi8wmttjr-w-" + "T" * 181)
        self.assertEqual(paths.claude_project_name(whole + "T"),
                         "-tmp-cqmi8wmttjr-w-" + "T" * 181 + "-ij2y1u")
        deep = "/tmp/cqmv2h02tjn/w/" + "L" * 90 + "/" + "M_" * 40 + "/" + "N" * 60
        self.assertEqual(paths.claude_project_name(deep), "-tmp-cqmv2h02tjn-w-" + "L" * 90 + "-"
                         + "M-" * 40 + "-" + "N" * 9 + "-v74okr")

    def test_the_older_spelling_comes_second_and_only_when_it_differs(self):
        self.assertEqual(paths.claude_project_names("/w/a_b.c"), ("-w-a-b-c", "-w-a_b-c"))
        self.assertEqual(paths.claude_project_names("/w/a.b"), ("-w-a-b",))


class Sessions(Fixture):
    def setUp(self):
        super().setUp()
        self.app = self.home / "meu_app ção"
        (self.app / ".git").mkdir(parents=True)

    def folder(self, name, sid, where):
        project = self.projects / name
        project.mkdir(exist_ok=True)
        path = project / f"{sid}.jsonl"
        path.write_text(json.dumps({"type": "system", "cwd": str(where)}) + "\n", encoding="utf-8")
        return path

    def found(self):
        return resolve_transcript(None, pathlib.Path(self.app))[0]

    def test_a_directory_with_underscore_space_and_accent_finds_its_session(self):
        mine = self.folder(paths.claude_project_name(self.app), "mine", self.app)
        self.assertEqual(mine, self.found())

    def test_the_older_spelling_is_read_when_the_current_one_is_absent_or_of_another(self):
        old = self.folder(paths.claude_legacy_name(self.app), "old", self.app)
        self.assertEqual(old, self.found())
        other = self.home / "meu-app ção"
        (other / ".git").mkdir(parents=True)
        self.folder(paths.claude_project_name(self.app), "other", other)
        self.assertEqual(old, self.found())
        new = self.folder(paths.claude_project_name(self.app), "new", self.app)
        self.assertEqual(new, self.found())

    def test_a_shared_folder_never_gives_the_session_of_the_other_project(self):
        other = self.home / "meu-app ção"
        (other / ".git").mkdir(parents=True)
        self.folder(paths.claude_project_name(self.app), "other", other)
        path, why = resolve_transcript(None, pathlib.Path(self.app))
        self.assertIsNone(path)
        self.assertIn("confirmed", why)

    def test_the_live_view_reads_either_spelling(self):
        sessions = self.home / "sessions"
        sessions.mkdir()
        (sessions / "1.json").write_text(json.dumps(
            {"pid": os.getpid(), "sessionId": "s1", "cwd": str(self.app), "procStart": "1"}), encoding="utf-8")
        line = json.dumps({"type": "assistant", "timestamp": "2026-12-16T10:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": "q", "name": "AskUserQuestion", "input": {"questions": [{"question": "ok?"}]}}]}})
        for name in (paths.claude_legacy_name(self.app), paths.claude_project_name(self.app)):
            with self.subTest(name):
                path = self.folder(name, "s1", self.app)
                path.write_text(line + "\n", encoding="utf-8")
                row = read_live(self.home, projects=self.projects, alive=lambda pid: True)["sessions"][0]
                self.assertEqual(row["pendingTool"], "AskUserQuestion")
                path.unlink()


class BothFolders(Fixture):
    """The same directory has a folder in each spelling, as after an update of Claude Code."""

    def setUp(self):
        super().setUp()
        self.app = self.home / "meu_app"
        self.twin = self.home / "meu-app"
        for repo in (self.app, self.twin):
            (repo / ".git").mkdir(parents=True)
        self.new = self.projects / paths.claude_project_name(self.app)
        self.old = self.projects / paths.claude_legacy_name(self.app)

    def session(self, folder, sid, when, where=None, requests=1, agent=True):
        """A session with `requests` requests in the main transcript and one in a subagent."""
        def asks(prefix, n):
            return [json.dumps({"type": "assistant", "timestamp": "2026-12-01T10:00:00Z", "attributionSkill": sid,
                                "message": {"id": f"{prefix}{i}", "model": "opus",
                                            "usage": {"input_tokens": 1, "output_tokens": 2},
                                            "content": [{"type": "tool_use", "name": "Bash", "input": {}}]}})
                    for i in range(n)]
        folder.mkdir(exist_ok=True)
        files = {folder / f"{sid}.jsonl": asks(sid, requests)}
        if agent:
            (folder / sid / "subagents").mkdir(parents=True)
            files[folder / sid / "subagents" / "agent-1.jsonl"] = asks(sid + "-sub", 1)
        for path, lines in files.items():
            head = json.dumps({"type": "system", "cwd": str(where or self.app)})
            path.write_text("\n".join([head, *lines]) + "\n", encoding="utf-8")
            os.utime(path, (when, when))
        return folder / f"{sid}.jsonl"

    def requests(self, *extra):
        _, out = self.run_in(self.app, "cache", "--harness", "claude", *extra)
        return sum(row["requests"] for row in out["rows"])

    def test_the_most_recent_of_the_two_folders_wins_in_every_reader(self):
        from quenching.components.commands.cli import collect_skill_use
        from quenching.specs.commands import cli
        self.session(self.new, "nova", 1_000)
        latest = self.session(self.old, "velha", 2_000)
        for verb in ("list", "digest"):
            with self.subTest(verb):
                self.assertEqual(str(latest), self.run_in(self.app, verb)[1]["transcript"])
        with self.subTest("handoff facts"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(["--root", str(self.app), "handoff", "facts", "--json"])
            self.assertEqual(str(latest), json.loads(out.getvalue())["transcript"])
        with self.subTest("cost"):
            code, out = self.run_in(self.app, "cost")
            self.assertEqual(2, code)
            self.assertIn("nova, velha", out["message"])
        with self.subTest("cache"):
            self.assertEqual(4, self.requests())
            self.assertEqual(2, self.requests("--session", "velha"))
        with self.subTest("components status"):
            self.assertEqual(2, collect_skill_use(str(self.app))[1]["claude"])

    def test_the_same_id_in_both_folders_counts_once_from_the_most_recent_copy(self):
        self.session(self.new, "s", 1_000)
        latest = self.session(self.old, "s", 2_000, requests=3)
        for arg in (None, "s"):
            with self.subTest(arg):
                self.assertEqual(latest, resolve_transcript(arg, self.app)[0])
        self.assertEqual(4, self.requests())
        self.assertEqual(4, self.requests("--session", "s"))
        code, out = self.run_in(self.app, "cost")
        self.assertEqual((0, str(self.old / "s" / "subagents")), (code, out["subagents"]))

    def test_the_subagents_left_in_the_older_copy_are_still_counted(self):
        self.session(self.old, "s", 1_000)
        self.session(self.new, "s", 2_000, agent=False)
        self.assertEqual(2, self.requests())
        self.assertEqual(str(self.old / "s" / "subagents"), self.run_in(self.app, "cost")[1]["subagents"])

    def test_a_proven_folder_proves_nothing_about_the_other(self):
        self.session(self.old, "mine", 1_000)
        self.session(self.new, "other", 2_000, where=self.twin)
        self.session(self.new, "mine", 3_000, where=self.twin)
        self.assertEqual(self.old / "mine.jsonl", resolve_transcript(None, self.app)[0])
        self.assertEqual(2, self.requests())

    def test_a_folder_linked_to_the_other_is_one(self):
        mine = self.session(self.old, "s", 1_000)
        try:
            self.new.symlink_to(self.old, target_is_directory=True)
        except OSError:
            self.skipTest("no symbolic links here")
        self.assertTrue(resolve_transcript(None, self.app)[0].samefile(mine))
        self.assertEqual(2, self.requests())


if __name__ == "__main__":
    unittest.main()
