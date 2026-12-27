"""Keep published surface listings derived from the structures they describe.

Counts come from ``skills/*/SKILL.md`` and the flow tables of the routers. The prose remains
hand-written, but a changed population cannot silently leave its consumers stale.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

import _paths  # noqa: F401
from quenching.components.commands.lint import router_flows
from quenching.components.surface import discover_skills

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN_ROOT = REPO_ROOT / "quenching"
SKILLS = PLUGIN_ROOT / "skills"
DOCS = REPO_ROOT / "docs"
README = REPO_ROOT / "README.md"
PROJECT_COMMANDS = DOCS / "project" / "commands.md"
MARKETPLACE = REPO_ROOT / ".claude-plugin" / "marketplace.json"

INVOCABLE = re.compile(r"`(/[a-z][a-z:-]*(?: [a-z][a-z-]*)?)`")


def _commands_on_disk() -> set[str]:
    """Every skill (`/quenching-specs`) and every flow its router table names (`/quenching-specs create`)."""
    found: set[str] = set()
    for skill in discover_skills(str(SKILLS)):
        found.add(skill["command"])
        found.update(f"{skill['command']} {flow}" for flow in router_flows(skill))
    # Since spec 676 a front is an argument of the align conductor, not a router of its own.
    for front in ("knowledge", "components", "design", "ops", "proof", "toolchain",
                  "delivery", "opensource", "flows", "security"):
        if front != "security":  # the security front has no align, only status
            found.add(f"/quenching-align {front}")
    return found


def _manifest_descriptions() -> list[str]:
    if not MARKETPLACE.is_file():  # the repository publishes no marketplace catalog
        return []
    marketplace = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    return [marketplace["description"], marketplace["plugins"][0]["description"]]


class ManifestSurfaceTests(unittest.TestCase):
    def test_manifest_counts_match_the_command_population(self):
        commands = _commands_on_disk()
        counts = {
            "local fronts": len({command[len("/quenching-"):].split("-")[0].split(" ")[0] for command in commands
                                  if command[len("/quenching-"):].split("-")[0].split(" ")[0] in {
                                      "knowledge", "design", "components", "ops", "proof",
                                      "toolchain", "delivery",
                                  }}),
        }
        for description in _manifest_descriptions():
            # The front count is stable enough to name, but when named it must be right.
            for stated in re.findall(r"\b(\d+) (?:local|aligned) fronts\b", description):
                self.assertEqual(counts["local fronts"], int(stated))
            # A command count drifts the moment a command is minted; none is frozen in prose.
            self.assertNotRegex(description, r"\b\d+ (?:specs |git )?commands\b")

    def test_manifest_count_check_discriminates_a_changed_population(self):
        commands = _commands_on_disk()
        self.assertNotIn("/quenching-" + "invented-command", commands)
        self.assertNotEqual(len(commands), len(commands | {"/quenching-" + "invented-command"}))

    def test_manifest_projection_covers_each_namespace_derived_from_the_surface(self):
        commands = _commands_on_disk()
        expected = {
            "knowledge": 8,
            "specs": 14,
            "components": 10,
            "git": 15,
            # The fronts are arguments of `/quenching-align` since spec 676: no skill of their own.
            "design": 0,
            "ops": 0,
            "proof": 0,
            "toolchain": 0,
            "delivery": 0,
            "security": 0,
            "opensource": 0,
        }
        actual = {
            namespace: sum(command == f"/quenching-{namespace}" or command.startswith(f"/quenching-{namespace}-")
                           or command.startswith(f"/quenching-{namespace} ") for command in commands)
            for namespace in expected
        }
        self.assertEqual(actual, expected)


class ListingSurfaceTests(unittest.TestCase):
    def test_project_catalog_lists_exactly_the_commands_on_disk(self):
        listed = set(INVOCABLE.findall(PROJECT_COMMANDS.read_text(encoding="utf-8")))
        self.assertEqual(listed, _commands_on_disk())

    def test_front_counts_and_workflow_prose_use_the_current_surface(self):
        texts = [
            README.read_text(encoding="utf-8"),
            (DOCS / "index.md").read_text(encoding="utf-8"),
            (DOCS / "tutorials" / "getting-started.md").read_text(encoding="utf-8"),
            (DOCS / "how-to" / "adopt-quenching.md").read_text(encoding="utf-8"),
            (DOCS / "standards" / "architecture" / "index.md").read_text(encoding="utf-8"),
        ]
        combined = "\n".join(texts).lower()
        self.assertGreaterEqual(combined.count("eight local"), 4)
        for stale in ("five local fronts", "seven local fronts", "five fronts", "five-front order", "develop` → `main",
                       "develop` carries"):
            self.assertNotIn(stale, combined)

    def test_root_workflow_prose_matches_the_declared_ci_and_branch_flow(self):
        root_readme = README.read_text(encoding="utf-8").lower()
        workflow = REPO_ROOT / ".github" / "workflows" / "ci.yml"
        self.assertIn(".github/workflows/ci.yml", root_readme)
        self.assertTrue(workflow.is_file())
        declared = workflow.read_text(encoding="utf-8")
        self.assertRegex(declared, r"(?m)^  push:\n    branches: \[main\]")
        self.assertRegex(declared, r"(?m)^  pull_request:")
        self.assertIn("single **`main`** branch", root_readme)
        for stale in ("workflow_dispatch", "apply enabled", "checkout of `develop`"):
            self.assertNotIn(stale, root_readme)

    def test_no_merge_loses_its_develop_run_and_a_pr_still_cancels_the_older_one(self):
        # A push tests only its own diff (base `github.event.before`) and a group keeps one pending
        # run, so a push needs a group of its own; a PR keeps the group of its ref.
        declared = (REPO_ROOT / ".github" / "workflows" / "ci-develop.yml").read_text(encoding="utf-8")
        block = re.search(r"(?m)^concurrency:\n((?:  .*\n)+)", declared).group(1)
        self.assertEqual(
            "  group: ci-develop-${{ github.event_name == 'push' && github.sha || github.ref }}\n"
            "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n",
            block,
        )

    def test_the_full_gate_runs_nightly_in_a_group_that_is_not_cancelled(self):
        declared = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertRegex(declared, r"(?m)^  schedule:\n    - cron: '\d+ \d+ \* \* \*'\n  workflow_dispatch:\n")
        block = re.search(r"(?m)^concurrency:\n((?:  .*\n)+)", declared).group(1)
        nightly = "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')"
        self.assertEqual(
            "  group: ci-${{ " + nightly + " && 'nightly-' || '' }}${{ github.ref }}\n"
            "  cancel-in-progress: ${{ github.event_name != 'schedule' && github.event_name != 'workflow_dispatch' }}\n",
            block,
        )

    def test_only_the_nightly_notice_may_write_and_it_reads_every_other_job(self):
        declared = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertRegex(declared, r"(?m)^permissions:\n  contents: read\n\n")
        body = declared.split("\njobs:\n", 1)[1]
        jobs = dict(re.findall(r"(?ms)^  ([a-z-]+):\n(.*?)(?=^  [a-z-]+:\n|\Z)", body))
        notice = jobs.pop("notice")
        for job in jobs.values():
            self.assertNotIn("permissions:", job)
        self.assertRegex(notice, r"(?m)^    permissions:\n      issues: write\n    steps:")
        needed = re.search(r"(?m)^    needs: \[(.*)\]$", notice).group(1).split(", ")
        self.assertEqual(sorted(jobs), sorted(needed))
        self.assertIn("always() && github.ref == 'refs/heads/develop'", notice)
        self.assertIn('select(.value.result != "success")', notice)

    @unittest.skipUnless(os.name == "posix" and shutil.which("bash") and shutil.which("jq"), "needs bash and jq")
    def test_a_refused_read_of_the_jobs_leaves_the_notice_with_the_jobs_only(self):
        declared = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        script = textwrap.dedent(declared.split("\n  notice:\n", 1)[1].split("\n        run: |\n", 1)[1])
        # Like the real one, `gh api` prints the error body to stdout and exits non-zero; with
        # `--paginate` the pages before the refused one are already out.
        stub = textwrap.dedent('''\
            #!/usr/bin/env bash
            if [ "$1" != api ]; then printf '%s\\n' "$*"; exit 0; fi
            case "$3" in
              */jobs) printf '%s' "$STUB_PAGE"; echo '{"message":"Refused","status":"403"}'; exit 1 ;;
            esac
        ''')
        with tempfile.TemporaryDirectory() as tmp:
            gh = pathlib.Path(tmp, "gh")
            gh.write_text(stub, encoding="utf-8")
            gh.chmod(0o755)
            for page in ("", "- Gate: a step\n"):
                env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], STUB_PAGE=page,
                           NEEDS='{"gate": {"result": "failure"}}', RUN="run-url", GH_REPO="o/r", GITHUB_RUN_ID="1")
                done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertIn("issue create", done.stdout)
                self.assertIn("- gate: failure", done.stdout)
                self.assertNotIn("Failed steps:", done.stdout)
                self.assertNotIn("Refused", done.stdout)

    def test_every_action_is_pinned_by_full_commit_sha(self):
        for name in ("ci.yml", "ci-develop.yml"):
            declared = (REPO_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            for use in re.findall(r"uses: (\S+)", declared):
                self.assertRegex(use, r"@[0-9a-f]{40}$")

    def test_windows_job_fails_a_step_that_runs_zero_tests(self):
        # The refusal of "Ran 0 tests" lives in the module both workflows call
        # (test_toolchain_windows_job proves it); here, that they call it, under bash.
        for name in ("ci.yml", "ci-develop.yml"):
            declared = (REPO_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            job = re.search(r"(?ms)^  windows:\n(.*?)(?=^  \S)", declared).group(1)
            self.assertRegex(job, r"(?m)^    defaults:\n      run:\n        shell: bash$", name)
            self.assertRegex(job, r"(?m)^        run: python -m scripts\.toolchain\.windows_job run$",
                             name)

    def test_gate_measures_on_the_newest_python_and_the_floor_runs_the_whole_suite(self):
        declared = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        jobs = dict(re.findall(r"(?ms)^  ([a-z-]+):\n(.*?)(?=^  [a-z-]+:\n|\Z)",
                               declared.split("\njobs:\n", 1)[1]))
        gate = [name for name, job in jobs.items() if "bash scripts/verify_repo.sh\n" in job]
        self.assertEqual(["suite"], gate)
        self.assertIn("python-version: '3.13'", jobs["suite"])
        self.assertIn('QUENCHING_TEST_SLOTS="$(nproc)"', jobs["suite"])
        self.assertIn("QUENCHING_GATE_PART_COVERAGE:", jobs["suite"])
        self.assertNotIn("QUENCHING_TEST_SCOPE", declared)
        floor = [name for name, job in jobs.items() if "uv run pytest" in job]
        self.assertEqual(["suite-floor"], floor)
        self.assertIn("python-version: '3.11'", jobs["suite-floor"])
        self.assertIn('--seed "$SEED" quenching/tests >', jobs["suite-floor"])
        self.assertNotIn("--cov", jobs["suite-floor"])
        for name in ("suite", "suite-floor", "gate", "gate-floor"):
            self.assertNotIn("github.event_name", jobs[name])

    def test_windows_gate_is_a_manual_workflow_outside_push_ci(self):
        ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("windows-gate", ci)
        declared = (REPO_ROOT / ".github" / "workflows" / "windows-gate.yml").read_text(encoding="utf-8")
        self.assertRegex(declared, r"(?m)^on:\n  workflow_dispatch:\n")
        for event in ("push:", "pull_request:", "schedule:"):
            self.assertNotIn(event, declared)
        self.assertRegex(declared, r"(?m)^permissions:\n  contents: read$")
        self.assertNotIn("secrets.", declared)
        for use in re.findall(r"uses: (\S+)", declared):
            self.assertRegex(use, r"@[0-9a-f]{40}$")

    def test_windows_gate_job_runs_the_whole_repository_gate(self):
        declared = (REPO_ROOT / ".github" / "workflows" / "windows-gate.yml").read_text(encoding="utf-8")
        job = re.search(r"(?ms)^  windows-gate:\n(.*)", declared).group(1)
        self.assertIn("runs-on: windows-latest", job)
        self.assertRegex(job, r"(?m)^    timeout-minutes: \d+$")
        self.assertRegex(job, r"(?m)^    defaults:\n      run:\n        shell: bash$")
        self.assertIn("uv sync --frozen --all-groups", job)
        self.assertRegex(job, r"(?m)^        run: uv run bash scripts/verify_repo\.sh$")
        self.assertNotIn("PYTHONUTF8", job)
        self.assertNotIn("QUENCHING_TEST_SCOPE", job)
        self.assertNotIn("permissions:", job)


if __name__ == "__main__":
    unittest.main()
