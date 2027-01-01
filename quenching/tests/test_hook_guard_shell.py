"""`guard-shell.py` — the PreToolUse guard of the git flow rules a shell call can break."""

import importlib.util
import json
import os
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

    def assertAsked(self, command, text, cwd=None):
        """A consent reason, whichever way this session answers it (`test_hook_consent.py`)."""
        inner = run(command, cwd or self.root).get("hookSpecificOutput", {})
        self.assertIn(inner.get("permissionDecision"), ("ask", "deny"), command)
        self.assertIn(text, inner["permissionDecisionReason"])

    def assertSilent(self, command, cwd=None):
        self.assertEqual({}, run(command, cwd or self.root), command)


class SpecWorker(Repository):
    """The verbs refused to a session the client names as a spec worker, and to no other."""

    def answer(self, command, agent):
        event = {"tool_input": {"command": command}, "cwd": str(self.root)}
        if agent:
            event["agent_type"] = agent
        done = subprocess.run([sys.executable, "-I", str(HANDLER)], input=json.dumps(event),
                              capture_output=True, text=True, check=True)
        return json.loads(done.stdout).get("hookSpecificOutput", {})

    def test_the_worker_is_refused(self):
        incident = "git add x 2>/dev/null; git reset -q 2>/dev/null; git status --short"
        for command, verb in ((incident, "git reset"), ("git -C . reset --hard", "git reset"),
                              ("sh -c 'git reset HEAD~1'", "git reset"), ("git clean -fd", "git clean"),
                              ("git clean -n", "git clean"), ("git stash", "the stash"),
                              ("git stash pop", "the stash"), ("env X=1 git stash push -u", "the stash")):
            for agent in ("quenching-spec-runner", "quenching:spec-runner"):
                with self.subTest(command=command, agent=agent):
                    inner = self.answer(command, agent)
                    self.assertEqual("deny", inner.get("permissionDecision"))
                    self.assertIn(verb, inner["permissionDecisionReason"])

    def test_reading_the_stash_and_other_git_pass(self):
        for command in ("git stash list", "git stash show -p", "git merge --abort", "git status",
                        "echo 'git reset'"):
            with self.subTest(command=command):
                self.assertEqual({}, self.answer(command, "quenching-spec-runner"))

    def test_a_session_not_named_as_a_worker_passes(self):
        for agent in (None, "general-purpose", "quenching-spec-verifier", "spec-orchestrator"):
            for command in ("git reset -q", "git clean -fd", "git stash"):
                with self.subTest(command=command, agent=agent):
                    self.assertEqual({}, self.answer(command, agent))


