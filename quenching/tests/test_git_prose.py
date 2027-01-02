"""The `git` pillar's prose contracts: the agents' grants and fixed reports, and the structure of
the `/quenching-git` flows, read as text with no repository and no subprocess.

These classes left `test_git.py` (spec 2622) because that module is in the `integration` layer
(`scripts/toolchain/layers.py`), which the `--affected` run defers: a prose cut of the git front
passed `--affected` with these readers red. Here they run in the light layer, selected by the
`quenching/skills/quenching-git/` rule of `scripts/toolchain/affected.py`.
"""
from __future__ import annotations

import json
import pathlib
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _flow import flow_text
from _surface import (assert_contract, assert_done_when, assert_step_order, assert_step_title,
                      assert_tool_call, fenced_code, heading_titles, workflow_steps)

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
GIT_FLOWS = PLUGIN_ROOT / "skills" / "quenching-git" / "references"
PR_CREATE = GIT_FLOWS / "pr-create.md"
PR_STATUS = GIT_FLOWS / "pr-status.md"
PUSH_COMMAND = GIT_FLOWS / "push.md"
REVERT_COMMAND = GIT_FLOWS / "revert.md"
PR_STATUS_SHORTCUT = GIT_FLOWS / "pr-status.md"
PR_REFERENCE = PLUGIN_ROOT / "references" / "git" / "pr.md"
MERGE_REFERENCE = PLUGIN_ROOT / "references" / "git" / "merge.md"
COMMIT_COMMAND = GIT_FLOWS / "commit.md"
COMMIT_INCREMENTAL_COMMAND = GIT_FLOWS / "commit-incremental.md"
CLEANUP_COMMAND = GIT_FLOWS / "cleanup.md"
SYNC_COMMAND = GIT_FLOWS / "sync.md"
CONCLUDE = PLUGIN_ROOT / "skills" / "quenching-specs" / "references" / "specs-conclude"
VERIFIER = PLUGIN_ROOT / "agents" / "spec-verifier.md"


