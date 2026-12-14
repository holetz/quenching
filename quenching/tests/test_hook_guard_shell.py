"""`guard-shell.py` — the PreToolUse guard of the git flow rules a shell call can break."""

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _hook_rules import install, rules  # noqa: E402,F401
import _paths  # noqa: F401  (temp root and git isolation)

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "guard-shell.py"
FLOW = {"integrationBranch": "develop", "releaseBranch": "main"}


def run(command, cwd, key="tool_input"):
    payload = json.dumps({"tool_name": "Bash", key: {"command": command}, "cwd": str(cwd)})
    done = subprocess.run([sys.executable, "-I", str(HANDLER)], input=payload,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


class Repository(unittest.TestCase):
    settings = FLOW
    branch = "plan/7-x"

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = pathlib.Path(holder.name, "repo")
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", self.branch)
        self.declare(self.settings)

    def declare(self, settings):
        install(self.root, git=settings)

    def assertDenied(self, command, text, cwd=None):
        out = run(command, cwd or self.root)
        inner = out.get("hookSpecificOutput", {})
        self.assertEqual("deny", inner.get("permissionDecision"), (command, out))
        self.assertIn(text, inner["permissionDecisionReason"])

    def assertWarned(self, command, text, cwd=None):
        out = run(command, cwd or self.root)
        self.assertIn(text, out.get("systemMessage", ""), command)
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"], command)

    def assertSilent(self, command, cwd=None):
        self.assertEqual({}, run(command, cwd or self.root), command)


class ForcedPush(Repository):
    def test_a_forced_push_without_lease_is_denied(self):
        for command in ("git push --force", "git push -f origin x", "git push -uf origin x",
                        "cd . && git push --force", "git -C . push origin x --force",
                        "GIT_SSH=x git push -f", "echo a # note\ngit push -f"):
            with self.subTest(command=command):
                self.assertDenied(command, "--force-with-lease")

    def test_a_lease_or_a_mention_passes(self):
        for command in ("git push --force-with-lease", "git push --force-with-lease=x origin x",
                        "git push origin x", "git push -o ci.skip origin x",
                        "git push --force-if-includes", 'echo "git push --force"',
                        "git commit -m 'never git push -f'", "ls # git push --force",
                        "cat <<'EOF'\ngit push --force\nEOF",
                        'git commit -m "$(cat <<\'EOF\'\nsay "no\ngit push -f\nEOF\n)"',
                        "git commit -F - <<EOF\ngit push -f\nEOF\ngit push"):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_copilot_shape_and_an_unparseable_command(self):
        out = run("git push -f", self.root, key="toolArgs")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
        # a command that does not tokenize is read once more line by line: its denials count
        self.assertDenied('git push -f "unterminated', "--force-with-lease")
        self.assertSilent('echo "unterminated')


class EachPartFailsAlone(Repository):
    """Every reading that tightens is apart: when it raises or fails, the verdict of the others
    stands (Z1..Z3, X1 and Y1 are the 2470 reproductions)."""

    Z1 = "git push --force origin main && cat <<END-NOTES\nDon't forget to tell the team.\nEND-NOTES\n"
    Z2 = "git push --force origin main\ncat <<EOF\nit's done\n"
    Z2B = "git push -f origin main && git commit --allow-empty -F - <<EOF\nfix \"x\n"
    Z3 = "git push --force origin main && x=$(cat <<EOF\nit's\nEOF)\necho \"$x\"\n"
    X1 = "git push --force origin main; cat <<EOF\r\nbody\r\nEOF\r\necho $'it\\'s'\r\n"
    Y1 = "echo \\\r\ngit push -f origin main;cat <<EOF\r\nit's\r\nEOF\n"
    UNPAIRED = "git push -f origin main; echo \"it's\n"
    ANSI = "echo $'it\\'s'; cat <<'EOF' && git push --force origin main\nplain body\nEOF\necho 'y\n"
    # one CR reading tokenizes and the other does not: the one that fails has its tolerant reading
    MIXED = "echo \\\r\ngit push -f origin main;cat <<EOF; echo \"it's\r\na 'b\r\nc\" d\r\nEOF\r\n\r\necho \"x\r\n"
    # the verifier's reproductions of the 2470 re-spawn: each denial had a single part behind it
    EARLY = "git push --force origin main || cat <<\\END-NOTES\nx\n\tEND-NOTES\nx'\n"
    PAREN_CRLF = "x=$(cat <<EOF\r\nEND-DOC\r\nEOF)\r\ntrue; git push -f origin main; "
    QUOTE_OVER = "cat <<-END && it's\nit's\nEND\ngit push origin +main\nx$'y\n"
    PAREN_QUOTE = "x=$(cat <<A.B && echo hi\nit's\nA.B)\ngit push -f origin main\ndon't\n"

    def setUp(self):
        super().setUp()
        self.body = load_body("guard_shell_parts")

    def decision(self, command):
        out = self.body.decide(json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                                           "cwd": str(self.root)}))
        return out.get("hookSpecificOutput", {}).get("permissionDecision", "allow")

    def test_the_extra_reading_that_does_not_tokenize_leaves_the_main_one(self):
        for command in (self.Z1, self.Z2, self.Z2B, self.Z3, self.Y1):
            with self.subTest(command=command):
                self.assertEqual("deny", self.decision(command))

    def test_the_extra_reading_that_raises_is_discarded_alone(self):
        with mock.patch.object(self.body, "judge_extra", side_effect=RuntimeError("boom")):
            for command in (self.Z1, self.Z2, self.Z2B, self.Z3, self.Y1):
                with self.subTest(command=command):
                    self.assertEqual("deny", self.decision(command))

    def test_the_tolerant_reading_that_raises_is_discarded_alone(self):
        with mock.patch.object(self.body, "tolerant_tokens", side_effect=RuntimeError("boom")):
            self.assertEqual("deny", self.decision(self.Z1))
            self.assertEqual("deny", self.decision("git push -f origin main"))
            # the main reading fails, the extra one still denies
            self.assertEqual("deny", self.decision("cat <<EOF; echo \"it's\ngit push -f origin main\n"))
            # the ANSI-C reading still sees X1's push
            self.assertEqual("deny", self.decision(self.X1))
            # the prefix reading still sees the push before the unclosed quote
            self.assertEqual("deny", self.decision(self.UNPAIRED))
            self.assertEqual("deny", self.decision(self.EARLY))
        self.assertEqual("deny", self.decision(self.UNPAIRED))

    def test_the_prefix_reading_that_raises_is_discarded_alone(self):
        with mock.patch.object(self.body, "prefix_tokens", side_effect=RuntimeError("boom")):
            for command in (self.UNPAIRED, self.EARLY, self.Z1, self.MIXED):
                with self.subTest(command=command):
                    self.assertEqual("deny", self.decision(command))
        with mock.patch.object(self.body, "prefix_tokens", side_effect=RuntimeError("boom")), \
                mock.patch.object(self.body, "tolerant_tokens", side_effect=RuntimeError("boom")):
            # with both fallbacks gone, the reading that does not tokenize adds nothing, never a crash
            self.assertEqual("allow", self.decision(self.UNPAIRED))

    def test_the_extra_and_the_inline_readings_back_each_other_up(self):
        for part in ("judge_extra", "judge_inline", "judge_main"):
            with mock.patch.object(self.body, part, side_effect=RuntimeError("boom")):
                for command in (self.Z1, self.Z2, self.Z3, self.Y1, self.PAREN_CRLF, self.EARLY):
                    with self.subTest(part=part, command=command):
                        self.assertEqual("deny", self.decision(command))

    def test_a_quote_open_on_the_heredoc_line_defers_the_body(self):
        self.assertEqual("deny", self.decision(self.QUOTE_OVER))
        with mock.patch.object(self.body, "judge_deferred", side_effect=RuntimeError("boom")):
            # what only the deferred reading saw falls back to the verdict before it
            self.assertEqual("allow", self.decision(self.QUOTE_OVER))
            self.assertEqual("deny", self.decision(self.Z1))

    def test_a_delimiter_followed_by_a_paren_closes_the_body(self):
        self.assertEqual("deny", self.decision(self.PAREN_QUOTE))
        with mock.patch.object(self.body, "judge_paren", side_effect=RuntimeError("boom")):
            self.assertEqual("allow", self.decision(self.PAREN_QUOTE))
            self.assertEqual("deny", self.decision(self.PAREN_CRLF))

    def test_a_reading_that_does_not_tokenize_has_its_own_tolerant_reading(self):
        self.assertEqual("deny", self.decision(self.MIXED))

    def test_the_ansi_reading_sees_past_an_escaped_quote(self):
        self.assertEqual("deny", self.decision(self.ANSI))
        self.assertEqual("deny", self.decision("echo $'it\\'s' && git push -f origin main"))
        self.assertEqual("allow", self.decision("echo $'it\\'s' && git push origin main"))

    def test_the_ansi_reading_that_raises_is_discarded_alone(self):
        with mock.patch.object(self.body, "judge_ansi", side_effect=RuntimeError("boom")):
            for command in (self.Z1, self.Z2, self.Z2B, self.Z3, self.X1, self.Y1, self.MIXED):
                with self.subTest(command=command):
                    self.assertEqual("deny", self.decision(command))
            # what only the ANSI-C reading saw falls back to the verdict before it
            self.assertEqual("allow", self.decision(self.ANSI))

    def test_an_ansi_quote_that_never_closes_is_left_to_the_tolerant_reading(self):
        self.assertEqual("deny", self.decision("git push -f origin main; echo $'it\\'s"))

    def test_the_tolerant_reading_only_adds_a_denial(self):
        self.assertEqual("allow", self.decision("echo \"it's\nnohup x &"))
        self.assertEqual("deny", self.decision("git push -f origin main; echo $'it\\'s'"))

    def test_the_delimiter_reading_that_raises_falls_back_to_the_old_one(self):
        with mock.patch.object(self.body, "heredoc_at", side_effect=RuntimeError("boom")):
            for command in (self.Z1, self.Z2, self.Z2B, self.Z3, self.X1, self.Y1):
                with self.subTest(command=command):
                    self.assertEqual("deny", self.decision(command))
            # the old reading takes `END` as the delimiter: stricter, never looser
            self.assertEqual("deny", self.decision(
                "cat <<END-DOC\nx\ngit push --force origin main\nEND-DOC\ngit status\n"))

    # what a part may return instead of its `{"deny": [...], "warn": [...]}`, and the raise
    BAD = {"None": None, "str": "deny", "list": [], "no lists": {"deny": None, "warn": []},
           "no warn": {"deny": []}, "not strings": {"deny": [1], "warn": [None]}}
    # the commands each part is alone to deny: the others stand without it
    ALONE = {"judge_deferred": ("QUOTE_OVER",), "judge_paren": ("PAREN_QUOTE",), "judge_ansi": ("ANSI",)}
    DANGERS = ("Z1", "Z2", "Z2B", "Z3", "X1", "Y1", "UNPAIRED", "ANSI", "MIXED", "EARLY",
               "PAREN_CRLF", "QUOTE_OVER", "PAREN_QUOTE")

    def test_a_part_that_returns_anything_but_its_lists_is_discarded_alone(self):
        parts = ("judge_main", "judge_extra", "judge_inline", "judge_deferred", "judge_paren",
                 "judge_ansi", "judge_tolerant", "judge_prefix")
        for part in parts:
            for label, value in [*self.BAD.items(), ("raise", RuntimeError("boom"))]:
                effect = {"side_effect": value} if label == "raise" else {"return_value": value}
                with mock.patch.object(self.body, part, **effect):
                    for name in self.DANGERS:
                        if name in self.ALONE.get(part, ()):
                            continue
                        with self.subTest(part=part, returns=label, command=name):
                            self.assertEqual("deny", self.decision(getattr(self, name)))

    def test_a_delimiter_that_returns_anything_but_its_pair_falls_back_to_the_old_one(self):
        for label, value in (("None", None), ("str", "EOF"), ("short", (3,)), ("swapped", ("EOF", 3)),
                             ("raise", RuntimeError("boom"))):
            effect = {"side_effect": value} if label == "raise" else {"return_value": value}
            with mock.patch.object(self.body, "heredoc_at", **effect):
                for name in ("Z1", "Z2", "Z2B", "Z3", "X1", "Y1", "UNPAIRED", "EARLY", "MIXED"):
                    with self.subTest(returns=label, command=name):
                        self.assertEqual("deny", self.decision(getattr(self, name)))

    def test_a_delimiter_that_cannot_be_read_leaves_the_heredoc_unread(self):
        # an unpaired quote in the delimiter opens no heredoc: the tolerant reading still sees the push
        self.assertEqual("deny", self.decision("git push --force origin main && cat <<\"EOF\nit's\n"))
        self.assertEqual("allow", self.decision(
            "cat <<END-DOC\nx\ngit push --force origin main\nEND-DOC\ngit status\n"))


