"""The command blocks of the git flows, run as written (spec 2540).

Each test reads the fenced commands from the flow's own text, fills the `<placeholders>` and runs
them in a throwaway repository, with an editor that always fails and no terminal."""
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLOWS = ROOT / "skills" / "quenching-git" / "references"
MERGE = ROOT / "references" / "git" / "merge.md"
CQ = ROOT / "assets" / "bin" / "cq"
AUTHOR = "Ana <ana@example.test>"


def recipe(path, heading, **values):
    """Every command of the bash blocks under `heading`, with each `<placeholder>` filled."""
    text = path.read_text(encoding="utf-8")
    section = re.split(r"^#{2,3} ", text.split(heading, 1)[1], maxsplit=1, flags=re.M)[0]
    lines = [line.split("  #")[0].strip()
             for block in re.findall(r"^```bash\n(.*?)^```", section, flags=re.M | re.S)
             for line in block.splitlines()]
    out = []
    for line in filter(None, lines):
        for name, value in values.items():
            line = line.replace(f"<{name}>", value)
        out.append(line)
    return out


class Recipe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.root = os.path.join(self.tmp, "repo")
        self.env = {**os.environ, "GIT_EDITOR": "false", "LC_ALL": "C"}
        subprocess.run(["git", "init", "-q", "--initial-branch=main", self.root], check=True,
                       timeout=30)
        for key, value in (("user.name", "Fixture"), ("user.email", "fixture@example.test"),
                           ("commit.gpgsign", "false")):
            self.git("config", key, value)
        self.write("f", "base\n")
        self.write("old", "one\ntwo\nthree\n")
        self.write("gone", "gone\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "Base")

    def run_(self, argv, cwd=None):
        return subprocess.run(argv, cwd=cwd or self.root, capture_output=True, text=True,
                              encoding="utf-8", env=self.env, stdin=subprocess.DEVNULL, timeout=60)

    def git(self, *args, cwd=None):
        got = self.run_(["git", *args], cwd)
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        return got.stdout.strip()

    def line(self, command, cwd=None):
        return self.run_(shlex.split(command), cwd)

    def write(self, name, body, cwd=None):
        with open(os.path.join(cwd or self.root, name), "w", encoding="utf-8") as fh:
            fh.write(body)

    def commit(self, name, body, subject, *extra):
        self.write(name, body)
        self.git("add", name)
        self.git("commit", "-q", "-m", subject, *extra)

    def paths(self, rev="HEAD"):
        return sorted(self.git("show", "--no-renames", "--name-only", "--format=", rev).split())


class MergeByRebase(Recipe):
    def setUp(self):
        super().setUp()
        self.git("switch", "-q", "-c", "work")
        self.commit("w", "w\n", "1.1 W")
        self.git("switch", "-q", "main")
        self.commit("other", "other\n", "Another spec")

    def merge(self, worktree):
        commands = recipe(MERGE, "### Rebase runs where the branch is\n",
                          **{"the base's checkout": self.root, "branch": "work", "base": "main",
                             "the branch's worktree": worktree})
        self.assertEqual(3, len(commands), commands)
        return commands

    def proof(self):
        commands = [c for c in recipe(MERGE, "## Merge strategies\n", branch="work", base="main")
                    if c.startswith("git branch --merged")]
        self.assertEqual(1, len(commands))
        got = self.line(commands[0])
        self.assertEqual(0, got.returncode, got.stderr)
        return got.stdout.strip(" *+\n")

    def assert_landed(self):
        self.assertEqual("work", self.proof())
        self.assertEqual("main", self.git("branch", "--show-current"))
        self.assertEqual(["1.1 W", "Another spec", "Base"],
                         self.git("log", "--format=%s", "main").splitlines())

    def test_with_a_worktree_the_base_moves_and_its_checkout_stays_on_the_base(self):
        slot = os.path.join(self.tmp, "slot")
        self.git("worktree", "add", "-q", slot, "work")
        _cut, rebase, forward = self.merge(slot)
        self.assertEqual("", self.proof())
        for command in (rebase, forward):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assert_landed()

    def test_without_a_worktree_a_temporary_one_carries_the_rebase(self):
        self.write("f", "uncommitted\n")
        for command in self.merge(self.root + "-rebase"):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assert_landed()
        self.git("worktree", "remove", self.root + "-rebase")
        self.assertEqual("M f", self.git("status", "--short"))

    def test_the_flow_records_only_after_the_proof(self):
        flow = (FLOWS / "merge.md").read_text(encoding="utf-8")
        self.assertLess(flow.index("git branch --merged <base> --list <branch>"),
                        flow.index('name="merge"'))


class CommitIncremental(Recipe):
    def group(self, subject, *paths, add=None):
        """The two writing commands of step 4 over one group; `add=()` is a group of deletions."""
        commands = recipe(FLOWS / "commit-incremental.md", "### 4. Confirm",
                          **{"resolved subject": subject})
        for command, listed in zip(commands[:2], (paths if add is None else add, paths)):
            command = command.replace("<path-1> <path-2>", shlex.join(listed))
            if listed:
                got = self.line(command)
                self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        self.assertEqual(subject, self.git("log", "-1", "--format=%s"))
        self.assertEqual(sorted(paths), self.paths())

    def test_each_group_takes_only_its_paths_from_a_full_index(self):
        self.write("f", "changed\n")
        self.write("new", "new\n")
        self.git("mv", "old", "renamed")
        self.git("rm", "-q", "gone")
        self.git("add", ".")
        self.group("New file", "new")
        self.group("Rename", "old", "renamed", add=("renamed",))
        self.group("Deletion", "gone", add=())
        self.assertEqual("M  f", self.git("status", "--short"))
        self.group("Edit", "f")
        self.assertEqual("", self.git("status", "--short"))

    def test_an_unstaged_rename_and_deletion_are_added_by_path(self):
        os.rename(os.path.join(self.root, "old"), os.path.join(self.root, "renamed"))
        os.remove(os.path.join(self.root, "gone"))
        self.group("Rename", "old", "renamed")
        self.group("Deletion", "gone")
        self.assertEqual("", self.git("status", "--short"))


class RevertOfAnArchivedSpec(Recipe):
    def cq(self, *args, stdin=None):
        got = subprocess.run([sys.executable, str(CQ), "specs", *args], cwd=self.root,
                             capture_output=True, text=True, encoding="utf-8", env=self.env,
                             input=stdin or "", timeout=60)
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        return got.stdout

    def test_the_reopened_task_is_back_in_the_queue(self):
        origin = os.path.join(self.tmp, "origin.git")
        self.git("init", "-q", "--bare", origin)
        self.git("remote", "add", "origin", origin)
        os.mkdir(os.path.join(self.root, ".agents"))
        self.commit(".agents/quenching.json", '{"backend": "git"}', "Config")
        self.commit("work", "work\n", "plan/1-x: 1.1 A")
        self.git("push", "-q", "origin", "main")
        self.cq("new", "x", "--title", "X")
        for heading, body in (("Problem", "p"), ("Outcome", "o"), ("Tasks", "- [ ] 1.1 A")):
            self.cq("section", "1", heading, "--write", stdin=body + "\n")
        self.cq("task", "1", "--check", "1.1", "--subject", "plan/1-x: 1.1 A")
        self.cq("promote", "1", "--to", "archive", "--outcome", "done")
        flow = (FLOWS / "revert.md").read_text(encoding="utf-8")
        revert = re.search(r"`(git revert <target>[^`]*)`", flow)[1]
        got = self.line(revert.replace("<target>", "HEAD"))
        self.assertEqual(0, got.returncode, got.stderr)
        writes = re.findall(r'^specs_write\(verb="(\w+)", (.*)\)$', flow, flags=re.M)
        for verb, fields in writes:
            if verb == "task":
                self.assertIn('action="uncheck"', fields)
                self.cq("task", "1", "--uncheck", "1.1", "--reason", "reverted by HEAD")
            else:
                self.cq(verb, "1", "--to", re.search(r'to="(\w+)"', fields)[1])
        status = json.loads(self.cq("status", "1", "--json"))
        self.assertEqual(("plans", 0), (status["phase"], status["tasks"]["checked"]))
        self.assertIn("1", [str(s["id"]) for s in json.loads(
            self.cq("list", "--json", "--phase", "plans"))["specs"]])

    def test_the_revert_runs_without_an_editor(self):
        flow = (FLOWS / "revert.md").read_text(encoding="utf-8")
        for command in re.findall(r"`(git revert [^`]*<target>[^`]*)`", flow):
            self.assertIn("--no-edit", command)


if __name__ == "__main__":
    unittest.main()
