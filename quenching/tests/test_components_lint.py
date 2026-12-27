"""`sk-unscoped-bash` reads the body its own remedy points at.

The finding used to say *"scope it to the commands the workflow runs, or state the reason in the
body"* while reading only `allowed-tools`. The second half of that remedy was unreachable: a body
that already stated the reason got the identical bytes as one nobody had looked at, so following
the advice changed nothing the check could see. That is the defect — not the warning, which is
correct in both cases, because the grant is the whole shell for the turn either way.

What the marker buys is a reader who can tell a deliberate grant from an unexamined one, and it is
a BOOLEAN on purpose: `marker_present` does not read the reason, judge it, or measure it. A check
that graded prose would be inventing a verdict it cannot support.

MUTATION PASS (2026-08-27, four mutations, each applied to `lint.py`, run, observed, reverted),
per `docs/standards/quality/selftest-mutation.md`. Run in both modes — this suite, and the
human `cq --root . components lint` arm over the real surface, where six bodies hold the grant and
none carries the marker:

| Mutation | Rule it attacks | This suite | Human arm |
| --- | --- | --- | --- |
| `marker_present` → always `True` | an unexamined grant is not priced | 6 failures | all six flip to the priced message |
| `marker_present` → always `False` | a stated reason IS observed | 3 failures | unchanged (none is priced) |
| drop the fence state | a quoted example does not price itself | 1 failure | unchanged (no body quotes it) |
| `startswith` → `in` | the marker is a line, not a mention | 1 failure | unchanged |

The human column is what makes the pass honest: three of the four mutations move nothing on the
real surface, so this fixture is their only witness — the same measurement
`selftest-mutation.md` §The third pass made about `named_by_bodies`.

The pass also graded the fixture, not only the code. `startswith` → `in` SURVIVED the first draft:
the near miss says `scoped` where the marker says `unrestricted`, so it contains no substring for
`in` to find, and `MENTIONED_BODY` had to be added to separate a line that IS the marker from a
sentence that names it. A rule with no case that fails without it is a rule nobody is holding.
"""

import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.frontmatter import parse_frontmatter
from quenching.components.commands import lint as lint_module
from quenching.components.commands.lint import (
    UNSCOPED_TOOLS,
    _frontmatter_strict_issues,
    _numbered_steps,
    _split_tools,
    _agent_grant_findings,
    _cq_call_findings,
    _step_criteria,
    cmd_lint,
    dangling_citations,
    dangling_flow_citations,
    route_hint,
    unresolved_route_citations,
    router_flows,
    router_description_findings,
    router_grant_findings,
    lint_agents,
    lint_command,
    marker_present,
    unscoped_marker,
)

TOOL = UNSCOPED_TOOLS[0]
MARKER = unscoped_marker(TOOL)
BASE = "/plugin"

PRICED_BODY = f"""\
# /qx:front:verb — does a thing

{MARKER} The workflow runs whatever the repo's own test command turns out to be, and that
is a fact about the target repository, not about this plugin.

Steps follow.
"""

UNPRICED_BODY = """\
# /qx:front:verb — does a thing

The workflow shells out. Steps follow.
"""

# `scoped` where the marker says `unrestricted`: the near miss that a substring test, or a
# reader skimming for the word "Why", would take for the real thing.
NEAR_MISS_BODY = """\
# /qx:front:verb — does a thing

**Why `Bash` is scoped here.** It is not — but this line is not the marker either.
"""

# The marker mid-sentence: prose ABOUT the marker, not a line that is one. A substring test
# takes this for the real thing, which is why the near miss above is not enough on its own —
# measured: with `startswith` relaxed to `in`, this is the only case that fails.
MENTIONED_BODY = f"""\
# /qx:front:verb — does a thing

A body that opens a line with {MARKER} prices its grant; this sentence only says so.
"""

FENCED_BODY = f"""\
# /qx:front:verb — does a thing

The mould shows what pricing looks like:

```markdown
{MARKER} The reason goes here.
```

This body quotes the marker; it does not write one.
"""


def command(body: str) -> dict:
    """One row of the shape `discover_commands` returns, holding the unscoped grant."""
    return {
        "command": "/front:verb",
        "path": f"{BASE}/commands/front/verb.md",
        "frontmatter": {"description": 'Trigger on "do the thing". Not for: anything else.',
                        "allowed-tools": f"Read, {TOOL}"},
        "anomalies": [],
        "hooks": {},
        "hooksParsed": True,
        "body": body,
        "bodyLines": len(body.splitlines()),
    }


def unscoped(body: str) -> dict:
    """The one `sk-unscoped-bash` finding for a body, which must always be present."""
    found = [f for f in lint_command(command(body), BASE) if f["code"] == "sk-unscoped-bash"]
    assert len(found) == 1, f"expected exactly one sk-unscoped-bash, got {len(found)}"
    return found[0]


def strict_findings(frontmatter: str) -> list[dict]:
    """Run the command lint against a real frontmatter file, preserving source syntax."""
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "command.md"
        path.write_text(f"---\n{frontmatter}\n---\n\nbody\n", encoding="utf-8")
        item = command("body\n")
        item["path"] = str(path)
        return [f for f in lint_command(item, BASE) if f["code"] == "sk-frontmatter-strict"]


class StrictFrontmatter(unittest.TestCase):
    def test_a_folded_scalar_swallowing_a_known_key_reports_the_key_and_line(self):
        found = strict_findings("description: >-\n  Trigger prose\n argument-hint: [input]\nallowed-tools: Read")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["key"], "argument-hint")
        self.assertEqual(found[0]["line"], 4)
        self.assertIn("align", found[0]["remedy"])

    def test_an_unquoted_nested_flow_sequence_reports_a_flat_or_quoted_remedy(self):
        found = strict_findings("description: trigger\nargument-hint: [ref [mainline]]")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["kind"], "nested-flow-sequence")
        self.assertIn("quote", found[0]["remedy"])

    def test_an_unquoted_flow_sequence_in_argument_hint_reports_the_quote_remedy(self):
        found = strict_findings("description: trigger\nargument-hint: [version, optional]")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["kind"], "unquoted-flow-sequence")
        self.assertEqual(found[0]["key"], "argument-hint")
        self.assertIn("quote", found[0]["remedy"])

    def test_a_quoted_argument_hint_is_not_reported(self):
        self.assertEqual([], strict_findings('description: trigger\nargument-hint: "[version, optional]"'))

    def test_the_repo_skill_argument_hints_are_quoted_strings(self):
        root = pathlib.Path(__file__).resolve().parent.parent.parent / ".agents" / "skills"
        for path in sorted(root.glob("*/SKILL.md")):
            issues = [issue for issue in _frontmatter_strict_issues(
                          path.read_text(encoding="utf-8"))
                      if issue["kind"] == "unquoted-flow-sequence"]
            self.assertEqual([], issues, path)

    def test_an_unquoted_plain_scalar_with_colon_space_reports_a_safe_form(self):
        found = strict_findings("description: Use when: this is explicit\nallowed-tools: Read")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["kind"], "plain-colon-space")
        self.assertIn(">-", found[0]["remedy"])

    def test_the_plugin_command_surface_has_no_lint_errors(self):
        plugin_root = pathlib.Path(__file__).resolve().parent.parent
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = cmd_lint(SimpleNamespace(path=None, json=True), str(plugin_root))
        payload = json.loads(output.getvalue())
        errors = [f for f in payload["findings"] if f["severity"] == "error"]
        self.assertEqual(errors, [])  # first: a red gate names the finding, not just the status
        self.assertEqual(status, 0)
        self.assertEqual(payload["commandCount"], 5)


