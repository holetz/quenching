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

from test_specs_release import CmdReleaseCommit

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
        for revs in (("diff", "HEAD~1", "HEAD"), ("log", "HEAD~1..HEAD"), ("show", "HEAD")):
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


@unittest.skipUnless(sys.platform.startswith("linux"), "only Linux stores every one of these names")
class ReleaseRollbackKeepsUserFiles(CmdReleaseCommit):
    """A refused `cq specs release` never deletes a file that was there before it ran."""

    def put(self, name, text):
        with open(os.path.join(os.fsencode(self.tmp), os.fsencode(name)), "wb") as handle:
            handle.write(text.encode())

    def text(self, name):
        with open(os.path.join(os.fsencode(self.tmp), os.fsencode(name)), "rb") as handle:
            return handle.read().decode()

    def exists(self, name):
        return os.path.lexists(os.path.join(os.fsencode(self.tmp), os.fsencode(name)))

    def commit_file(self, name, text):
        self.put(name, text)
        self.git("add", "-f", name)
        self.git("commit", "-q", "-m", name)

    def failing_hook(self, body=""):
        folder = os.path.join(self.tmp, ".git", "hooks")
        os.makedirs(folder, exist_ok=True)
        self.put(".git/hooks/pre-commit", f"#!{sys.executable}\nimport os\n{body}\nraise SystemExit(1)\n")
        os.chmod(os.path.join(folder, "pre-commit"), 0o755)
        self.git("config", "core.hooksPath", folder)

    def refused(self):
        code, payload = self._release_payload()
        self.assertEqual((code, payload["code"]), (2, "sp-release-git-failed"), payload)
        return payload

    def test_the_deploy_rewrites_a_gitignore_that_hid_user_files(self):
        self.install_deploy_stub(manifest=True, body="open('.agents/.gitignore', 'w').write('')\n"
                                                     "open('gerado é.txt', 'w').write('g')\n")
        self.commit_file(".agents/.gitignore", "*.local\n")
        names = [".agents/é.local", ".agents/plain.local", ".agents/[a].local"]
        for name in names:
            self.put(name, "user")
        self.failing_hook()
        self.assertIs(self.refused()["partial"], False)
        self.assertEqual([self.text(n) for n in names], ["user"] * 3)
        self.assertFalse(self.exists("gerado é.txt"))
        self.assertEqual(self.git("status", "--porcelain"), " M CHANGELOG.md\n")

    def test_the_hook_empties_the_root_gitignore(self):
        self.commit_file(".gitignore", "user*\n")
        for name in ("user é.txt", "user.txt"):
            self.put(name, "user")
        self.failing_hook("open('.gitignore', 'w').close()")
        self.assertIs(self.refused()["partial"], False)
        self.assertEqual([self.text("user é.txt"), self.text("user.txt")], ["user"] * 2)
        self.assertEqual(self.git("status", "--porcelain"), " M CHANGELOG.md\n")

    def test_a_generated_name_that_is_not_utf8_is_not_mistaken_for_the_user_file(self):
        self.commit_file(".gitignore", '"caf*\n')
        self.put('"caf\\351.md"', "user")
        self.failing_hook("open(b'caf\\xe9.md', 'w').close()")
        self.assertIs(self.refused()["partial"], False)
        self.assertEqual(self.text('"caf\\351.md"'), "user")
        self.assertFalse(self.exists(b"caf\xe9.md"))

    def test_a_user_file_survives_an_index_the_rollback_cannot_reset(self):
        self.commit_file(".gitignore", "user*\n")
        self.put("user.txt", "user")
        self.failing_hook("open('.gitignore', 'w').close(); os.system('git add user.txt')\n"
                          "open('.git/index.lock', 'w').close()")
        self.assertIs(self.refused()["partial"], True)
        self.assertEqual(self.text("user.txt"), "user")

    def test_what_the_rollback_cannot_undo_is_reported(self):
        self.commit_file(".gitignore", "*.local\n")
        for name in ("gone é.local", "new.local", "same.local"):
            self.put(name, "user")
        self.failing_hook("os.remove('gone é.local'); open('new.local', 'w').write('other text')\n"
                          "open('made.local', 'w').close()")
        payload = self.refused()
        self.assertIs(payload["partial"], True)
        self.assertEqual(sorted(payload["rollbackFailures"]), [
            "ignored file created during the run, kept: made.local",
            "untracked file deleted during the run, not recoverable here: gone é.local",
            "untracked file rewritten during the run, not recoverable here: new.local"])
        self.assertEqual(self.text("same.local"), "user")

    def test_a_generated_name_that_reads_as_a_pattern_is_removed(self):
        self.failing_hook("open('*.txt', 'w').close(); os.mkdir('sub')\n"
                          "open('sub/.gitignore', 'w').write('x\\n'); open('sub/x', 'w').close()")
        self.assertIs(self.refused()["partial"], False)
        self.assertFalse(self.exists("*.txt") or self.exists("sub/x") or self.exists("sub/.gitignore"))

    def lose_the_rule(self, rule, body=""):
        """The deploy rewrites a committed .gitignore that held one more rule."""
        self.install_deploy_stub(manifest=True, body=f"open('.agents/.gitignore', 'w').write('')\n{body}")
        self.commit_file(".agents/.gitignore", rule)

    def refused_naming(self, paths):
        head, index = self.git("rev-parse", "HEAD"), self.git("ls-files")
        code, payload = self._release_payload()
        self.assertEqual((code, payload.get("step"), payload.get("paths"), payload.get("partial")),
                         (2, "ignored-file", paths, False), payload)
        for path in paths:
            self.assertIn(path, payload["message"])
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("ls-files"), self.git("tag")),
                         (head, index, ""))
        self.assertEqual(self.text("quenching/VERSION").strip(), "9.9.9")

    def test_a_file_that_was_ignored_never_enters_the_release_commit(self):
        self.lose_the_rule("*.local\n.env\n")
        names = [".agents/.env", ".agents/[a].local", ".agents/é.local"]
        for name in names:
            self.put(name, "secret")
        self.refused_naming(names)
        self.assertEqual([self.text(n) for n in names], ["secret"] * 3)
        self.assertEqual(self.text(".agents/.gitignore"), "*.local\n.env\n")
        self.assertEqual(self.git("status", "--porcelain"), " M CHANGELOG.md\n")
        # the way out the message names
        os.makedirs(os.path.join(self.tmp, ".git", "info"), exist_ok=True)
        self.put(".git/info/exclude", "*.local\n.env\n")
        self.assertEqual(self.release(), 0)
        self.assertFalse(set(names) & set(self.git("ls-files", "-z").split("\0")))
        self.assertEqual([self.text(n) for n in names], ["secret"] * 3)

    def test_an_ignored_cache_and_an_ignored_repository_are_refused_too(self):
        self.lose_the_rule("__pycache__/\nnested/\n")
        for folder in ("__pycache__", "nested"):
            os.mkdir(os.path.join(self.tmp, ".agents", folder))
        self.put(".agents/__pycache__/a.pyc", "cache")
        nested = os.path.join(self.tmp, ".agents", "nested")
        self.git("init", "-q", nested)
        self.git("-C", nested, "-c", "user.name=T", "-c", "user.email=t@example.com",
                 "commit", "-q", "--allow-empty", "-m", "x")
        self.git("config", "diff.ignoreSubmodules", "all")
        self.refused_naming([".agents/__pycache__/a.pyc", ".agents/nested"])
        self.assertTrue(self.exists(".agents/nested/.git") and self.exists(".agents/__pycache__/a.pyc"))

    def test_a_file_the_release_creates_still_enters_the_commit(self):
        self.lose_the_rule("*.local\n", "open('.agents/new.local', 'w').write('g')\n")
        self.put("hidden.txt", "user")
        os.makedirs(os.path.join(self.tmp, ".git", "info"), exist_ok=True)
        self.put(".git/info/exclude", "hidden.txt\n")
        self.assertEqual(self.release(), 0)
        tracked = self.git("ls-files").split("\n")
        self.assertIn(".agents/new.local", tracked)
        self.assertNotIn("hidden.txt", tracked)

    def test_a_new_changelog_enters_the_commit_unless_a_rule_hid_it(self):
        self.git("rm", "-q", "--cached", "CHANGELOG.md")
        self.git("commit", "-q", "-m", "untrack")
        self.install_deploy_stub(manifest=True, body="open('.gitignore', 'w').write('')\n")
        self.commit_file(".gitignore", "CHANGELOG.md\n")
        self.refused_naming(["CHANGELOG.md"])
        self.commit_file(".gitignore", "")
        self.assertEqual(self.release(), 0)
        self.assertIn("CHANGELOG.md", self.git("ls-files").split("\n"))

    def test_a_tree_git_cannot_read_is_refused_before_any_write(self):
        self.put(".git/index", "broken")
        code, payload = self._release_payload()
        self.assertEqual((code, payload["code"], payload["step"]),
                         (2, "sp-release-git-failed", "status"), payload)
        self.assertEqual(self.text("quenching/VERSION").strip(), "9.9.9")


# Inherited for its repository and helpers only: its own tests run in test_specs_release.py.
for _name in [n for n in dir(CmdReleaseCommit) if n.startswith("test_")]:
    setattr(ReleaseRollbackKeepsUserFiles, _name, None)
del CmdReleaseCommit


if __name__ == "__main__":
    unittest.main()