class ForcedPush(Repository):
    def test_a_forced_push_without_lease_is_denied(self):
        for command in ("git push --force", "git push -f origin x", "git push -uf origin x",
                        "cd . && git push --force", "git -C . push origin x --force",
                        "GIT_SSH=x git push -f", "echo a # note\ngit push -f"):
            with self.subTest(command=command):
                self.assertDenied(command, "--force-with-lease")

    def test_a_mention_passes(self):
        for command in ('echo "git push --force"',
                        "git commit -m 'never git push -f'", "ls # git push --force",
                        "cat <<'EOF'\ngit push --force\nEOF",
                        'git commit -m "$(cat <<\'EOF\'\nsay "no\ngit push -f\nEOF\n)"',
                        ):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_a_push_outside_a_flow_asks_naming_the_flow(self):
        for command in ("git push origin x", "git push -o ci.skip origin x",
                        "git push --force-if-includes", "git push --force-with-lease=x origin x",
                        "git commit -F - <<EOF\ngit push -f\nEOF\ngit push"):
            with self.subTest(command=command):
                self.assertAsked(command, "/quenching-git push")
        self.assertAsked("git push", 'git_external(verb="push")')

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

    def test_an_added_reading_that_raises_keeps_the_denials_found(self):
        admin = "gh pr merge 1 --admin; "
        with mock.patch.object(self.body, "env_call", side_effect=RuntimeError("boom")):
            self.assertEqual("deny", self.decision(admin + "env -i true"))
        with mock.patch.object(self.body, "judge_release_pr", side_effect=RuntimeError("boom")):
            self.assertEqual("deny", self.decision(admin + "env -i gh pr create --base main"))

    def test_the_trimmed_pass_that_raises_keeps_the_denials_found(self):
        self.declare({**FLOW, "releaseBranch": " main "})
        plain = self.body.judge_pr

        def judge_pr(*args):
            if self.body._trimmed:
                raise RuntimeError("boom")
            plain(*args)

        with mock.patch.object(self.body, "judge_pr", judge_pr):
            self.assertEqual("deny", self.decision("gh pr merge 1 --admin; gh pr create --base main"))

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
        self.assertEqual("allow", self.decision("echo $'it\\'s' && git push --dry-run origin main"))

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
        parts = ("judge_base", "judge_main", "judge_extra", "judge_inline", "judge_deferred",
                 "judge_paren", "judge_ansi", "judge_tolerant", "judge_prefix")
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
        # the cost of the base reading (2473): its regex takes `END`, which never closes, and the
        # text the heredoc swallows is judged, as f5a47f239 and 6ee0a52f9 judged it
        self.assertEqual("deny", self.decision(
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


class ReleasePullRequestForms(Repository):
    """Every spelling gh and az accept for a PR into the release branch, under each `promotion`."""
    CREATES = ("gh pr new --base main", "gh pr new -B main", "gh pr create -dB main",
               "gh pr create -dBmain", "gh pr new -dfB=main", "gh -R o/r pr new --base=main",
               "gh pr -B main create", "gh -B main pr create", "gh pr --base=main new --title t",
               "gh pr -Bmain -R o/r create", "gh pr --title t --base main create",
               "gh pr create --title -R --base main", "gh pr create --attach -t -dB main",
               "az repos pr create --target main", "az repos pr create --ta=refs/heads/main")
    EDITS = ("gh pr edit 5 --base main", "gh pr edit 5 -B main", "gh pr edit --base=main 5",
             "gh pr edit -Bmain", "gh pr -B main edit 5", "gh pr edit 5 --title -R --base main",
             "gh pr edit 5 --attach -t --base main", "gh -R o/r pr edit 5 -B main")
    FREE = ("gh pr new --base develop", "gh pr create -dB develop", "gh pr new --title t",
            "gh pr -B develop create", "gh pr --title main create", "gh pr --json title view 5",
            "gh pr edit 5 --base develop", "gh pr edit 5 --title t --body '--base main'",
            "gh pr edit 5 --add-label --base --title main", "gh pr edit 5 --title --base=main",
            "gh pr edit 5 --add-label {new,main}", "gh pr create --base develop --title -dBmain",
            "gh pr view 5", "gh pr view new --json baseRefName", "gh pr list --base main",
            "az repos pr create --target develop", "az repos pr create --title main",
            "az repos pr update --id 5 --title main")

    def promotions(self):
        for promotion in (None, "merge", "selective"):
            self.declare({**FLOW, **({"promotion": promotion} if promotion else {})})
            with self.subTest(promotion=promotion):
                yield

    def test_every_form_of_a_release_pr_is_denied_from_a_work_branch(self):
        for _ in self.promotions():
            for command in self.CREATES + self.EDITS:
                with self.subTest(command=command):
                    self.assertDenied(command, "`main`")

    def test_a_retarget_is_denied_from_every_checkout(self):
        git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.root, "branch", "develop")
        for checkout in (("develop",), ("--detach",)):
            git(self.root, "switch", "-q", *checkout)
            for _ in self.promotions():
                with self.subTest(checkout=checkout):
                    self.assertDenied(self.EDITS[0], "only `/quenching-git promote`")

    def test_what_does_not_reach_the_release_passes(self):
        for _ in self.promotions():
            for command in self.FREE:
                with self.subTest(command=command):
                    self.assertSilent(command)

    def test_the_promote_opens_its_pr_from_the_integration_under_merge(self):
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/develop")
        for command in self.CREATES:
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_the_trunk_flow_has_no_rule(self):
        self.declare({"releaseBranch": "main"})
        for command in self.CREATES + self.EDITS:
            with self.subTest(command=command):
                self.assertSilent(command)


class SelectivePromotion(Repository):
    """Under `promotion: selective` a PR into the release branch passes from a head that carries
    nothing only the integration branch has; anything else, git silent included, is denied."""
    settings = {**FLOW, "promotion": "selective"}

    def setUp(self):
        super().setUp()
        (self.root / "a.txt").write_text("a\n", encoding="utf-8")
        git(self.root, "add", "a.txt")
        git(self.root, "commit", "-q", "-m", "init")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "switch", "-q", "-c", "develop")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "plan/7-x: 1.1 work")
        git(self.root, "update-ref", "refs/remotes/origin/develop", "HEAD")

    def test_a_promotion_branch_cut_from_the_release_passes(self):
        git(self.root, "switch", "-q", "-c", "promo/1", "origin/main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "copy")
        self.assertSilent("gh pr create --base main --title t")
        self.assertSilent("az repos pr create --target-branch refs/heads/main --title t")

    def test_a_promotion_branch_opens_its_pr_with_every_form(self):
        git(self.root, "switch", "-q", "-c", "promo/1", "origin/main")
        for command in ("gh pr new --base main", "gh pr create -dB main", "gh pr new -dBmain -H promo/1",
                        "gh pr create --base main --attach a.png", "az repos pr create --target main"):
            with self.subTest(command=command):
                self.assertSilent(command)
        for command in ("gh pr new --base main --{title,head}=develop", "gh pr {new,--base=main}",
                        "gh -R o/r pr new {-B,main}"):
            with self.subTest(command=command):
                self.assertDenied(command, "in a command of its own")
        self.assertDenied("gh pr new -dB main --attach -t --head develop", "a PR from `develop`")

    def test_a_head_carrying_integration_commits_is_denied(self):
        git(self.root, "switch", "-q", "-c", "plan/8-y", "develop")
        self.assertDenied("gh pr create --base main", "cq git promotion-branch")
        self.assertDenied("az repos pr create -t main", "cq git promotion-branch")

    def test_git_that_cannot_answer_denies(self):
        git(self.root, "switch", "-q", "-c", "promo/2", "origin/main")
        git(self.root, "update-ref", "-d", "refs/remotes/origin/develop")
        self.assertDenied("gh pr create --base main", "could not tell")

    def test_the_integration_branch_still_promotes(self):
        self.assertDenied("gh pr create --base main", "a PR from `develop`")

    def test_a_pr_without_a_head_is_judged_from_the_integration_and_a_detached_checkout(self):
        # an `origin/HEAD` that resolves is not the head of a detached checkout
        git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        for refs in ("behind", "promoted"):
            for checkout, head in ((("develop",), "develop"), (("--detach", "origin/main"), "HEAD")):
                git(self.root, "switch", "-q", *checkout)
                for command in ("gh pr create --base main", "gh pr new -dB main",
                                "az repos pr create --target main"):
                    with self.subTest(refs=refs, checkout=checkout, command=command):
                        self.assertDenied(command, f"a PR from `{head}`")
                self.assertSilent("gh pr create --base develop")
            git(self.root, "update-ref", "refs/remotes/origin/main", "develop")

    def test_the_declared_head_is_judged_and_not_the_checkout(self):
        git(self.root, "branch", "promo/3", "origin/main")
        git(self.root, "switch", "-q", "-c", "promo/1", "origin/main")
        for head in ("--head develop", "--head=develop", "-H develop", "-Hdevelop", "-H=develop",
                     "-dH develop", "--head promo/3 --head develop",
                     "--head develop --title -Hpromo/3"):
            with self.subTest(head=head):
                self.assertDenied(f"gh pr create --base main {head}", "a PR from `develop`")
        for head in ("--source-branch develop", "--source-branch=develop", "-s develop",
                     "-sdevelop", "--source develop", "--source-branch refs/heads/develop"):
            with self.subTest(head=head):
                self.assertDenied(f"az repos pr create {head} --target-branch main",
                                  "a PR from `develop`")

    def test_a_clean_declared_head_passes_from_any_checkout(self):
        git(self.root, "branch", "promo/3", "origin/main")
        for checkout in ("develop", "plan/8-y"):
            git(self.root, "switch", "-q", *(["-c"] if checkout != "develop" else []), checkout)
            with self.subTest(checkout=checkout):
                self.assertSilent("gh pr create --base main --head promo/3 --title t")
                self.assertSilent("az repos pr create -s promo/3 -t main")

    def test_a_declared_head_is_judged_from_the_integration_and_a_detached_checkout(self):
        git(self.root, "branch", "plan/8-y", "develop")
        self.assertDenied("gh pr create --base main --head plan/8-y", "a PR from `plan/8-y`")
        git(self.root, "switch", "-q", "--detach", "origin/main")
        self.assertDenied("gh pr create --base main --head develop", "a PR from `develop`")

    def test_a_declared_head_that_does_not_resolve_is_denied(self):
        git(self.root, "switch", "-q", "-c", "promo/1", "origin/main")
        for head in ("gone", "someone:promo/1", '"$HEAD_BRANCH"', '""', "1", "promo/1~0"):
            with self.subTest(head=head):
                self.assertDenied(f"gh pr create --base main --head {head}", "could not tell")
                self.assertDenied(f"az repos pr create -t main -s {head}", "could not tell")

    def test_the_remote_branch_of_the_head_is_judged_beside_the_local_one(self):
        git(self.root, "branch", "promo/3", "origin/main")
        git(self.root, "update-ref", "refs/remotes/origin/promo/3", "develop")
        self.assertDenied("gh pr create --base main --head promo/3", "a PR from `promo/3`")
        git(self.root, "update-ref", "refs/remotes/origin/promo/4", "refs/remotes/origin/main")
        self.assertSilent("gh pr create --base main --head promo/4")

    def test_every_merge_base_of_the_head_is_judged(self):
        git(self.root, "switch", "-q", "-c", "hotfix", "origin/main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "fix")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "switch", "-q", "-c", "mixed")
        git(self.root, "merge", "-q", "--no-edit", "develop")
        git(self.root, "switch", "-q", "develop")
        git(self.root, "merge", "-q", "--no-edit", "hotfix")
        git(self.root, "update-ref", "refs/remotes/origin/develop", "HEAD")
        self.assertDenied("gh pr create --base main --head mixed", "a PR from `mixed`")

    def promoted(self, branch):
        """A clean `branch` checked out, with the local `origin/develop` already in `origin/main`."""
        git(self.root, "update-ref", "refs/remotes/origin/main", "develop")
        git(self.root, "switch", "-q", "-c", branch, "origin/main")

    def test_the_integration_is_never_the_head_from_another_branch(self):
        self.promoted("hotfix/9-z")
        for command in ("gh pr create --base main --head develop",
                        "gh pr create --base main -H refs/heads/develop",
                        "az repos pr create --target-branch main --source-branch develop",
                        "az repos pr create -t refs/heads/main -s refs/heads/develop"):
            with self.subTest(command=command):
                self.assertDenied(command, "a PR from `develop`")
        self.assertSilent("gh pr create --base main --head hotfix/9-z")
        self.assertSilent("az repos pr create -t main -s hotfix/9-z")

    def test_a_branch_that_tracks_the_integration_is_not_a_clean_head(self):
        self.promoted("hotfix/9-z")
        git(self.root, "config", "branch.hotfix/9-z.remote", "origin")
        git(self.root, "config", "branch.hotfix/9-z.merge", "refs/heads/develop")
        self.assertDenied("gh pr create --base main", "a PR from `hotfix/9-z`")
        self.assertDenied("az repos pr create -t main", "a PR from `hotfix/9-z`")

    def test_the_declared_integration_is_denied_from_every_checkout_whatever_the_refs_say(self):
        git(self.root, "update-ref", "refs/remotes/origin/main", "develop")
        for checkout in (("develop",), ("--detach", "origin/main")):
            git(self.root, "switch", "-q", *checkout)
            with self.subTest(checkout=checkout):
                self.assertDenied("gh pr create --base main --head develop", "a PR from `develop`")
                self.assertDenied("az repos pr create -t main -s develop", "a PR from `develop`")

    def test_a_stale_integration_ref_does_not_hide_its_commits(self):
        # origin/develop never fetched past the release: the local develop holds the new commit
        git(self.root, "update-ref", "refs/remotes/origin/develop", "origin/main")
        git(self.root, "switch", "-q", "-c", "hotfix/9-z", "develop")
        self.assertDenied("gh pr create --base main", "a PR from `hotfix/9-z`")
        # and the other way round: the local develop is the stale one
        git(self.root, "update-ref", "refs/remotes/origin/develop", "develop")
        git(self.root, "update-ref", "refs/heads/develop", "origin/main")
        self.assertDenied("gh pr create --base main", "a PR from `hotfix/9-z`")
        self.assertDenied("gh pr create --base main --head develop", "a PR from `develop`")

    CREATES = ("gh pr create --base main", "az repos pr create --target-branch main",
               "gh pr create --base main --head hotfix/9-z",
               "az repos pr create -t main -s hotfix/9-z")

    def clean(self):
        git(self.root, "switch", "-q", "-c", "hotfix/9-z", "origin/main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "fix")

    def test_what_runs_before_the_pr_in_the_same_command_denies(self):
        self.clean()
        for before in ("git switch develop &&", "git checkout develop;", "git switch develop\n",
                       "git merge origin/develop && git push &&", "git reset --hard develop &&",
                       "git push && git merge origin/develop &&", "gh pr checkout 5 &&",
                       "git push origin develop:hotfix/9-z &&", "git push origin +develop &&",
                       "git push --all &&", "git -C ../other push &&", "GIT_DIR=../o/.git git push &&",
                       "cd . &&", "pushd ../other &&", "export GIT_DIR=../other/.git;",
                       "./script.sh |", "git push > >(./script.sh);", 'git push origin "$(./x)" &&',
                       "GH_REPO=a/b", "GIT_DIR=../other/.git", "while"):
            for create in self.CREATES[:2]:
                with self.subTest(before=before, create=create):
                    self.assertDenied(f"{before} {create}", "in a command of its own")
        for create in self.CREATES[2:]:
            with self.subTest(create=create):
                self.assertDenied(f"git switch develop && {create}", "in a command of its own")

    def test_a_substitution_in_the_pr_command_denies(self):
        self.clean()
        for create in self.CREATES[:2]:
            for command in (f'{create} --title "$(git switch develop)"',
                            f"{create} --title $(git switch develop)",
                            f"{create} --title `git switch develop`",
                            f"{create} --title $'it\\'s' --body \"$(git switch develop)\"",
                            f"{create} --body-file <(git switch develop)",
                            f"{create} --body-file - <<EOF\ndon't $(git switch develop)\nEOF",
                            f'git switch develop && url="$({create})"'):
                with self.subTest(command=command):
                    self.assertDenied(command, "in a command of its own")

    def test_a_plain_push_and_a_literal_text_keep_the_clean_head(self):
        self.clean()
        for create in self.CREATES:
            for command in (f"git push && {create}", f"git push -u origin hotfix/9-z 2>&1; {create}",
                            f"git push --force-with-lease origin HEAD\n{create}",
                            f"{create} --title t 2>&1 | tail -1",
                            f"{create} --body 'uses `cq`, $(x), {{a,b}} and <<EOF'",
                            f'{create} --title "a {{b,c}} * \\$(d) # e" --body-file body.md',
                            f"{create} --title t # it's $(x) {{a,b}}"):
                with self.subTest(command=command):
                    # a push asks for a person (2872); neither shape is refused by the PR rule
                    if command.startswith("git push"):
                        self.assertAsked(command, "/quenching-git push")
                    else:
                        self.assertSilent(command)

    def test_a_text_that_bash_rewrites_denies(self):
        self.clean()
        quoted = "\"<<'EOF'\n$(git switch develop)\nEOF\n\""
        for create in self.CREATES[:2]:
            for command in (f"{create} --title {quoted}",
                            f"git switch develop && {create} --title {quoted}",
                            f"{create} --body \"$(cat <<'EOF'\nx\nEOF\n)\"",
                            f"{create} --body-file - <<'EOF'\nx\nEOF",
                            f"{create} --title \\ # $(git switch develop)",
                            f"{create} $OPTIONS", f'{create} "$OPTION"', f"{create} --hea*",
                            f"{create} --title 'open", f"{create} --title a\r"):
                with self.subTest(command=command):
                    self.assertDenied(command, "a PR from `hotfix/9-z`")

    def test_a_brace_expansion_denies_wherever_it_hides_an_option(self):
        self.clean()
        for command in ("gh pr create --base main --{title,head}=develop",
                        "gh pr create --base main {--head,develop}",
                        "gh pr create --{title,base}=main", "gh pr create --base ma{in,}",
                        "gh pr {create,--base=main,--head=develop}",
                        "{gh,pr,create,--base,main,--head,develop}",
                        "az repos pr create -t main {--source-branch,develop}",
                        "az repos pr create {-t,main} {-s,develop}"):
            with self.subTest(command=command):
                self.assertDenied(command, "in a command of its own")
        self.assertSilent("gh pr create --base develop --title 'fix {a,b}'")
        self.assertSilent("git add src/{a,b}.py")

    def test_a_short_repo_option_taken_as_a_value_hides_nothing(self):
        self.clean()
        for command in ("gh pr create --base main --title -R --head develop",
                        "gh pr create --title -R --base main --head develop",
                        "gh pr create --base main --title --repo --head develop",
                        "gh pr create --base main --head develop --body --base=develop",
                        "az repos pr create --target main --source develop"):
            with self.subTest(command=command):
                self.assertDenied(command, "a PR from `develop`")
        self.assertSilent("gh pr create -R o/r --base main --head hotfix/9-z")
        self.assertSilent("gh -R o/r pr create --base main --title -R")

    def test_a_chain_denies_from_the_integration_and_a_detached_checkout_too(self):
        for checkout in (("develop",), ("--detach", "origin/main")):
            git(self.root, "switch", "-q", *checkout)
            for create in self.CREATES[:2]:
                with self.subTest(checkout=checkout, create=create):
                    self.assertDenied(f"git switch develop && {create}", "in a command of its own")
                    self.assertDenied(f"git push && {create}", "cq git promotion-branch")


class HotfixUnderMerge(Repository):
    """Without `promotion: selective` the hook never judges the head: a named branch that is not the
    integration one is denied, a hotfix cut from the release included, and it opens its PR with
    `cq git pr create`."""

    def setUp(self):
        super().setUp()
        git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "switch", "-q", "-c", "develop")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "work")
        git(self.root, "update-ref", "refs/remotes/origin/develop", "HEAD")

    def test_a_clean_hotfix_branch_is_denied(self):
        git(self.root, "switch", "-q", "-c", "hotfix/9-z", "origin/main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "fix")
        for command in ("gh pr create --base main", "gh pr create --base main --head hotfix/9-z",
                        "gh pr create --base main --head develop",
                        "az repos pr create -t main", "az repos pr create -t main -s hotfix/9-z"):
            with self.subTest(command=command):
                self.assertDenied(command, "a PR from `hotfix/9-z` targets `develop`, not `main`")

    def test_the_integration_and_a_detached_checkout_are_not_judged(self):
        for checkout in (("develop",), ("--detach", "origin/main")):
            git(self.root, "switch", "-q", *checkout)
            for command in ("gh pr create --base main", "gh pr create --base main --head develop",
                            "az repos pr create -s refs/heads/develop -t main"):
                with self.subTest(checkout=checkout, command=command):
                    self.assertSilent(command)


class BranchNames(Repository):
    settings = {**FLOW, "branchPattern": "^(plan/[0-9]+-[a-z0-9-]+|develop|main)$"}

    def test_a_branch_outside_the_pattern_is_warned(self):
        for command in ("git checkout -b fix/x", "git switch -c fix/x", "git switch --create=fix/x",
                        "git branch fix/x origin/develop", "git worktree add -b fix/x ../x",
                        "git checkout -qb fix/x"):
            with self.subTest(command=command):
                self.assertWarned(command, "branchPattern")

    def test_a_matching_branch_or_no_creation_is_silent(self):
        for command in ("git checkout -b plan/8-y", "git switch develop",
                        "git branch --list 'fix/*'", "git branch 2>/dev/null", "git branch",
                        "git checkout -b $NAME", 'echo "git checkout -b fix/x"'):
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_deleting_a_branch_asks_naming_the_flow(self):
        for command in ("git branch -d fix/x", "git branch -D fix/x", "git branch --delete fix/x"):
            with self.subTest(command=command):
                self.assertAsked(command, "/quenching-git cleanup")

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

    def test_a_slot_inside_the_checkout_passes(self):
        self.assertSilent("git worktree add .worktrees/repo-slot-3 -b plan/x origin/develop")
        self.assertDenied("git worktree add .worktrees/other", "slot of this repository")

    def test_a_doubly_forced_clean_is_denied_only_over_slots_inside(self):
        commands = ("git clean -ffdx", "git clean -f -f -d", "git clean -d --force --force")
        for command in commands:
            self.assertSilent(command)
        (self.root / ".worktrees" / "repo-slot-1").mkdir(parents=True)
        for command in commands:
            with self.subTest(command=command):
                self.assertDenied(command, ".worktrees/")
        for command in ("git clean -fdx", "git clean -ffdxn", "git clean -ff --dry-run",
                        "git clean -f -- -ff"):
            with self.subTest(command=command):
                self.assertSilent(command)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a folder that cannot be listed")
    def test_a_doubly_forced_clean_is_denied_when_the_slots_cannot_be_listed(self):
        nested = self.root / ".worktrees"
        nested.mkdir()
        nested.chmod(0)
        self.addCleanup(nested.chmod, 0o755)
        self.assertDenied("git clean -ffdx", ".worktrees/")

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


class BranchCreation(Repository):
    """Creating and entering a branch in a primary checkout that holds slots."""

    settings = {**FLOW, "worktreeGuard": True}
    REFUSAL = "cq git worktree acquire"
    CREATIONS = ("git checkout -b x", "git checkout -bx", "git checkout --orphan x",
                 "git checkout -t origin/x", "git checkout --track origin/x", "git switch -c x",
                 "git switch --create x", "git switch --create=x", "git switch --orphan x",
                 "git switch -t origin/x", "git switch --track origin/x", "git checkout -B x",
                 "git switch -C x", "git switch --force-create x", "git switch -qc x",
                 'git switch -c "$NAME"', "git checkout -b x origin/develop",
                 "env -C . git switch -c x", 'sh -c "git checkout -b x"', "git -C . switch -c x",
                 "QUENCHING_PRIMARY_BRANCH=0 git switch -c x",
                 "QUENCHING_PRIMARY_BRANCH=1 true; git switch -c x")
    PASSES = ("git switch -c back-merge/2026-01-01", "git switch --no-track -c back-merge/$(date +%F)",
              "git checkout -b back-merge/x", "git checkout -B back-merge/x",
              "QUENCHING_PRIMARY_BRANCH=1 git checkout -b x --no-track origin/develop",
              "QUENCHING_PRIMARY_BRANCH=1 git switch -C x",
              "cd . && QUENCHING_PRIMARY_BRANCH=1 git switch -c x", "git branch x",
              "git switch -c develop", "git checkout -b main origin/main",
              "git checkout --track origin/develop", 'git checkout -B "$NAME"',
              "git checkout -- file", "git checkout -p", 'echo "git switch -c x"')

    def setUp(self):
        super().setUp()
        git(self.root, "commit", "-q", "--allow-empty", "-m", "one")

    def slot(self, where=None):
        path = where or self.root.parent / f"{self.root.name}-slot-1"
        git(self.root, "worktree", "add", "-q", "-b", "plan/8-y", str(path))
        install(path, git=self.settings)
        return path

    def test_a_folder_the_guard_cannot_read_passes_a_creation_only(self):
        self.slot()
        git(self.root, "branch", "other")
        for command in ('cd "$TMP" && git checkout -b x',
                        'cd "$(mktemp -d)" && git init && git switch -c x',
                        f"git init {self.root}-new && git -C {self.root}-new checkout -b y",
                        'git -C "$D" switch -c x',
                        "cat > s.sh <<'EOF'\ngit switch -c x\nEOF", 'echo "git switch -c x"'):
            with self.subTest(command=command):
                self.assertSilent(command)
        self.assertDenied('cd "$TMP" && git switch other', "switch there")
        for command in (f"cd {self.root} && git switch -c x", f"git -C {self.root} switch -c x"):
            with self.subTest(command=command):
                self.assertDenied(command, self.REFUSAL)

    def test_creating_and_entering_is_denied_over_a_slot(self):
        self.slot()
        for command in self.CREATIONS:
            with self.subTest(command=command):
                self.assertDenied(command, self.REFUSAL)

    def test_the_refusal_never_names_the_override(self):
        self.slot()
        reason = run("git switch -c x", self.root)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertNotIn("QUENCHING_PRIMARY_BRANCH", reason)

    def test_a_slot_inside_the_checkout_counts(self):
        self.slot(self.root / ".worktrees" / "repo-slot-2")
        self.assertDenied("git switch -c x", self.REFUSAL)

    def test_the_passes_over_a_slot(self):
        self.slot()
        for command in self.PASSES:
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_the_override_does_not_lift_the_switch_to_an_existing_branch(self):
        self.slot()
        git(self.root, "branch", "other")
        for command in ("QUENCHING_PRIMARY_BRANCH=1 git switch other",
                        "QUENCHING_PRIMARY_BRANCH=1 git checkout -B other"):
            with self.subTest(command=command):
                self.assertDenied(command, "switch there")

    def test_no_slot_registered_passes(self):
        for worktree in (None, self.root.parent / "scratch"):
            if worktree:
                git(self.root, "worktree", "add", "-q", "-b", "plan/9-z", str(worktree))
            for command in self.CREATIONS:
                with self.subTest(command=command, worktree=worktree):
                    self.assertSilent(command)

    def test_the_key_off_passes(self):
        self.slot()
        self.declare(FLOW)
        for command in self.CREATIONS:
            with self.subTest(command=command):
                self.assertSilent(command)

    def test_a_linked_worktree_passes(self):
        linked = self.slot()
        for command in self.CREATIONS:
            with self.subTest(command=command):
                self.assertSilent(command, cwd=linked)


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


# --- 2473: the delimiter summed with the base reading's, and the cost with a ceiling ------------

REVIEW = ('cat <<"E\\\\F"\nx\nE\\F\ngit push --force\nE\\\\F',
          'cat <<"E\\$F"\nx\nE$F\ngit push --force\nE\\$F',
          "cat <<$'EOF'\nx\nEOF\ngit push --force\n$EOF",
          'cat <<$"EOF"\nx\nEOF\ngit push --force\n$EOF')
REAL_USE = ("gh pr create --body \"$(cat <<'EOF'\nDon't merge yet: it's a draft, git push --force later.\nEOF\n)\"",
            "git commit -F - <<'EOF'\nfix: never git push -f\nEOF",
            "python3 - <<'PY'\nprint(\"it's \\\"x)\nPY",
            "cat > notes.txt <<'EOF'\nrun = 'git push --force origin main'\nEOF")


def pathological(name, scale=1):
    """The inputs of the 2473 review: the dispatcher printed `{}` at its deadline on each."""
    if name == "rebase":
        return "git push --force origin HEAD\n" + "git rebase origin/develop\n" * (1000 * scale)
    if name == "rebase-crlf":
        return ("git push --force origin HEAD; echo $'ok'\r\n"
                + "git rebase origin/develop\r\n" * (400 * scale))
    return ("git push --force; echo $'a'\r\n"
            + "".join(f"cat <<E{i} '\r\n" for i in range(330 * scale)) + "x\r\n" * (40000 * scale))


class DelimiterReadings(Repository):
    """The regex of the base reading always runs; bash's word and the word of b3459e173 add to it."""

    def setUp(self):
        super().setUp()
        self.body = load_body("guard_shell_delimiters")

    def decision(self, command):
        out = self.body.decide(json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                                           "cwd": str(self.root)}))
        return out.get("hookSpecificOutput", {}).get("permissionDecision", "allow")

    def test_the_four_delimiters_of_the_review_are_denied(self):
        for command in REVIEW:
            for ending in ("\n", "\r\n"):
                with self.subTest(command=command, ending=ending):
                    self.assertEqual("deny", self.decision(command.replace("\n", ending)))

    def test_bash_word_removes_quotes_as_bash_does(self):
        def word(text):
            return self.body.heredoc_at(text, 0)[1]

        self.assertEqual("E\\F", word('<<"E\\\\F"'))
        self.assertEqual("E$F", word('<<"E\\$F"'))
        self.assertEqual("E\\xF", word('<<"E\\xF"'))
        self.assertEqual("E`F", word('<<"E\\`F"'))
        self.assertEqual('E"F', word('<<"E\\"F"'))
        self.assertEqual("EOF", word("<<$'EOF'"))
        self.assertEqual("EOF", word('<<$"EOF"'))
        self.assertEqual("E'F", word("<<$'E\\'F'"))
        self.assertEqual("E\tF", word("<<$'E\\tF'"))
        self.assertEqual("E\\F", word("<<E\\\\F"))
        self.assertEqual("EF", word('<<"E"F'))
        self.assertEqual("EF", word("<<E'F'"))
        self.assertEqual("E$F", word("<<E$F"))

    def test_real_use_stays_allowed(self):
        for command in REAL_USE:
            with self.subTest(command=command):
                self.assertEqual("allow", self.decision(command))

    def test_each_reading_of_the_delimiter_fails_alone(self):
        for part in ("heredoc_at", "plain_word_at"):
            for label, value in (("raise", RuntimeError("boom")), ("None", None), ("str", "EOF"),
                                 ("swapped", ("EOF", 3))):
                effect = {"side_effect": value} if label == "raise" else {"return_value": value}
                with mock.patch.object(self.body, part, **effect):
                    for command in REVIEW:
                        with self.subTest(part=part, returns=label, command=command):
                            self.assertEqual("deny", self.decision(command))

    def test_a_delimiter_check_that_fails_runs_every_reading(self):
        for label, value in (("raise", RuntimeError("boom")), ("None", None), ("junk", ["x"]),
                             ("empty", [])):
            effect = {"side_effect": value} if label == "raise" else {"return_value": value}
            with mock.patch.object(self.body, "other_delimiters", **effect):
                for command in REVIEW[:2] + (EachPartFailsAlone.QUOTE_OVER, EachPartFailsAlone.ANSI):
                    with self.subTest(returns=label, command=command):
                        # `empty` is a valid answer: only the regex readings run, and they still deny
                        self.assertEqual("deny", self.decision(command))

    def test_the_base_reading_alone_denies_what_the_regex_reads(self):
        # the regex reads none of the four as a heredoc: its lines are commands
        for command in REVIEW:
            found = self.body.judge_base(command, False, str(self.root))
            self.assertTrue(found["deny"], command)