class SourceSurfaceRoot(unittest.TestCase):
    """Spec 631: a `verify:` written as `cq components lint …` must read the changed source."""

    SOURCE = pathlib.Path(__file__).resolve().parent.parent
    DEPLOYED = SOURCE.parent / ".agents"

    def _lint(self, path, root) -> tuple[int, dict]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = cmd_lint(SimpleNamespace(path=path, json=True), str(root))
        return status, json.loads(output.getvalue())

    def test_naming_the_source_judges_it_as_its_own_surface(self):
        status, payload = self._lint(str(self.SOURCE), self.DEPLOYED)
        errors = [f for f in payload["findings"] if f["severity"] == "error"]
        self.assertEqual(errors, [])
        self.assertEqual(status, 0)
        self.assertEqual(payload["root"], str(self.SOURCE))
        self.assertEqual(payload["commandCount"], 5)

    def test_a_bare_lint_beside_the_source_reads_the_source(self):
        status, payload = self._lint(None, self.DEPLOYED)
        self.assertEqual(status, 0)
        self.assertEqual(payload["root"], str(self.SOURCE))
        self.assertEqual(payload["deployed"], str(self.DEPLOYED))
        self.assertEqual(payload["commandCount"], 5)

    def test_naming_the_deployed_surface_still_reads_it(self):
        _, payload = self._lint(str(self.DEPLOYED), self.DEPLOYED)
        self.assertEqual(payload["root"], str(self.DEPLOYED))
        self.assertNotIn("deployed", payload)

    def test_a_deployed_surface_with_no_source_beside_it_is_linted_as_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = pathlib.Path(tmp, ".agents")
            (agents / "skills").mkdir(parents=True)
            (pathlib.Path(tmp, "quenching")).mkdir()  # a folder named so, but not the source
            _, payload = self._lint(None, agents)
        self.assertEqual(payload["root"], str(agents))
        self.assertNotIn("deployed", payload)


class ReferenceRoot(unittest.TestCase):
    """`sk-reference-root`: a reference citation must resolve from an installed references root."""

    COMMON = ".agents/quenching/references/"
    OWN = ".agents/skills/quenching-specs/references/"

    def _codes(self, body: str, known=None) -> list[str]:
        return [f["code"] for f in lint_command(command(body), BASE, None, known)
                if f["code"] == "sk-reference-root"]

    def test_a_bare_components_read_target_is_an_error(self):
        body = "Run `cq components read specs-develop/questions.md --sections x`.\n"
        known = {self.COMMON + "specs-develop/questions.md"}
        self.assertEqual(self._codes(body, known), ["sk-reference-root"])

    def test_a_link_through_the_retired_assets_root_is_an_error(self):
        body = "See [q](assets/references/specs-develop/questions.md).\n"
        self.assertEqual(self._codes(body), ["sk-reference-root"])

    def test_a_rooted_link_is_clean_when_no_tree_is_present(self):
        for root in (self.COMMON, self.OWN):
            self.assertEqual(self._codes(f"See [q]({root}a/questions.md).\n"), [])

    def test_a_rooted_link_to_a_missing_file_is_an_error_with_a_tree(self):
        known = {self.COMMON + "a/real.md", self.OWN + "flow.md"}
        for ok in (f"[r]({self.COMMON}a/real.md)\n", f"[r]({self.OWN}flow.md)\n"):
            self.assertEqual(self._codes(ok, known), [])
        for bad in (f"[r]({self.COMMON}a/gone.md)\n", f"[r]({self.OWN}gone.md)\n", "[r](a/real.md)\n"):
            self.assertEqual(self._codes(bad, known), ["sk-reference-root"], bad)

    def test_a_url_to_a_references_path_is_not_a_finding(self):
        body = "[API](https://example.org/references/api.md) and [b](https://x.io/assets/references/b.md)\n"
        self.assertEqual(self._codes(body), [])

    def test_a_user_doc_link_with_a_references_directory_is_not_a_finding(self):
        body = "[the API](../../docs/references/api.md)\n"
        self.assertEqual(self._codes(body), [])

    def test_a_quoted_components_read_target_without_the_root_is_an_error(self):
        for q in ('"', "'"):
            body = f"Run cq components read {q}assets" + f"/references/a.md{q} --sections x.\n"
            self.assertEqual(self._codes(body), ["sk-reference-root"], q)
        quoted_ok = f'cq components read "{self.COMMON}a.md"\n'
        self.assertEqual(self._codes(quoted_ok), [])


class RouterChecks(unittest.TestCase):
    """The router is a table of flows: its grant is their union and a cited flow must be in it."""

    def _router(self, tmp: str, router_tools: str, flow_tools: str) -> dict:
        skill = pathlib.Path(tmp) / "skills" / "quenching-git"
        (skill / "references").mkdir(parents=True, exist_ok=True)
        (skill / "references" / "go.md").write_text(f"---\nallowed-tools: {flow_tools}\n---\n\n# go\n",
                                                    encoding="utf-8")
        body = "| Flow | Reference |\n| --- | --- |\n| `go` | [references/go.md](.agents/skills/quenching-git/references/go.md) |\n"
        return {"command": "/quenching-git", "path": str(skill / "SKILL.md"), "body": body,
                "frontmatter": {"allowed-tools": router_tools}}

    def test_the_flows_are_read_from_the_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(list(router_flows(self._router(tmp, "Read", "Read"))), ["go"])
        self.assertEqual(router_flows(command("No table here.\n")), {})

    def test_a_tool_a_flow_declares_and_the_router_lacks_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = self._router(tmp, "Read", "Read, Write")
            found = router_grant_findings(cmd, router_flows(cmd), {"command": "/quenching-git", "path": "x"})
            self.assertEqual([(f["code"], f["severity"]) for f in found], [("sk-router-grant", "error")])
            self.assertEqual(found[0]["missing"], ["Write"])

    def test_the_union_is_covered_by_a_wider_or_equal_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            for router_tools, flow_tools in (("Read, Write", "Read, Write"),
                                             ("Bash, Read", "Bash(git status:*), Read"),
                                             ("Bash(cq:*), Read", "Bash(cq git base:*), Read")):
                cmd = self._router(tmp, router_tools, flow_tools)
                self.assertEqual(router_grant_findings(cmd, router_flows(cmd), {"command": "c", "path": "x"}), [],
                                 router_tools)

    def test_a_flow_the_description_does_not_name_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = self._router(tmp, "Read", "Read")
            where = {"command": "/quenching-git", "path": "x"}
            cmd["frontmatter"]["description"] = "Run one flow: status. Not for: x."
            found = router_description_findings(cmd, router_flows(cmd), where)
            self.assertEqual([(f["code"], f["severity"]) for f in found], [("sk-router-description", "error")])
            self.assertEqual(found[0]["missing"], ["go"])
            cmd["frontmatter"]["description"] = "Run one flow: go, status. Not for: x."
            self.assertEqual(router_description_findings(cmd, router_flows(cmd), where), [])

    def test_the_250_budget_binds_a_router_too(self):
        long = 'Trigger on "x". ' + "y" * 400 + " Not for: z."
        with tempfile.TemporaryDirectory() as tmp:
            cmd = self._router(tmp, "Read", "Read")
            cmd["frontmatter"]["description"] = long
            cmd["anomalies"], cmd["hooks"], cmd["hooksParsed"], cmd["bodyLines"] = [], {}, True, 3
            self.assertIn("sk-description-budget", [f["code"] for f in lint_command(cmd, BASE)])
        plain = command("No table.\n")
        plain["frontmatter"]["description"] = long
        self.assertIn("sk-description-budget", [f["code"] for f in lint_command(plain, BASE)])

    def test_a_cited_flow_the_table_does_not_list_is_dangling(self):
        routers = {"quenching-git": {"go"}}
        self.assertEqual(dangling_flow_citations("run `/quenching-git go` then `/quenching-git stop`.", routers),
                         ["/quenching-git stop"])
        self.assertEqual(dangling_flow_citations("`/quenching-" + "old stop`", routers), [])


class StepCriterion(unittest.TestCase):
    def test_child_headings_under_workflow_are_steps_without_numbers(self):
        body = ("## Workflow\n\n### Probe\n\nRead the payload.\n\n"
                "### Report\n\nWrite the report.\n\n**Done when:** report exists.\n")
        self.assertEqual(_numbered_steps(body), ["### Probe", "### Report"])
        self.assertEqual(_step_criteria(body), (2, 1))

    def test_a_top_level_bullet_sequence_under_steps_is_operational(self):
        body = "## Steps\n\n- Probe the front.\n- Report the result.\n"
        self.assertEqual(_numbered_steps(body), ["- Probe the front.", "- Report the result."])

    def test_narrative_bullets_and_a_lone_bullet_are_not_steps(self):
        self.assertEqual(_numbered_steps("## Notes\n\n- A narrative note.\n- Another note.\n"), [])
        self.assertEqual(_numbered_steps("## Workflow\n\n- One sentence of context.\n"), [])


