"""The command blocks of the git flows, run as written (spec 2540).

Each test reads the fenced commands from the flow's own text, fills the `<placeholders>` and runs
them in a throwaway repository, with an editor that always fails and no terminal. The shell guard,
with `shared.git.worktreeGuard` on, reads each command first, as the harness does."""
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
from _hook_rules import install

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLOWS = ROOT / "skills" / "quenching-git" / "references"
MERGE = ROOT / "references" / "git" / "merge.md"
CQ = ROOT / "assets" / "bin" / "cq"
GUARD = ROOT / "assets" / "hooks" / "guard-shell.py"
AUTHOR = "Ana <ana@example.test>"


def section_of(path, heading):
    text = path.read_text(encoding="utf-8")
    return re.split(r"^#{2,3} ", text.split(heading, 1)[1], maxsplit=1, flags=re.M)[0]


def verb(path, heading, name, **values):
    """The `cq git` command of the one `git_write(verb="<name>", …)` call under `heading`."""
    calls = re.findall(rf'^git_write\(verb="{name}", (.*)\)$', section_of(path, heading), flags=re.M)
    assert len(calls) == 1, calls
    words = [str(CQ), "git", *name.split("_")]
    for key, value in re.findall(r"(\w+)=<([^>]+)>", calls[0]):
        words += [f"--{key}", values[value]]
    return shlex.join([sys.executable, *words, "--json"])


