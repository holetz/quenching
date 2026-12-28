"""Regression contract for the pre-existing error policy.

The policy is prose spread over the standard, the flows and the agents, so each surface is
checked for the same three commitments: proof on the base, a declared `[fix-preexistente]` task
or a captured spec, and a bar that never drops.

Over the instruction surface (flows and agents) a test pins what breaks, never how a sentence reads
(`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin): the markers
another agent reads, the fixed proof path, and the audit kind the verifier fails on. The behavior
once pinned by naming `xfail` and `--no-verify` in every flow — a fix that skips, xfails, suppresses
or bypasses the hook is no fix — moves to an eval (spec 2618 task 1.5); the added suppression itself
is detected by `git/audit.py` (`test_git.py::test_lowered_only_warns_for_added_suppressions`). The
standards under `docs/` are not instruction surface and keep their phrases.
"""

from pathlib import Path
import unittest

import _paths  # noqa: F401
from _flow import flow_text
from _surface import assert_contract

ROOT = Path(__file__).resolve().parents[2]
STANDARD = ROOT / "docs/standards/workflows/task-execution.md"
LIFECYCLE = ROOT / "docs/standards/workflows/plan-lifecycle.md"
EXECUTE = ROOT / "quenching/skills/quenching-specs/references/execute.md"
CONCLUDE = ROOT / "quenching/skills/quenching-specs/references/conclude.md"
RUNNER = ROOT / "quenching/agents/spec-runner.md"
VERIFIER = ROOT / "quenching/agents/spec-verifier.md"
ORCHESTRATOR = ROOT / "quenching/agents/spec-orchestrator.md"
AUDIT = ROOT / "quenching/assets/bin/quenching/git/audit.py"


def read(path):
    return flow_text(path)


class PreexistingErrorsTests(unittest.TestCase):
    def test_standard_carries_proof_criteria_and_capture(self):
        text = read(STANDARD)
        self.assertIn("### Pre-existing errors", text)
        for phrase in (
            "proves",
            ".quenching/red",
            "four criteria hold together",
            "[fix-preexistente]",
            "finding-set --spec <id>",
            "The bar does not drop",
        ):
            self.assertIn(phrase, text, phrase)

    def test_shipped_texts_cite_no_standard_a_target_lacks(self):
        # `cq` installs no task-execution standard: a shipped text states the rule itself.
        cited = [str(p.relative_to(ROOT)) for home in ("skills", "references", "agents")
                 for p in (ROOT / "quenching" / home).rglob("*.md")
                 if "task-execution.md" in p.read_text(encoding="utf-8")]
        self.assertEqual(cited, [])

    def test_lifecycle_names_the_exception(self):
        text = read(LIFECYCLE)
        self.assertIn("pre-existing error", text)
        self.assertIn("given to it", text)

    def test_flows_route_a_foreign_red(self):
        for path in (EXECUTE, CONCLUDE, RUNNER):
            text = read(path)
            with self.subTest(body=path.name):
                assert_contract(self, text, "fix-preexistente",
                                reader="spec-verifier (fix-task suppression check)")
                assert_contract(self, text, "finding-new",
                                reader="spec-orchestrator (failed-merge NOTE)")
                # Structure: the fixed base-worktree path the RED proof is read from.
                self.assertIn(".quenching/red", text)

    def test_verifier_fails_suppression_in_a_fix_task(self):
        # Structure: the verifier fails on the audit kind `git/audit.py` emits, inside a fix task.
        text = read(VERIFIER)
        self.assertIn("[fix-preexistente]", text)
        self.assertIn("`suppression-added`", text)
        self.assertIn('"suppression-added"', AUDIT.read_text(encoding="utf-8"))

    def test_orchestrator_names_the_capturing_spec(self):
        assert_contract(self, read(RUNNER), "BASE-RED:", reader="spec-orchestrator")
        assert_contract(self, read(ORCHESTRATOR), "BASE-RED:",
                        reader="spec-orchestrator reads the runner's DISCOVERIES line")


if __name__ == "__main__":
    unittest.main()