class GateAndGrantLint(unittest.TestCase):
    def _findings(self, body: str, allowed: str) -> list[dict]:
        item = command(body)
        item["frontmatter"]["allowed-tools"] = allowed
        return lint_command(item, BASE)

    def test_a_confirmation_gate_without_ask_user_question_is_an_error(self):
        found = [f for f in self._findings(
            "Present the plan. Wait for the user's confirmation before writing.", "Read, Write")
                 if f["code"] == "sk-prose-gate"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "error")
        self.assertIn("AskUserQuestion", found[0]["remedy"])

    def test_a_fenced_git_call_without_a_matching_grant_is_an_error(self):
        found = [f for f in self._findings("```bash\ngit add -- file\n```",
                                            "Read, Bash(git status:*)")
                 if f["code"] == "sk-grant-gap"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["tool"], "git add")
        self.assertEqual(found[0]["line"], 2)
        self.assertIn("Bash(git add:*)", found[0]["remedy"])

    def test_historical_or_negative_confirmation_prose_is_not_a_gate(self):
        bodies = (
            "A previous run waited for confirmation; this report only describes it.",
            "Never ask for confirmation here; the operation is read-only.",
        )
        for body in bodies:
            with self.subTest(body=body):
                self.assertNotIn("sk-prose-gate",
                                 {f["code"] for f in self._findings(body, "Read")})


