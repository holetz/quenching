"""A clone that used Postgres opens the `quenching` branch only when its file says `git` (spec 3408)."""
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _mark_repo import GIT, POSTGRES, SILENT, MarkRepo

from quenching.common import store_mark
from quenching.common.config import find_repo_root, load_config
from quenching.specs.backends import open_backend


class TheMark(MarkRepo):
    def test_a_clone_that_used_postgres_is_noted_once_and_git_sees_nothing(self):
        self.used_postgres()
        self.assertEqual([""], self.marks())
        self.assertEqual("?? .agents/", self.git("status", "--porcelain"))

    def test_a_repository_on_git_has_no_mark(self):
        for text in (GIT, *SILENT.values()):
            self.write(text)
            load_config(self.root)
            self.cq("specs", "list")
            self.assertEqual([], self.marks())
        self.assertFalse((self.repo / ".git" / "quenching-postgres").exists())

    def test_a_note_that_cannot_be_written_stops_nothing(self):
        self.write(POSTGRES)
        with mock.patch.object(os, "makedirs", side_effect=PermissionError("read-only")):
            self.uses(self.root)
        self.assertEqual([], self.marks())

    def test_a_process_follows_a_mark_another_one_took_away(self):
        self.used_postgres()
        store_mark.forget(self.root)
        self.uses(self.root)
        self.assertEqual([""], self.marks())


class TheRule(MarkRepo):
    def test_a_lost_file_is_refused_and_says_the_two_ways_out(self):
        self.used_postgres().unlink()
        message = self.refused_everywhere()["message"]
        self.assertIn(".agents/quenching.json is not there", message)
        self.assertIn("bring back the .agents/quenching.json that names `postgres`", message)
        self.assertIn('write `"backend": "git"`', message)
        self.assertNotIn(str(self.top), message)

    def test_a_file_that_says_nothing_of_the_store_is_refused(self):
        self.used_postgres()
        for name, text in SILENT.items():
            with self.subTest(name):
                self.write(text)
                self.refused_everywhere()

    def test_the_same_files_open_git_where_nobody_used_postgres(self):
        for name, text in {"git": GIT, **SILENT}.items():
            with self.subTest(name):
                self.write(text)
                self.assertEqual((0, None), self.said("specs", "list"))

    def test_a_legacy_file_over_the_one_that_names_postgres_is_refused(self):
        self.used_postgres()
        self.write('{"shared": {}}', home=".claude")
        self.assertIn("remove .claude/quenching.json if .agents/quenching.json names `postgres`",
                      self.refused_everywhere()["message"])

    def test_git_in_the_file_opens_the_branch_and_takes_the_mark_away(self):
        for home in (".agents", ".claude"):
            self.used_postgres().unlink()
            path = self.write(GIT, home=home)
            self.assertEqual((0, None), self.said("specs", "new", "One"))
            self.assertEqual([], self.marks())
            path.unlink()
            self.assertEqual((0, None), self.said("specs", "list"))     # nothing remembers it any more

    def test_a_store_held_open_is_not_asked_again(self):
        self.write(GIT)
        store = open_backend(self.root)[0]
        store_mark.note(self.root)
        self.file.unlink()
        self.assertIs(store, open_backend(self.root)[0])

    def test_a_file_lost_from_head_names_git_as_the_other_way_out(self):
        self.used_postgres()
        self.commit("Declare the store")
        self.file.unlink()
        _, answer = self.cq("specs", "list")
        self.assertEqual("sp-store-config-lost", answer["code"])
        self.assertIn('write `"backend": "git"`', answer["message"])
        self.assertNotIn("commit the deletion", answer["message"])
        self.commit("Drop it")
        self.refused_everywhere()


