"""Every `cq` read that hands a git path to its caller hands the path as it is on disk: accents,
spaces, quotes, tabs, line breaks and renames, against a throwaway repository."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
ODD = ["decisão.md", "com espaço.md", 'diz "oi".md', '"todo entre aspas"', "tab\taqui.md",
       "quebra\nde linha.md", "retorno\rde carro.md", "\ninicio.md", " ", "fim ", "barra\\n.md",
       "seta -> dupla.md", "separador unicode.md", "plain.md"]
# Two names that differ only in bytes no UTF-8 text can carry, and the name that spells one of them.
BYTES = {b"caf\xe9.md": '"caf\\351.md"', b"caf\xe8.md": '"caf\\350.md"',
         b'"caf\\351.md"': '"\\"caf\\\\351.md\\""'}


@unittest.skipUnless(sys.platform.startswith("linux"), "only Linux stores every one of these names")
class PathCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        self.write("a.txt", "a fixed content, long enough for a rename to be seen\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def git(self, *argv, cwd=None):
        subprocess.run(["git", *argv], cwd=cwd or self.repo, check=True, capture_output=True)

    def write(self, name, text="x\n", root=None):
        path = os.path.join(os.fsencode(root or self.repo), os.fsencode(name))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(text.encode())

    def cq(self, *argv, cwd=None):
        proc = subprocess.run([sys.executable, CQ, *argv, "--json"], cwd=cwd or self.repo,
                              capture_output=True)
        return json.loads(proc.stdout.decode("utf-8"))


class StateAuditAndHistory(PathCase):
    def test_untracked_and_staged_names_arrive_whole(self):
        for name in ODD:
            self.write(name)
        state = self.cq("git", "state")
        self.assertEqual(sorted(state["status"]), sorted(f"?? {n}" for n in ODD))
        self.git("add", "-A")
        state = self.cq("git", "state")
        self.assertEqual(sorted(state["staged"]), sorted(ODD))
        self.assertEqual(sorted(state["status"]), sorted(f"A  {n}" for n in ODD))
        self.assertTrue(state["complete"])

    def test_history_name_only_arrives_whole_one_line_per_path(self):
        for name in ODD:
            self.write(name)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "odd")
        for revs in (("diff", "HEAD~1", "HEAD"), ("log", "HEAD~1..HEAD")):
            got = self.cq("git", "history", *revs, "--name-only")
            self.assertEqual(got["paths"], sorted(ODD), revs)
            self.assertEqual(len(got["output"].splitlines()), len(ODD), revs)
            self.assertIn("decisão.md\n", got["output"])
            self.assertIn('"quebra\\nde linha.md"\n', got["output"])

    def test_names_that_are_not_utf8_stay_apart_in_git_quoted_form(self):
        for name in BYTES:
            self.write(name)
        self.assertEqual(sorted(self.cq("git", "state")["status"]),
                         sorted(f"?? {text}" for text in BYTES.values()))
        self.git("add", "-A")
        self.assertEqual(sorted(self.cq("git", "state")["staged"]), sorted(BYTES.values()))
        self.git("commit", "-q", "-m", "bytes")
        got = self.cq("git", "history", "diff", "HEAD~1", "HEAD", "--name-only")
        self.assertEqual(got["paths"], sorted(BYTES.values()))

    def test_a_rename_keeps_both_sides_in_order(self):
        self.git("mv", "a.txt", "decisão nova.md")
        self.write("b.txt")
        state = self.cq("git", "state")
        self.assertEqual(state["status"], ["R  a.txt -> decisão nova.md", "?? b.txt"])
        self.assertEqual(state["staged"], ["decisão nova.md"])

    def test_a_rename_whose_name_carries_the_arrow_splits_one_way(self):
        self.git("mv", "a.txt", "b -> c.txt")
        self.assertEqual(self.cq("git", "state")["status"], ['R  a.txt -> "b -> c.txt"'])

    def test_a_rename_seen_only_in_the_working_tree_is_one_entry(self):
        os.rename(os.path.join(self.repo, "a.txt"), os.path.join(self.repo, "é.txt"))
        self.git("add", "-N", "é.txt")
        self.assertEqual(self.cq("git", "state")["status"], [" R a.txt -> é.txt"])

    def test_audit_status_arrives_whole(self):
        tree = os.path.join(self.tmp, "wt")
        self.git("worktree", "add", "-q", "-b", "spec/1", tree)
        for name in ODD:
            self.write(name, root=tree)
        got = self.cq("git", "audit", "--worktree", tree, "--base", "main", "--branch", "spec/1")
        self.assertEqual(sorted(got["status"]), sorted(f"?? {n}" for n in ODD))

    def test_plain_ascii_output_is_what_git_prints(self):
        self.git("mv", "a.txt", "moved.txt")
        self.write("new.txt")
        self.write("dir/inner.txt")
        plain = subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, check=True,
                               capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(self.cq("git", "state")["status"], plain)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.write("new.txt", "y\n")
        self.git("commit", "-q", "-a", "-m", "two")
        for argv, revs in ((["diff"], ["HEAD~2", "HEAD"]), (["log", "--format="], ["HEAD~2..HEAD"])):
            plain = subprocess.run(["git", *argv, "--name-only", *revs], cwd=self.repo, check=True,
                                   capture_output=True, text=True).stdout
            got = self.cq("git", "history", argv[0], *revs, "--name-only")
            self.assertEqual(got["output"], plain)
            self.assertEqual(got["paths"], sorted(set(plain.splitlines())))


class OtherReads(PathCase):
    def test_ignored_entries_arrive_unquoted_and_a_shared_link_is_still_a_link(self):
        from quenching.git.ignored import ignored_entries
        self.write(".gitignore", "*.local\npasta é/\nligação\n")
        names = [f"{n}.local" for n in ODD]
        for name in names:
            self.write(name)
        self.write("pasta é/nota.txt")
        self.write(b"caf\xe9.local")
        os.symlink(self.tmp, os.path.join(self.repo, "ligação"))
        self.assertEqual(sorted(ignored_entries(self.repo)),
                         sorted([*names, "pasta é/", '"caf\\351.local"']))

    def test_an_ignored_folder_with_an_accent_is_classified_like_an_ascii_one(self):
        from quenching.git.ignored import classify, declared_regenerable, ignored_entries
        self.write(".gitignore", "saída/\nout/\n*.x\n")
        for folder in ("saída", "out"):
            self.write(f"{folder}/node_modules/dep.js")
            self.write(f"{folder}/trabalho.txt")
            self.write(f"{folder}/node_modules\\meu.txt")     # one file, not a cache folder
        self.write("node_modules\\meu.x")
        got = classify(self.repo, ignored_entries(self.repo), declared_regenerable({}))
        self.assertEqual(sorted(got[0]), ["out/node_modules/dep.js", "saída/node_modules/dep.js"])
        self.assertEqual(sorted(got[1]), sorted(
            ["node_modules\\meu.x", "out/node_modules\\meu.txt", "out/trabalho.txt",
             "saída/node_modules\\meu.txt", "saída/trabalho.txt"]))

    def test_retire_names_the_dirty_paths_it_kept(self):
        remote = os.path.join(self.tmp, "origin.git")
        self.git("init", "-q", "--bare", "-b", "main", remote, cwd=self.tmp)
        self.git("remote", "add", "origin", remote)
        self.git("push", "-q", "origin", "main")
        tree = os.path.join(self.tmp, "wt")
        self.git("worktree", "add", "-q", "-b", "plan/1-x", tree)
        for name in ODD:
            self.write(name, root=tree)
        self.git("mv", "a.txt", "nova é.txt", cwd=tree)
        got = self.cq("git", "worktree", "retire", "--path", tree, "--branch", "plan/1-x",
                      "--base", "main")
        self.assertEqual(sorted(got["dirty"]), sorted([*ODD, "a.txt -> nova é.txt"]))
        self.assertTrue(os.path.isdir(tree))

    def test_the_handoff_lists_every_dirty_path_and_keeps_the_ahead_count(self):
        from quenching.specs.commands.handoff import inflight
        for name in ODD:
            self.write(name)
        self.git("mv", "a.txt", "nova é.txt")
        got = inflight(self.repo)
        self.assertEqual(sorted(got["dirty"]),
                         sorted([*(f"?? {n}" for n in ODD), "R  a.txt -> nova é.txt"]))
        self.assertEqual(got["ahead"], 1)

    def test_a_refused_release_restores_and_removes_exactly_what_it_wrote(self):
        from quenching.specs.release import dirty_paths, rollback_release
        self.write("decisão.md", "antes\n")
        self.write(".gitignore", "dupla.md\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.write("decisão.md", "depois\n")
        self.write("dupla.md", "ignored work the old arrow split would have removed\n")
        for name in ODD[1:]:
            self.write(name)
        self.assertEqual(sorted(dirty_paths(self.repo)), sorted(ODD))
        self.assertEqual(rollback_release(self.repo, None), [])
        self.assertEqual(dirty_paths(self.repo), [])
        self.assertEqual(pathlib.Path(self.repo, "decisão.md").read_text(encoding="utf-8"), "antes\n")
        self.assertTrue(os.path.exists(os.path.join(self.repo, "dupla.md")))


if __name__ == "__main__":
    unittest.main()