class ReadingCost(Repository):
    """Each git question runs once per directory; the extra readings stop at the first denial and
    at their budget; the base reading has none."""

    def setUp(self):
        super().setUp()
        git(self.root, "commit", "-q", "--allow-empty", "-m", "one")
        git(self.root, "branch", "published")
        git(self.root, "branch", "-q", "--set-upstream-to=published")
        self.body = load_body("guard_shell_cost_2473")

    def out(self, command, cwd=None):
        return self.body.decide(json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                                            "cwd": str(cwd or self.root)}))

    def processes(self, command, cwd=None):
        calls = []
        real = subprocess.run

        def counting(argv, *args, **kwargs):
            if argv[:1] == ["git"]:
                calls.append(argv)
            return real(argv, *args, **kwargs)
        with mock.patch.object(self.body.subprocess, "run", side_effect=counting):
            out = self.out(command, cwd)
        return calls, out

    def test_git_runs_at_most_once_per_rebase_line(self):
        lines = 40
        for label, command in (
                ("lf", "git rebase origin/develop\n" * lines),
                ("crlf", "git rebase origin/develop\r\n" * lines),
                ("crlf+ansi", "echo $'ok'\r\n" + "git rebase origin/develop\r\n" * lines),
                ("ansi", "echo $'ok'; " + "git rebase origin/develop\n" * lines),
                ("pushed", "git push --force origin HEAD\n" + "git rebase origin/develop\r\n" * lines)):
            with self.subTest(command=label):
                calls, _ = self.processes(command)
                self.assertLessEqual(len(calls), lines, label)
                self.assertLessEqual(len(calls), 1, label)  # one directory, one question

    def test_the_memory_never_shares_an_answer_between_directories(self):
        other = self.root.parent / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "x")
        git(other, "commit", "-q", "--allow-empty", "-m", "one")
        command = f"cd {self.root} && git rebase -i HEAD~1\ncd {other} && git rebase -i HEAD~1\n" * 3
        calls, out = self.processes(command, cwd=self.root.parent)
        self.assertEqual({str(self.root), str(other)}, {argv[2] for argv in calls})
        self.assertEqual(2, len(calls))
        self.assertIn("already published", out.get("systemMessage", ""))
        # the unpublished directory answers apart: alone, it is silent
        self.assertEqual({}, self.out(f"cd {other} && git rebase -i HEAD~1", cwd=self.root.parent))

    def test_a_memory_that_fails_leaves_the_question_to_git(self):
        for part, label, value in (("recalled", "raise", RuntimeError("boom")),
                                   ("recalled", "junk", "yes"), ("recalled", "None", None),
                                   ("remember", "raise", RuntimeError("boom"))):
            effect = {"side_effect": value} if label == "raise" else {"return_value": value}
            with mock.patch.object(self.body, part, **effect):
                with self.subTest(part=part, returns=label):
                    self.assertIn("already published", self.out("git rebase -i HEAD~1").get("systemMessage", ""))
                    for name in EachPartFailsAlone.DANGERS:
                        out = self.out(getattr(EachPartFailsAlone, name))
                        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"], name)

    def test_the_budget_never_skips_the_base_reading(self):
        with mock.patch.object(self.body, "budget_spent", return_value=True):
            for command in ("git push -f origin main",) + REVIEW + tuple(
                    getattr(EachPartFailsAlone, name) for name in ("Z1", "Z2", "UNPAIRED", "EARLY")):
                with self.subTest(command=command):
                    self.assertEqual("deny", self.out(command)["hookSpecificOutput"]["permissionDecision"])
            # what only an extra reading saw falls back to the base reading's verdict
            self.assertEqual({}, self.out(EachPartFailsAlone.ANSI))
        with mock.patch.object(self.body, "EXTRAS_BUDGET", 0.0):
            self.assertEqual("deny", self.out(REVIEW[0])["hookSpecificOutput"]["permissionDecision"])

    def test_a_budget_that_fails_runs_every_extra_reading(self):
        for label, value in (("raise", RuntimeError("boom")), ("junk", "yes"), ("None", None)):
            effect = {"side_effect": value} if label == "raise" else {"return_value": value}
            with mock.patch.object(self.body, "budget_spent", **effect):
                for name in EachPartFailsAlone.DANGERS:
                    with self.subTest(returns=label, command=name):
                        out = self.out(getattr(EachPartFailsAlone, name))
                        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])

    def test_the_readings_run_in_a_fixed_order_and_stop_at_the_first_denial(self):
        ran = []

        def spy(name, real):
            def part(*args, **kwargs):
                ran.append((name, args[1], kwargs.get("delimiter")))
                return real(*args, **kwargs)
            return part
        names = ("judge_base", "judge_main", "judge_inline", "judge_deferred", "judge_paren", "judge_ansi")
        patches = [mock.patch.object(self.body, name, side_effect=spy(name, getattr(self.body, name)))
                   for name in names]
        for patch in patches:
            patch.start()
        try:
            self.out("git push -f origin main\r\n")
            # the base reading (every CR reading) denies: no extra reading runs
            self.assertEqual([("judge_base", False, None), ("judge_base", True, None)], ran)
            ran.clear()
            self.out("echo $'it\\'s'\r\ncat <<'EOF' && git status\nx\nEOF\n")
            self.assertEqual(("judge_base", False, None), ran[0])
            self.assertEqual(("judge_base", True, None), ran[1])
            order = [name for name, _, _ in ran[2:]]
            self.assertEqual(order, sorted(order, key=names.index))
            ran.clear()
            self.out(EachPartFailsAlone.ANSI)  # only the ANSI-C reading denies it: it is the last
            self.assertEqual("judge_ansi", ran[-1][0])
        finally:
            for patch in patches:
                patch.stop()

    def test_the_pathological_inputs_are_denied_quickly(self):
        for name in ("rebase", "rebase-crlf", "chain"):
            with self.subTest(command=name):
                calls, out = self.processes(pathological(name))
                self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
                self.assertLessEqual(len(calls), 1)

    def test_an_input_past_the_recursion_limit_is_denied_in_time(self):
        """Case C of spec 2476: 340 heredocs the regex never closes chain the base reading past the
        recursion limit; the push after them is denied at a bounded cost. The cost is work done, the
        characters handed to the tokenizer, and never time, which a loaded runner blurs (spec 3102).
        The bound is a ratio against the same reading of a quarter of the input (spec 2616): with the
        tails cut at `TAIL_DEPTH` it is ~6x, with each level rereading the rest it is ~16x."""
        def heredocs(count):
            return ("git status\n# x\r\n" + ("cat <<E-D\n" + "Ex\n" * 200 + "E-D\n") * count
                    + "git push --force origin x\n")

        real, read = self.body.tokens_of, []

        def counting(command, *args, **kwargs):  # it returns before the reading recurses: no frame added
            read.append(len(command))
            return real(command, *args, **kwargs)
        self.body.tokens_of = counting

        costs = {}
        for count in (85, 340):
            read.clear()
            self.assertEqual("deny", self.out(heredocs(count))["hookSpecificOutput"]["permissionDecision"])
            costs[count] = sum(read)
        self.assertLess(costs[340], 9 * costs[85])

    def test_a_text_and_its_tokens_are_judged_once_per_judgement(self):
        real, nested = self.body.read, []

        def reading(found, command, split, ansi, directory, **mode):
            if self.body._depth:
                nested.append((command, split, ansi, directory, self.body._depth, *sorted(mode.items())))
            real(found, command, split, ansi, directory, **mode)
        judged = []
        tokens_judged = self.body.judge_tokens

        def judging(tokens, directory, found):
            judged.append((tuple(tokens), directory, self.body._depth, self.body._tidy))
            tokens_judged(tokens, directory, found)
        with mock.patch.object(self.body, "read", reading), \
                mock.patch.object(self.body, "judge_tokens", judging):
            self.body.judge('echo "$(git log)" "$(git log)"; echo "$(echo "$(git log)")"', str(self.root))
        self.assertIn("git log", [command for command, *_ in nested])
        self.assertEqual(len(set(nested)), len(nested))
        self.assertEqual(len(set(judged)), len(judged))


