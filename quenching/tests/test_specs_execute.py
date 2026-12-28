"""Structure and behavior of task-level execution commits.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. This file keeps
the published tool calls and shell command shapes, the ordering of the verification/commit/tick
chain, the record fields the spec store and later reads parse, the reasoning triggers (RED in a
base worktree, cleanup, resume, hook skip, boundary keep), and the real git history the contract
promises (two tasks stay two commits, only staged files commit, a linked node_modules blocks
removal until unlinked). The behaviors once pinned here as literal sentences — the red proof
running and printing a base path, preserving a commit whose spec tick failed, an optional hook
failure being reported, the resume baseline scope, an autonomous build never supplying an outcome
and the hooks staying context — move to evals (spec 2618 task 1.5).
"""

import json
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401
from _flow import flow_text
from _surface import (
    assert_contract,
    assert_tool_call,
    heading_titles,
)
from _tools import WINDOWS, bash

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ROOT / "quenching/skills/quenching-specs/references/execute.md"
REFERENCE = ROOT / "quenching/references/specs-execute/execution.md"
CONCLUDE = ROOT / "quenching/skills/quenching-specs/references/conclude.md"
SCALE = ROOT / "quenching/references/specs-develop/spec-driven.md"
RUNNER = ROOT / "quenching/agents/spec-runner.md"
ORCHESTRATOR = ROOT / "quenching/agents/spec-orchestrator.md"
VERIFIER = ROOT / "quenching/agents/spec-verifier.md"
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"


def git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout.strip()


def flat(path):
    return " ".join(Path(path).read_text(encoding="utf-8").split())


