"""The folder Claude Code gives a directory, and the readers that look for it by that name.

The expected names were measured on Claude Code 2.1.347 with a disposable HOME and no network."""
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


if __name__ == "__main__":
    unittest.main()
