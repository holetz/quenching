"""Contract tests for the knowledge alignment and documentation orchestration surfaces.

Over the instruction surface these tests pin structure only, per
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin: step order, the
published tool calls, the payload fields, flags and finding codes the flows read, and the sections
they cite. The citation-check tests run the mechanism over fixtures.
"""

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import bash  # noqa: E402
from _surface import (  # noqa: E402
    assert_heading_order, assert_tool_call, heading_titles, tool_calls,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALIGN_DECLARATION = ROOT.parent / "docs" / "standards" / "architecture" / "align-surface.md"
# Fixture paths for the citation-check tests, joined so this file never cites a path of its own.
FIXTURE_REFERENCES = "/".join(("quenching", "references"))

STEP = re.compile(r"^### (\d+)\. (.+)$", re.MULTILINE)


def steps(path: pathlib.Path) -> dict[int, dict]:
    """The `### N. Title` steps of a flow in file order, each body up to the next `##`/`###`.

    `_surface.workflow_steps` reads only a bare `## Workflow` heading; these flows title theirs
    `## Workflow (…)`."""
    text = path.read_text(encoding="utf-8")
    found = {}
    for match in STEP.finditer(text):
        rest = text[match.end():]
        end = re.search(r"^#{2,3} ", rest, re.MULTILINE)
        found[int(match.group(1))] = {"title": match.group(2),
                                      "body": rest[:end.start()] if end else rest}
    return found


def conductor() -> str:
    """The `/quenching-align` text a whole run reads: the skill, with `align/conduct.md` — what only
    a run with work reads — where the skill sends to it, before its invariants."""
    skill = (ROOT / "skills" / "quenching-align" / "SKILL.md").read_text(encoding="utf-8")
    later = (ROOT / "references" / "align" / "conduct.md").read_text(encoding="utf-8")
    head, tail = skill.split("## Invariants", 1)
    return head + later + "\n## Invariants" + tail


def assert_steps_in_order(case, path: pathlib.Path, *numbers: int) -> dict[int, dict]:
    found = steps(path)
    case.assertEqual([], [n for n in numbers if n not in found], f"missing steps in {path.name}")
    order = list(found)
    positions = [order.index(n) for n in numbers]
    case.assertEqual(sorted(positions), positions, f"steps out of order in {path.name}")
    return found


class KnowledgeAlignmentContract(unittest.TestCase):
    def test_align_preflights_evidence_and_classifies_residuals(self):
        # Structure: the preflight and its residual codes sit in step 1, before step 2's inventory.
        path = ROOT / "references" / "knowledge-align" / "align.md"
        probe = assert_steps_in_order(self, path, 1, 2)[1]["body"]
        self.assertIn("preflight", probe)
        for code in ("source-gap", "plugin-package-gap", "not-applicable"):
            self.assertIn(f"`{code}`", probe)

    def test_align_convergence_order_is_explicit(self):
        # Structure: step 8 re-runs the validator before the projection check, and names the flag.
        path = ROOT / "references" / "knowledge-align" / "align.md"
        found = assert_steps_in_order(self, path, 8, 9)
        self.assertIn("Verify", found[8]["title"])
        verify = found[8]["body"]
        validate = assert_tool_call(self, verify, "knowledge_read", verb="validate")
        project = assert_tool_call(self, verify, "knowledge_write", verb="project",
                                   contains=("check=true",))
        self.assertLess(verify.index(validate), verify.index(project))
        self.assertNotIn("--glossary-term", verify)

    def test_align_asks_per_family_and_applies_the_router(self):
        # Structure: the payload fields the family decision reads and the `--router` flag.
        align = (ROOT / "references" / "components-align" / "align.md").read_text(encoding="utf-8")

        for field in ("`families`", "`candidate: true`", "`routers`"):
            self.assertIn(field, align)
        self.assertIn("--router <family>", align)

    def test_align_tightens_directives_under_its_own_ok(self):
        # Structure: step 7 precedes step 8 and names the four destination codes of its table.
        # Its own OK and the plugin's `quenching:begin`/`end` block left untouched are covered by
        # the evals `proposes-the-four-destinations-and-writes-nothing` and
        # `applies-only-the-confirmed-rows` (quenching/assets/evals/components/align/evals.json).
        path = ROOT / "references" / "components-align" / "align.md"
        tighten = assert_steps_in_order(self, path, 7, 8)[7]["body"]
        for destination in ("remove", "convert", "mechanize", "keep"):
            self.assertIn(f"`{destination}`", tighten)

    def test_status_collects_the_payload_that_controls_derive_from(self):
        # Structure: step 2 makes the published reads and the `Glob`, and precedes step 4's report.
        path = ROOT / "skills" / "quenching-knowledge" / "references" / "status.md"
        found = assert_steps_in_order(self, path, 2, 4)
        collect = found[2]["body"]
        assert_tool_call(self, collect, "knowledge_read", verb="status")
        assert_tool_call(self, collect, "knowledge_read", verb="validate", contains=("activity=true",))
        validates = [call for call in tool_calls(collect, "knowledge_read") if "validate" in call]
        self.assertTrue(all("activity=true" in call for call in validates), validates)
        self.assertIn("`Glob` `/docs/**/*.md`", collect)
        self.assertIn("**Catalog controls**", found[4]["body"])

    def test_conductor_order_follows_the_architecture_declaration(self):
        declaration = ALIGN_DECLARATION.read_text(encoding="utf-8")
        edges_block = declaration.split("## Conductor order and dependency edges", 1)[1].split(
            "The conductor has a separate named", 1
        )[0]
        edges = re.findall(r"^\|\s*`([^`]+)\s+→\s+([^`]+)`\s*\|", edges_block, re.MULTILINE)
        self.assertGreater(len(edges), 1)
        declared_order = [edges[0][0], *[target for _, target in edges]]
        self.assertEqual(
            [source for source, target in edges[1:]],
            declared_order[1:-1],
        )

        align = conductor()
        execution = align.split("## Execution order", 1)[1].split("## Workflow", 1)[0]
        rows = [line for line in execution.splitlines() if line.startswith("| `")]
        parsed = []
        for row in rows:
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            front = re.match(r"`([^`]+)`", cells[0]).group(1)
            route = cells[1].strip("`")
            dependency = cells[2].strip("`")
            parsed.append((front, route, dependency))

        self.assertGreater(len(parsed), 1)
        self.assertEqual(len({front for front, _, _ in parsed}), len(parsed))
        self.assertEqual([front for front, _, _ in parsed], declared_order)
        for index, (front, route, dependency) in enumerate(parsed):
            with self.subTest(front=front):
                self.assertEqual(route, f".agents/quenching/references/{front}-align/align.md")
                self.assertEqual(dependency, "applicability" if index == 0 else parsed[index - 1][0])

        self.assertIn(".agents/quenching/references/<front>-align/align.md", align)
        for front, _, _ in parsed:
            self.assertTrue((ROOT / "references" / f"{front}-align" / "align.md").is_file(), front)
        workflow = align.split("## Workflow", 1)[1].split("## Invariants", 1)[0]
        stage_positions = [workflow.index(f"### Front: `{front}`") for front, _, _ in parsed]
        self.assertEqual(stage_positions, sorted(stage_positions))
        self.assertIn("### Applicability", workflow)
        # The conductor is Markdown, and the session reader consumes completed transcripts rather
        # than intercepting Skill calls. This assertion therefore proves declaration/stage order,
        # not runtime invocation order.

    def test_the_conductor_is_small_and_each_front_carries_its_own_text(self):
        """12,288 bytes is what a session loads for every align, one front or all of them."""
        path = ROOT / "skills" / "quenching-align" / "SKILL.md"
        self.assertIn(".agents/quenching/references/align/conduct.md",
                      path.read_text(encoding="utf-8").split("\nIf all applicable fronts are conformant", 1)[1])
        copies = [ROOT.parent / home / "skills" / "quenching-align" / "SKILL.md" for home in (".agents", ".claude")]
        for installed in (path, *copies):
            self.assertLessEqual(len(installed.read_bytes()), 12288, installed)
        # Spec 3166: the offer is in the module that has the audit, and the conductor names it.
        offer = "references/security-align/leak-offer.md"
        self.assertIn(f".agents/quenching/{offer}", path.read_text(encoding="utf-8"))
        text = (ROOT / offer).read_text(encoding="utf-8")
        assert_tool_call(self, text, "security_read", verb="audit")
        assert_tool_call(self, text, "config_write", verb="set", contains=('key="shared.git.leakCheck"',))
        self.assertIn("Under the conductor", conductor())
        for reference in sorted((ROOT / "references").glob("*-align/align.md")):
            with self.subTest(front=reference.parent.name):
                self.assertIn("Under the conductor", heading_titles(reference.read_text(encoding="utf-8")))

    def test_a_clean_run_reads_no_more_than_26000_bytes_up_to_its_stop(self):
        """Spec 3219's count: what a clean run of every front reads, the findings line included."""
        def part(name, start, end):
            text = (ROOT / name).read_text(encoding="utf-8")
            first = text.index(start)
            return text[first:text.index(end, first + len(start))].encode("utf-8")

        whole = ("skills/quenching-align/SKILL.md", "references/align/tool-resolution.md",
                 "references/align/findings-return.md", "references/security-align/leak-offer.md")
        read = sum(len((ROOT / name).read_bytes()) for name in whole)
        read += len(part("references/flows-align/align.md", "## The probe\n", "## The remedies\n"))
        read += len(part("references/specs-develop/questions.md", "### The findings line", "\n## "))
        self.assertLessEqual(read, 26000)

    def test_the_fronts_outside_the_profile_are_reported(self):
        skill = " ".join((ROOT / "skills" / "quenching-align" / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("Report the rest as skipped by profile.", skill)

    def test_a_named_front_makes_only_its_own_offers(self):
        skill = " ".join((ROOT / "skills" / "quenching-align" / "SKILL.md").read_text(encoding="utf-8").split())
        offers = skill.split("- **one-time offers**", 1)[1].split("**Not applicable**", 1)[0]
        self.assertIn("each only when its front is probed", offers)
        self.assertIn("`knowledge`'s `docs-work-area`", offers)
        self.assertIn("`proof`'s `proof-machine-guard`", offers)

    def test_conductor_handles_upgrade_actions_before_the_first_front(self):
        align = conductor()
        step = align[align.index("### Upgrade actions"):align.index("### Applicability")]
        self.assertLess(step.index("deploy --actions"), step.index("deploy --settle-actions"))
        # A status run reads this step before conduct.md, so the step itself says it settles nothing.
        self.assertLess(step.index("`status` run settles nothing"), step.index("deploy --settle-actions"))
        self.assertNotIn("--run-action", align)
        self.assertIn("never from the pending file", step)
        self.assertIn("`person` action", step)
        self.assertIn("stop\n  nothing", step)
        self.assertIn("no upgrade action is\nlisted", align)
        self.assertIn("allowed-tools: Bash, Read, Grep, Glob, Write, Edit, Task, Skill, "
                      "AskUserQuestion\n", align)

    def test_conductor_lists_unused_skills_for_the_human(self):
        # Structure: the `sk-unused` finding code is read by the components probe and carried to
        # the authorization and the report. Leaving the skill to the human is behavior, moved to
        # evals (spec 2618 task 1.5).
        align = conductor()
        assert_heading_order(self, align, "Applicability", "Authorization", "Report")
        applicability = align.split("### Applicability", 1)[1].split("### Authorization", 1)[0]
        authorization = align.split("### Authorization", 1)[1].split("### Front:", 1)[0]
        report = align.split("### Report", 1)[1].split("## Flow: status", 1)[0]

        probe = applicability.split("- **`components`**", 1)[1].split("- **`ops`**", 1)[0]
        assert_tool_call(self, probe, "components_read", verb="status")
        for section in (probe, authorization, report):
            self.assertIn("`sk-unused`", section)

    def _return_step(self):
        align = conductor()
        assert_heading_order(self, align, "Applicability", "Authorization", "Re-probe and convergence",
                             "The return to quenching", "Report")
        stage = align.split("### The return to quenching", 1)[1].split("### Report", 1)[0]
        # Spec 3149: the text is in the reference, and the conductor keeps the limit in its own words.
        self.assertIn("the Authorization OK never covers it, and an unattended run sends nothing",
                      " ".join(stage.split()))
        self.assertNotIn("finding-return", align)
        self.assertIn(".agents/quenching/references/align/findings-return.md", align)
        reference = (ROOT / "references" / "align" / "findings-return.md").read_text(encoding="utf-8")
        return align, reference

    def test_the_return_is_probed_on_a_whole_run_before_the_conformant_stop(self):
        align, reference = self._return_step()
        probe = align.split("- **findings to return**", 1)[1].split("**Not applicable**", 1)[0]
        self.assertIn("only on a run of every front", probe)
        self.assertNotIn("--write", probe)
        read = reference.split("## The probe", 1)[1].split("## The question", 1)[0]
        self.assertIn("specs finding-return --json", read)
        self.assertNotIn("--write", read)
        self.assertLess(align.index("- **findings to return**"),
                        align.index("If all applicable fronts are conformant"))
        self.assertIn("the conformant stop below does not end the run", " ".join(probe.split()))
        status = align.split("## Flow: status", 1)[1]
        self.assertNotIn("return", status.lower().replace("returns", ""))
        for line in reference.splitlines():
            if "specs finding-return" in line:
                self.assertIn("<!-- cli: ", line)
        self.assertIn("allowed-tools: Bash, Read, Grep, Glob, Write, Edit, Task, Skill, "
                      "AskUserQuestion\n", align)

    def test_the_return_sends_only_after_a_yes_to_its_own_question(self):
        _align, reference = self._return_step()
        self.assertEqual(1, reference.count("finding-return --write"))
        step = reference.split("## The question", 1)[1]
        blocks = {name: step.index(name) for name in (
            "**Unattended**", "one question of its own", "**On a yes to that question**",
            "finding-return --write --plan <digest> --by human-in-context", "**On a no, or no answer**")}
        self.assertEqual(sorted(blocks.values()), list(blocks.values()))
        unattended, asked, no = (" ".join(step[a:b].split()) for a, b in (
            (blocks["**Unattended**"], blocks["one question of its own"]),
            (blocks["one question of its own"], blocks["**On a yes to that question**"]),
            (blocks["**On a no, or no answer**"], len(step))))
        self.assertIn("the Authorization OK never covers it", " ".join(step.split()))
        self.assertIn("send nothing and ask nothing: list in the report each finding", unattended)
        for text in (unattended, asked, no):
            self.assertNotIn("--write", text)
        for field in ("the exact `text` of each file", "`to.repository`", "`to.branch`", "`author`",
                      "the host records the account"):
            self.assertIn(field, asked)
        self.assertIn("everything stays in place", no)

    def test_no_other_body_names_the_return(self):
        named, read = [], 0
        for folder in ("skills", "agents", "references"):
            found = sorted((ROOT / folder).rglob("*.md"))
            self.assertTrue(found, f"no body read under {folder}")
            read += len(found)
            named += [path.relative_to(ROOT).as_posix() for path in found
                      if re.search(r"findings?[-_]return", path.read_text(encoding="utf-8"))]
        self.assertGreater(read, 50)
        self.assertEqual(["skills/quenching-align/SKILL.md", "references/align/findings-return.md",
                          "references/specs-develop/specs-surface.md"], named)
        surface = (ROOT / named[2]).read_text(encoding="utf-8")
        line = next(row for row in surface.splitlines() if "finding-return" in row)
        self.assertIn("only `/quenching-align` runs it", line)

    def _citation_check(self, files):
        """Run half 2 over a throwaway repository holding the check, the manifest, the `cq`
        parsers half 2 measures calls against, and `files`."""
        check = ROOT / "assets" / "checks" / "citation-check.sh"
        files = {
            # Half 2 refuses a corpus with no command or `cq` call to measure; every fixture has both.
            f"{FIXTURE_REFERENCES}/calls.md": "/quenching-specs status\n`cq specs status --spec <id> --json`\n",
            **files,
        }
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)
            script = repo / "quenching" / "assets" / "checks" / check.name
            script.parent.mkdir(parents=True)
            shutil.copy2(check, script)
            shutil.copy2(ROOT / "assets" / "modules.json", script.parents[1] / "modules.json")
            for relative, text in files.items():
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Citation Test"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "fixture"], cwd=repo, check=True)
            # Untracked, so half 2 imports the parsers without reading their source as citations.
            shutil.copytree(
                ROOT / "assets" / "bin",
                script.parents[1] / "bin",
                ignore=shutil.ignore_patterns("__pycache__"),
            )
            return subprocess.run(
                [bash(), str(script), "--half", "2"], cwd=repo, text=True, capture_output=True,
                encoding="utf-8",
            )

    #: A section address that resolves: half 2 is inconclusive over a fixture with none.
    ADDRESSED = {f"{FIXTURE_REFERENCES}/reference.md": "# Reference\n\n## Existing\n\n§Existing\n"}

    def test_citation_check_skips_retired_commands_in_changelog_fragments(self):
        retired = "/" + "-".join(("quenching", "specs", "continue"))
        result = self._citation_check({
            **self.ADDRESSED,
            "changelog.d/1.md": f"- `{retired}` retired (1).\n",
        })

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_citation_check_measures_paths_in_changelog_fragments(self):
        retired = "/" + "-".join(("quenching", "specs", "continue"))
        missing_path = f"{FIXTURE_REFERENCES}/" + "missing.md"
        result = self._citation_check({
            **self.ADDRESSED,
            "changelog.d/1.md": f"- `{retired}` moved to `{missing_path}` (1).\n",
        })

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("missing.md", result.stdout)
        self.assertNotIn("is no skill", result.stdout)

    def test_citation_check_rejects_unknown_section_addresses(self):
        result = self._citation_check({
            "quenching/skills/quenching-knowledge/references/status.md": (
                "/quenching-knowledge status\n"
                "`quenching/skills/quenching-knowledge/references/status.md`\n"
                "[reference.md](../../../references/reference.md) §Inexistente\n"
            ),
            f"{FIXTURE_REFERENCES}/reference.md": "# Reference\n\n## Existing\n",
        })

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("§Inexistente", result.stdout)
        self.assertIn("cited sections", result.stdout)

    def test_citation_check_rejects_missing_plugin_root_paths(self):
        missing_path = ".agents/quenching/references/" + "missing.md"
        result = self._citation_check({
            "quenching/skills/quenching-knowledge/references/status.md": (
                "/quenching-knowledge status\n"
                f"`{missing_path}`\n"
                "[reference.md](../../../references/reference.md) §Existing\n"
            ),
            f"{FIXTURE_REFERENCES}/reference.md": "# Reference\n\n## Existing\n",
        })

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("missing.md", result.stdout)
        self.assertIn("cited paths", result.stdout)

    def test_citation_check_resolves_bundle_relative_section_targets(self):
        # A path relative to the bundle (`naming/surface.md`) names `docs/standards/naming/`;
        # resolving nothing used to skip the marker in silence, so a dead section passed green.
        # The bundle path is assembled so this file does not itself cite a standard that is absent.
        standard = "docs/standards/naming/" + "surface.md"
        citing = "quenching/skills/quenching-knowledge/references/status.md"
        files = {
            citing: (
                "/quenching-knowledge status\n"
                "`quenching/skills/quenching-knowledge/references/status.md`\n"
                "(`naming/surface.md` §Three forms) ends here.\n"
            ),
            standard: "# Surface\n\n## Two forms, and the condition\n",
        }
        dead = self._citation_check(files)
        self.assertEqual(dead.returncode, 1, dead.stdout + dead.stderr)
        self.assertIn("§Three forms", dead.stdout)
        self.assertIn(standard, dead.stdout)

        files[citing] = files[citing].replace("§Three forms", "§Two forms")
        live = self._citation_check(files)
        self.assertEqual(live.returncode, 0, live.stdout + live.stderr)
        self.assertIn("cited sections: 1 checked, all resolve", live.stdout)

    def test_citation_check_rejects_unknown_cq_verbs_in_references(self):
        # `cq specs backlog reindex` sat in a reference, green: the lint reads bodies only.
        dead = self._citation_check({
            f"{FIXTURE_REFERENCES}/reindex.md": "# Reindex\n\n## Capture\n\nRun `cq specs backlog reindex` after a capture (§Capture).\n",
        })
        self.assertEqual(dead.returncode, 1, dead.stdout + dead.stderr)
        self.assertIn("`backlog` is not a verb of `cq specs`", dead.stdout)
        self.assertIn("cited cq calls", dead.stdout)

        live = self._citation_check({
            f"{FIXTURE_REFERENCES}/reindex.md": "# Reindex\n\n## Capture\n\nRun `cq specs status --spec <id>` after a capture (§Capture).\n",
        })
        self.assertEqual(live.returncode, 0, live.stdout + live.stderr)
        self.assertIn("cited cq calls: 2 checked", live.stdout)

if __name__ == "__main__":
    unittest.main()