class TaskExecutionContractTests(unittest.TestCase):
    def test_execute_commits_through_the_deterministic_verb(self):
        command = flow_text(COMMAND)

        # Structure: the published commit call validates as a `git_write` commit.
        assert_tool_call(self, command, "git_write", verb="commit",
                         contains=('subject="<subject>"', 'root="<worktree>"'))
        # Negative: the old Skill / raw-git mechanisms stay dead.
        self.assertNotIn('Skill("quenching-specs:git:commit"', command)
        self.assertNotIn("git commit -m", command)
        self.assertNotIn('--subject "plan/<id>-<handle>', command)

    def test_runner_points_at_the_red_proof_and_keeps_the_evidence_line(self):
        flat_text = " ".join(RUNNER.read_text(encoding="utf-8").split())
        self.assertIn("execution.md §The RED proof", flat_text)

    def test_red_is_measured_in_a_base_worktree_without_stash(self):
        for text in (REFERENCE.read_text(encoding="utf-8"), RUNNER.read_text(encoding="utf-8")):
            flat_text = " ".join(text.split())
            assert_contract(self, flat_text,
                            "RED: <test> fails without <fix> (copied test, base worktree)",
                            reader="the conductor quoting the runner's report")
            self.assertNotIn("(git apply -R", flat_text)

    def test_red_worktree_is_removed_before_returning(self):
        for text in (REFERENCE.read_text(encoding="utf-8"),):
            flat_text = " ".join(text.split())
            # Structure: the exact fixed-path commands are published, without --force.
            self.assertIn("git worktree add --detach .quenching/red <base>", flat_text)
            self.assertIn("git worktree remove .quenching/red", flat_text)
            self.assertIn("rmdir .quenching", flat_text)
            self.assertNotIn("worktree remove --force", flat_text)

    def test_red_cleanup_restores_tracked_file_from_base(self):
        for text in (REFERENCE.read_text(encoding="utf-8"),):
            flat_text = " ".join(text.split())
            # Structure: the restoration command is cat-file, not show/checkout/restore.
            self.assertIn("git -C .quenching/red cat-file --filters HEAD:<file>", flat_text)
            self.assertNotIn("git -C .quenching/red show HEAD:<file>", flat_text)
            self.assertNotIn("git -C .quenching/red checkout", flat_text)
            self.assertNotIn("git -C .quenching/red restore", flat_text)

    def test_red_cleanup_restores_checkout_bytes_and_removes_worktree(self):
        test_path = "tests/test_x.py"
        for carrier in (REFERENCE,):
            text = carrier.read_text(encoding="utf-8")
            restore = re.search(
                r"`(git -C \.quenching/red [^`]+ HEAD:<file>) > \.quenching/red/<file>`",
                text,
            )
            self.assertIsNotNone(restore, carrier)
            argv = shlex.split(restore.group(1).replace("<file>", test_path))
            for mode in ("attributes", "autocrlf", "plain-lf"):
                with self.subTest(carrier=carrier.name, mode=mode):
                    with tempfile.TemporaryDirectory() as directory:
                        root = Path(directory)
                        git(root, "init", "-q", "-b", "main")
                        git(root, "config", "maintenance.auto", "false")
                        git(root, "config", "gc.auto", "0")
                        git(root, "config", "user.email", "red-check@example.invalid")
                        git(root, "config", "user.name", "RED cleanup check")
                        git(root, "config", "core.autocrlf", "false")
                        git(root, "config", "core.eol", "lf")
                        original = b"def test_base():\n    assert True\n"
                        source = root / test_path
                        source.parent.mkdir()
                        source.write_bytes(original)
                        if mode == "attributes":
                            (root / ".gitattributes").write_text("*.py text eol=crlf\n")
                        git(root, "add", ".")
                        git(root, "commit", "-qm", "base test")
                        if mode == "autocrlf":
                            git(root, "config", "core.autocrlf", "true")
                        red = root / ".quenching/red"
                        git(root, "worktree", "add", "--detach", str(red), "HEAD")
                        target = red / test_path
                        checkout = target.read_bytes()
                        expected = (original if mode == "plain-lf"
                                    else original.replace(b"\n", b"\r\n"))
                        self.assertEqual(checkout, expected)
                        target.write_bytes(b"def test_new():\n    assert False\n")
                        with target.open("wb") as output:
                            subprocess.run(argv, cwd=root, stdout=output,
                                           stderr=subprocess.PIPE, check=True)
                        self.assertEqual(target.read_bytes(), checkout)
                        self.assertEqual(git(red, "status", "--short"), "")
                        git(root, "worktree", "remove", str(red))
                        self.assertFalse(red.exists())

    def test_red_links_js_dependencies_and_unlinks_before_removal(self):
        link = ".quenching/red/<pkg>/node_modules"
        for carrier in (REFERENCE,):
            flat_text = " ".join(carrier.read_text(encoding="utf-8").split())
            with self.subTest(carrier=carrier.name):
                # Structure: the exact link/run/unlink commands and their order.
                self.assertIn(f'`ln -s "$PWD/<pkg>/node_modules" {link}`', flat_text)
                self.assertIn("`npm --prefix .quenching/red/<pkg> test`", flat_text)
                self.assertIn(f"`rm {link}`", flat_text)
                self.assertLess(flat_text.index(f"`rm {link}`"),
                                flat_text.index("git worktree remove .quenching/red"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            git(root, "init", "-q", "-b", "main")
            git(root, "config", "maintenance.auto", "false")
            git(root, "config", "gc.auto", "0")
            git(root, "config", "user.email", "red-check@example.invalid")
            git(root, "config", "user.name", "RED cleanup check")
            (root / "pkg").mkdir()
            (root / "pkg/package.json").write_text("{}\n")
            (root / ".gitignore").write_text("node_modules/\n")
            git(root, "add", ".")
            git(root, "commit", "-qm", "base package")
            installed = root / "pkg/node_modules"
            installed.mkdir()
            (installed / "marker").write_text("installed\n")
            red = root / ".quenching/red"
            git(root, "worktree", "add", "--detach", str(red), "HEAD")
            (red / "pkg/node_modules").symlink_to(installed)
            refused = subprocess.run(["git", "worktree", "remove", str(red)], cwd=root,
                                     capture_output=True, text=True)
            self.assertNotEqual(refused.returncode, 0)
            (red / "pkg/node_modules").unlink()
            git(root, "worktree", "remove", str(red))
            self.assertFalse(red.exists())
            self.assertEqual((installed / "marker").read_text(), "installed\n")

    def test_red_runs_python_against_the_base_tree_source(self):
        for carrier in (REFERENCE,):
            flat_text = " ".join(carrier.read_text(encoding="utf-8").split())
            with self.subTest(carrier=carrier.name):
                self.assertIn('`PYTHONPATH="$PWD/<src>" PYTHONDONTWRITEBYTECODE=1 '
                              '"$WORKTREE/.venv/bin/python" -m pytest -p no:cacheprovider <test>`',
                              flat_text)
                self.assertIn("`uv run`", flat_text)
                self.assertIn("`PYTHONPATH=\"$PWD/<src>\" \"$WORKTREE/.venv/bin/python\" -c "
                              "'import <module>; print(<module>.__file__)'`", flat_text)

    def test_resume_closes_a_task_on_its_committed_attempt(self):
        reference = " ".join(REFERENCE.read_text(encoding="utf-8").split())
        self.assertIn("**A clean tree whose interrupted attempt is already committed.**", reference)
        assert_contract(self, reference,
                        "`decision: adopted committed attempt of <task>: <shas>`",
                        reader="a later run reading the recorded decisions")
        # Structure: the task record fields the tick reads are named, and the rule is the
        # published precondition.
        self.assertIn("`commit=`", reference)
        self.assertIn("`subject=`", reference)

        step2_path = COMMAND.parent / "specs-execute/step-2-tree-isolation-state.md"
        step2 = " ".join(step2_path.read_text(encoding="utf-8").split())
        self.assertIn("**2c.", step2)
        self.assertIn("§The precondition", step2)
        self.assertIn("5i", step2)
        step5_path = COMMAND.parent / "specs-execute/step-5-implement-tasks.md"
        step5 = step5_path.read_text(encoding="utf-8")
        self.assertRegex(step5, r"(?m)^i\.\s+\*\*")
        self.assertIn("step-5i-preexisting-red.md", step5)

        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())
        self.assertIn("execution.md §The precondition", runner)
        self.assertIn("plan/<id>-<handle>: <task-id> <task title>", runner)

    def test_external_backend_records_task_after_the_commit(self):
        command = flow_text(COMMAND)
        flat_command = " ".join(command.split())
        reference = REFERENCE.read_text(encoding="utf-8")

        # Structure: the verify gates one call that stages, commits and ticks, and the tool form
        # of that call is published for a run with no shell.
        self.assertLess(command.index("<the task's verify:>"),
                        command.index(".agents/quenching/bin/cq git commit --path <file>"))
        # A test command's output passes the filter before the commit; its exit travels with it.
        filtered = command[command.index("cq-verify-exit:$?"):]
        self.assertLess(filtered.index(".agents/quenching/bin/cq specs verify-ran"),
                        filtered.index(".agents/quenching/bin/cq git commit --path <file>"))
        assert_tool_call(self, flat_command, "git_write", verb="commit",
                         contains=("paths=[", "spec=<id>", "task=<t>"))
        # Contract: the refusal token the runner branches on after a commit whose tick failed.
        assert_contract(self, flat_command, "reason: tick-failed",
                        reader="the `cq git commit` payload")
        self.assertNotIn("<the spec file>", reference)

    def test_execute_runs_enabled_hooks_and_reports_optional_failures(self):
        command = flow_text(COMMAND)
        config = json.loads(_paths.repository_config(ROOT).read_text(encoding="utf-8"))

        # Structure: the hook is invoked through Skill, the report carries the declaration
        # fields, and the work checkout/diff target is named.
        self.assertIn('Skill("<declared hook command>",', command)
        self.assertIn("optional: true", command)
        self.assertIn("condition", command)
        self.assertIn("enabled: false", command)
        self.assertIn("work checkout: <toplevel>", command)
        self.assertIn("origin/<base>...HEAD", command)
        self.assertIn("git -C <toplevel> diff", command)
        self.assertNotIn("set-head origin", command)
        self.assertIn("Never write `refs/remotes/origin/HEAD`", command)
        hooks = config["shared"]["hooks"]["after_specs_execute_task"]
        self.assertEqual([h["command"] for h in hooks], ["/security-review"])
        self.assertTrue(hooks[0]["optional"])
        self.assertTrue(hooks[0]["condition"])
        self.assertIn("unresolved", command)

    def test_execute_skips_the_hook_when_the_build_runs_in_a_worktree(self):
        command = " ".join(flow_text(COMMAND).split())

        # Contract: the report classification token read by the runner's HOOKS: line.
        assert_contract(self, command, "skipped: worktree",
                        reader="the spec-runner's HOOKS: report line")
        self.assertIn("git rev-parse --path-format=absolute --git-dir", command)
        self.assertIn("git rev-parse --path-format=absolute --git-common-dir", command)

    def test_resume_reruns_the_last_checked_verify_before_any_code(self):
        step2_path = COMMAND.parent / "specs-execute/step-2-tree-isolation-state.md"
        step2 = " ".join(step2_path.read_text(encoding="utf-8").split())

        # Structure: the resume rule `2c.` exists, names the baseline and the `5i` route, and
        # forbids `--affected`.
        self.assertIn("**2c.", step2)
        self.assertIn("baseline", step2)
        self.assertIn("5i", step2)
        self.assertIn("`--affected`", step2)

    def test_execute_cites_the_notes_rule_for_replies_and_changes(self):
        for name, section in (("step-2-tree-isolation-state.md", "§Replies bind the work"),
                              ("step-5-implement-tasks.md", "§Writing a note")):
            with self.subTest(name):
                step = (COMMAND.parent / "specs-execute" / name).read_text(encoding="utf-8")
                self.assertIn(f'specs-develop/notes.md", sections=["{section}"]', step)

    def test_runner_hooks_line_accepts_the_worktree_skip(self):
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())

        assert_contract(self, runner, "ran|failed|unresolved|skipped: worktree",
                        reader="the conductor reading the runner's HOOKS: line")

    def test_low_complexity_scale_names_the_provider_pr_skill(self):
        scale = SCALE.read_text(encoding="utf-8")

        self.assertIn('Skill("quenching-git", "pr-create <id>")', scale)

    def test_autonomous_conclude_answers_every_question_without_inferring_the_outcome(self):
        conclude = " ".join(flow_text(CONCLUDE).split())
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())

        # Structure: the index owns the `autonomous` heading, and every conclude step that can
        # ask publishes its `Under autonomous` answer block.
        self.assertIn("Under `autonomous`",
                      heading_titles(CONCLUDE.read_text(encoding="utf-8")))
        steps_dir = CONCLUDE.parent / "specs-conclude"
        without_answer = [p.name for p in sorted(steps_dir.glob("step-*.md"))
                          if "Under `autonomous`" not in p.read_text(encoding="utf-8")]
        self.assertEqual(without_answer, ["step-2-review.md"])

        # Structure: the step 1 answer table keeps two cells per row and every answer
        # routes to `needs-human`, with the outcome taken only from `--outcome`.
        step1 = (steps_dir / "step-1-resolve.md").read_text(encoding="utf-8")
        rows = [line for line in step1.splitlines() if line.startswith("| ")][2:]
        self.assertEqual(3, len(rows))
        for row in rows:
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            self.assertEqual(2, len(cells), row)
            self.assertIn("needs-human", cells[1])
        self.assertIn("--outcome", rows[0])

        # Structure: the runner carries the outcome flags and never forces or abandons.
        self.assertIn("`--outcome done`", runner)
        self.assertIn("`--force`", runner)
        self.assertIn("`abandoned`", runner)
        self.assertIn("`needs-human:`", runner)
        self.assertIn("`autonomous`", conclude)

    def test_conclude_runs_in_its_own_spawn(self):
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())
        orchestrator = " ".join(ORCHESTRATOR.read_text(encoding="utf-8").split())

        # Contract: the `execute-done:` NOTE the runner emits and the orchestrator reads.
        assert_contract(self, runner, "NOTE: execute-done:",
                        reader="the spec-orchestrator routing the runner's NOTE")
        self.assertIn("execute-done:", orchestrator)
        self.assertIn("`conclude`", orchestrator)
        self.assertIn("`spec-verifier`", orchestrator)
        self.assertIn("`model`", orchestrator)
        self.assertIn("`spec-verifier`", runner)

    def test_outside_autonomous_every_task_checked_concludes_as_done(self):
        """Spec 2493, the human's decision of 2026-12-18: the orchestrator states `--outcome done` on
        the conclude spawn when every task is checked, the runner passes it on, and the conclude names
        the exception to "never infer the outcome"."""
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())
        orchestrator = " ".join(ORCHESTRATOR.read_text(encoding="utf-8").split())
        conclude = " ".join(CONCLUDE.read_text(encoding="utf-8").split())
        step1_path = CONCLUDE.parent / "specs-conclude/step-1-resolve.md"
        step1 = " ".join(step1_path.read_text(encoding="utf-8").split())

        # Structure: the org decision is dated and carried as the `--outcome done` token across
        # the orchestrator, runner and conclude step.
        self.assertIn("`--outcome done`", orchestrator)
        self.assertIn("`execute-done:`", orchestrator)
        self.assertIn("`--outcome done`", runner)
        self.assertIn("`--outcome done`", step1)
        self.assertIn("2026-12-18", conclude)
        self.assertIn("spec 2493", conclude)
        self.assertIn("2026-12-18", step1)

    def test_autonomous_runner_concludes_in_the_same_spawn(self):
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())

        # Structure: the runner carries the exact same-spawn conclude invocation and both
        # spawn modes; the adoption/merge order is behavior left to an eval (spec 2618 task 1.5).
        self.assertIn("/quenching-specs conclude <id> autonomous --outcome done", runner)
        self.assertIn("one spawn", runner)
        self.assertIn("two spawns", runner)

    def test_autonomous_orchestrator_runs_one_spawn_and_one_verifier(self):
        raw = ORCHESTRATOR.read_text(encoding="utf-8")
        orchestrator = " ".join(raw.split())
        # Structure: the orchestrator's grant includes the runner and the spec-verifier.
        tools = next(line for line in raw.splitlines() if line.startswith("tools:"))
        self.assertIn("quenching-spec-runner", tools)
        self.assertIn("quenching-spec-verifier", tools)
        self.assertIn("one runner spawn", orchestrator)
        self.assertIn("two spawns", orchestrator)
        self.assertIn("execute-done:", orchestrator)

    def test_autopilot_economy_mode_cites_the_single_autonomous_spawn(self):
        autopilot = " ".join(AUTOPILOT.read_text(encoding="utf-8").split())

        self.assertIn("runner spawn per member", autopilot)
        self.assertIn("spec-verifier once", autopilot)
        self.assertNotIn("the `execute-done:`/`conclude` two spawns", autopilot)

    def test_verifier_checks_are_closed_to_their_named_evidence(self):
        verifier = " ".join(VERIFIER.read_text(encoding="utf-8").split())

        # Structure: the closure lead and one `Counts:` line per closed check.
        self.assertIn("**Each check is closed.**", verifier)
        self.assertEqual(verifier.count("Counts:"), 5)

    def test_verifier_reads_epic_authorization_for_grants_and_ruler(self):
        raw = VERIFIER.read_text(encoding="utf-8")
        verifier = " ".join(raw.split())

        # Structure: the epic authorization heading exists, its read call validates, both
        # grant checks cite it, and no new bash grant is added to the tools line.
        self.assertIn("Epic authorization (checks 9 and 10)", heading_titles(raw))
        assert_tool_call(self, verifier, "specs_read", verb="section",
                         contains=("spec=<epic>", 'heading="Design"'))
        self.assertEqual(verifier.count("(§Epic authorization)"), 2)
        head = raw.split("---")[1]
        self.assertNotIn("cq specs section", head)
        self.assertNotIn("Bash(cq specs show:*), Bash(cq specs show:*)", head)

    def test_worker_budget_is_a_size_estimate_not_a_stop(self):
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())

        self.assertIn("a size estimate, not a stop limit", runner)
        self.assertNotIn("NOTE: budget:", runner)

    def test_orchestration_reads_scheduling_records_from_status(self):
        for carrier in ("agents/spec-orchestrator.md", "skills/quenching-specs/references/orchestrate.md"):
            with self.subTest(carrier=carrier):
                text = (ROOT / "quenching" / carrier).read_text(encoding="utf-8")
                flat_text = " ".join(re.sub(r"[`*_]", "", text).split())
                self.assertTrue("cq specs status --spec <id> --json" in flat_text
                                or 'specsread(verb="status", spec=<id>)' in flat_text, carrier)
                # Structure: the scheduler reads its fields from the status records.
                self.assertIn("records.priority.complexity", flat_text)
                self.assertIn("records.approved", flat_text)
                self.assertTrue("cq specs show --spec <id> --json" in flat_text
                                or 'specsread(verb="show", spec=<id>)' in flat_text, carrier)
                # Negative: the old show-payload prose stays dead.
                self.assertNotRegex(flat_text, r"Read complexity and approved from each spec's show")
                self.assertNotIn("Split the set from the show payloads", flat_text)
                self.assertNotIn("show --full", flat_text)

    def test_explicit_subject_commits_only_staged_files(self):
        with tempfile.TemporaryDirectory() as directory:
            git(directory, "init", "-q", "-b", "main")
            git(directory, "config", "maintenance.auto", "false")
            git(directory, "config", "gc.auto", "0")
            git(directory, "config", "user.email", "execute-check@example.invalid")
            git(directory, "config", "user.name", "task execution check")
            Path(directory, "README.md").write_text("seed\n", encoding="utf-8")
            git(directory, "add", "README.md")
            git(directory, "commit", "-qm", "seed")

            Path(directory, "staged.txt").write_text("staged\n", encoding="utf-8")
            Path(directory, "unstaged.txt").write_text("unstaged\n", encoding="utf-8")
            git(directory, "add", "staged.txt")
            git(directory, "commit", "-qm", "explicit subject wins")

            self.assertEqual(git(directory, "log", "-1", "--format=%s"),
                             "explicit subject wins")
            self.assertEqual(git(directory, "show", "--format=", "--name-only", "HEAD"),
                             "staged.txt")
            self.assertEqual(git(directory, "status", "--short"), "?? unstaged.txt")

    def test_boundary_keeps_each_task_commit_and_has_no_reset_contract(self):
        command = flow_text(COMMAND).lower()
        reference = REFERENCE.read_text(encoding="utf-8").lower()

        for text in (command, reference):
            self.assertNotIn("section squash", text)
            self.assertNotIn("git reset --soft", text)
            self.assertNotIn("re-stamped onto the section", text)

        with tempfile.TemporaryDirectory() as directory:
            git(directory, "init", "-q", "-b", "main")
            git(directory, "config", "maintenance.auto", "false")
            git(directory, "config", "gc.auto", "0")
            git(directory, "config", "user.email", "execute-check@example.invalid")
            git(directory, "config", "user.name", "task execution check")
            Path(directory, "README.md").write_text("seed\n", encoding="utf-8")
            git(directory, "add", "README.md")
            git(directory, "commit", "-qm", "seed")
            base = git(directory, "rev-parse", "HEAD")

            for filename, subject in (
                ("task-one.txt", "plan/x: 1.1 first task"),
                ("task-two.txt", "plan/x: 1.2 second task"),
            ):
                Path(directory, filename).write_text(filename + "\n", encoding="utf-8")
                git(directory, "add", filename)
                git(directory, "commit", "-qm", subject)

            self.assertEqual(git(directory, "rev-list", "--count", f"{base}..HEAD"), "2")
            subjects = git(directory, "log", "--format=%s", f"{base}..HEAD").splitlines()
            self.assertEqual(
                subjects,
                ["plan/x: 1.2 second task", "plan/x: 1.1 first task"],
            )

    def test_autonomous_execute_blocks_on_missing_approval_and_a_real_block(self):
        command = " ".join(flow_text(COMMAND).split())
        runner = " ".join(RUNNER.read_text(encoding="utf-8").split())

        # Structure: the autonomous real-block rule and the decision/needs-human record fields.
        self.assertIn("Under `autonomous`", command)
        self.assertIn("real block", command)
        self.assertIn("`approved`", command)
        assert_contract(self, command, "decision: <what> — <evidence or criterion>",
                        reader="a later run reading the recorded decisions")
        assert_contract(self, runner, "needs-human: <the real block and the question>",
                        reader="the spec-orchestrator reading the runner's NOTE")