def recipe(path, heading, **values):
    """Every command of the bash blocks under `heading`, with each `<placeholder>` filled."""
    section = section_of(path, heading)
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
        install(self.root, git={"worktreeGuard": True})
        self.git("add", ".")
        self.git("commit", "-q", "-m", "Base")

    def run_(self, argv, cwd=None):
        return subprocess.run(argv, cwd=cwd or self.root, capture_output=True, text=True,
                              encoding="utf-8", env=self.env, stdin=subprocess.DEVNULL, timeout=60)

    def git(self, *args, cwd=None):
        got = self.run_(["git", *args], cwd)
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        return got.stdout.strip()

    def guard(self, command, cwd=None):
        """The decision of the real hook body on `command`: "deny", or None."""
        got = subprocess.run([sys.executable, "-I", str(GUARD)], capture_output=True, text=True,
                             encoding="utf-8", timeout=60, input=json.dumps(
                                 {"tool_name": "Bash", "tool_input": {"command": command},
                                  "cwd": cwd or self.root}))
        self.assertEqual(0, got.returncode, got.stderr)
        return json.loads(got.stdout).get("hookSpecificOutput", {}).get("permissionDecision")

    def line(self, command, cwd=None):
        self.assertIsNone(self.guard(command, cwd), command)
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

    HEADING = "### Rebase runs where the branch is\n"

    def merge(self, worktree):
        commands = recipe(MERGE, self.HEADING,
                          **{"the base's checkout": self.root, "branch": "work", "base": "main",
                             "the branch's worktree": worktree})
        self.assertEqual(2, len(commands), commands)
        return commands

    def acquire(self):
        return self.line(verb(MERGE, self.HEADING, "worktree_acquire", branch="work", base="main",
                              session="ses"))

    def release(self, slot):
        return self.line(verb(FLOWS / "merge.md", "### 5. Remove the worktree", "worktree_release",
                              **{"the slot path": slot, "the merged branch": "work"}))

    def slots(self):
        """`{path: lock line}` of every worktree but the base's checkout."""
        out = {}
        for block in self.git("worktree", "list", "--porcelain").split("\n\n")[1:]:
            lines = block.splitlines()
            out[lines[0].partition(" ")[2]] = next(
                (line for line in lines if line.startswith("locked")), "")
        return out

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
        self.assertEqual("", self.proof())
        for command in self.merge(slot):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assert_landed()

    def test_the_guard_of_these_tests_denies_a_worktree_outside_the_slots(self):
        self.assertEqual("deny", self.guard(f"git worktree add {self.root}-rebase work"))

    def test_without_a_worktree_a_slot_carries_the_rebase_and_is_given_back(self):
        self.write("f", "uncommitted\n")
        got = self.acquire()
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        slot = json.loads(got.stdout)["path"]
        for command in self.merge(slot):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assert_landed()
        self.assertRegex(self.slots()[slot], r'^locked "?quenching: work ')
        got = self.release(slot)
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        self.assertEqual("locked quenching: available", self.slots()[slot])
        self.assertEqual("M f", self.git("status", "--short"))

    def test_a_conflict_in_the_slot_is_resolved_there_and_the_rerun_reuses_it(self):
        self.commit("w", "theirs\n", "Conflicting")
        slot = json.loads(self.acquire().stdout)["path"]
        rebase, forward = self.merge(slot)
        self.assertEqual(1, self.line(rebase).returncode)
        self.assertEqual("", self.proof())
        # A rerun before the conflict is resolved is refused, and the open rebase survives it.
        self.assertNotEqual(0, self.acquire().returncode)
        self.assertIn("rebase in progress", self.git("status", cwd=slot))
        self.write("w", "both\n", cwd=slot)
        self.git("add", "w", cwd=slot)
        for command in recipe(FLOWS / "conflict-resolve.md", "### 5. Conclude"):
            if "REBASE_HEAD" in command or "rebase" in command:
                got = self.line(command, cwd=slot)
                self.assertEqual(0, got.returncode, got.stderr)
        held = [path for path in self.slots()
                if self.git("branch", "--show-current", cwd=path) == "work"]
        self.assertEqual([slot], held)
        for command in (rebase, forward):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assertEqual("work", self.proof())
        self.assertEqual(0, self.release(slot).returncode)
        self.assertEqual("locked quenching: available", self.slots()[slot])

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

    def untrack(self, ignored):
        """Untrack `local.cfg` beside a staged edit, and run the flow over the two groups."""
        self.commit("local.cfg", "local\n", "Track the local file")
        self.git("rm", "-q", "--cached", "local.cfg")
        self.write("f", "changed\n")
        self.git("add", "f")
        if ignored:
            self.write(".gitignore", "local.cfg\n")
        listed = recipe(FLOWS / "commit-incremental.md", "### 1. Snapshot",
                        **{"staged deletions": "local.cfg"})[-1]
        self.assertEqual("local.cfg", self.line(listed).stdout.strip())
        self.group("Edit", "f")
        add, index, commit = recipe(
            FLOWS / "commit-incremental.md", "### 4. Confirm",
            **{"resolved subject": "Untrack", "other paths of the group": ".gitignore"})[3:]
        if ignored:
            self.assertEqual(0, self.line(add).returncode)
        paths = [".gitignore", "local.cfg"] if ignored else ["local.cfg"]
        self.assertEqual(paths, self.line(index).stdout.split())
        got = self.line(commit)
        self.assertEqual(0, got.returncode, got.stderr)
        self.assertEqual(paths, self.paths())
        self.assertEqual("", self.git("ls-files", "local.cfg"))
        with open(os.path.join(self.root, "local.cfg"), encoding="utf-8") as fh:
            self.assertEqual("local\n", fh.read())
        self.assertEqual("" if ignored else "?? local.cfg", self.git("status", "--short"))

    def test_an_untracked_file_now_ignored_is_committed_as_untracked(self):
        self.untrack(ignored=True)

    def test_an_untracked_file_with_no_ignore_rule_is_committed_as_untracked(self):
        self.untrack(ignored=False)

    def test_a_staged_deletion_with_no_file_is_not_an_untrack(self):
        self.git("rm", "-q", "gone")
        listed = recipe(FLOWS / "commit-incremental.md", "### 1. Snapshot",
                        **{"staged deletions": "gone"})[-1]
        self.assertEqual("", self.line(listed).stdout)

    def test_an_operation_in_progress_ends_with_the_step_the_refusal_names(self):
        rows = dict(re.findall(r"^\| ([^|]+) \| (.*) \|$", section_of(
            FLOWS / "commit-incremental.md", "### 1. Snapshot"), flags=re.M))
        steps = {name.split(",")[0]: re.findall(r"`(git [^`]+)`", step)[-1]
                 for name, step in rows.items() if "`git " in step}
        self.git("switch", "-q", "-c", "work")
        self.commit("f", "w\n", "1.1 W")
        self.git("switch", "-q", "main")
        self.commit("f", "theirs\n", "Another spec")
        self.env["GIT_EDITOR"] = "true"
        # The exit code of a commit by path while each operation is open, as the text states it.
        for operation, start, code in (("merge", ["merge", "work"], 128),
                                       ("cherry-pick", ["cherry-pick", "work"], 128),
                                       ("rebase", ["rebase", "main", "work"], 0)):
            with self.subTest(operation=operation):
                tip = self.git("rev-parse", "main")
                self.assertEqual(1, self.run_(["git", *start]).returncode)
                self.write("f", f"{operation}\n")
                self.git("add", "f")
                self.write("gone", f"{operation}\n")
                self.assertEqual(code, self.run_(
                    ["git", "commit", "-m", "Part", "--", "gone"]).returncode)
                got = self.line(steps[operation])
                self.assertEqual(0, got.returncode, got.stdout + got.stderr)
                self.assertNotIn("in progress", self.git("status"))
                self.assertNotIn("still merging", self.git("status"))
                self.git("switch", "-q", "--discard-changes", "main")
                self.git("reset", "-q", "--hard", tip)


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


