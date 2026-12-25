"""`cq components session memory` names the memory of the current repository, never another's."""
import _paths  # noqa: F401
import json
import pathlib
import re
import unittest

from test_session_repository_boundary import Fixture  # its import puts the package on the path
from quenching.common.paths import claude_legacy_name, claude_project_name


class Memory(Fixture):
    def setUp(self):
        super().setUp()
        self.app = self.above / "meu_app"
        self.twin = self.above / "meu-app"
        for repo in (self.app, self.twin):
            (repo / ".git").mkdir(parents=True)

    def memory(self, name, *files, sessions=()):
        """A project folder holding `files`, with one session started in each of `sessions`."""
        project = self.projects / name
        (project / "memory").mkdir(parents=True, exist_ok=True)
        for file in files:
            (project / "memory" / file).write_text("x\n", encoding="utf-8")
        for n, where in enumerate(sessions):
            (project / f"s{n}.jsonl").write_text(
                json.dumps({"type": "system", "cwd": str(where)}) + "\n", encoding="utf-8")
        return str(project / "memory")

    def ask(self, cwd):
        return self.run_in(cwd, "memory")

    def test_the_own_folder_is_proven_by_its_sessions(self):
        (self.app / "src").mkdir()
        where = self.memory(claude_project_name(self.app), "MEMORY.md", "a.md", sessions=[self.app])
        for cwd in (self.app, self.app / "src"):
            with self.subTest(cwd.name):
                code, out = self.ask(cwd)
                self.assertEqual((0, where, True, 1), (code, out["directory"], out["confirmed"], out["memories"]))

    def test_the_memory_of_the_directory_above_is_never_named(self):
        other = self.memory(claude_project_name(self.above), "a.md", sessions=[self.above])
        code, out = self.ask(self.app)
        self.assertEqual((2, "se-no-memory"), (code, out["code"]))
        self.assertNotIn(other, json.dumps(out))

    def test_a_folder_shared_with_another_project_or_with_no_session_is_not_proven(self):
        name = claude_project_name(self.app)
        self.assertEqual(name, claude_project_name(self.twin))
        self.memory(name, "a.md")
        for sessions, counts in (((), (0, 0)), ((self.twin,), (0, 1)), ((self.twin, self.app), (1, 1))):
            with self.subTest(counts):
                self.memory(name, sessions=sessions)
                code, out = self.ask(self.app)
                self.assertEqual((1, "se-memory-unconfirmed", False),
                                 (code, out["code"], out["confirmed"]))
                self.assertEqual(counts, (out["ownSessions"], out["foreignSessions"]))

    def test_the_older_spelling_is_found_when_the_current_one_holds_no_memory(self):
        old = self.memory(claude_legacy_name(self.app), "old.md", sessions=[self.app])
        self.assertEqual((0, old), (self.ask(self.app)[0], self.ask(self.app)[1]["directory"]))
        new = self.memory(claude_project_name(self.app), sessions=[self.app])
        self.assertEqual(old, self.ask(self.app)[1]["directory"])
        self.memory(claude_project_name(self.app), "new.md")
        self.assertEqual(new, self.ask(self.app)[1]["directory"])

    def test_an_index_alone_never_hides_the_memories_of_the_other_spelling(self):
        self.memory(claude_project_name(self.app), "MEMORY.md", sessions=[self.app])
        old = self.memory(claude_legacy_name(self.app), "MEMORY.md", "velha.md", sessions=[self.app])
        code, out = self.ask(self.app)
        self.assertEqual((0, old, 1), (code, out["directory"], out["memories"]))
        self.assertNotIn("other", out)

    def test_with_memories_in_both_the_second_is_named_with_its_own_proof(self):
        new = self.memory(claude_project_name(self.app), "nova.md", sessions=[self.app])
        old = self.memory(claude_legacy_name(self.app), "velha.md", sessions=[self.app])
        code, out = self.ask(self.app)
        self.assertEqual((0, new, old, ["velha.md"], True),
                         (code, out["directory"], out["other"]["directory"], out["other"]["files"],
                          out["other"]["confirmed"]))
        self.assertNotIn("code", out["other"])
        self.memory(claude_project_name(self.app), sessions=[self.twin])
        code, out = self.ask(self.app)
        self.assertEqual((0, old, new, "se-memory-unconfirmed"),
                         (code, out["directory"], out["other"]["directory"], out["other"]["code"]))
        self.memory(claude_legacy_name(self.app), sessions=[self.twin])
        code, out = self.ask(self.app)
        self.assertEqual((1, "se-memory-unconfirmed", "se-memory-unconfirmed"),
                         (code, out["code"], out["other"]["code"]))

    def test_one_folder_answers_with_the_same_fields_as_before(self):
        self.memory(claude_project_name(self.app), "a.md", sessions=[self.app])
        self.assertEqual(["ok", "directory", "of", "confirmed", "ownSessions", "foreignSessions",
                          "memories", "files"], list(self.ask(self.app)[1]))

    def test_a_worktree_beside_the_checkout_reads_the_memory_of_the_main_one(self):
        inner = self.worktree(self.above / "wt_1")
        where = self.memory(claude_project_name(self.repo), "a.md", sessions=[self.repo, inner])
        code, out = self.ask(inner)
        self.assertEqual((0, where), (code, out["directory"]))

    def test_the_proven_folder_wins_over_a_nearer_one_of_another_project(self):
        sub = self.app / "api"
        sub.mkdir()
        sibling = self.above / "meu_app-api"
        sibling.mkdir()
        self.assertEqual(claude_project_name(sub), claude_project_name(sibling))
        self.memory(claude_project_name(sub), "b.md", sessions=[sibling])
        where = self.memory(claude_project_name(self.app), "a.md", sessions=[self.app])
        self.assertEqual((0, where), (self.ask(sub)[0], self.ask(sub)[1]["directory"]))

    def test_an_empty_folder_is_reported_with_no_memory(self):
        self.memory(claude_project_name(self.app))
        code, out = self.ask(self.app)
        self.assertEqual((0, 0, []), (code, out["memories"], out["files"]))

    def test_reading_changes_nothing(self):
        self.memory(claude_project_name(self.app), "a.md", sessions=[self.app])
        before = sorted((str(p), p.stat().st_mtime_ns) for p in self.projects.rglob("*"))
        self.ask(self.app)
        self.assertEqual(before, sorted((str(p), p.stat().st_mtime_ns) for p in self.projects.rglob("*")))


class OneRule(unittest.TestCase):
    def test_no_shipped_text_spells_the_project_folder_by_hand(self):
        shipped = pathlib.Path(__file__).resolve().parents[1]
        copies = re.compile(r"projects/<(?:encoded-)?(?:cwd|target)>/memory|chr\(92\) ?\+ ?\"/:\.\"|projects/<target>")
        for top in ("skills", "references", "agents"):
            for path in (shipped / top).rglob("*.md"):
                with self.subTest(path.name):
                    self.assertIsNone(copies.search(path.read_text(encoding="utf-8")))

    def test_the_flow_deletes_nothing_from_an_unproven_folder_without_a_person(self):
        flow = (pathlib.Path(__file__).resolve().parents[1]
                / "skills/quenching-knowledge/references/import-memory.md").read_text(encoding="utf-8")
        self.assertIn('components_read(verb="session_memory")', flow)
        self.assertIn("se-memory-unconfirmed", flow.split("## Invariants")[1])
        self.assertIn("other.directory", flow)


if __name__ == "__main__":
    unittest.main()