@unittest.skipIf(WINDOWS or not bash(), "the probe is a POSIX bash snippet")
class HookProbe(unittest.TestCase):
    def test_quotes_and_braces_resolve_and_only_a_missing_script_is_reported(self):
        section = REFERENCE.read_text(encoding="utf-8").split("## The hook probe", 1)[1]
        snippet = section.split("```bash\n", 1)[1].split("\n```", 1)[0]
        present = [
            'python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/x.py',
            "python3 $CLAUDE_PROJECT_DIR/.claude/hooks/x.py",
            'python3 "${CLAUDE_PROJECT_DIR}/.claude/hooks/x.py"',
            "python3 '.claude/hooks/x.py'",
        ]
        missing = ['python3 "$CLAUDE_PROJECT_DIR"/.claude/hooks/gone.py']
        for commands, expected in ((present, "none"), (present + missing, "gone.py")):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                hooks = Path(directory, ".claude/hooks")
                hooks.mkdir(parents=True)
                (hooks / "x.py").write_text("", encoding="utf-8")
                Path(directory, ".claude/settings.json").write_text(json.dumps(
                    {"hooks": {"PreToolUse": [{"hooks": [{"command": c} for c in commands]}]}}),
                    encoding="utf-8")
                out = subprocess.run([bash(), "-c", snippet], cwd=directory, check=True,
                                     text=True, stdout=subprocess.PIPE).stdout
                self.assertIn(expected, out)
                self.assertNotIn("x.py", out)


if __name__ == "__main__":
    unittest.main()