class ConflictResolve(Recipe):
    def conclude(self, operation):
        commands = recipe(FLOWS / "conflict-resolve.md", "### 5. Conclude")
        rebase = [c for c in commands if "REBASE_HEAD" in c or "rebase" in c]
        return rebase if operation == "rebase" else [c for c in commands if c not in rebase]

    def resolve(self, body):
        """Resolve `f` and run the rebase's commands; the exit code of each."""
        self.write("f", body)
        self.git("add", "f")
        return [self.line(command).returncode for command in self.conclude("rebase")]

    def rebase(self, *bodies):
        self.git("switch", "-q", "-c", "work")
        for n, body in enumerate(bodies, 1):
            self.commit("f", body, f"1.{n} W", "--author", AUTHOR)
        self.git("switch", "-q", "main")
        self.commit("f", "theirs\n", "Another spec")
        self.git("switch", "-q", "work")
        self.assertEqual(1, self.run_(["git", "rebase", "main"]).returncode)

    def assert_ended(self, *commits):
        self.assertIn("On branch work", self.git("status"))
        self.assertNotIn("rebase in progress", self.git("status"))
        self.assertEqual(list(commits),
                         self.git("log", "--format=%an %s", "main..work").splitlines())

    def test_two_conflicts_in_a_row_keep_each_author(self):
        self.rebase("w1\n", "w2\n")
        self.assertEqual([0, 1], self.resolve("theirs w1\n"))
        self.assertEqual([0, 0], self.resolve("theirs w2\n"))
        self.assert_ended("Ana 1.2 W", "Ana 1.1 W")

    def test_a_commit_left_empty_is_dropped_in_the_middle_and_at_the_end(self):
        self.rebase("w1\n", "w2\n", "w3\n")
        self.assertEqual([1, 1], self.resolve("theirs\n"))
        self.assertEqual([0, 1], self.resolve("theirs w2\n"))
        self.assertEqual([1, 0], self.resolve("theirs w2\n"))
        self.assert_ended("Ana 1.2 W")

    def test_a_merge_keeps_the_prepared_subject_and_both_parents(self):
        self.git("switch", "-q", "-c", "work")
        self.commit("f", "w\n", "1.1 W")
        self.git("switch", "-q", "main")
        self.commit("f", "theirs\n", "Another spec")
        self.assertEqual(1, self.run_(["git", "merge", "work"]).returncode)
        self.write("f", "both\n")
        self.git("add", "f")
        for command in self.conclude("merge"):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assertEqual("Merge branch 'work'", self.git("log", "-1", "--format=%B"))
        self.assertEqual(2, len(self.git("log", "-1", "--format=%p").split()))


if __name__ == "__main__":
    unittest.main()