class DeployedDispatcher(unittest.TestCase):
    """The review inputs through the dispatcher as `.claude/settings.json` runs it, with its real
    `--deadline`: a `{}` there is the guard giving up, never a verdict."""

    def test_the_review_inputs_are_denied_by_the_deployed_dispatcher(self):
        root = PLUGIN_ROOT.parent
        settings = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        handler = next(hook["command"] for group in settings["hooks"]["PreToolUse"]
                       for hook in group["hooks"] if "guard-shell" in hook.get("command", ""))
        self.assertIn("--deadline=25", handler)
        with tempfile.TemporaryDirectory() as holder:
            for name in ("rebase", "rebase-crlf", "chain"):
                payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": pathological(name)},
                                      "cwd": holder})
                done = subprocess.run(["sh", "-c", handler], input=payload, capture_output=True, text=True,
                                      cwd=root, env={**__import__("os").environ, "CLAUDE_PROJECT_DIR": str(root)},
                                      timeout=60)
                with self.subTest(command=name):
                    out = json.loads(done.stdout)
                    self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"], done.stdout[:200])

    def test_a_wrapped_git_verb_reaches_the_guard_through_the_deployed_handler(self):
        root = PLUGIN_ROOT.parent
        settings = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        hook = next(hook for group in settings["hooks"]["PreToolUse"]
                    for hook in group["hooks"] if "guard-shell" in hook.get("command", ""))
        self.assertNotIn("if", hook)  # a rule such as `Bash(git *)` never starts on `bash -c`
        with tempfile.TemporaryDirectory() as holder:
            for verb in ("clean -fd", "reset -q", "stash"):
                payload = json.dumps({"tool_name": "Bash", "agent_type": "quenching-spec-runner",
                                      "agent_id": "a", "cwd": holder,
                                      "tool_input": {"command": f"bash -c 'git {verb}'"}})
                done = subprocess.run(["sh", "-c", hook["command"]], input=payload, capture_output=True,
                                      text=True, cwd=root, timeout=60,
                                      env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)})
                with self.subTest(verb=verb):
                    out = json.loads(done.stdout)
                    self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"], done.stdout[:200])


