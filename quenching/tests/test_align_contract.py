"""Contract tests for the knowledge alignment and documentation orchestration surfaces."""

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import bash  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALIGN_DECLARATION = ROOT.parent / "docs" / "standards" / "architecture" / "align-surface.md"
# Fixture paths for the citation-check tests, joined so this file never cites a path of its own.
FIXTURE_REFERENCES = "/".join(("quenching", "references"))


class KnowledgeAlignmentContract(unittest.TestCase):
    def test_align_preflights_evidence_and_classifies_residuals(self):
        align = (ROOT / "references" / "knowledge-align" / "align.md").read_text(encoding="utf-8")

        for marker in (
            "preflight",
            "source-gap",
            "plugin-package-gap",
            "plan-drift",
            "not-applicable",
            "### Publication map",
            "Semantic resource ambiguity",
        ):
            self.assertIn(marker, align)

        preflight = align.index("Before the inventory")
        inventory = align.index("### 2. Inventory + map")
        self.assertLess(preflight, inventory)

    def test_align_convergence_order_is_explicit(self):
        align = (ROOT / "references" / "knowledge-align" / "align.md").read_text(encoding="utf-8")
        verify = align.split("### 8. Verify, then decide: loop or stop", 1)[1].split(
            "### 9. Report", 1
        )[0]
        checks = (
            "knowledge_read(verb=\"validate\")",
            "knowledge_write(verb=\"project\", check=true)",
            "knowledge_write(verb=\"nav\", check=true)",
            "knowledge_write(verb=\"site_source\", check=true)",
            "strict site build",
            "documentation-site-check.py",
        )
        positions = [verify.index(check) for check in checks]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("--glossary-term", verify)

    def test_align_asks_per_family_and_applies_the_router(self):
        align = (ROOT / "references" / "components-align" / "align.md").read_text(encoding="utf-8")
        doctrine = (
            ROOT / "references" / "components-command-new" / "doctrine.md"
        ).read_text(encoding="utf-8")
        section = "§A target extends a vertical with its own router"

        self.assertIn("`families`", align)
        self.assertIn("`candidate: true`", align)
        self.assertIn("`routers`", align)
        self.assertIn("--router <family>", align)
        self.assertNotIn("typed-only shortcut", align)
        self.assertNotIn("Propose, never apply", align)
        self.assertIn(section, align)
        self.assertIn(section, doctrine)

    def test_status_collects_the_payload_that_controls_derive_from(self):
        status = (ROOT / "skills" / "quenching-knowledge" / "references" / "status.md").read_text(encoding="utf-8")
        collect = status.split("### 2. Collect (read-only)", 1)[1].split("### 3.", 1)[0]
        report = status.split("### 4. Report", 1)[1].split("### 5.", 1)[0]

        self.assertIn("knowledge_read(verb=\"status\")", collect)
        self.assertNotIn("knowledge_read(verb=\"validate\")", collect)
        self.assertIn("knowledge_read(verb=\"validate\", activity=true)", collect)
        self.assertIn("`Glob` `/docs/**/*.md` for the density counts", collect)
        controls = report.split("6. **Catalog controls**", 1)[1]
        self.assertIn("status payload", controls)
        self.assertLess(
            status.index("knowledge_read(verb=\"status\")"), status.index("**Catalog controls**")
        )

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

        align = (ROOT / "skills" / "quenching-align" / "SKILL.md").read_text(encoding="utf-8")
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

    def test_conductor_lists_unused_skills_for_the_human(self):
        align = (ROOT / "skills" / "quenching-align" / "SKILL.md").read_text(encoding="utf-8")
        applicability = align.split("### Applicability", 1)[1].split("### Authorization", 1)[0]
        authorization = align.split("### Authorization", 1)[1].split("### Front:", 1)[0]
        report = align.split("### Report", 1)[1].split("## Flow: status", 1)[0]
        invariants = align.split("## Invariants", 1)[1]

        probe = applicability.split("- **`components`**", 1)[1].split("- **`ops`**", 1)[0]
        self.assertIn('components_read(verb="status")', probe)
        self.assertIn("`sk-unused`", probe)
        nothing = applicability.split("If all applicable fronts are conformant", 1)[1]
        self.assertIn("`sk-unused`", nothing)
        self.assertIn("`sk-unused`", authorization)
        self.assertIn("`sk-unused`", report)
        self.assertRegex(invariants, r"Never delete or retire a skill[^\n]*\n?[^\n]*`sk-unused`")

    def test_build_gates_catalog_and_glossary_qa(self):
        build = (ROOT / "skills" / "quenching-knowledge" / "references" / "documentation-build.md").read_text(
            encoding="utf-8"
        )

        self.assertIn("catalog-publication-check.py", build)
        self.assertIn("catalog route", build)
        self.assertIn("not-applicable", build)
        self.assertIn("reference/catalog/index.md", build)
        self.assertIn("--glossary-term", build)

    def test_build_checks_all_generated_paths_for_tracking(self):
        build = (ROOT / "skills" / "quenching-knowledge" / "references" / "documentation-build.md").read_text(
            encoding="utf-8"
        )

        self.assertIn("git ls-files site .quenching site-source", build)
        self.assertIn("site-source-tracked", build)

    def test_embedded_documentation_references_use_current_paths(self):
        architecture = (
            ROOT / "skills" / "quenching-knowledge" / "references" / "knowledge-documentation" / "architecture.md"
        ).read_text(encoding="utf-8")
        validation = (
            ROOT / "skills" / "quenching-knowledge" / "references" / "knowledge-documentation" / "validation.md"
        ).read_text(encoding="utf-8")

        legacy_home = "docs/" + "documentation"
        self.assertNotIn(legacy_home, architecture)
        self.assertNotIn(legacy_home, validation)
        self.assertNotIn("--plan .quenching/documentation/plan.md --config", validation)
        self.assertIn("site-source/assets/glossary-abbreviations.txt", validation)
        self.assertIn("--glossary-term", validation)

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
