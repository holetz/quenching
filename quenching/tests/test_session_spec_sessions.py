import json
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"))

from quenching.session import spec_sessions  # noqa: E402


def repository(path: pathlib.Path) -> str:
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return str(path)


class SignalTests(unittest.TestCase):
    def test_title_and_request_name_the_spec(self):
        self.assertEqual(spec_sessions.attribute(spec_sessions.title_ids("Build spec 12"), set()), "12")
        self.assertEqual(spec_sessions.attribute(spec_sessions.request_ids("on plan/13-x")), "13")

    def test_a_declared_spec_wins_over_a_branch_it_mentions(self):
        self.assertEqual(spec_sessions.request_ids("Spec: 5. In flight: plan/6-y"), {"5"})

    def test_signals_that_disagree_leave_no_owner(self):
        self.assertEqual(spec_sessions.attribute({"1"}, {"2"}), "")
        self.assertIsNone(spec_sessions.attribute(set(), set()))

    def test_a_child_inherits_only_when_it_has_no_signal(self):
        got = spec_sessions.inherit({"a": "1", "b": None, "c": "", "d": "2"},
                                    {"a": None, "b": "a", "c": "a", "d": "a"})
        self.assertEqual(got, {"a": "1", "b": "1", "c": "", "d": "2"})


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.repo = repository(self.root / "repo")
        other = repository(self.root / "other")
        gone = str(self.root / "repo-removed")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, directory TEXT, project_id TEXT, title TEXT);
            CREATE TABLE session_message (session_id TEXT, type TEXT, seq INT, data TEXT);""")
        self.db.executemany("INSERT INTO session_v2 VALUES (?,?,?,?,?)", [
            ("live", None, self.repo, "p1", "Build spec 7"),
            ("removed", None, gone, "p1", "anything"),
            ("scratch", "live", str(self.root), "global", None),
            ("elsewhere", None, other, "p2", "Build spec 7"),
            ("child-elsewhere", "live", other, "p2", None)])
        self.db.execute("INSERT INTO session_message VALUES ('removed', 'user', 1, ?)",
                        (json.dumps({"text": "Spec: 8"}),))

    def test_the_same_number_in_another_repository_stays_out(self):
        kept = spec_sessions.opencode_repository(self.db, {"session_v2"}, pathlib.Path(self.repo))
        self.assertEqual(kept, {"live", "removed", "scratch"})

    def test_title_prompt_and_inheritance_in_the_store(self):
        parents = {"live": None, "removed": None, "scratch": "live", "elsewhere": None}
        got = spec_sessions.opencode_specs(self.db, {"session_v2", "session_message"}, parents)
        self.assertEqual(got, {"live": "7", "removed": "8", "scratch": "7", "elsewhere": "7"})


class ClaudeTests(unittest.TestCase):
    def transcript(self, *records):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = pathlib.Path(tmp.name) / "s.jsonl"
        path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n")
        return path

    def test_title_and_branch(self):
        path = self.transcript({"type": "custom-title", "customTitle": "Build spec 3"},
                               {"type": "user", "gitBranch": "plan/3-x", "message": {"content": "go"}})
        self.assertEqual(spec_sessions.claude_spec(path), "3")

    def test_a_session_on_two_spec_branches_has_no_owner(self):
        path = self.transcript({"type": "assistant", "gitBranch": "plan/3-x"},
                               {"type": "assistant", "gitBranch": "plan/4-y"})
        self.assertEqual(spec_sessions.claude_spec(path), "")


if __name__ == "__main__":
    unittest.main()
