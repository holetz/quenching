"""The authoring doctrine the four documents owe the builder: the tests a task declares, the
`(operational)` marker, the gate exit in the fixed report, and the resume of a paused subagent.

Each rule lives in the document that owns it and is cited by the body that follows it, never
restated there — so this suite asserts the rule where a human writing or reading that document
will meet it."""

import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "quenching/references/specs-develop/artifacts.md"
DEVELOP = ROOT / "quenching/skills/quenching-specs/references/specs-develop/step-4-compose.md"
AGENTS = ROOT / "docs/standards/automation/agents.md"
CONTEXT_DISCIPLINE = ROOT / "docs/standards/automation/context-discipline.md"


def text(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class FilesNamesWhatTheVerifierCompares(unittest.TestCase):
    """The codes and the paths a program or the gate reads; the wording around them is free."""

    def test_artifacts_documents_the_codes_of_files_and_of_the_operational_marker(self):
        body = text(ARTIFACTS)
        for token in ("files: (operational)", "`sp-files-annotation`", "`sp-files-unreadable`",
                      "`sp-files-operational`", "`sp-operational-no-verify`", "`operational: true`",
                      "`sp-tasks-frozen`"):
            self.assertIn(token, body)

    def test_artifacts_names_the_derived_files_the_gate_checks(self):
        body = text(ARTIFACTS)
        for path in ("quenching/assets/bin/quenching/mcp/catalog.py",
                     "quenching/assets/bin/quenching/mcp/coverage.py",
                     "quenching/tests/test_quenching_mcp_coverage.py", "zensical.toml",
                     "quenching/README.md"):
            self.assertIn(f"`{path}`", body)
            self.assertTrue((ROOT / path).exists(), path)

    def test_compose_settles_the_execution_metadata_of_each_task(self):
        body = text(DEVELOP)
        for token in ("`[P]`", "`files:`", "`pattern:`", "which tests does this task touch?",
                      "§Execution metadata"):
            self.assertIn(token, body)


class TheReportAndTheOperationalTask(unittest.TestCase):
    def test_agents_names_the_gate_exit_field(self):
        body = text(AGENTS)
        self.assertIn("The fixed report carries the gate's exit in a field of its own", body)
        self.assertIn("`GATE_EXIT: <code | not-run>`", body)
        self.assertIn("an omitted line is read as inconclusive, never as a pass", body)

    def test_agents_accepts_the_operational_task_without_a_commit(self):
        body = text(AGENTS)
        self.assertIn("A task that writes no repository file is accepted without a commit", body)
        self.assertIn("the verifier requires a sha only from the tasks that declared paths", body)
        self.assertIn("so the marker can never hide a change", body)


class AResumedSubagent(unittest.TestCase):
    def test_context_discipline_resumes_inside_the_measured_boundary(self):
        body = text(CONTEXT_DISCIPLINE)
        self.assertIn("A paused subagent is resumed inside the measured boundary, never "
                      "relaunched by habit", body)
        self.assertIn("A resume is not a launch", body)
        self.assertIn("Past the measured `boundaries`", body)
        self.assertIn("after a `budget:` stop, the cold relaunch is the honest option", body)


if __name__ == "__main__":
    unittest.main()
