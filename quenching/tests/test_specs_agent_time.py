import contextlib
import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"))

from quenching.specs.backends.memory import MemoryBackend  # noqa: E402
from quenching.specs.commands import agent_time, cli  # noqa: E402
from quenching.specs.schema import canonical_headings  # noqa: E402

MINUTE = 60_000


def document(title: str) -> str:
    parts = ["---", f"title: {title}", "date: 2026-12-01", "outcome: done", "---", ""]
    for heading in canonical_headings():
        parts += [f"## {heading}", "", "- none — fixture", ""]
    return "\n".join(parts) + "\n"


class AgentTimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.repo, self.db = root / "repo", root / "opencode.db"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.backend = MemoryBackend()
        self.ids = []
        for name in ("built", "unbuilt"):
            self.backend.create_spec("archive", document(name))
            self.ids.append(str(max(self.backend.docs)))
        patches = [mock.patch.object(agent_time, "open_backend", return_value=(self.backend, None)),
                   mock.patch.dict(os.environ, {"QUENCHING_TRANSCRIPTS_ROOT": str(root / "projects")})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.store([(0, 10), (5, 15)])

    def store(self, spans):
        db = sqlite3.connect(self.db)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT, project_id TEXT, title TEXT);
            CREATE TABLE session_message (session_id TEXT, type TEXT, seq INT, data TEXT);""")
        for n, (start, end) in enumerate(spans):
            db.execute("INSERT INTO session_v2 VALUES (?, NULL, 'build', ?, 'p', ?)",
                       (f"s{n}", str(self.repo), f"Build spec {self.ids[0]}"))
            db.execute("INSERT INTO session_message VALUES (?, 'assistant', 1, ?)", (f"s{n}", json.dumps(
                {"time": {"created": 1 + start * MINUTE, "completed": 1 + end * MINUTE}})))
        db.commit()
        db.close()

    def run_verb(self, *argv):
        parser, _ = cli.build_parser()
        args = parser.parse_args(["agent-time", *argv, "--opencode-db", str(self.db), "--json"])
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = agent_time.cmd_agent_time(args, str(self.repo), agent_time.Emitter())
        return code, json.loads(buffer.getvalue())

    def stored(self, sid):
        return self.backend.read_specs([sid])[sid]["frontmatter"].get("agentTime")

    def test_parallel_sessions_make_total_larger_than_elapsed(self):
        code, got = self.run_verb("--all", "--write")
        self.assertEqual((code, got["written"]), (0, 1), got)
        self.assertEqual(got["unmeasured"], {"no-session": [self.ids[1]]})
        rec = self.stored(self.ids[0])
        self.assertEqual((rec["total"], rec["elapsed"], rec["sessions"], rec["runtime"], rec["scope"]),
                         ("20.0", "15.0", "2", "opencode", "build"))
        self.assertIsNone(self.stored(self.ids[1]))

    def test_a_second_run_changes_nothing(self):
        self.run_verb("--all", "--write")
        before = dict(self.backend.docs)
        for extra in ((), ("--replace",)):
            _, got = self.run_verb("--all", "--write", *extra)
            self.assertEqual((got["written"], got["kept"]), (0, [self.ids[0]]), got)
        self.assertEqual(before, self.backend.docs)

    def test_without_write_nothing_is_stamped(self):
        _, got = self.run_verb(self.ids[0])
        self.assertEqual((got["written"], got["measured"][0]["total"]), (0, 20.0))
        self.assertIsNone(self.stored(self.ids[0]))

    def test_an_unreadable_store_leaves_the_spec_unmeasured_with_the_reason(self):
        self.db.write_bytes(b"not a database" * 100)
        code, got = self.run_verb(self.ids[0], "--write")
        self.assertEqual((code, got["written"]), (1, 0), got)
        self.assertEqual(got["unmeasured"], {"unreadable-source": [self.ids[0]]})

    def test_one_id_or_all_is_required(self):
        for argv in ((), (self.ids[0], "--all")):
            code, got = self.run_verb(*argv)
            self.assertEqual((code, got["code"]), (2, "sp-agent-time-scope"))


if __name__ == "__main__":
    unittest.main()