def load_body(name):
    spec = importlib.util.spec_from_file_location(name, HANDLER)
    body = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(body)
    return body


class SlotRuleConformance(unittest.TestCase):
    """The copy in the hook body must answer as `common/slot_paths` does."""

    def test_the_copy_answers_as_the_quenching_rule(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.common.slot_paths import slot_number
        body = load_body("guard_shell_body")
        with tempfile.TemporaryDirectory() as holder:
            primary = str(pathlib.Path(holder, "repo"))
            for name in ("repo-slot-1", "repo-slot-12", "repo-slot-", "repo-slot-1x", "repo-slotx-1",
                         "other-slot-1", "repo", "repo.worktrees/x", "repo/repo-slot-1",
                         "repo/.worktrees/repo-slot-4", "repo/.worktrees/other-slot-4",
                         "repo/.worktrees/repo-slot-4/x", "x/../repo-slot-2"):
                path = str(pathlib.Path(holder, name))
                with self.subTest(name=name):
                    self.assertEqual(slot_number(primary, path) is not None,
                                     body.is_slot_path(primary, path))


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


class HeredocAndCd(Repository):
    """3104: a text here-document body, `cd` with options and `cd $HOME`."""

    settings = {**FLOW, "worktreeGuard": True}

    def setUp(self):
        super().setUp()
        self.worktree = self.root / ".worktrees" / "w"
        store = self.root / ".git" / "worktrees" / "w"
        for path, text in ((self.root / ".git/refs/heads/feature", "0" * 40), (store / "commondir", "../.."),
                           (store / "HEAD", "ref: refs/heads/wt"),
                           (self.worktree / ".git", f"gitdir: {store}")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text + "\n")
        home = mock.patch.dict(os.environ, {"HOME": str(self.root.parent)})
        home.start()
        self.addCleanup(home.stop)

    def test_a_quoted_body_no_shell_reads_is_text(self):
        body = 'x "$(\n`git worktree add /tmp/x` and git switch feature\nEOF'
        for command in (f"cat > f <<'EOF'\n{body}", f'tee f <<"EOF"\n{body}\ngit status',
                        f"cat > f <<'EOF'\n{body}\nbash f"):  # the known limit of a script run in the same call
            with self.subTest(command=command):
                self.assertSilent(command)
        for command in (f"bash <<'EOF'\n{body}", f"cat <<'EOF' | sh\n{body}",
                        f"cat > f <<EOF\n{body}", f"$SHELL <<'EOF'\n{body}",
                        'eval "$(cat <<\'EOF\'\n"$(git worktree add /tmp/x)"\nEOF\n)"'):
            with self.subTest(command=command):
                self.assertIn("deny", str(run(command, self.root)), command)

    def test_a_cd_with_an_option_is_followed_into_the_main_checkout(self):
        for command in (f'X={self.root}; cd -- "$X" && git switch feature', 'cd -P "$X" && git switch feature',
                        "cd -L $X; git switch feature", f"cd -- {self.root} && git switch feature",
                        f"cd -e -P {self.root}; env -C . git switch feature"):
            with self.subTest(command=command):
                self.assertDenied(command, "/quenching-git branch", cwd=self.worktree)

    def test_a_leading_cd_into_a_worktree_lets_the_switch_through(self):
        for target in (f"-- {self.worktree}", "-P .worktrees/w", f"-L -e {self.worktree}",
                       "$HOME/repo/.worktrees/w", '"${HOME}/repo/.worktrees/w"', "-- $HOME/repo/.worktrees/w"):
            with self.subTest(target=target):
                self.assertSilent(f"cd {target} && git switch feature")

    def test_a_link_into_the_main_checkout_is_resolved_before_the_switch_is_judged(self):
        (self.root / "sub").mkdir()
        link = self.root.parent / "link"
        link.symlink_to(self.root / "sub")
        for option in ("-L", "--", "-P"):
            with self.subTest(option=option):
                self.assertDenied(f"cd {option} {link} && git switch feature", "/quenching-git branch")

    def test_every_other_shape_keeps_its_refusal(self):
        wt = self.worktree
        for command in (f"cd -- {wt}; git switch feature", f"cd -- {wt} | true && git switch feature",
                        f"false || cd -- {wt} && git switch feature", f"cd -x {wt} && git switch feature",
                        f"cd -- {wt} && git -C {self.root} switch feature",
                        f"cd -- {wt} && git log && git switch feature && cd {self.root} && git switch feature",
                        "cd -- $HOME/repo && git switch feature", "cd $HOME/repo && git switch feature",
                        "cd $HOME/repo/nope/../.worktrees/w && git switch feature",
                        "HOME=/tmp; cd $HOME/repo/.worktrees/w && git switch feature",
                        "cd '$HOME/repo/.worktrees/w' && git switch feature",
                        "cd $HOME/repo/.worktrees/w; git switch feature"):
            with self.subTest(command=command):
                self.assertDenied(command, "/quenching-git branch")


if __name__ == "__main__":
    unittest.main()