class TheName(MarkRepo):
    def test_a_folder_too_deep_to_name_a_file_is_marked_too(self):
        part = self.repo.joinpath(*["pasta-com-acentuação-" * 2] * 6)
        self.used_postgres(part).unlink()
        self.assertEqual([part.relative_to(self.repo).as_posix()], self.marks())
        self.refused_everywhere(cwd=part)

    def test_the_file_of_a_part_is_named_from_the_top(self):
        part = self.repo / "part"
        self.used_postgres(part).unlink()
        message = self.refused_everywhere(cwd=part)["message"]
        self.assertIn("part/.agents/quenching.json is not there", message)
        self.assertIn("bring back the part/.agents/quenching.json that names `postgres`", message)
        self.write('{"shared": {}}', part, home=".claude")
        self.write(POSTGRES, part)
        self.assertIn("remove part/.claude/quenching.json if part/.agents/quenching.json names `postgres`",
                      self.refused_everywhere(cwd=part)["message"])

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "permissions are not asked")
    def test_a_folder_of_marks_that_cannot_be_read_refuses_and_git_in_the_file_opens(self):
        self.used_postgres().unlink()
        marks = self.repo / ".git" / "quenching-postgres"
        self.addCleanup(marks.chmod, 0o755)
        for mode in (0o000, 0o600):
            marks.chmod(mode)
            message = self.refused_everywhere()["message"]
            self.assertIn("`quenching-postgres` of the git directory", message)
        self.write(GIT)
        self.assertEqual((0, None), self.said("specs", "list"))


class WhereItCounts(MarkRepo):
    def test_every_worktree_shares_it(self):
        for name in ("beside", "repo/.worktrees/inside"):
            self.git("worktree", "add", "-q", "--detach", str(self.top / name))
        self.used_postgres().unlink()
        for name in ("beside", "repo/.worktrees/inside"):
            with self.subTest(name):
                self.refused_everywhere(cwd=self.top / name)

    def test_a_worktree_with_no_file_of_its_own_is_refused_when_the_main_one_loses_it(self):
        inside = self.repo / ".worktrees" / "inside"
        self.git("worktree", "add", "-q", "--detach", str(inside))
        self.used_postgres(at=inside).unlink()
        self.assertEqual([""], self.marks())
        self.refused_everywhere(cwd=inside)

    def test_a_worktree_inside_a_part_does_not_mark_the_whole(self):
        inside = self.repo / "part" / "trees" / "inside"
        self.git("worktree", "add", "-q", "--detach", str(inside))
        self.used_postgres(self.repo / "part", at=inside)
        self.assertEqual(["part"], self.marks())

    def test_a_submodule_where_a_command_ran_remembers_too(self):
        source, origin = self.make("lib")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(origin), "lib")
        self.commit("Add lib")
        lib = self.repo / "lib"
        self.person(lib)
        self.used_postgres(at=lib).unlink()
        self.refused_everywhere(cwd=lib, repos=(lib, origin))
        self.write(GIT)
        self.assertEqual((0, None), self.said("specs", "list", cwd=lib))
        self.file.unlink()
        self.assertEqual((0, None), self.said("specs", "list", cwd=lib))

    def test_a_part_of_a_monorepo_that_lost_its_file_goes_on_governing(self):
        part, deep = self.repo / "part", self.repo / "part" / "deep"
        deep.mkdir(parents=True)
        self.used_postgres(part).unlink()
        self.assertEqual(["part"], self.marks())
        for above in (None, "{}"):
            if above:
                self.write(above)
            for cwd in (part, deep):
                self.assertEqual(str(part), find_repo_root(str(cwd)))
                self.refused_everywhere(cwd=cwd)
        self.assertEqual((0, None), self.said("specs", "list"))         # the whole never used it

    def test_a_part_under_a_file_that_says_git_follows_that_file(self):
        part = self.repo / "part"
        part.mkdir()
        self.used_postgres(part).unlink()
        self.write(GIT)
        self.assertEqual((0, None), self.said("specs", "list", cwd=part))
        self.assertEqual(["part"], self.marks())

    def test_a_part_on_git_is_not_taken_for_the_whole(self):
        part = self.repo / "part"
        self.used_postgres()
        for text in (GIT, '{"shared": {}}'):
            self.write(text, part, home=".claude")
            self.assertEqual((0, None), self.said("specs", "list", cwd=part))
        self.assertEqual([""], self.marks())


if __name__ == "__main__":
    unittest.main()