class PullRequests(Repository):
    def test_admin_merge_is_denied_and_a_raw_merge_warned(self):
        self.assertDenied("gh pr merge 3 --admin --squash", "--admin")
        self.assertDenied("gh -R o/r pr merge --admin", "--admin")
        self.assertWarned("gh pr merge 3 --merge", "cq git pr merge")
        self.assertSilent("gh pr view 3")
        self.assertSilent('echo "gh pr merge --admin"')

    def test_a_spec_branch_may_not_target_the_release_branch(self):
        for command in ("gh pr create --base main", "gh pr create --base=main --fill",
                        "gh pr create -B main", "gh pr create -Bmain"):
            with self.subTest(command=command):
                self.assertDenied(command, "targets `develop`")
        for command in ("gh pr create --base develop", "gh pr create --fill",
                        'gh pr create --base develop --title "--base main"'):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_the_integration_branch_promotes(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/develop")
        self.assertSilent("gh pr create --base main")

    def test_the_branch_follows_a_cd(self):
        other = self.root.parent
        self.assertDenied(f"cd {self.root} && gh pr create --base main", "develop", cwd=other)
        self.assertSilent("cd $WHERE && gh pr create --base main")

    def test_the_trunk_flow_has_no_base_rule(self):
        self.declare({"releaseBranch": "main"})
        self.assertSilent("gh pr create --base main")


class AzurePullRequests(Repository):
    def test_a_policy_bypass_is_denied(self):
        for command in ("az repos pr update --id 1 --bypass-policy true",
                        "az repos pr update --id 1 --bypass-policy=True --status completed",
                        "az repos pr update --id 1 --bypass-policy", "az repos pr update --bypass-p yes --id 1",
                        "az repos pr create --bypass-policy true --title t"):
            with self.subTest(command=command):
                self.assertDenied(command, "--bypass-policy")

    def test_a_global_option_before_the_group_does_not_hide_the_bypass(self):
        # through the real hook process, the `&& git status` tail making the FAST pre-filter pass
        for command in ("az --only-show-errors repos pr update --id 1 --bypass-policy true && git status",
                        "az -o json repos pr update --id 1 --bypass-policy true && git status",
                        "az --debug --subscription s repos pr update --id 1 --bypass-policy true",
                        "az --subscription s -o json repos pr create --bypass-policy true --title t",
                        "az --only-show-errors repos pr update --bypass-p yes --id 1"):
            with self.subTest(command=command):
                self.assertDenied(command, "--bypass-policy")
        self.assertSilent("az --only-show-errors repos pr update --id 1 --title t")
        self.assertSilent("az -o json repos pr list")

    def test_the_create_refusal_never_points_at_the_merge(self):
        out = run("az --only-show-errors repos pr create --bypass-policy true --title t", self.root)
        reason = out["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("open the PR without the flag", reason)
        self.assertNotIn("merge", reason)
        update = run("az repos pr update --id 1 --bypass-policy true", self.root)
        self.assertIn("cq git pr merge", update["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_declared_if_rule_matches_a_call_with_a_global_option(self):
        import fnmatch
        modules = json.loads((PLUGIN_ROOT / "assets" / "modules.json").read_text())
        rules_ = []
        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "if" and isinstance(value, list):
                        rules_.extend(value)
                    else:
                        walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)
        walk(modules)
        bash = [r[5:-1] for r in rules_ if r.startswith("Bash(az")]
        self.assertTrue(bash, rules_)
        for call in ("az repos pr update --id 1", "az --only-show-errors repos pr update --id 1",
                     "az -o json --subscription s repos pr create"):
            self.assertTrue(any(fnmatch.fnmatchcase(call, r) for r in bash), call)

    def test_a_bypass_set_to_false_is_only_a_raw_completion(self):
        self.assertWarned("az repos pr update --id 1 --bypass-policy false --status completed",
                          "cq git pr merge")
        self.assertSilent("az repos pr update --id 1 --bypass-policy false --title t")

    def test_a_raw_completion_is_warned(self):
        for command in ("az repos pr update --id 1 --status completed",
                        "az repos pr update --id 1 --status=Completed",
                        "az repos pr update --id 1 --auto-complete true",
                        "az repos pr update --id 1 --auto-complete"):
            with self.subTest(command=command):
                self.assertWarned(command, "cq git pr merge")
        for command in ("az repos pr update --id 1 --status abandoned",
                        "az repos pr update --id 1 --auto-complete false"):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_other_pr_calls_and_mentions_pass(self):
        for command in ("az repos pr list", "az repos pr show --id 1", "az repos list",
                        'echo "az repos pr update --bypass-policy true"',
                        "az repos pr update --id 1 --title '--bypass-policy true'"):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_a_spec_branch_may_not_target_the_release_branch(self):
        for command in ("az repos pr create --target-branch main", "az repos pr create --target-branch=main",
                        "az repos pr create -t main", "az repos pr create --target-branch refs/heads/main"):
            with self.subTest(command=command):
                self.assertDenied(command, "targets `develop`")
        for command in ("az repos pr create --target-branch develop", "az repos pr create --title t"):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_the_integration_branch_promotes_and_the_trunk_flow_has_no_rule(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/develop")
        self.assertSilent("az repos pr create --target-branch main")
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/plan/7-x")
        self.declare({"releaseBranch": "main"})
        self.assertSilent("az repos pr create --target-branch main")


class BranchNames(Repository):
    settings = {**FLOW, "branchPattern": "^(plan/[0-9]+-[a-z0-9-]+|develop|main)$"}

    def test_a_branch_outside_the_pattern_is_warned(self):
        for command in ("git checkout -b fix/x", "git switch -c fix/x", "git switch --create=fix/x",
                        "git branch fix/x origin/develop", "git worktree add -b fix/x ../x",
                        "git checkout -qb fix/x"):
            with self.subTest(command=command):
                self.assertWarned(command, "branchPattern")

    def test_a_matching_branch_or_no_creation_is_silent(self):
        for command in ("git checkout -b plan/8-y", "git switch develop", "git branch -d fix/x",
                        "git branch --list 'fix/*'", "git branch 2>/dev/null", "git branch",
                        "git checkout -b $NAME", 'echo "git checkout -b fix/x"'):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_it_is_opt_in(self):
        self.declare(FLOW)
        self.assertSilent("git checkout -b fix/x")


class PublishedHistory(Repository):
    def publish(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "one")
        git(self.root, "branch", "published")
        git(self.root, "branch", "-q", "--set-upstream-to=published")

    def test_rewriting_a_published_head_is_warned(self):
        self.publish()
        for command in ("git commit --amend --no-edit", "git rebase -i HEAD~1"):
            with self.subTest(command=command):
                self.assertWarned(command, "already published")
        self.assertSilent("git rebase --abort")

    def test_an_unpublished_head_or_no_upstream_is_silent(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "one")
        self.assertSilent("git commit --amend --no-edit")
        self.publish()
        git(self.root, "commit", "-q", "--allow-empty", "-m", "two")
        self.assertSilent("git commit --amend --no-edit")


class Subjects(Repository):
    settings = {**FLOW, "subjectPatterns": ["^plan/[0-9]+: ", "^[A-Z][^.]*$"]}

    def test_a_subject_outside_the_patterns_is_warned(self):
        for command in ("git commit -m 'feat: x'", "git commit -am 'feat: x'",
                        "git commit --message='feat: x'", "git commit -mwip"):
            with self.subTest(command=command):
                self.assertWarned(command, "subjectPatterns")

    def test_a_matching_or_unreadable_subject_is_silent(self):
        for command in ("git commit -m 'Add the thing' -m 'feat: body'", "git commit",
                        "git commit -F message.txt", 'git commit -m "$(cat <<EOF\nfeat: x\nEOF\n)"',
                        "git log -m", "echo \"git commit -m 'feat: x'\""):
            with self.subTest(command=command):
                self.assertSilent(command)


class Background(Repository):
    def test_what_outlives_the_command_is_warned(self):
        for command in ("nohup python3 serve.py", "python3 serve.py &", "FOO=1 nohup x > log 2>&1",
                        "while true; do sleep 5; done", "until test -f x\ndo\n sleep 1\ndone"):
            with self.subTest(command=command):
                self.assertWarned(command, "outlive the command")

    def test_a_bounded_or_foreground_command_is_silent(self):
        for command in ("make && echo ok", "x 2>&1 | tail", "x &> log", "sleep 1",
                        "timeout 60 bash loop.sh", "timeout 9 sh -c 'while :; do sleep 1; done'",
                        "while read line; do echo $line; done < f", "echo 'nohup x &'",
                        "git commit -m 'Run a & b'", "a & wait"):
            with self.subTest(command=command):
                self.assertSilent(command)


class WorktreePool(Repository):
    settings = {**FLOW, "worktreeGuard": True}

    def slot(self, n=3):
        return self.root.parent / f"{self.root.name}-slot-{n}"

    def test_outside_the_pool_is_denied_with_the_guard(self):
        for command in ("git worktree add /tmp/x", "git worktree add ../outro-nome",
                        f"git worktree add -b plan/x {self.root.parent}/scratch/wt origin/develop",
                        "git worktree add ../repo-slot-3x", "git worktree add ../repo-slot-",
                        "git worktree add ~/wt", "git worktree add ../other-slot-3",
                        f"git worktree add {self.root}-slot-3/nested"):
            with self.subTest(command=command):
                self.assertDenied(command, "/quenching-git branch")

    def test_a_slot_passes_from_every_directory_form(self):
        slot = self.slot()
        for command in (f"git worktree add {slot} -b plan/x origin/develop",
                        "git worktree add ../repo-slot-3 -b plan/x origin/develop",
                        f"git -C {self.root} worktree add {slot}",
                        f"cd {self.root} && git worktree add ../repo-slot-12",
                        "git worktree list", "git worktree remove ../x",
                        'echo "git worktree add /tmp/x"',
                        "git worktree add $WHERE", "git worktree add `pwd`/x"):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_a_slot_is_resolved_from_inside_another_slot(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "one")
        git(self.root, "worktree", "add", "-q", "-b", "plan/y", str(self.slot(1)))
        install(self.slot(1), git=self.settings)
        self.assertSilent("git worktree add ../repo-slot-2", cwd=self.slot(1))
        self.assertDenied("git worktree add ../elsewhere", "slot of this repository",
                          cwd=self.slot(1))

    def test_detach_is_denied_even_in_a_slot(self):
        for command in (f"git worktree add --detach {self.slot()}",
                        f"git worktree add -d {self.slot()}",
                        "git worktree add ../repo-slot-3 --detach origin/develop"):
            with self.subTest(command=command):
                self.assertDenied(command, "--detach")

    def test_the_red_proof_worktree_is_exempt_and_nothing_else_under_quenching(self):
        for command in ("git worktree add --detach .quenching/red origin/develop",
                        f"git worktree add --detach {self.root}/.quenching/red develop"):
            with self.subTest(command=command):
                self.assertSilent(command)
        self.assertDenied("git worktree add --detach .quenching/other develop", "--detach")
        self.assertDenied("git worktree add .quenching/red/x develop", "slot of this repository")

    def test_without_the_key_it_only_warns(self):
        self.declare(FLOW)
        self.assertWarned("git worktree add /tmp/x", "shared.git.worktreeGuard")
        self.assertWarned(f"git worktree add --detach {self.slot()}", "--detach")
        self.assertSilent(f"git worktree add {self.slot()}")


class SecretCopies(Repository):
    def test_a_secret_leaving_the_checkout_is_warned(self):
        for command in ("cp .env ../outro/.env", "ln -s $PWD/.env /tmp/wt/.env",
                        "rsync .env.local /tmp/out/", "cp -p .env /tmp", "mv .env ~/x",
                        "install -m 600 .env /tmp/wt/.env", "cp -t /tmp .env",
                        "rsync .env host:/srv/app/", f"cd {self.root}/.. && cd repo && cp .env /tmp"):
            with self.subTest(command=command):
                self.assertWarned(command, "shared.sharedPaths")

    def test_what_stays_or_only_mentions_it_is_silent(self):
        for command in ("cp .env.example .env", "cp .env.sample /tmp/x", "cp .env .env.bak",
                        "cp .env sub/dir/.env", f"cp .env {self.root}/other", "cp config.json /tmp",
                        'echo "cp .env /tmp"', "git commit -m 'cp .env /tmp'",
                        "cat <<'EOF'\ncp .env /tmp\nEOF", "cp .env $DEST", "cat .env",
                        "git add .env.example"):
            with self.subTest(command=command):
                self.assertSilent(command)


def load_body(name):
    spec = importlib.util.spec_from_file_location(name, HANDLER)
    body = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(body)
    return body


class SlotRuleConformance(unittest.TestCase):
    """The copy in the hook body must answer as `slots._slot_pattern` and `survey` do."""

    def test_the_copy_answers_as_the_quenching_rule(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import slots
        body = load_body("guard_shell_body")
        with tempfile.TemporaryDirectory() as holder:
            primary = str(pathlib.Path(holder, "repo"))
            parent = pathlib.Path(primary).resolve().parent
            for name in ("repo-slot-1", "repo-slot-12", "repo-slot-", "repo-slot-1x", "repo-slotx-1",
                         "other-slot-1", "repo", "repo.worktrees/x", "repo/repo-slot-1",
                         "x/../repo-slot-2"):
                path = str(pathlib.Path(holder, name))
                real = pathlib.Path(path).resolve()
                expected = (slots._slot_pattern(primary).match(real.name) is not None
                            and real.parent == parent)
                with self.subTest(name=name):
                    self.assertEqual(expected, body.is_slot_path(primary, path))


class NoMatchCost(unittest.TestCase):
    def test_a_command_outside_the_prefilter_opens_nothing(self):
        body = load_body("guard_shell_cost")
        for command in ("ls -la src; cat README.md", "cp a.cfg ../b.cfg", "cat .sh_envrc"):
            raw = json.dumps({"tool_input": {"command": command}, "cwd": "/"})
            with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen, \
                    mock.patch("builtins.open") as opened, mock.patch("os.stat") as stat:
                self.assertEqual({}, body.decide(raw))
            for spy in (run, popen, opened, stat):
                spy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