class AllowedToolsForms(unittest.TestCase):
    """One grant written in line, as `[a, b]` and as `- item` is one grant to every rule."""

    TOOLS = ("Bash", "Read", "Bash(git add:*, git commit:*)")
    SCOPED = ("Read", "Bash(git add:*, git commit:*)")
    BODY = ("Wait for the user's confirmation before writing.\n"
            "```bash\ngit status\n```\n")

    @staticmethod
    def _forms(key: str, tools: tuple[str, ...]) -> dict[str, str]:
        return {"line": f"{key}: {', '.join(tools)}\n",
                "flow": f"{key}: [{', '.join(tools)}]\n",
                "quoted flow": f"{key}: [{', '.join(json.dumps(t) for t in tools)}]\n",
                "block": f"{key}:\n" + "".join(f"  - {t}\n" for t in tools),
                "spaces": f"{key}: {' '.join(tools)}\n",
                "unindented": f"{key}:\n" + "".join(f"- {t}\n" for t in tools),
                "several lines": f"{key}: [\n" + "".join(f"  {t},\n" for t in tools) + "]\n",
                "comments": f"{key}:\n" + "".join(f"  - {t} # why\n" for t in tools),
                "empty items": f"{key}:\n" + "".join(f"  -\n  - {t}\n" for t in tools)}

    def _lint(self, head: str, body: str) -> list[tuple]:
        item = command(body)
        item["frontmatter"] = {**item["frontmatter"], **parse_frontmatter(f"---\n{head}---\n")}
        return sorted((f["code"], f.get("tool", "")) for f in lint_command(item, BASE))

    def test_every_form_gets_the_same_command_findings(self):
        for tools, expected in ((self.TOOLS, ("sk-unscoped-bash", "Bash")),
                                (self.SCOPED, ("sk-grant-gap", "git status")),
                                (("AskUserQuestion",), ("sk-fork-gate", ""))):
            seen = {name: self._lint("context: fork\n" + head, self.BODY)
                    for name, head in self._forms("allowed-tools", tools).items()}
            self.assertIn(expected, seen["line"])
            for name, found in seen.items():
                self.assertEqual(found, seen["line"], (name, tools))

    def test_every_form_covers_the_same_router_union(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = pathlib.Path(tmp, "go.md")
            flows = {"go": str(ref)}
            for flow_name, flow in self._forms("allowed-tools", self.SCOPED).items():
                ref.write_text(f"---\n{flow}---\n", encoding="utf-8")
                for name, router in self._forms("allowed-tools", self.SCOPED).items():
                    cmd = {"frontmatter": parse_frontmatter(f"---\n{router}---\n")}
                    self.assertEqual(router_grant_findings(cmd, flows, {}), [], (flow_name, name))

    def test_every_form_gets_the_same_agent_findings(self):
        tools = self._forms("tools", ("Skill",) + self.SCOPED)
        deny = self._forms("disallowedTools", ("Bash(x:*)",))
        seen = {}
        for name in tools:
            with tempfile.TemporaryDirectory() as root:
                agents = pathlib.Path(root, "agents")
                agents.mkdir()
                (agents / "a.md").write_text(
                    f"---\nname: a\n{tools[name]}{deny[name]}---\n`git status`\n",
                    encoding="utf-8")
                seen[name] = [(f["code"], f["tool"]) for f in lint_agents(root, root)]
        self.assertEqual({code for code, _ in seen["line"]},
                         {"sk-agent-disallowed-bash", "sk-agent-skill-widens", "sk-agent-grant-gap"})
        for name, found in seen.items():
            self.assertEqual(found, seen["line"], name)

    def test_a_value_that_is_no_list_of_tools_grants_nothing(self):
        for head in ("allowed-tools:\n", "allowed-tools: []\n", "allowed-tools: null\n",
                     "allowed-tools: ~\n", "allowed-tools: 5\n", "allowed-tools: [[Bash], Read]\n",
                     "allowed-tools:\n  Bash: x\n", "allowed-tools: {Bash: x}\n"):
            found = self._lint(head, self.BODY)
            self.assertIn(("sk-grant-gap", "git status"), found, head)
            self.assertNotIn(("sk-unscoped-bash", "Bash"), found, head)


class SplitTools(unittest.TestCase):
    def test_spaces_split_only_outside_parentheses_and_quotes(self):
        for spec, want in (
                ("Read Bash", ["Read", "Bash"]),
                ("Read,Bash  Grep\nGlob", ["Read", "Bash", "Grep", "Glob"]),
                ("Bash(git log:*) Read", ["Bash(git log:*)", "Read"]),
                ("Bash(git add:*, git commit:*) Read", ["Bash(git add:*, git commit:*)", "Read"]),
                ("Bash (git log:*), Read", ["Bash (git log:*)", "Read"]),
                ("'my tool' Read", ["'my tool'", "Read"]),
                (["Read Bash", "Grep"], ["Read", "Bash", "Grep"])):
            self.assertEqual(_split_tools(spec), want, spec)


class MarkerPredicate(unittest.TestCase):
    def test_a_line_opening_with_the_marker_prices_the_grant(self):
        """Kills: `marker_present` → always `False`."""
        self.assertTrue(marker_present(PRICED_BODY, TOOL))

    def test_a_body_that_says_nothing_does_not(self):
        """Kills: `marker_present` → always `True`."""
        self.assertFalse(marker_present(UNPRICED_BODY, TOOL))

    def test_a_near_miss_does_not(self):
        """Kills: any test looser than the literal line — a reader skimming for "Why".

        `scoped` for `unrestricted` is one word apart from the marker and means the opposite
        of what the grant is."""
        self.assertFalse(marker_present(NEAR_MISS_BODY, TOOL))

    def test_the_marker_mentioned_mid_line_does_not(self):
        """Kills: `startswith` → `in`.

        The marker is a LINE, not a mention. Prose explaining the convention names it in
        passing, and a body that explains pricing has not priced anything."""
        self.assertFalse(marker_present(MENTIONED_BODY, TOOL))

    def test_the_marker_quoted_inside_a_fence_does_not(self):
        """Kills: drop the fence state.

        This repo's own moulds show the marker in a fenced example. A body that demonstrates
        what pricing looks like has not priced anything."""
        self.assertFalse(marker_present(FENCED_BODY, TOOL))

    def test_the_marker_is_derived_from_the_tool_name(self):
        """The literal is parameterised, so a second unscoped tool gets its marker for free
        instead of silently sharing Bash's."""
        self.assertIn(f"`{TOOL}`", MARKER)
        self.assertNotEqual(unscoped_marker(TOOL), unscoped_marker("Write"))


class FindingShape(unittest.TestCase):
    """The finding is reported in BOTH cases — the grant is the whole shell either way, and a
    check that fell silent on a priced body would be trading a report for a marker."""

    def test_both_bodies_still_raise_the_finding_at_warn(self):
        for label, body in (("priced", PRICED_BODY), ("unpriced", UNPRICED_BODY)):
            with self.subTest(label):
                found = unscoped(body)
                self.assertEqual(found["severity"], "warn")
                self.assertEqual(found["tool"], TOOL)

    def test_priced_is_carried_as_data_not_only_as_prose(self):
        """A JSON consumer decides on the field, never by matching the message text."""
        self.assertTrue(unscoped(PRICED_BODY)["priced"])
        self.assertFalse(unscoped(UNPRICED_BODY)["priced"])

    def test_the_unpriced_message_carries_the_exact_marker_to_write(self):
        """The remedy has to be followable from the message alone — that is the whole defect
        this spec closes."""
        self.assertIn(MARKER, unscoped(UNPRICED_BODY)["message"])

    def test_the_priced_message_claims_presence_and_nothing_about_quality(self):
        message = unscoped(PRICED_BODY)["message"]
        self.assertIn("whole shell", message)
        self.assertNotIn(MARKER, message)


class BodySizeBudgetTests(unittest.TestCase):
    def _codes(self, body: str) -> set[str]:
        return {f["code"] for f in lint_command(command(body), BASE)}

    def test_a_body_over_the_budget_warns(self):
        found = [f for f in lint_command(command("x" * 13000), BASE) if f["code"] == "sk-body-size"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warn")

    def test_a_body_under_the_budget_is_silent(self):
        self.assertNotIn("sk-body-size", self._codes("x" * 1000))

    def test_a_justified_opt_out_line_silences_it(self):
        body = "<!-- body-size: justified — one atomic procedure -->\n" + "x" * 13000
        self.assertNotIn("sk-body-size", self._codes(body))

    def test_the_budget_counts_bytes_not_characters(self):
        self.assertIn("sk-body-size", self._codes("é" * 7000))


class CqCallsAgainstTheParsers(unittest.TestCase):
    """A `cq` call in prose is checked against the pillar's real argparse, in commands and agents."""

    WHERE = {"command": "agent:x", "path": "agents/x.md"}

    def _codes(self, body):
        return [f["code"] for f in _cq_call_findings(body, self.WHERE)]

    def test_a_missing_required_option_is_a_flag_finding(self):
        found = _cq_call_findings("run `cq specs task --check 1.1` first", self.WHERE)
        self.assertEqual([f["code"] for f in found], ["sk-cq-flag"])
        self.assertEqual(found[0]["severity"], "error")
        self.assertEqual(found[0]["line"], 1)
        self.assertIn("--spec", found[0]["message"])

    def test_show_and_parallel_without_an_id_are_flag_findings(self):
        for call in ("cq specs show --task 1.1", "cq specs parallel --json"):
            found = _cq_call_findings(f"```bash\n{call}\n```\n", self.WHERE)
            self.assertEqual([f["code"] for f in found], ["sk-cq-flag"], call)
            self.assertIn("--spec", found[0]["message"])

    def test_show_and_parallel_with_an_id_are_clean(self):
        body = "```bash\ncq specs show 12 --task 1.1\ncq specs parallel --spec 12\ncq specs status\n```\n"
        self.assertEqual(self._codes(body), [])

    def test_an_unknown_flag_is_a_flag_finding(self):
        self.assertEqual(self._codes("`cq specs show --spec <id> --nope`"), ["sk-cq-flag"])

    def test_an_unknown_verb_is_named(self):
        found = _cq_call_findings("`cq specs bogus`", self.WHERE)
        self.assertEqual([f["code"] for f in found], ["sk-cq-unknown-verb"])
        self.assertIn("bogus", found[0]["message"])

    def test_an_unknown_pillar_is_an_unknown_verb_of_cq(self):
        for body in ("Run `cq session context --json`.", "`cq spces show --spec 1`",
                     "```bash\ncq --root . session context\n```\n"):
            found = _cq_call_findings(body, self.WHERE)
            self.assertEqual([f["code"] for f in found], ["sk-cq-unknown-verb"], body)
            self.assertIn("is not a verb of `cq`", found[0]["message"], body)

    def test_the_launchers_own_commands_and_a_placeholder_pillar_are_clean(self):
        body = ("`cq deploy --target . --write`\n\n`cq doctor --json`\n\n`cq modules`\n\n"
                "`cq --root . doctor`\n\n`cq <pillar> --help`\n\n`cq --version`\n")
        self.assertEqual(self._codes(body), [])

    def test_modules_after_a_global_option_is_an_unknown_verb(self):
        for body in ("Run `cq --root /tmp modules --json`.", "`cq --root=. modules`"):
            found = _cq_call_findings(body, self.WHERE)
            self.assertEqual([f["code"] for f in found], ["sk-cq-unknown-verb"], body)
            self.assertIn("first word of `cq`", found[0]["message"], body)
        self.assertEqual(self._codes("`cq --root . deploy --target . --write`\n\n`cq modules --json`\n"), [])

    def test_a_correct_call_is_clean_inline_and_fenced(self):
        body = "`cq specs show --spec <id> --json`\n\n```bash\ncq --root . specs status --spec 1\n```\n"
        self.assertEqual(self._codes(body), [])

    def test_a_negated_line_is_ignored(self):
        self.assertEqual(self._codes("never run `cq specs bogus`"), [])

    def test_no_before_another_noun_negates_nothing(self):
        self.assertEqual(self._codes("When no reviewer answered `cq specs bogus` it stamps."), ["sk-cq-unknown-verb"])

    def test_never_skip_is_a_double_negation_that_requires_the_call(self):
        self.assertEqual(self._codes("Never skip `cq specs bogus` once done."), ["sk-cq-unknown-verb"])

    def test_do_not_skip_is_a_double_negation_that_requires_the_call(self):
        self.assertEqual(self._codes("Do not skip `cq specs bogus` once done."), ["sk-cq-unknown-verb"])

    def test_no_right_before_the_span_still_negates(self):
        for line in ("there is no `cq specs bogus` grant", "it is no longer `cq specs bogus`"):
            self.assertEqual(self._codes(line), [], line)

    def test_no_longer_before_a_verb_negates(self):
        for line in ("Do that, no longer call `cq specs bogus` here", "we no longer run `cq specs bogus`"):
            self.assertEqual(self._codes(line), [], line)

    def test_no_more_before_a_verb_negates(self):
        for line in ("we no more run `cq specs bogus`", "it will no more call `cq specs bogus`"):
            self.assertEqual(self._codes(line), [], line)

    def test_no_more_than_is_a_limit_and_requires_the_call(self):
        self.assertEqual(self._codes("Run no more than one `cq specs bogus` per task."), ["sk-cq-unknown-verb"])

    def test_a_bare_skip_still_negates(self):
        self.assertEqual(self._codes("the runner skips `cq specs bogus`"), [])

    def test_a_span_that_only_names_the_verb_cites_it(self):
        self.assertEqual(self._codes("the tick is `cq specs task --check`"), [])

    def test_a_fenced_call_continued_with_a_backslash_is_one_call(self):
        body = "```bash\ncq specs show \\\n  --spec 1\n```\n"
        self.assertEqual(self._codes(body), [])


class AgentGrantGap(unittest.TestCase):
    WHERE = {"command": "agent:x", "path": "agents/x.md"}

    def test_a_cq_call_without_its_grant_is_a_gap(self):
        found = _agent_grant_findings("run `cq specs record 1 branch`", "Read, Bash(cq specs show:*)",
                                      self.WHERE)
        self.assertEqual([f["code"] for f in found], ["sk-agent-grant-gap"])
        self.assertEqual(found[0]["tool"], "cq specs record")

    def test_a_granted_call_and_an_unscoped_bash_are_clean(self):
        body = "`cq specs show --spec 1` and `git log -3`"
        self.assertEqual(_agent_grant_findings(body, "Bash(cq specs show:*), Bash(git log:*)",
                                               self.WHERE), [])
        self.assertEqual(_agent_grant_findings(body, "Bash, Read", self.WHERE), [])

    def test_a_bare_call_granted_by_the_launcher_path_is_warned_once_with_what_to_type(self):
        body = "call `cq git worktree adopt --json` once, then `cq git worktree adopt`"
        for launcher in (".agents/quenching/bin/cq", ".agents/quenching/bin/cq.cmd"):
            found = _agent_grant_findings(body, f"Read, Bash({launcher} git worktree adopt:*)", self.WHERE)
            self.assertEqual([("sk-agent-grant-gap", "warn")],
                             [(f["code"], f["severity"]) for f in found], launcher)
            self.assertIn(f"type `{launcher} git worktree adopt --json`", found[0]["message"])

    def test_a_body_that_types_what_the_warning_asks_is_clean(self):
        for launcher in (".agents/quenching/bin/cq", ".agents/quenching/bin/cq.cmd"):
            self.assertEqual(_agent_grant_findings(
                f"call `{launcher} git worktree adopt --json`",
                f"Bash({launcher} git worktree adopt:*)", self.WHERE), [], launcher)

    def test_only_a_bare_cq_is_warned_and_any_other_spelling_is_an_error(self):
        path = ".agents/quenching/bin/cq"
        verb = "git worktree adopt"
        for typed in (f"OUT=$(cq {verb})", f"$(cq {verb})", f"$ cq {verb}", f"cd x && cq {verb}",
                      f"cd x && {path} {verb}", f"OUT={path} {verb}", f"$ {path} {verb}", f'"{path}" {verb}', f'"cq" {verb}'):
            found = _agent_grant_findings(f"```bash\n{typed}\n```", f"Bash({path} {verb}:*)", self.WHERE)
            self.assertEqual([("sk-agent-grant-gap", "error")],
                             [(f["code"], f["severity"]) for f in found], typed)

    def test_the_granted_launcher_is_clean_only_when_typed_character_by_character(self):
        path = ".agents/quenching/bin/cq"
        grant = f"{path} git worktree adopt"
        exact = (grant, f"{grant} --json", f"{grant} && ls")
        error = (f'{path} "git" worktree adopt --json', f"{path} git worktree 'adopt' --json",
                 f"{path} git  worktree  adopt", f"{path}  git worktree adopt", f"{path} [git] worktree adopt",
                 f"{grant}, then", f"{grant})", f"{grant};", f"OUT=$({grant})")
        continued = (f"{path} \\\n  git worktree adopt", f"{path} git worktree \\\n  adopt",
                     f"{grant} \\\n  --json")
        table = [(typed, fenced, []) for typed in exact for fenced in (False, True)]
        table += [(typed, fenced, ["error"]) for typed in error for fenced in (False, True)]
        table += [(typed, True, ["error"]) for typed in continued]
        for typed, fenced, expected in table:
            with self.subTest(typed=typed, fenced=fenced):
                body = f"```bash\n{typed}\n```" if fenced else f"run `{typed}` once"
                found = _agent_grant_findings(body, f"Bash({grant}:*)", self.WHERE)
                self.assertEqual(expected, [f["severity"] for f in found])

    def test_a_warned_call_does_not_hide_a_sibling_verb_without_a_grant(self):
        found = _agent_grant_findings("`cq git worktree adopt` and `cq git worktree slots`",
                                      "Bash(.agents/quenching/bin/cq git worktree adopt:*)", self.WHERE)
        self.assertEqual([("warn", "cq git worktree adopt"), ("error", "cq git worktree slots")],
                         [(f["severity"], f["invocation"]) for f in found])

    def test_the_installed_launcher_covers_no_other_verb_and_no_other_path_counts(self):
        body = "call `cq git worktree adopt --json` once"
        for grant in (".agents/quenching/bin/cq git worktree slots", ".agents/quenching/bin/cqx git",
                      "tools/cq git worktree adopt", "x/.agents/quenching/bin/cq git worktree adopt"):
            found = _agent_grant_findings(body, f"Bash({grant}:*)", self.WHERE)
            self.assertEqual([(f["code"], f["severity"]) for f in found],
                             [("sk-agent-grant-gap", "error")], grant)

    def test_a_line_that_says_the_agent_does_not_run_the_verb_is_clean(self):
        for body in ("The steward does not run `cq specs record`.",
                     "It skips the command's `cq specs record` stamp.",
                     "It cannot call `cq specs record`."):
            self.assertEqual(_agent_grant_findings(body, "Read", self.WHERE), [], body)

    def test_a_real_call_on_a_line_with_a_loose_negation_is_still_a_gap(self):
        for body in ("It runs `cq specs record 1 branch` without asking.",
                     "It skips the check. Then run `cq specs record 1 branch`.",
                     "Never mind: run `cq specs record 1 branch`."):
            found = _agent_grant_findings(body, "Read", self.WHERE)
            self.assertEqual([f["code"] for f in found], ["sk-agent-grant-gap"], body)

    def test_negation_is_adjacent_wrapped_lines_and_abbreviations_included(self):
        for body in ("The steward never\n`cq specs record`s anything.",
                     "Never run task 3.1's `cq specs record` yourself.",
                     "Never stamp a record, e.g. `cq specs record 1 pr`.",
                     "It holds no `cq specs record` grant."):
            self.assertEqual(_agent_grant_findings(body, "Read", self.WHERE), [], body)
        for body in ("Without a PR yet, open it with `gh pr create --base main`.",
                     "When the store cannot answer, retry `cq specs record 1 pr`."):
            found = _agent_grant_findings(body, "Read", self.WHERE)
            self.assertEqual([f["code"] for f in found], ["sk-agent-grant-gap"], body)

    def test_an_option_before_the_verb_falls_outside_the_grant(self):
        for tools, body in (("Bash(cq specs show:*)", "`cq --root <wt> specs show --spec 1 --full`"),
                            ("Bash(cq specs show:*)", "`cq specs --root <wt> show --spec 1`"),
                            ("Bash(git status:*)", "`git -C <wt> status --porcelain`")):
            found = _agent_grant_findings(body, tools, self.WHERE)
            self.assertEqual([f["code"] for f in found], ["sk-agent-grant-gap"], body)
            self.assertIn("option before its verb", found[0]["message"], body)

    def test_an_option_after_the_verb_stays_inside_the_grant(self):
        for tools, body in (("Bash(cq specs show:*)", "`cq specs show --spec 1 --full`"),
                            ("Bash(git status:*)", "`git status --porcelain`")):
            self.assertEqual(_agent_grant_findings(body, tools, self.WHERE), [], body)

    def test_a_missing_grant_and_a_displaced_option_on_one_verb_are_both_reported(self):
        body = "`cq --root <wt> specs show --spec 1` and `cq specs show --spec 2`"
        self.assertEqual(len(_agent_grant_findings(body, "Bash(cq specs show:*)", self.WHERE)), 1)
        body = "`cq --root <wt> specs show --spec 1` and `cq specs record 1 pr`"
        self.assertEqual(len(_agent_grant_findings(body, "Bash(cq specs show:*)", self.WHERE)), 2)

    def test_lint_agents_reads_the_agents_folder(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            (agents / "a.md").write_text(
                "---\nname: a\ntools: Read, Bash(cq specs task:*)\n---\n"
                "Run `cq specs task --check 1.1` then `cq specs record 1 branch`.\n", encoding="utf-8")
            codes = sorted(f["code"] for f in lint_agents(root, root))
        self.assertEqual(codes, ["sk-agent-grant-gap", "sk-cq-cli-citation", "sk-cq-cli-citation",
                                 "sk-cq-flag"])

    def test_lint_agents_reads_the_body_beside_a_generic_surface(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, ".claude", "agents")
            agents.mkdir(parents=True)
            (agents / "a.md").write_text(
                "---\nname: a\ntools: Read\n---\nRun `git status`.\n", encoding="utf-8")
            surface = os.path.join(root, ".agents")
            found = lint_agents(surface, surface)
        self.assertEqual([(f["code"], f["path"]) for f in found],
                         [("sk-agent-grant-gap", "../.claude/agents/a.md")])

    def test_one_agent_body_gets_the_same_findings_through_claude_and_agents(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, ".claude", "agents")
            agents.mkdir(parents=True)
            (agents / "a.md").write_text(
                "---\nname: a\ntools: Skill, Bash(cq specs task:*)\ndisallowedTools: Bash(x:*)\n---\n"
                "`cq specs task --nope` `cq specs nope` `cq specs record 1 branch` `git status`\n"
                "`nope_read(verb=\"x\")` `git_nope(verb=\"x\")` `git_read(\"state\")`\n", encoding="utf-8")
            seen = {}
            for folder in (".claude", ".agents"):
                surface = os.path.join(root, folder)
                found = lint_agents(surface, surface, mount=frozenset({"specs"}))
                seen[folder] = ({f["code"] for f in found}, {f["path"] for f in found})
        self.assertEqual(seen[".claude"][0], seen[".agents"][0])
        self.assertEqual(seen[".claude"][0], {
            "sk-agent-disallowed-bash", "sk-agent-grant-gap", "sk-agent-skill-widens",
            "sk-cq-cli-citation", "sk-cq-flag", "sk-cq-unknown-verb", "sk-mcp-hidden-citation",
            "sk-mcp-unknown-tool"})
        self.assertEqual({"agents/a.md"}, seen[".claude"][1])
        self.assertEqual({"../.claude/agents/a.md"}, seen[".agents"][1])

    def agent_that_cannot_be_opened(self, make) -> None:
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            make(agents / "a.md")
            found = lint_agents(root, root)
        self.assertEqual([(f["code"], f["severity"], f["path"]) for f in found],
                         [("sk-unreadable", "error", "agents/a.md")])
        self.assertIn("cannot be opened", found[0]["message"])

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_an_agent_that_is_a_dangling_link_is_unreadable(self):
        self.agent_that_cannot_be_opened(lambda path: path.symlink_to("nowhere"))

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_an_agent_that_is_a_looping_link_is_unreadable(self):
        self.agent_that_cannot_be_opened(lambda path: path.symlink_to(path.name))

    def test_an_agent_that_is_a_directory_is_unreadable(self):
        self.agent_that_cannot_be_opened(lambda path: path.mkdir())

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "the mode does not stop this reader")
    def test_an_agent_without_read_permission_is_unreadable(self):
        def locked(path):
            path.write_text("---\nname: a\n---\n", encoding="utf-8")
            path.chmod(0)
        self.agent_that_cannot_be_opened(locked)

    def test_doctor_reports_a_settings_file_that_is_not_utf8(self):
        from quenching.components.commands.doctor import _wider_findings
        with tempfile.TemporaryDirectory() as root:
            pathlib.Path(root, "settings.json").write_bytes(b'{"hooks": {}, "x": "\xe9"}')
            found = _wider_findings(root)
        self.assertEqual([(f["code"], f["path"]) for f in found],
                         [("sk-unreadable", "settings.json")])

    def test_lint_without_commands_still_checks_the_agents(self):
        from quenching.components.commands.lint import cmd_lint
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            (agents / "a.md").write_text(
                "---\nname: a\ntools: Read, Skill\n---\nbody\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_lint(SimpleNamespace(path=None, json=True), root)
        codes = [f["code"] for f in json.loads(out.getvalue())["findings"]]
        self.assertEqual(codes, ["sk-agent-skill-widens"])

    def test_a_bash_pattern_in_disallowed_tools_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            (agents / "a.md").write_text(
                "---\nname: a\ntools: Bash(echo:*), Read\ndisallowedTools: Bash(x:*), Write\n---\nBody.\n",
                encoding="utf-8")
            (agents / "b.md").write_text(
                "---\nname: b\ntools: Bash(echo:*)\ndisallowedTools: Write\n---\nBody.\n",
                encoding="utf-8")
            found = lint_agents(root, root)
        self.assertEqual([(f["code"], f["command"]) for f in found],
                         [("sk-agent-disallowed-bash", "agent:a")])

    def test_disallowed_tools_in_yaml_list_forms_is_an_error(self):
        forms = {"block": "disallowedTools:\n  - Write\n  - Bash(x:*)\n",
                 "flow": "disallowedTools: [Write, Bash(x:*)]\n",
                 "scalar": "disallowedTools: Write, Bash(x:*)\n"}
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            for name, line in forms.items():
                (agents / f"{name}.md").write_text(
                    f"---\nname: {name}\ntools: Bash(echo:*)\n{line}---\nBody.\n", encoding="utf-8")
            found = lint_agents(root, root)
        self.assertEqual(sorted((f["code"], f["command"]) for f in found),
                         [("sk-agent-disallowed-bash", f"agent:{n}") for n in ("block", "flow", "scalar")])


    def test_a_bare_bash_in_disallowed_tools_is_an_error_when_the_agent_needs_shell(self):
        cases = {
            "grant": "---\nname: grant\ntools: Bash(git status:*)\ndisallowedTools: Bash\n---\nBody.\n",
            "call": "---\nname: call\ntools: Read\ndisallowedTools: Bash\n---\nRun `git status --short`.\n",
            "fence": "---\nname: fence\ntools: Read\ndisallowedTools: Bash\n---\nOnly read.\n",
        }
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            for name, text in cases.items():
                (agents / f"{name}.md").write_text(text, encoding="utf-8")
            found = [f for f in lint_agents(root, root) if f["code"] == "sk-agent-disallowed-bash"]
        self.assertEqual(sorted((f["code"], f["command"]) for f in found),
                         [("sk-agent-disallowed-bash", "agent:call"),
                          ("sk-agent-disallowed-bash", "agent:grant")])

    def test_skill_without_unrestricted_bash_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            for name, tools in (("a", "Bash(echo:*), Read, Skill"), ("b", "Read, Skill(x)"),
                                ("c", "Bash, Read, Skill"), ("d", "Bash(echo:*), Read")):
                (agents / f"{name}.md").write_text(f"---\nname: {name}\ntools: {tools}\n---\nBody.\n",
                                                   encoding="utf-8")
            found = lint_agents(root, root)
        self.assertEqual([(f["code"], f["command"], f["tool"]) for f in found],
                         [("sk-agent-skill-widens", "agent:a", "Skill"),
                          ("sk-agent-skill-widens", "agent:b", "Skill(x)")])

    def test_skill_in_a_yaml_list_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            for name, tools in (("inline", "Read, Skill"), ("block", "\n  - Read\n  - Skill"),
                                ("flow", "[Read, Skill]"), ("bash", "\n  - Bash\n  - Skill")):
                (agents / f"{name}.md").write_text(f"---\nname: {name}\ntools: {tools}\n---\nBody.\n",
                                                   encoding="utf-8")
            found = lint_agents(root, root)
        self.assertEqual(sorted((f["command"], f["tool"]) for f in found
                                if f["code"] == "sk-agent-skill-widens"),
                         [("agent:block", "Skill"), ("agent:flow", "Skill"), ("agent:inline", "Skill")])

    def test_skill_after_a_comma_continuation_is_an_error(self):
        with tempfile.TemporaryDirectory() as root:
            agents = pathlib.Path(root, "agents")
            agents.mkdir()
            (agents / "cont.md").write_text("---\nname: cont\ntools: Read,\n  Skill\n---\nBody.\n",
                                            encoding="utf-8")
            found = lint_agents(root, root)
        self.assertEqual([(f["code"], f["tool"]) for f in found], [("sk-agent-skill-widens", "Skill")])


class DanglingCitation(unittest.TestCase):
    """A target's own surface: a cited `/front:verb` whose front exists but whose verb was
    removed is a finding in `lint` and in `doctor`; a plugin's command is not."""

    def _target(self, root: str, bodies: dict[str, str]) -> None:
        for rel_path, body in bodies.items():
            path = pathlib.Path(root, "commands", rel_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"---\ndescription: d\n---\n{body}\n", encoding="utf-8")

    def _codes(self, fn, root: str) -> list[str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            fn(SimpleNamespace(path=None, json=True), root)
        return [f["code"] for f in json.loads(out.getvalue())["findings"]
                if f["code"] == "sk-dangling-citation"]

    def test_a_removed_verb_of_an_existing_front_is_reported_by_lint_and_doctor(self):
        from quenching.components.commands.doctor import cmd_doctor
        with tempfile.TemporaryDirectory() as root:
            self._target(root, {"frente/novo.md": "Run /frente:velho first.",
                                "frente/outro.md": "Body."})
            self.assertEqual(self._codes(cmd_lint, root), ["sk-dangling-citation"])
            self.assertEqual(self._codes(cmd_doctor, root), ["sk-dangling-citation"])

    def test_live_plugin_and_unknown_front_citations_are_silent(self):
        from quenching.components.commands.doctor import cmd_doctor
        body = ("See /frente:novo, /quenching-specs develop and /alheia:coisa, "
                "and the namespace /frente:grupo.")
        with tempfile.TemporaryDirectory() as root:
            self._target(root, {"frente/novo.md": body, "frente/grupo/a.md": "Body."})
            self.assertEqual(self._codes(cmd_lint, root), [])
            self.assertEqual(self._codes(cmd_doctor, root), [])

    @staticmethod
    def _mark_source(root: str) -> None:
        """Make `root` the source of quenching: it carries `VERSION` and `assets/modules.json`."""
        pathlib.Path(root, "VERSION").write_text("1.0.0\n", encoding="utf-8")
        modules = pathlib.Path(root, "assets", "modules.json")
        modules.parent.mkdir(exist_ok=True)
        modules.write_text('{"modules": []}', encoding="utf-8")

    def test_a_plugin_surface_is_left_to_the_bare_citation_check(self):
        with tempfile.TemporaryDirectory() as root:
            self._target(root, {"frente/novo.md": "Run /frente:velho first."})
            self._mark_source(root)
            self.assertEqual(self._codes(cmd_lint, root), [])

    def _lint_other(self, cwd: str, path: str) -> list[str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmd_lint(SimpleNamespace(path=path, json=True), cwd)
        return [f["code"] for f in json.loads(out.getvalue())["findings"]
                if f["code"] == "sk-dangling-citation"]

    def test_the_target_surface_judges_its_citations_not_the_cwd_surface(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/velho.md": "Body.", "frente/outro.md": "Body."})
            self._target(target, {"frente/novo.md": "Run /frente:velho first.",
                                  "frente/outro.md": "Body."})
            tgt = os.path.join(target)
            self.assertEqual(self._lint_other(cwd, tgt), ["sk-dangling-citation"])
            # a file inside the target keeps the surface that contains it
            one = os.path.join(target, "commands", "frente", "novo.md")
            self.assertEqual(self._lint_other(cwd, one), ["sk-dangling-citation"])

    def test_a_cwd_front_does_not_accuse_a_target_citation_that_exists_there(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/outro.md": "Body."})
            self._target(target, {"frente/novo.md": "Run /frente:velho first.",
                                  "frente/velho.md": "Body."})
            self.assertEqual(self._lint_other(cwd, target), [])

    def _findings_other(self, cwd: str, path: str) -> list[dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmd_lint(SimpleNamespace(path=path, json=True), cwd)
        return json.loads(out.getvalue())["findings"]

    def test_the_commands_dir_of_a_target_is_judged_by_the_target_surface(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/outro.md": "Body."})
            self._target(target, {"frente/novo.md": "Run /frente:velho first.",
                                  "frente/velho.md": "Body."})
            commands_dir = os.path.join(target, "commands")
            self.assertEqual(self._lint_other(cwd, commands_dir), [])

    def test_a_source_target_keeps_its_prefix_from_a_cwd_that_is_not_the_source(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/outro.md": "Body."})
            self._target(target, {"frente/novo.md": "Run /frente:outro first.",
                                  "frente/outro.md": "Body."})
            self._mark_source(target)
            codes = [f["code"] for f in self._findings_other(cwd, target)]
            self.assertIn("sk-bare-citation", codes)

    def test_a_nested_command_file_is_judged_by_the_commands_dir_that_holds_it(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/outro.md": "Body."})
            self._target(target, {"frente/novo.md": "Run /frente:velho first.",
                                  "frente/outro.md": "Body."})
            commands_dir = os.path.join(target, "commands")
            one = os.path.join(commands_dir, "frente", "novo.md")

            def payload(path: str) -> dict:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cmd_lint(SimpleNamespace(path=path, json=True), cwd)
                return json.loads(out.getvalue())

            folder, single = payload(commands_dir), payload(one)
            self.assertEqual(single["root"], commands_dir)
            expected = [f for f in folder["findings"] if f.get("command") == "/frente:novo"]
            self.assertTrue(expected)
            self.assertEqual(single["findings"], expected)
            self.assertEqual({f["command"] for f in single["findings"]}, {"/frente:novo"})


    def test_a_cwd_source_prefix_is_not_applied_to_a_bare_target(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/outro.md": "Body."})
            self._mark_source(cwd)
            self._target(target, {"frente/novo.md": "Run /frente:outro first.",
                                  "frente/outro.md": "Body."})
            codes = [f["code"] for f in self._findings_other(cwd, target)]
            self.assertNotIn("sk-bare-citation", codes)

    def test_the_agents_of_a_target_are_judged_from_another_cwd(self):
        with tempfile.TemporaryDirectory() as cwd, tempfile.TemporaryDirectory() as target:
            self._target(cwd, {"frente/outro.md": "Body."})
            self._target(target, {"frente/outro.md": "Body."})
            agents = pathlib.Path(target, "agents")
            agents.mkdir()
            (agents / "a.md").write_text(
                "---\nname: a\ntools: Read, Skill\n---\nbody\n", encoding="utf-8")
            codes = [f["code"] for f in self._findings_other(cwd, target)]
            self.assertIn("sk-agent-skill-widens", codes)

    def test_the_predicate_reports_each_miss_once(self):
        self.assertEqual(dangling_citations("/a:x /a:x /a:y /b:z", {"/a:x"}), ["/a:y"])



Q = "quenching"   # spelled apart so the proof doctor reads no made-up skill as a citation


class UnresolvedRoutes(unittest.TestCase):
    """A route cited in a body that resolves to no skill of the surface: a router removed, the
    hyphenated flow form, a skill the target no longer has."""

    def _surface(self, root: str, skills: dict[str, str]) -> None:
        for name, body in skills.items():
            path = pathlib.Path(root, ".agents", "skills", name, "SKILL.md")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"---\nname: {name}\ndescription: d\n---\n{body}\n", encoding="utf-8")

    def _found(self, surface: str) -> list[dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmd_lint(SimpleNamespace(path=None, json=True), surface)
        return [f for f in json.loads(out.getvalue())["findings"]
                if f["code"] == "sk-dangling-citation"]

    ROUTER = ("| Flow | Reference |\n| --- | --- |\n"
              "| `create` | [references/create.md](references/create.md) |\n")

    def test_the_three_forms_on_a_target_with_the_right_route_in_the_message(self):
        body = (f"Not for: x → `/{Q}-specs-create`, `/{Q}-foo align` and "
                "`/minha-skill-apagada`.")
        with tempfile.TemporaryDirectory() as root:
            self._surface(root, {"quenching-specs": self.ROUTER, "minha": body})
            found = self._found(os.path.join(root, ".agents"))
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["severity"], "warn")
            self.assertEqual(found[0]["citations"],
                             [f"/{Q}-specs-create", f"/{Q}-foo", "/minha-skill-apagada"])
            self.assertIn("use `/quenching-specs create`", found[0]["message"])

    def test_a_declared_retirement_names_the_new_route(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.dict(lint_module.RETIRED_ROUTES, {f"/{Q}-old": f"/{Q}-new go"}):
            self._surface(root, {"quenching-specs": self.ROUTER, "minha": f"See `/{Q}-old`."})
            self.assertIn(f"use `/{Q}-new go`", self._found(os.path.join(root, ".agents"))[0]["message"])

    def test_paths_urls_host_commands_and_live_skills_are_silent(self):
        body = ("`/docs` `/tmp/x` `https://a.b/c` `/clear` `/minha` `/minha extra` "
                "`/quenching-specs create` and `/quenching-specs` in `/quenching-specs-`.")
        with tempfile.TemporaryDirectory() as root:
            pathlib.Path(root, "docs").mkdir()
            self._surface(root, {"quenching-specs": self.ROUTER, "minha": body})
            self.assertEqual(self._found(os.path.join(root, ".agents")), [])

    def test_a_target_router_cited_with_a_flow_it_does_not_list_is_reported(self):
        router = self.ROUTER.replace("`create`", "`make`").replace("create.md", "make.md")
        with tempfile.TemporaryDirectory() as root:
            self._surface(root, {"meu": router, "outro": "Run `/meu make` then `/meu drop`."})
            self.assertEqual(self._found(os.path.join(root, ".agents"))[0]["citations"], ["/meu drop"])

    def test_the_predicates_stay_off_text_that_is_not_a_citation(self):
        routers = {"quenching-specs": {"create"}}
        inv = {"/quenching-specs"}
        self.assertEqual(unresolved_route_citations(
            f"see /{Q}-foo in prose", inv, routers, "quenching", True, None), [])
        self.assertEqual(unresolved_route_citations(
            f"`/{Q}-foo` and `/alheia`", inv, routers, "quenching", True, None),
            [f"/{Q}-foo"])
        self.assertEqual(route_hint(f"/{Q}-specs-create", "quenching", routers),
                         "/quenching-specs create")

    def test_a_slash_after_a_closing_backtick_is_prose_not_a_route(self):
        routers = {"quenching-specs": {"create"}}
        inv = {"/quenching-specs"}
        body = "Use `nbformat`/metadata, `NO`/expirado and `target`/se é; but `/alheia` opens one."
        self.assertEqual(unresolved_route_citations(
            body, inv, routers, "quenching", False, None), ["/alheia"])
        self.assertEqual(unresolved_route_citations(
            "x `a` `/outra` and `b`/c", inv, routers, "quenching", False, None), ["/outra"])

    def test_the_hyphenated_retired_route_names_the_replacement(self):
        routers = {"quenching-specs": {"create"}}
        inv = {"/quenching-specs"}
        cite = f"/{Q}-design-genre-new"
        self.assertEqual(unresolved_route_citations(
            f"run `{cite}` now", inv, routers, "quenching", False, None), [cite])
        self.assertEqual(route_hint(cite, "quenching", routers), "/quenching-components genre-new")

    def test_a_retired_front_route_names_the_align_that_replaced_it(self):
        # Spec 676: a front is an argument of `/quenching-align`, not a skill of its own.
        for old, new in {
            f"/{Q}-ops align": "/quenching-align ops",
            f"/{Q}-design status": "/quenching-align status design",
            f"/{Q}-security status": "/quenching-align status security",
            "/quenching-knowledge align": "/quenching-align knowledge",
            "/quenching-components status": "/quenching-align status components",
        }.items():
            with self.subTest(old=old):
                self.assertEqual(route_hint(old, "quenching", {}), new)

    def test_the_source_reports_an_error_and_a_router_over_budget_is_an_error(self):
        long = "x" * 300
        with tempfile.TemporaryDirectory() as tmp:
            router = ops_router(tmp, long)
            self.assertEqual(
                [f["severity"] for f in lint_command(router, BASE, plugin_source=True)
                 if f["code"] == "sk-description-budget"], ["error"])
            self.assertEqual(
                [f["severity"] for f in lint_command(router, BASE)
                 if f["code"] == "sk-description-budget"], ["warn"])
        plain = command("No table.\n")
        plain["frontmatter"]["description"] = long
        self.assertEqual(
            [f["severity"] for f in lint_command(plain, BASE, plugin_source=True)
             if f["code"] == "sk-description-budget"], ["warn"])


class RouterBudget(unittest.TestCase):
    def test_the_flow_names_are_not_charged_against_the_budget(self):
        flows = [f"flow-number-{index:02d}" for index in range(20)]
        body = "| Flow | Reference |\n| --- | --- |\n" + "".join(
            f"| `{flow}` | [references/{flow}.md](references/{flow}.md) |\n" for flow in flows)
        with tempfile.TemporaryDirectory() as tmp:
            router = ops_router(tmp, "")
            router["body"] = body
            router["bodyLines"] = len(body.splitlines())
            names = ", ".join(flows)
            for filler, expected in ((200, []), (300, ["error"])):
                with self.subTest(filler=filler):
                    router["frontmatter"]["description"] = names + "x" * filler
                    self.assertEqual(expected, [
                        f["severity"] for f in lint_command(router, BASE, plugin_source=True)
                        if f["code"] == "sk-description-budget"])


def ops_router(tmp: str, description: str) -> dict:
    skill = pathlib.Path(tmp) / "skills" / "quenching-git"
    skill.mkdir(parents=True, exist_ok=True)
    body = "| Flow | Reference |\n| --- | --- |\n| `go` | [references/go.md](references/go.md) |\n"
    cmd = {"command": "/quenching-git", "path": str(skill / "SKILL.md"), "body": body,
           "frontmatter": {"description": description}}
    cmd["anomalies"], cmd["hooks"], cmd["hooksParsed"], cmd["bodyLines"] = [], {}, True, 3
    return cmd


class ImportMemoryModel(unittest.TestCase):
    SOURCES = ("import-memory.md", "knowledge-import-memory/memory-routing.md")

    def _codes(self, relpath: str, body: str) -> list[str]:
        with tempfile.TemporaryDirectory() as d:
            skill = pathlib.Path(d) / "skills" / "quenching-knowledge"
            target = skill / "references" / relpath
            target.parent.mkdir(parents=True)
            (skill / "SKILL.md").write_text("---\nname: quenching-knowledge\ndescription: x\n---\n\n# k\n")
            target.write_text(body)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_lint(SimpleNamespace(json=True, path=d), d)
            return [f["code"] for f in json.loads(out.getvalue())["findings"]]

    def test_a_haiku_pin_in_the_import_memory_sources_is_an_error(self):
        for relpath in self.SOURCES:
            with self.subTest(relpath=relpath):
                self.assertIn("sk-import-memory-model", self._codes(relpath, "# m\n\nwith `model: haiku`\n"))

    def test_naming_the_tier_and_pinning_it_elsewhere_are_clean(self):
        self.assertNotIn("sk-import-memory-model", self._codes(self.SOURCES[0], "# m\n\nnot on haiku\n"))
        self.assertNotIn("sk-import-memory-model", self._codes("glossary-backfill.md", "# m\n\n`model: haiku`\n"))


class GenericSurface(unittest.TestCase):
    def test_lint_reads_skills_by_name_on_a_surface_root_and_on_one_skill_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = pathlib.Path(tmp, ".agents")
            skill = agents / "skills" / "front-verb"
            skill.mkdir(parents=True)
            path = skill / "SKILL.md"
            path.write_text("---\ndescription: a skill\n---\n\nBody.\n", encoding="utf-8")
            reports = []
            for target in (None, str(path)):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cmd_lint(SimpleNamespace(path=target, json=True), str(agents))
                reports.append(json.loads(out.getvalue()))

        for report in reports:
            self.assertEqual(report["commandCount"], 1)
            self.assertNotIn("sk-no-commands", [f["code"] for f in report["findings"]])
            self.assertEqual({f["command"] for f in report["findings"]} - {"/front-verb"}, set())

    def test_a_skill_folder_is_one_command_with_its_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp, "src")
            skill = root / "skills" / "front-verb"
            (skill / "references").mkdir(parents=True)
            (root / "VERSION").write_text("1.0.0\n", encoding="utf-8")
            (root / "assets").mkdir()
            (root / "assets" / "modules.json").write_text("{}", encoding="utf-8")
            (skill / "references" / "a.md").write_text("A reference.\n", encoding="utf-8")
            (skill / "SKILL.md").write_text(
                "---\ndescription: a skill\n---\n\nSee "
                "[a](.agents/skills/front-verb/references/a.md).\n", encoding="utf-8")
            reports = []
            for target in (str(skill), str(skill / "SKILL.md")):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cmd_lint(SimpleNamespace(path=target, json=True), str(root))
                reports.append(json.loads(out.getvalue()))

        for report in reports:
            self.assertEqual(report["commandCount"], 1)
            codes = [f["code"] for f in report["findings"]]
            self.assertNotIn("sk-reference-root", codes)
            self.assertEqual({f["command"] for f in report["findings"]} - {"/front-verb"}, set())


class DanglingTargetProse(unittest.TestCase):
    """Spec 2278: a target's `AGENTS.md` and `docs/**/*.md` cite routes too; the retired and the
    nonexistent quenching routes are warned there, and nothing else in that prose is judged."""

    ROUTER = ("| Flow | Reference |\n| --- | --- |\n"
              "| `create` | [references/create.md](references/create.md) |\n")

    def test_docs_and_agents_md(self):
        with tempfile.TemporaryDirectory() as root:
            for name, body in {"quenching-specs": self.ROUTER}.items():
                path = pathlib.Path(root, ".agents", "skills", name, "SKILL.md")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"---\nname: {name}\ndescription: d\n---\n{body}\n",
                                encoding="utf-8")
            pathlib.Path(root, "AGENTS.md").write_text(
                f"Run `/{Q}-design genre-new` and `/alheia` and `nbformat`/metadata.\n",
                encoding="utf-8")
            doc = pathlib.Path(root, "docs", "standards", "x.md")
            doc.parent.mkdir(parents=True)
            doc.write_text(f"See `/{Q}-design-genre-new` and `/{Q}-specs create`.\n",
                           encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cmd_lint(SimpleNamespace(path=os.path.join(root, ".agents"), json=True), root)
            found = [f for f in json.loads(out.getvalue())["findings"]
                     if f["code"] == "sk-dangling-citation"]
        by_path = {f["path"]: f for f in found}
        self.assertEqual(set(by_path), {"AGENTS.md", os.path.join("docs", "standards", "x.md")})
        for f in by_path.values():
            self.assertEqual(f["severity"], "warn")
        self.assertEqual(by_path["AGENTS.md"]["citations"], [f"/{Q}-design genre-new"])
        self.assertEqual(by_path[os.path.join("docs", "standards", "x.md")]["citations"],
                         [f"/{Q}-design-genre-new"])
        self.assertIn("use `/quenching-components genre-new`",
                      by_path["AGENTS.md"]["message"])


if __name__ == "__main__":
    unittest.main()
