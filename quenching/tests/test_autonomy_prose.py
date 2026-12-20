"""Structure: each consumer names the `shared.autonomy` key it reads, and the canonical merge text
the orchestrator parses stays where it is written and read.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the `config_read` call and the keys it names, the `key=` fields the orchestrator
reads from its brief, the canonical policy text, the `TaskStop` the Liveness rule calls and the
`approved`/`epic_progress` calls with their arguments. The behavior once pinned as sentences — the
slot belonging to the spec across every launch, a valid flag winning over the key, and re-reading
the mtime and the child check right before `TaskStop` with both readings recorded — moves to evals
(spec 2618 task 1.5).
"""
from __future__ import annotations

import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call
from quenching.config.autonomy import DEFAULTS

ROOT = Path(__file__).resolve().parents[2]
CANONICAL = "forced execution, push, PR and merge of every member"
POLICY_READER = "spec-orchestrator, step 4 (the merge word)"


def text(rel: str) -> str:
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


ORCHESTRATE = "quenching/skills/quenching-specs/references/orchestrate.md"
ORCHESTRATOR = "quenching/agents/spec-orchestrator.md"
AUTOPILOT = "quenching/skills/quenching-specs/references/autopilot.md"


class AutonomyProseTests(unittest.TestCase):
    def test_orchestrate_reads_its_keys_from_the_effective_config(self):
        body = text(ORCHESTRATE)
        assert_tool_call(self, body, "config_read", verb="show", contains=("effective=true",))
        for key in ("runAloneUpTo", "merge", "maxWorkers"):
            self.assertIn(key, DEFAULTS)
            self.assertIn(f"shared.autonomy.{key}", body)
            # Contract: the brief carries `key=<v>`, which the spec-orchestrator reads.
            assert_contract(self, body, f"{key}=<v>", reader="spec-orchestrator, protocol step 1")

    def test_orchestrator_consumes_the_three_values_and_keeps_the_merge_text(self):
        body = text(ORCHESTRATOR)
        for key in ("runAloneUpTo=", "merge=", "maxWorkers="):
            self.assertIn(key, body)
        assert_contract(self, body, CANONICAL, reader=POLICY_READER)
        self.assertIn("**Parallelism.**", body)

    def test_autopilot_reads_its_keys_and_writes_the_canonical_text(self):
        body = text(AUTOPILOT)
        for key in ("maxLaunches", "livenessMinutes"):
            self.assertIn(key, DEFAULTS)
            self.assertIn(f"shared.autonomy.{key}", body)
        assert_contract(self, body, CANONICAL, reader=POLICY_READER)
        self.assertIn("`TaskStop`", body)

    def test_the_autonomous_stamp_and_the_epic_read_are_cited_with_their_arguments(self):
        """2545: a body that names only `by=` or only the verb costs a refused call."""
        for rel in ("quenching/skills/quenching-specs/references/develop.md",
                    "quenching/agents/spec-runner.md"):
            assert_tool_call(self, text(rel), "specs_write", verb="record",
                             contains=("spec=<id>", 'name="approved"', 'by="orchestrator-forced"'))
        self.assertNotIn("approved --set", text("quenching/references/specs-develop/questions.md"))
        assert_tool_call(self, text(ORCHESTRATOR), "specs_read", verb="epic_progress",
                         contains=("epic=<id>",))


if __name__ == "__main__":
    unittest.main()