class BodiesNameOriginBase(unittest.TestCase):
    def test_bodies_name_origin_base(self):
        for rel in ("agents/spec-verifier.md", "agents/spec-orchestrator.md", "skills/quenching-specs/references/conclude.md"):
            text = flow_text(PLUGIN_ROOT / rel) if rel.endswith("conclude.md") else (PLUGIN_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("origin/<base>", text, rel)
        verifier = (PLUGIN_ROOT / "agents" / "spec-verifier.md").read_text(encoding="utf-8")
        self.assertIn("base=\"origin/<base>\"", verifier)
        # the audit may read the branch off the worktree: the declared one is still compared with it
        self.assertIn("branch=<branch>", verifier)
        # only a failed check fails the verdict: the rule sits inside check 7, and the spec's record
        # stands in when nothing else declares a branch
        check_7 = verifier.split("\n7. History:", 1)[1].split("\n8. ", 1)[0]
        self.assertIn("a declared branch other than `checkedOut` is FAIL", check_7)
        self.assertIn("else the spec's `branch.work`", verifier)


class ConcludeSubjects(unittest.TestCase):
    """On a `fix/` branch a `<branch>: conclude …` subject is refused by the `commit-msg` hook:
    only step 2 spells the prefix, by the branch's type, and steps 3 and 5 point at it."""

    def test_the_prefix_follows_the_branch_type(self):
        review = (CONCLUDE / "step-2-review.md").read_text(encoding="utf-8")
        self.assertLess(review.index("`<type>(<scope>): conclude review:"),
                        review.index("else `<branch>: conclude review:"))
        for name in ("step-3-docs.md", "step-5-distil.md"):
            text = (CONCLUDE / name).read_text(encoding="utf-8")
            self.assertNotIn("<branch>: conclude", text, name)
            self.assertIn("behind step 2's prefix", text, name)


class PromoteRemote(unittest.TestCase):
    def test_a_named_remote_is_the_repository_of_the_pr(self):
        """`pr create` and `pr merge` take no remote (spec 3416)."""
        text = " ".join((GIT_FLOWS / "promote.md").read_text(encoding="utf-8").split())
        self.assertIn("`remote:<name>` must name the repository of the PR", text)


class ReviewerGrants(unittest.TestCase):
    """The `reviewer` reads history through `cq git history`, which cannot write a file."""

    def test_reviewer_has_no_raw_git_grant(self):
        text = (PLUGIN_ROOT / "agents" / "spec-reviewer.md").read_text(encoding="utf-8")
        tools = next(line for line in text.splitlines() if line.startswith("tools:"))
        grants = re.findall(r"Bash\(([^)]*)\)", tools)
        self.assertIn("cq git history:*", grants)
        for raw in ("git log:*", "git show:*", "git diff:*"):
            self.assertNotIn(raw, grants)

    def test_the_reviewer_runs_only_the_declared_scopes_and_reads_their_diff_first(self):
        text = (PLUGIN_ROOT / "agents" / "spec-reviewer.md").read_text(encoding="utf-8")
        self.assertIn("\ntools: Read, Grep, Glob, Bash(cq git history:*), Bash(cq proof run:*)\n", text)
        self.assertIn("read the diff of the declared scopes and of the scripts they call", text)


class VerifierGrants(unittest.TestCase):
    """The read-only `verifier` holds no grant whose `*` sits mid-pattern, and no raw `git` or
    `bash` grant: those admitted `branch -D`, `clean -fdx`, `--output=<file>` and arbitrary code."""

    def test_no_wildcard_mid_pattern_and_no_raw_git_or_bash(self):
        text = (PLUGIN_ROOT / "agents" / "spec-verifier.md").read_text(encoding="utf-8")
        tools = next(line for line in text.splitlines() if line.startswith("tools:"))
        grants = re.findall(r"Bash\(([^)]*)\)", tools)
        self.assertIn("cq git audit:*", grants)
        self.assertIn("cq git pr view:*", grants)
        for grant in grants:
            self.assertNotIn("*", grant.removesuffix(":*"), grant)
            self.assertFalse(grant.startswith(("git ", "bash ")), grant)

    def test_check_9_cites_the_surfaces_the_grants_audit_covers(self):
        # Structure: check 9 names each surface path the audit reads, and the fail-closed markers
        # the audit emits are the ones the verifier quotes. How each surface is read (at any
        # depth, transitively, a CI include's first level, a prose key at an exact path) is the
        # audit's own behavior, covered by the `test_grants_*` cases of `Audit` in `test_git.py`.
        text = " ".join(VERIFIER.read_text(encoding="utf-8").split())
        check = text.split("9. Grants:", 1)[1].split("10. Ruler:", 1)[0]
        for surface in (".claude-plugin/*.json", ".codex-plugin/*.json", ".mcp.json", ".lsp.json",
                        ".gitlab-ci.yml", "azure-pipelines*.yml", "bitbucket-pipelines.yml",
                        ".circleci/", ".buildkite/", ".github/actions/", ".github/workflows/",
                        "`hooks`", "`mcpServers`", "`lspServers`", "`include`", "`template:`",
                        "`uses: ./`", "`plugins[]`"):
            self.assertIn(surface, check)
        audit = (PLUGIN_ROOT / "assets" / "bin" / "quenching" / "git" / "audit.py").read_text(encoding="utf-8")
        for marker in ("(removed or rewritten lines)", "(symlink)", "(no line read)",
                       "(unparsed frontmatter)", "(deleted)", "(pipeline not ruled out)"):
            self.assertIn(f'"{marker}"', audit)
            assert_contract(self, check, f"`{marker}`", reader="spec-verifier check 9, quoting the audit's `grants`")

    def test_checks_9_and_10_name_the_proof_that_absolves_a_relocation(self):
        # Structure: the payload field and the namespace-rewrite format the relocation proof reads.
        # Which relocation the audit absolves is covered by `AuditRelocation` in `test_git.py`.
        text = " ".join(VERIFIER.read_text(encoding="utf-8").split())
        self.assertIn("the payload's `generated`", text)
        assert_contract(self, text, "`quenching:<head>` to `<module>:<head>`",
                        reader="spec-verifier checks 9 and 10, matching the audit's BASE map")


class VerifierOperationalTask(unittest.TestCase):
    """Check 2 reads the `operational` field of the task the store reports, and check 3 reads the
    runner's `GATE_EXIT:` field. Which task owes a sha, and that the gate's `inconclusive` decides
    nothing, are behavior left to evals (spec 2618 task 1.5)."""

    @classmethod
    def setUpClass(cls):
        cls.text = " ".join(VERIFIER.read_text(encoding="utf-8").split())

    def test_check_2_reads_the_operational_field_of_the_store(self):
        check = self.text.split("2. Commits:", 1)[1].split("3. Gate:", 1)[0]
        assert_tool_call(self, check, "specs_read", verb="show", contains=("tasks=[<t>]",))
        assert_contract(self, check, '"operational": true', reader="spec-verifier check 2, from specs_read(verb=\"show\")")
        self.assertIn("(operational)", check)

    def test_check_3_reads_the_gate_exit_field_and_returns_its_three_states(self):
        check = self.text.split("3. Gate:", 1)[1].split("4. Scope:", 1)[0]
        self.assertIn("`GATE_EXIT:`", check)
        for state in ("`ok`", "`inconclusive`", "`fail`", "`not-run`"):
            self.assertIn(state, check)
        assert_contract(self, self.text, "3 gate: ok|inconclusive|fail",
                        reader="spec-orchestrator, reading the verifier's fixed return format")


class VerifierScopeCheck(unittest.TestCase):
    """Check 4 subtracts what the audit proved before it compares the union: the payload fields it
    reads, the deploy manifest it `Read`s, the per-task read and the evidence line the conductor
    reads, in that order. When scope is `n/a`, that an empty union still fails, that proven copies
    alone pass and that any other path stays listed are behavior left to evals (spec 2618 task 1.5)."""

    @classmethod
    def setUpClass(cls):
        text = VERIFIER.read_text(encoding="utf-8")
        cls.check = " ".join(text.split("4. Scope:", 1)[1].split("5. Hygiene:", 1)[0].split())

    def test_check_4_subtracts_in_order_before_comparing(self):
        marks = ("the payload's `generated`", "`.agents/.quenching-deploy.json`",
                 "the payload's `concluded`", "`renamed`",
                 'specs_read(verb="show", spec=<id>, tasks=[<t>])')
        for mark in marks:
            self.assertIn(mark, self.check)
        places = [self.check.index(mark) for mark in marks]
        self.assertEqual(places, sorted(places))

    def test_check_4_names_where_the_tasks_files_are_read(self):
        assert_tool_call(self, self.check, "specs_read", verb="show", contains=("tasks=[<t>]",))
        self.assertIn("`changed`", self.check)

    def test_check_4_lists_the_subtracted_paths_apart_for_the_conductor(self):
        assert_contract(self, self.check, "`conclude: <paths>`", reader="the conductor reading the verifier's evidence")
        assert_contract(self, self.check, "`renamed: <from> → <to>`", reader="the conductor reading the verifier's evidence")


class VerifierHistoryCheck(unittest.TestCase):
    def test_check_7_reads_the_audits_history_fields(self):
        # Structure: the payload fields check 7 reads. Which reflog moves count as a rewrite is the
        # audit's own rule, covered by the `test_head_rewrites_*` cases of `Audit` in `test_git.py`.
        text = VERIFIER.read_text(encoding="utf-8")
        check = " ".join(text.split("7. History:", 1)[1].split("8. Conclusion:", 1)[0].split())
        for field in ("`ancestry`", "`rewrites.branch`", "`rewrites.head`", "`SHAS`", "`/quenching-git sync`"):
            self.assertIn(field, check)


class OrchestratorGrants(unittest.TestCase):
    """The `orchestrator` reads the wave audit through `cq git state`, never a raw `git status`
    or `git stash list` grant: those admit the config's filter drivers and `--output`."""

    def test_no_raw_status_or_stash_grant(self):
        text = (PLUGIN_ROOT / "agents" / "spec-orchestrator.md").read_text(encoding="utf-8")
        tools = next(line for line in text.splitlines() if line.startswith("tools:"))
        grants = re.findall(r"Bash\(([^)]*)\)", tools)
        self.assertIn("cq git state:*", grants)
        self.assertNotIn("git status:*", grants)
        self.assertNotIn("git stash list:*", grants)

    def test_the_verifier_prompt_carries_the_gate_exit_the_worker_reported(self):
        # Contract: the orchestrator relays the runner's `GATE_EXIT:` field, the one check 3 reads.
        # Relaying it verbatim, and `sem relato` when none came, is behavior left to an eval.
        text = " ".join((PLUGIN_ROOT / "agents" / "spec-orchestrator.md").read_text(encoding="utf-8").split())
        assert_contract(self, text, "`GATE_EXIT:`", reader="spec-verifier check 3")
        self.assertIn("`GATE_EXIT:`", " ".join(VERIFIER.read_text(encoding="utf-8").split()))

    # The delegation prompt's order (fixed text first, variables last, for a shared cacheable
    # prefix) is behavior, left to an eval (spec 2618 task 1.5).


class RunnerGateExit(unittest.TestCase):
    """The gate's exit code is a FIELD of the runner's fixed report — never a number a verifier has
    to find inside prose. That both lines are owed in every STATE is behavior left to an eval
    (spec 2618 task 1.5); what stays here is the fixed report the readers parse."""

    @classmethod
    def setUpClass(cls):
        text = (PLUGIN_ROOT / "agents" / "spec-runner.md").read_text(encoding="utf-8")
        report = text.split("## Return format", 1)[1]
        cls.report = fenced_code(report.split("\n## ", 1)[0])

    def test_the_report_splits_the_verdict_from_the_exit_code(self):
        reader = "spec-orchestrator and spec-verifier check 3, parsing the runner's fixed report"
        assert_contract(self, self.report, "GATE: pass | fail | not-run — <command>", reader=reader)
        assert_contract(self, self.report,
                        "GATE_EXIT: <the exit code that command returned, or `not-run`>", reader=reader)
        lines = [line.split(":", 1)[0] for line in self.report.splitlines()]
        self.assertEqual(lines.index("GATE") + 1, lines.index("GATE_EXIT"))


class BranchDirtyCut(unittest.TestCase):
    """The one exception to the clean-tree precondition: a caller that authorized a cut from
    `origin/<base>` proceeds. What stays here is the structure: step 1 reads `status` and decides
    before step 3 cuts from `origin/<base>`, and step 5 reports. That the authorization is the
    caller's word, that the dirty paths stay in the base and are reported, that the exception is
    worktree-only and that anything else refuses are behavior left to evals (spec 2618 task 1.5)."""

    FLOW = PLUGIN_ROOT / "skills" / "quenching-git" / "references" / "branch.md"

    def test_the_dirty_check_gates_the_cut(self):
        assert_step_order(self, self.FLOW, 1, 3, 5)
        assert_done_when(self, self.FLOW, 1, 3, 5)
        steps = workflow_steps(self.FLOW)
        self.assertIn("`status`", steps[1]["body"])
        self.assertIn("`origin/<base>`", steps[1]["body"])


class HotfixFlow(unittest.TestCase):
    """The hotfix's path (spec 2699): the calls each flow makes and the fields it reads. That the
    prefix alone marks the hotfix, that a branch cut from the wrong base is refused and that the
    preflight is announced and never run by `cq` are behavior left to evals."""

    EXECUTE = PLUGIN_ROOT / "skills" / "quenching-specs" / "references" / "specs-execute"

    def test_the_cut_takes_the_primary_as_base(self):
        step = workflow_steps(BranchDirtyCut.FLOW)[3]["body"]
        for name in ("`hotfix/<id>-<handle>`", "`releaseBranch`", "`branch.base`"):
            self.assertIn(name, step)
        isolation = (PLUGIN_ROOT / "references" / "git" / "isolation.md").read_text(encoding="utf-8")
        self.assertIn("`hotfix/<id>-…`", isolation)

    def test_the_adoption_reads_the_verb_that_tells_the_base_apart(self):
        text = (self.EXECUTE / "step-2-tree-isolation-state.md").read_text(encoding="utf-8")
        assert_tool_call(self, text, "git_read", verb="hotfix_checks")
        self.assertIn("`carriesIntegration: true`", text)

    def test_pr_create_takes_the_primary_only_from_the_record(self):
        step = workflow_steps(PR_CREATE)[1]["body"]
        self.assertIn("`releaseBranch`", step)
        self.assertIn("`branch.base`", step)

    def test_the_conclude_reads_the_preflight_before_the_pr(self):
        text = (CONCLUDE / "step-7-gate.md").read_text(encoding="utf-8")
        call = assert_tool_call(self, text, "git_read", verb="hotfix_checks")
        self.assertLess(text.index(call), text.index('Skill("quenching-git", "pr-create <id> autonomous")'))

    def test_the_merged_hotfix_is_stamped_and_then_brought_back(self):
        text = (CONCLUDE / "step-8-archive.md").read_text(encoding="utf-8")
        stamp = assert_tool_call(self, text, "specs_write", verb="record", contains=('name="released"',))
        back = assert_tool_call(self, text, "git_external", verb="back_merge")
        self.assertLess(text.index(stamp), text.index(back))
        assert_contract(self, text, "`back-merge-conflict`", reader="the conclude, from the verb's `reason`")

    def test_under_merge_the_executor_enters_by_its_own_pr(self):
        # Structure: the integration branch only moves by a PR, so the `merge` route of the test stage
        # opens and merges one, and no push in the step is left without the route it belongs to.
        text = (GIT_FLOWS / "release-stages" / "step-3-test.md").read_text(encoding="utf-8")
        routes = {name: body for name, body in
                  re.findall(r"^- `(selective|merge)` → (.*?)(?=^- |^\S|\Z)", text, re.M | re.S)}
        self.assertEqual({"selective", "merge"}, set(routes))
        assert_tool_call(self, routes["merge"], "git_external", verb="pr_create", contains=("base=<base>",))
        assert_tool_call(self, routes["merge"], "git_external", verb="pr_merge")
        self.assertNotIn('verb="pr_create"', routes["selective"])
        self.assertEqual(text.count('verb="push"'),
                         sum(body.count('verb="push"') for body in routes.values()))

    def test_the_publish_stage_reads_the_proof_of_head_before_the_tag(self):
        # Structure (spec 3149): the read comes before the draft and the tag, and the stage reads the
        # two fields that decide: `proved` and `red`.
        text = (GIT_FLOWS / "release-stages" / "step-5-publish.md").read_text(encoding="utf-8")
        proof = assert_tool_call(self, text, "git_read", verb="release_proof", contains=('commit="HEAD"',))
        for verb in ("release_draft", "release_tag"):
            self.assertLess(text.index(proof), text.index(f'git_write(verb="{verb}"'))
        rule = text[text.index(proof):text.index("**a. Draft.**")]
        for field in ("`proved`", "`red`"):
            self.assertIn(field, rule)

    def test_an_apply_is_recorded_as_started_and_approved_before_it_runs(self):
        # Structure (spec 3306): confirm, preview, the approved start and the result, in that order; the
        # conclude of a hotfix reads the steps after its back-merge and follows the same file.
        text = (PLUGIN_ROOT / "references" / "git" / "after-deploy.md").read_text(encoding="utf-8")
        calls = [assert_tool_call(self, text, "git_external", verb="release_confirm"),
                 assert_tool_call(self, text, "git_external", verb="release_step", contains=('result="previewed"',)),
                 assert_tool_call(self, text, "git_external", verb="release_step",
                                  contains=('result="applying"', "approved=true")),
                 assert_tool_call(self, text, "git_external", verb="release_step", contains=('result="done"',))]
        at = [text.index(call) for call in calls]
        self.assertEqual(sorted(at), at)
        hotfix = (CONCLUDE / "step-8-archive.md").read_text(encoding="utf-8")
        steps = assert_tool_call(self, hotfix, "git_read", verb="release_steps")
        self.assertLess(hotfix.index('verb="back_merge"'), hotfix.index(steps))
        release = (GIT_FLOWS / "release-stages" / "step-5b-after-deploy.md").read_text(encoding="utf-8")
        for caller in (hotfix, release):
            self.assertIn("references/git/after-deploy.md", caller)

    def test_every_file_tool_the_release_grants_is_used_by_a_stage(self):
        granted = re.search(r"^allowed-tools: (.*)$",
                            (GIT_FLOWS / "release.md").read_text(encoding="utf-8"), re.M).group(1)
        stages = "".join(p.read_text(encoding="utf-8")
                         for p in sorted((GIT_FLOWS / "release-stages").glob("*.md")))
        for tool in {"Edit", "Write"} & set(re.split(r",\s*", granted)):
            self.assertIn(f"`{tool}`", stages, tool)

    def test_every_call_of_the_promotion_passes_the_remote(self):
        flows = ("promote.md", "release-stages/step-2-select.md", "release-stages/step-3-test.md",
                 "release-stages/step-4-promote.md")
        for flow in flows:
            text = (GIT_FLOWS / flow).read_text(encoding="utf-8")
            for call in re.findall(r'verb="(?:inventory|promotion_branch|push)"[^`\n]*\)', text):
                with self.subTest(flow=flow, call=call):
                    self.assertIn('remote="<remote>"', call)

    def test_the_promote_and_the_release_call_the_verb(self):
        for flow in ("promote.md", "release-stages/step-6-return.md"):
            with self.subTest(flow=flow):
                text = (GIT_FLOWS / flow).read_text(encoding="utf-8")
                assert_tool_call(self, text, "git_external", verb="back_merge")
                self.assertNotIn("merge-base --is-ancestor", text)


class PullRequestPayload(unittest.TestCase):
    """The PR command's spec-id payload: the published reads, the section order, the provider-native
    link formats and the one confirmation step.

    A surface test pins what breaks, never how a sentence reads; see
    `docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. Left to
    evals (spec 2618 task 1.5): an absent optional section is omitted, never invented; the item is
    read from the status, never derived from `path` or the id; a mismatched or absent item ends the
    body with `Spec <id>` and no closing keyword; on Azure no `Closes` sentence is invented; the
    source-branch deletion is a separate offer.
    """

    @classmethod
    def setUpClass(cls):
        cls.command = flow_text(PR_CREATE)
        cls.payload_step = workflow_steps(PR_CREATE)[2]["body"]

    def test_spec_payload_names_the_canonical_sections_in_order(self):
        assert_step_title(self, PR_CREATE, 2, "title", "body")
        assert_tool_call(self, self.payload_step, "specs_read", verb="status", contains=("spec=<id>",))
        assert_tool_call(self, self.payload_step, "specs_read", verb="section",
                         contains=('headings="Problem,Proposal,Impact,Validation,Tasks"',))
        positions = [self.payload_step.index(f"`{heading}`") for heading in
                     ("Problem", "Proposal", "Impact", "Validation", "Tasks")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("`branch`", self.payload_step)

    def test_pr_create_selects_a_named_remote_and_defaults_to_origin(self):
        command = self.command.lower()
        self.assertIn("remote:<name>", command)
        self.assertIn("git_read(verb=\"state\")", command)
        self.assertIn("git_external(verb=\"push\", branch=<branch>, remote=<remote>)", command)
        self.assertIn("git_external(verb=\"pr_create\", base=<base>, head=<branch>", command)
        self.assertNotIn("git push -u", command)
        self.assertIn("origin", command)

    def test_the_provider_link_reads_the_status_item_and_uses_native_formats(self):
        step = " ".join(self.payload_step.split())
        for field in ("`item`", "`item.provider`", "`item.number`", "`card`"):
            self.assertIn(field, step)
        assert_contract(self, step, "`Closes #<n>`", reader="GitHub's closing-keyword parser")
        self.assertIn("`work_item=<n>`", step)
        assert_tool_call(self, step, "git_external", verb="pr_create")
        self.assertIn("work_item=<n>", fenced_code(workflow_steps(PR_CREATE)[4]["body"]))

    def test_the_declared_pr_body_names_the_spec_and_closes_no_tracker_item(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        body = json.loads((root / ".agents" / "quenching.json").read_text(encoding="utf-8")
                          )["shared"]["gitConventions"]["prBody"]
        self.assertIn("`Spec <id>` with no closing keyword", body)
        self.assertNotIn("Closes", body)
        self.assertNotIn("GitHub", body)

    def test_payload_is_fixed_before_the_single_external_write_confirmation(self):
        assert_step_order(self, PR_CREATE, 2, 3, 4)
        assert_done_when(self, PR_CREATE, 2, 4)
        assert_step_title(self, PR_CREATE, 4, "one confirmation")
        self.assertEqual(self.command.count("(.agents/quenching/references/specs-develop/questions.md) §1"), 1)

    def test_azure_source_branch_deletion_is_an_explicit_argument(self):
        command = self.command.lower()
        reference = MERGE_REFERENCE.read_text(encoding="utf-8")
        self.assertIn("delete_source_branch=true", command)
        self.assertIn("The squash caveat", heading_titles(reference))

    def test_status_command_routes_both_providers_and_normalizes_the_snapshot(self):
        command = PR_STATUS_SHORTCUT.read_text(encoding="utf-8") + PR_STATUS.read_text(encoding="utf-8")
        reference = PR_REFERENCE.read_text(encoding="utf-8")
        combined = f"{command}\n{reference}"
        for phrase in (
            "specs_read(verb=\"config\")",
            "git_read(verb=\"state\")",
            "gh repo view",
            "gh pr view",
            "gh api graphql",
            "az repos pr show",
            "az repos pr list",
            "az devops invoke",
            "provider",
            "pullRequest",
            "source",
            "base",
            "checks",
            "approvals",
            "unresolvedThreads",
            "mergeability",
            "spec",
            "nextStep",
            "unknown",
            "pagination",
        ):
            self.assertIn(phrase, combined)

    def test_status_command_is_read_only_and_keeps_provider_failures_distinct(self):
        command = (PR_STATUS_SHORTCUT.read_text(encoding="utf-8") + PR_STATUS.read_text(encoding="utf-8")).lower()
        reference = PR_REFERENCE.read_text(encoding="utf-8").lower()
        combined = f"{command}\n{reference}"
        for phrase in (
            "read-only",
            "authentication",
            "permission",
            "not-found",
        ):
            self.assertIn(phrase, combined)
        for forbidden in (
            "gh pr create",
            "gh pr merge",
            "git push",
            "az repos pr update",
            "resolvereviewthread",
            "askuserquestion",
        ):
            self.assertNotIn(forbidden, command)

    def test_push_command_resolves_destination_upstream_and_normal_refspec(self):
        # Structure: the commands and calls each step runs. The refusals (dirty tree, detached HEAD,
        # divergence, no commits ahead) are behavior left to evals (spec 2618 task 1.5).
        command = PUSH_COMMAND.read_text(encoding="utf-8")
        lower = command.lower()
        for phrase in (
            "git status --porcelain --untracked-files=all",
            "git branch --show-current",
            "git_read(verb=\"state\")",
            "git_read(verb=\"base\")",
            "git ls-remote",
            "git rev-list --left-right --count",
            "git log",
            "git reflog show <branch>",
            "git_external(verb=\"push\", branch=<branch>",
            "lease=<expected-remote-sha>",
            "refs/heads/<branch>:refs/heads/<branch>",
            "askuserquestion",
            "/quenching-git pr-create",
        ):
            self.assertIn(phrase.lower(), lower)
        self.assertNotIn("head:refs/heads", lower)

    def test_push_command_runs_no_other_write(self):
        # Structure: no other write command appears. That a lease needs a proven rebase and a fresh
        # confirmation of the shown SHAs is behavior left to an eval (spec 2618 task 1.5).
        command = PUSH_COMMAND.read_text(encoding="utf-8").lower()
        assert_step_order(self, PUSH_COMMAND, 2, 3, 4, 5)
        for forbidden in (
            "git fetch",
            "git add",
            "git commit",
            "git rebase",
            "git reset",
            "git merge",
            "gh pr create",
            "--no-verify",
        ):
            self.assertNotIn(forbidden, command)
        self.assertNotIn("git push --force ", command)

    def test_revert_command_resolves_commit_or_task_and_requires_merge_mainline(self):
        command = REVERT_COMMAND.read_text(encoding="utf-8")
        lower = command.lower()
        for phrase in (
            "commit:<ref>",
            "spec:<id> task:<id>",
            "specs_read(verb=\"status\", spec=",
            "git log --grep",
            "--fixed-strings",
            "git rev-parse --verify",
            "git merge-base --is-ancestor",
            "git rev-list --parents",
            "git show",
            "git diff <target>^ <target>",
            "mainline:<n>",
            "git revert <target>",
            "git revert -m <mainline> <target>",
            "git revert --continue",
            "git revert --abort",
            "askuserquestion",
            "specs_write(verb=\"task\", spec=",
            'action="uncheck"',
            "reason=",
            "## execution",
        ):
            self.assertIn(phrase.lower(), lower)

    def test_revert_command_preserves_history_and_reopens_only_after_the_commit(self):
        # Structure: no rewriting or publishing command, and step 5 runs `git revert` before it
        # reopens the task. Never resolving a conflict is behavior left to an eval.
        command = REVERT_COMMAND.read_text(encoding="utf-8").lower()
        for forbidden in (
            "git reset",
            "git rebase",
            "git add",
            "--force",
            "--no-verify",
            "cq specs record",
        ):
            self.assertNotIn(forbidden, command)
        self.assertIsNone(re.search(r"(?<!quenching-)git push", command))
        create = workflow_steps(REVERT_COMMAND)[5]["body"]
        self.assertLess(create.index("git revert <target>"), create.index('specs_write(verb="task"'))
        assert_done_when(self, REVERT_COMMAND, 4, 5)

    def test_the_whole_spec_leaves_the_integration_by_a_confirmed_pr(self):
        # Structure (spec 2700): the merge comes from the inventory, the decision is recorded
        # before the PR, and neither the cut nor the PR takes over the delivery's records.
        text = REVERT_COMMAND.read_text(encoding="utf-8")
        body = text[text.index("### The whole spec"):text.index("## Invariants")]
        assert_tool_call(self, body, "git_read", verb="inventory", contains=())
        assert_tool_call(self, body, "git_external", verb="pr_create", contains=("base=<base>",))
        order = [body.index(s) for s in ('git_read(verb="inventory")', "**List the dependents.**",
                                         "**Ask once.**", 'git_write(verb="worktree_acquire"',
                                         "git revert -m 1 <merge> --no-edit",
                                         'name="integrationDecision"', 'git_external(verb="push"',
                                         'git_external(verb="pr_create"')]
        self.assertEqual(sorted(order), order)
        for call in re.findall(r"^git_(?:write|external)\(.*?\)", body, re.M):
            self.assertNotIn("spec=<id>", call)
        self.assertIn("probableDependencies", body)
        self.assertIn("dependsOn", body)

    def test_cleanup_selects_reported_remote_branches_before_deleting(self):
        # Structure: the report field, the guarded calls and the four separate decisions. A remote
        # branch never in the local selection is behavior left to an eval (spec 2618 task 1.5).
        text = CLEANUP_COMMAND.read_text(encoding="utf-8")
        cleanup = text.lower()
        self.assertIn("remoteBranches".lower(), cleanup)
        self.assertIn("git push <remote> --delete", cleanup)
        assert_tool_call(self, text, "git_external", verb="prune",
                         contains=("remote_branch=<branch>", "remote=<remote>", "expect_tip=<tip>", "id=<id>"))
        self.assertIn("remote:<name>", cleanup)
        for decision in ("**D1", "**D2", "**D3", "**D4"):
            self.assertIn(decision, text)
        self.assertIn("(.agents/quenching/references/specs-develop/questions.md) §1", text)
        self.assertEqual(cleanup.count("**askuserquestion**"), 0)

    def test_cleanup_acts_on_a_fresh_report_with_no_fetch(self):
        # Structure: step 1 reads the full report, and no fetch or prune command is granted or run.
        # That nothing unreported is deleted is the `prune` verb's own re-read (exit 2), covered by
        # its tests; never forcing is left to an eval (spec 2618 task 1.5).
        text = CLEANUP_COMMAND.read_text(encoding="utf-8")
        assert_tool_call(self, workflow_steps(CLEANUP_COMMAND)[1]["body"], "git_read", verb="stale",
                         contains=("remote=<remote>", "full=true"))
        grant = re.search(r"^allowed-tools: (.*)$", text, re.M).group(1)
        self.assertNotIn("git fetch", grant)
        self.assertNotIn("git remote", grant)
        self.assertNotIn("git fetch", fenced_code(text))
        self.assertNotIn("--force", fenced_code(text))


class ReviewCommentIsData(unittest.TestCase):
    def test_step_3_keeps_orders_in_a_comment_from_running(self):
        text = (GIT_FLOWS / "pr-review.md").read_text(encoding="utf-8")
        step = " ".join(text.split("\n### 3. ", 1)[1].split("\n### 4. ", 1)[0].split())
        self.assertIn("data written by someone else", step)
        self.assertIn("is not executed", step)
        self.assertIn("confirmation names it", step)


class CommitSubjectContract(unittest.TestCase):
    """Structure of `/quenching-git commit`. Left to evals (spec 2618 task 1.5): an explicit subject
    always wins; ambiguous or missing context refuses without a question; the command commits the
    existing index only, never staging, amending or bypassing hooks."""

    def test_omitted_subject_derives_from_the_spec_without_a_question(self):
        command = COMMIT_COMMAND.read_text(encoding="utf-8")
        grant = re.search(r"^allowed-tools: (.*)$", command, re.M).group(1)
        self.assertNotIn("AskUserQuestion", grant)
        step = workflow_steps(COMMIT_COMMAND)[2]["body"]
        assert_tool_call(self, step, "git_write", verb="specs", contains=("branch=<current-branch>",))
        assert_tool_call(self, step, "specs_read", verb="next", contains=("spec=<spec-id>",))

    def test_subject_resolution_keeps_the_staged_index_boundary(self):
        command = COMMIT_COMMAND.read_text(encoding="utf-8")
        grant = re.search(r"^allowed-tools: (.*)$", command, re.M).group(1)
        self.assertNotIn("git add", grant)
        assert_tool_call(self, workflow_steps(COMMIT_COMMAND)[3]["body"], "git_write", verb="commit",
                         contains=("subject=<subject>",))
        assert_step_order(self, COMMIT_COMMAND, 1, 2, 3, 4)


class SyncContract(unittest.TestCase):
    """Structure of `/quenching-git sync`. Left to evals (spec 2618 task 1.5): no persistent fetch
    configuration is changed, and the flow never publishes itself."""

    @classmethod
    def setUpClass(cls):
        cls.text = SYNC_COMMAND.read_text(encoding="utf-8")
        cls.lower = cls.text.lower()

    def test_sync_fetches_without_persisting_pruning_configuration(self):
        for phrase in ("git remote get-url origin", "git fetch origin <base>", "no-remote"):
            self.assertIn(phrase, self.lower)
        for forbidden in ("git config fetch.prune", "fetch.prune=true", "configure fetch.prune",
                          "pruning configuration"):
            self.assertNotIn(forbidden, self.lower)
        self.assertNotIn("git config", re.search(r"^allowed-tools: (.*)$", self.text, re.M).group(1))

    def test_sync_hands_rebased_publication_to_push_with_a_lease(self):
        self.assertIn("force-with-lease", self.lower)
        self.assertIn("quenching-git push", self.lower)
        self.assertNotIn("git push", re.search(r"^allowed-tools: (.*)$", self.text, re.M).group(1))


class IncrementalCommitContract(unittest.TestCase):
    """Structure of `/quenching-git commit-incremental`: its snapshot commands, the guard step before
    the staging step, the explicit `git add --` form, its patterns and limits. Left to evals (spec
    2618 task 1.5): a clean snapshot is a no-op; unmerged, unreadable, oversized or secret content
    refuses before any `git add`; secret values never reach the report; the fallback subject is one
    short English imperative; hooks and signing stay on and a failure leaves earlier commits and the
    remaining changes intact."""

    @classmethod
    def setUpClass(cls):
        cls.command = COMMIT_INCREMENTAL_COMMAND.read_text(encoding="utf-8")
        cls.lower = cls.command.lower()
        cls.steps = workflow_steps(COMMIT_INCREMENTAL_COMMAND)

    def test_snapshot_covers_clean_staged_unstaged_and_untracked_states(self):
        snapshot = fenced_code(self.steps[1]["body"])
        for phrase in ("git status --short", "git diff --name-status", "git diff --cached --name-status",
                       "git ls-files --others --exclude-standard"):
            self.assertIn(phrase, snapshot)

    def test_safety_guards_stop_before_staging(self):
        assert_step_order(self, COMMIT_INCREMENTAL_COMMAND, 1, 4)
        assert_done_when(self, COMMIT_INCREMENTAL_COMMAND, 1, 4)
        for number, step in self.steps.items():
            if number != 4:
                self.assertNotIn("git add", fenced_code(step["body"]), number)
        self.assertIn("git add --", fenced_code(self.steps[4]["body"]))

    def test_each_group_stages_explicit_paths_without_broad_selectors(self):
        code = fenced_code(self.command)
        self.assertIn("git add --", code)
        for broad in ("git add -A", "git add .", "git add -u"):
            self.assertNotIn(broad, code)

    def test_subjects_are_resolved_without_interaction_and_reported(self):
        self.assertIn("gitconventions.commitsubject", self.lower)
        self.assertIn("`chore: ", self.lower)
        grant = re.search(r"^allowed-tools: (.*)$", self.command, re.M).group(1)
        self.assertIn("AskUserQuestion", grant)

    def test_content_guards_have_bounded_reads_and_named_patterns(self):
        for phrase in ("1 mib per file", "10 mib total", "api[_-]?key", "client[_-]?secret"):
            self.assertIn(phrase, self.lower)

    def test_no_command_bypasses_hooks_signing_or_history(self):
        code = fenced_code(self.command)
        for forbidden in ("--no-verify", "--no-gpg-sign", "--amend", "git reset"):
            self.assertNotIn(forbidden, code)


def _grants(path: pathlib.Path, key: str) -> set:
    """The comma-separated grants of a frontmatter key; a comma inside parentheses never separates."""
    head = path.read_text(encoding="utf-8").split("---", 2)[1]
    match = re.search(rf"^{key}:\s*(?:>-\s*\n)?((?:.*\n)(?:[ \t]+.*\n)*)", head, re.M)
    joined = " ".join(match.group(1).split()) if match else ""
    return {g.strip() for g in re.split(r",\s*(?![^()]*\))", joined) if g.strip()}


class OrchestratorPublishTools(unittest.TestCase):
    """The `spec-orchestrator` publishes through `cq git` verbs and never through `Skill`, whose
    target's `allowed-tools` would amplify the agent's grant (specs 1339, 1365, 2154)."""

    @classmethod
    def setUpClass(cls):
        cls.agent = PLUGIN_ROOT / "agents" / "spec-orchestrator.md"
        cls.tools = _grants(cls.agent, "tools")

    def test_the_orchestrator_holds_no_skill_and_no_write_tool(self):
        self.assertEqual(sorted(g for g in self.tools if g.startswith(("Skill", "Edit", "Write"))), [])

    def test_the_orchestrator_holds_no_broad_cq_python_or_merge_grant(self):
        for broad in ("Bash(cq:*)", "Bash(cq git:*)", "Bash(python3:*)", "Bash"):
            self.assertNotIn(broad, self.tools)
        self.assertIn("Bash(cq git pr merge:*)", self.tools)

    def test_an_existing_pr_is_read_from_the_status_before_publishing(self):
        """Structure: the publish step reads the spec's `pr` from its status and reports it on the
        runner's `PR:` field. That an existing PR is adopted, never opened twice, and that a FAIL
        after it exists never deletes it, is behavior left to an eval (spec 2618 task 1.5)."""
        text = " ".join(self.agent.read_text(encoding="utf-8").split())
        assert_tool_call(self, text, "specs_read", verb="status", contains=("spec=<id>",))
        self.assertIn("carries `pr`", text)
        assert_contract(self, text, "`PR:`", reader="spec-orchestrator, reading the runner's fixed report")


class OrchestratorPublishGrants(unittest.TestCase):
    """The `spec-orchestrator` acts through `cq git` verbs: no grant of its `tools:` admits the commands
    reproduced against the 1279 blocklist on 2026-10-08."""

    REPRODUCED = ("cq specs section 1292 Outcome --w", "cq specs section 1292 Outcome --write",
                  "gh pr merge https://github.com/o/r/pull/1 -d",
                  "gh pr merge https://github.com/o/r/pull/1 -s",
                  "gh pr merge https://github.com/o/r/pull/1 -r",
                  "git -c alias.x='!touch /tmp/pwn' x", "git stash", "git reset --hard",
                  "git push --force origin main", "git branch -D main",
                  "gh pr create --base main --head x --title t --body b",
                  "az repos pr update --id 7 --status completed --bypass-policy true",
                  "az repos pr create --auto-complete --bypass-policy true")

    @classmethod
    def setUpClass(cls):
        text = (PLUGIN_ROOT / "agents" / "spec-orchestrator.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith("tools:"))
        cls.grants = re.findall(r"Bash\(([^)]*)\)", line)

    @staticmethod
    def _admits(grant: str, command: str) -> bool:
        if grant.endswith(":*"):
            prefix = grant[:-2]
            return command == prefix or command.startswith(prefix + " ")
        return command == grant

    def test_no_grant_admits_a_reproduced_command(self):
        for command in self.REPRODUCED:
            for grant in self.grants:
                self.assertFalse(self._admits(grant, command), (grant, command))

    def test_grants_are_plain_prefixes_with_no_raw_git_or_gh_write(self):
        self.assertNotIn("cq git:*", self.grants)
        self.assertEqual([g for g in self.grants if g.startswith("cq git ")], [
            "cq git state:*", "cq git push:*", "cq git pr create:*", "cq git pr probe:*",
            "cq git pr record:*", "cq git pr merge:*", "cq git base:*", "cq git conventions:*",
            "cq git worktree slots:*", "cq git worktree adopt:*"])
        for unused in ("stale", "prune", "audit", "commit", "worktree retire", "worktree add"):
            for grant in self.grants:
                self.assertFalse(self._admits(grant, f"cq git {unused}"), (grant, unused))
        for grant in self.grants:
            self.assertNotIn("*", grant.removesuffix(":*"), grant)
            self.assertFalse(grant.startswith(("git add", "git commit", "git push", "git merge", "bash",
                                               "gh pr merge", "gh pr create", "cq specs section")), grant)

    def test_every_cq_git_verb_the_body_calls_is_granted(self):
        text = (PLUGIN_ROOT / "agents" / "spec-orchestrator.md").read_text(encoding="utf-8").split("\n---\n", 1)[-1]
        for verb in set(re.findall(r"`?cq git ((?:pr|worktree) [a-z]+|[a-z]+)", text)):
            if verb in ("pr", "worktree", "takes", "declares", "verb", "verbs"):
                continue  # prose, not a call
            self.assertTrue(any(self._admits(g, f"cq git {verb}") for g in self.grants), verb)

    def test_the_verbs_it_relies_on_exist(self):
        from quenching.git import DISPATCH
        for verb in ("state", "push", "pr", "base", "conventions"):
            self.assertIn(verb, DISPATCH)

    def test_the_cleanup_is_not_granted_and_the_note_hands_it_to_the_vertical(self):
        text = " ".join((PLUGIN_ROOT / "agents" / "spec-orchestrator.md").read_text(encoding="utf-8").split())
        # Structure: the NOTE names the flow that retires it; its wording is the human's to read.
        self.assertIn("/quenching-git cleanup", text)
        self.assertNotIn("cq git worktree retire", text)


if __name__ == "__main__":
    unittest.main()
