"""The command blocks of the git flows, run as written (specs 2540 and 2544).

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
        self.commit("w", "w\n", "1.1 W", "--author", AUTHOR)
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
        # The flow that ends the rebase is the only next step the text names.
        text = section_of(MERGE, self.HEADING)
        self.assertIn("`/quenching-git conflict-resolve`", text)
        self.assertNotIn("rebase --continue", text + (FLOWS / "merge.md").read_text(encoding="utf-8"))
        self.assertEqual("", self.proof())
        # A rerun before the conflict is resolved is refused, and the open rebase survives it.
        self.assertNotEqual(0, self.acquire().returncode)
        # The declared limit: the refused run leaves one slot more, clean and unlocked.
        extra = [path for path, lock in self.slots().items() if path != slot and not lock]
        self.assertEqual(1, len(extra))
        self.assertEqual("", self.git("status", "--short", cwd=extra[0]))
        self.assertIn("rebase in progress", self.git("status", cwd=slot))
        self.write("w", "both\n", cwd=slot)
        self.git("add", "w", cwd=slot)
        for command in recipe(FLOWS / "conflict-resolve.md", "### 5. Conclude"):
            if "REBASE_HEAD" in command or "rebase" in command:
                got = self.line(command, cwd=slot)
                self.assertEqual(0, got.returncode, got.stderr)
        self.assertNotIn("rebase in progress", self.git("status", cwd=slot))
        self.assertEqual("Ana 1.1 W", self.git("log", "-1", "--format=%an %s", "work"))
        held = [path for path in self.slots()
                if self.git("branch", "--show-current", cwd=path) == "work"]
        self.assertEqual([slot], held)
        for command in (rebase, forward):
            got = self.line(command)
            self.assertEqual(0, got.returncode, got.stderr)
        self.assertEqual("work", self.proof())
        self.assertEqual(["Ana 1.1 W", "Fixture Conflicting"],
                         self.git("log", "-2", "--format=%an %s", "main").splitlines())
        self.git("switch", "-q", "-c", "next")
        self.git("switch", "-q", "main")
        taken = self.line(shlex.join([sys.executable, str(CQ), "git", "worktree", "acquire",
                                      "--branch", "next", "--base", "main", "--json"]))
        self.assertEqual(extra, [json.loads(taken.stdout)["path"]])
        self.assertEqual(0, self.release(slot).returncode)
        self.assertEqual("locked quenching: available", self.slots()[slot])

    def test_the_flow_records_only_after_the_proof(self):
        flow = (FLOWS / "merge.md").read_text(encoding="utf-8")
        self.assertLess(flow.index("git branch --merged <base> --list <branch>"),
                        flow.index('name="merge"'))


class CommitIncremental(Recipe):
    FLOW = FLOWS / "commit-incremental.md"
    OPERATION = re.compile(r"merging|rebas|cherry-pick", re.I)

    def flow(self, *groups, moved_from=()):
        """Run step 4 over `groups` of paths: the stop's `(operation, paths)`, or None at the end.

        `moved_from` are the old paths of a `git mv` whose new path is in the first group."""
        for number, paths in enumerate(groups, 1):
            commands = recipe(self.FLOW, "### 4. Confirm", **{
                "path-1> <path-2": shlex.join(paths), "resolved subject": f"Group {number}"})
            first = next(i for i, c in enumerate(commands) if c.startswith("git add"))
            if number == 1:
                before = self.state()
                out = [self.line(command) for command in commands[:first]]
                self.assertEqual([0] * first, [got.returncode for got in out])
                operation = bool(out) and bool(self.OPERATION.search(out[0].stdout))
                staged = {row.split("\t")[1] for row in out[1].stdout.splitlines()} if out else set()
                foreign = sorted(staged - set(paths) - set(moved_from))
                if operation or foreign:
                    self.assertEqual(before, self.state())
                    return operation, sorted(staged) if operation else foreign
            for command in commands[first:]:
                got = self.line(command)
                self.assertEqual(0, got.returncode, f"{command}: {got.stdout}{got.stderr}")
        return None

    def state(self):
        return self.git("rev-parse", "HEAD"), self.git("ls-files", "--stage")

    def log(self):
        return [(self.git("log", "-1", "--format=%s", rev), self.paths(rev)) for rev in
                self.git("rev-list", "--reverse", "HEAD").split()[1:]]

    def edit(self, *names):
        for name in names:
            self.write(name, f"{name} changed\n")

    def test_files_staged_for_two_groups_stop_before_the_first_add(self):
        self.edit("f", "gone")
        self.git("add", "f", "gone")
        self.assertEqual((False, ["gone"]), self.flow(["f"], ["gone"]))
        self.assertEqual([], self.log())

    def test_files_staged_only_for_the_second_group_stop_too(self):
        self.edit("f", "gone")
        self.git("add", "gone")
        self.assertEqual((False, ["gone"]), self.flow(["f"], ["gone"]))

    def test_the_way_on_the_stop_names_keeps_an_untrack_and_a_mode_bit(self):
        self.edit("f")
        self.git("rm", "-q", "--cached", "gone")
        self.git("config", "core.fileMode", "false")
        self.git("update-index", "--chmod=+x", "old")
        self.assertEqual((False, ["gone", "old"]), self.flow(["f"], ["gone", "old"]))
        self.assertIn('`/quenching-git commit "<subject>"`', section_of(self.FLOW, "### 4. Confirm"))
        got = self.line(shlex.join([sys.executable, str(CQ), "git", "commit", "--subject", "Staged",
                                    "--json"]))
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        self.assertIsNone(self.flow(["f"]))
        self.assertEqual([("Staged", ["gone", "old"]), ("Group 1", ["f"])], self.log())
        self.assertEqual("", self.git("ls-files", "gone"))
        self.assertTrue(self.git("ls-files", "--stage", "old").startswith("100755"))
        self.assertEqual("?? gone", self.git("status", "--short"))

    def test_files_staged_only_for_the_first_group_go_on(self):
        self.edit("f", "gone")
        self.git("add", "f")
        self.assertIsNone(self.flow(["f"], ["gone"]))
        self.assertEqual([("Group 1", ["f"]), ("Group 2", ["gone"])], self.log())

    def test_nothing_staged_goes_on(self):
        self.edit("f", "gone", "new")
        self.assertIsNone(self.flow(["f", "new"], ["gone"]))
        self.assertEqual([("Group 1", ["f", "new"]), ("Group 2", ["gone"])], self.log())
        self.assertEqual("", self.git("status", "--short"))

    def test_an_untrack_git_reads_as_a_rename_is_listed_by_its_own_path(self):
        self.git("rm", "-q", "--cached", "old")
        self.write("old.example", "one\ntwo\nthree\n")
        self.git("add", "old.example")
        self.assertIn("R100", self.git("diff", "--cached", "--name-status"))
        self.assertEqual((False, ["old"]), self.flow(["old.example"], ["old"]))

    def test_a_git_mv_in_another_group_is_listed_by_both_paths(self):
        self.git("mv", "old", "moved")
        self.edit("f")
        self.assertEqual((False, ["moved", "old"]), self.flow(["f"], ["old", "moved"]))

    def test_a_git_mv_in_the_first_group_goes_on_as_one_rename(self):
        self.git("mv", "old", "moved")
        self.edit("f")
        # Structure: step 4 names the `git mv` case; that the agent keeps the old path in the
        # group is behavior, left to an eval (spec 2618 task 1.5).
        self.assertIn("`git mv`", section_of(self.FLOW, "### 4. Confirm"))
        self.assertIsNone(self.flow(["moved"], ["f"], moved_from=["old"]))
        self.assertEqual([("Group 1", ["moved", "old"]), ("Group 2", ["f"])], self.log())

    def test_an_open_operation_stops_even_with_everything_in_the_first_group(self):
        self.git("config", "status.short", "true")
        self.git("switch", "-q", "-c", "work")
        self.commit("f", "w\n", "1.1 W")
        self.git("switch", "-q", "main")
        self.commit("f", "theirs\n", "Another spec")
        for operation, start in (("merge", ["merge", "work"]), ("cherry-pick", ["cherry-pick", "work"]),
                                 ("rebase", ["rebase", "main", "work"])):
            with self.subTest(operation=operation):
                self.assertEqual(1, self.run_(["git", *start]).returncode)
                self.write("f", "both\n")
                self.git("add", "f")
                self.assertEqual((True, ["f"]), self.flow(["f"]))
                self.git(operation, "--abort")
                self.git("switch", "-q", "main")

    def test_a_rebase_stopped_with_no_conflict_stops_the_flow(self):
        self.commit("f", "next\n", "Next")
        self.assertEqual(1, self.run_(["git", "rebase", "--exec", "false", "HEAD~1"]).returncode)
        self.assertNotEqual(0, self.run_(["git", "rev-parse", "-q", "--verify", "REBASE_HEAD"]).returncode)
        self.edit("gone")
        self.assertEqual((True, []), self.flow(["gone"]))


class RevertOfAnArchivedSpec(Recipe):
    def cq(self, *args, stdin=None):
        return self.tool("specs", *args, stdin=stdin)

    def tool(self, *args, stdin=None):
        got = subprocess.run([sys.executable, str(CQ), *args], cwd=self.root,
                             capture_output=True, text=True, encoding="utf-8", env=self.env,
                             input=stdin or "", timeout=60)
        self.assertEqual(0, got.returncode, got.stdout + got.stderr)
        return got.stdout

    def reopened(self, *, isolated=False):
        """Spec 1 archived as done, then taken through `revert.md` with the real CLI."""
        origin = os.path.join(self.tmp, "origin.git")
        self.git("init", "-q", "--bare", origin)
        self.git("remote", "add", "origin", origin)
        self.commit(".agents/quenching.json", '{"backend": "git"}', "Config")
        self.git("push", "-q", "origin", "main")
        if isolated:
            self.git("switch", "-q", "-c", "plan/1-x")
        self.commit("work", "work\n", "plan/1-x: 1.1 A")
        if isolated:
            self.git("switch", "-q", "main")
            self.git("merge", "-q", "--no-ff", "plan/1-x", "-m", "plan/1-x: merge (merge-commit)")
        self.git("push", "-q", "origin", "main")
        self.cq("new", "x", "--title", "X")
        for heading, body in (("Problem", "p"), ("Outcome", "o"), ("Tasks", "- [ ] 1.1 A")):
            self.cq("section", "1", heading, "--write", stdin=body + "\n")
        self.cq("task", "1", "--check", "1.1", "--subject", "plan/1-x: 1.1 A")
        if isolated:
            self.cq("record", "1", "branch", "--set", "base=main", "--set", "work=plan/1-x")
            self.cq("record", "1", "merge", "--set", "strategy=merge-commit",
                    "--set", "subject=plan/1-x: merge (merge-commit)")
        self.cq("promote", "1", "--to", "archive", "--outcome", "done")
        flow = (FLOWS / "revert.md").read_text(encoding="utf-8")
        revert = re.search(r"`(git revert <target>[^`]*)`", flow)[1]
        target = self.git("log", "--grep=plan/1-x: 1.1 A", "--fixed-strings", "--format=%H")
        got = self.line(revert.replace("<target>", target.strip()))
        self.assertEqual(0, got.returncode, got.stderr)
        writes = re.findall(r'^specs_write\(verb="(\w+)", (.*)\)$', flow, flags=re.M)
        for verb, fields in writes:
            if verb == "task":
                self.assertIn('action="uncheck"', fields)
                self.cq("task", "1", "--uncheck", "1.1", "--reason", "reverted by HEAD")
            else:
                got = json.loads(self.cq(
                    verb, "1", "--to", re.search(r'to="(\w+)"', fields)[1], "--json"))
        return got

    def test_the_reopened_task_is_back_in_the_queue(self):
        self.reopened()
        status = json.loads(self.cq("status", "1", "--json"))
        self.assertEqual(("plans", 0), (status["phase"], status["tasks"]["checked"]))
        self.assertIn("1", [str(s["id"]) for s in json.loads(
            self.cq("list", "--json", "--phase", "plans"))["specs"]])

    def reconcile(self):
        return [(str(r["id"]), r["action"]) for r in json.loads(
            self.cq("reconcile", "--write", "--json"))["specs"]]

    def commands(self, text):
        return [c.removeprefix("cq ").split() for c in re.findall(r"`(cq [^`]+)`", text)]

    def test_the_redone_work_archives_only_after_its_own_merge(self):
        acquire = self.commands(self.reopened(isolated=True)["next"])[0]
        slot = json.loads(self.tool(*[a.replace("<new-name>", "again") for a in acquire],
                                    "--session", "s", "--json"))["path"]
        self.git("-C", slot, "commit", "-q", "--allow-empty", "-m", "plan/1-again: 1.1 A")
        self.cq("task", "1", "--check", "1.1", "--subject", "plan/1-again: 1.1 A")
        self.assertEqual([], self.reconcile())
        self.git("merge", "-q", "--no-ff", "plan/1-again", "-m", "plan/1-again: merge")
        self.git("push", "-q", "origin", "main")
        self.assertEqual([("1", "archived")], self.reconcile())
        self.assertIn("work: plan/1-x", self.cq("section", "1", "Discoveries"))

    def test_with_nothing_to_redo_the_printed_commands_archive_again(self):
        got = self.reopened(isolated=True)["next"]
        check, close = (c for c in self.commands(got) if c[:2] in (["specs", "task"], ["specs", "promote"]))
        self.tool(*[a.replace("<task>", "1.1") for a in check])
        self.assertEqual([], self.reconcile())
        self.tool(*close)
        self.assertEqual("archive", json.loads(self.cq("status", "1", "--json"))["phase"])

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
