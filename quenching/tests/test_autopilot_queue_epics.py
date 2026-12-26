"""Structure: the autopilot queue reads every open epic, and the worker ceiling is a flag then a key.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the published `epic_progress`/`promote` calls of step 2, the `--max-workers` flag,
the `shared.autonomy.maxWorkers` key, the `maxWorkers=<n>` the orchestrator reads, and the range
the flag shares with the key's validation in `quenching.config.autonomy`. The behavior once pinned
as sentences — every other open epic joining the queue, a queue epic reused as it stands by steps
4–5, and an out-of-range flag being ignored and named in the report — moves to evals (spec 2618
task 1.5).
"""
from __future__ import annotations

import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call, workflow_steps
from quenching.config.autonomy import DEFAULTS, MAX_WORKERS

ROOT = Path(__file__).resolve().parents[2]
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"
TEXT = AUTOPILOT.read_text(encoding="utf-8")
STEPS = workflow_steps(AUTOPILOT)


class AutopilotQueueEpicsTests(unittest.TestCase):
    def test_step_2_reads_each_open_epic_and_closes_terminal_ones(self):
        body = STEPS[2]["body"]
        self.assertIn("**Open composites.**", body)
        assert_tool_call(self, body, "specs_read", verb="epic_progress", contains=("epic=<id>",))
        assert_tool_call(self, body, "specs_write", verb="promote", contains=('outcome="done"',))
        self.assertIn('outcome="abandoned"', body)

    def test_worker_ceiling_is_the_flag_then_the_key(self):
        self.assertIn("`--max-workers <n>`", TEXT)
        self.assertIn("shared.autonomy.maxWorkers", TEXT)
        # Contract: the spec-orchestrator reads `maxWorkers=` from its brief (its step 1).
        assert_contract(self, STEPS[5]["body"], "`maxWorkers=<n>`",
                        reader="spec-orchestrator, protocol step 1")
        self.assertNotIn("At most 3 workers", TEXT)

    def test_the_flag_range_and_default_match_the_key_validation(self):
        # Fails when the prose range or default drifts from what `coerce` accepts.
        span = f"1–{MAX_WORKERS}"
        self.assertGreaterEqual(TEXT.count(span), 2, "the input and the Cost invariant name the range")
        self.assertIn(f"default **{DEFAULTS['maxWorkers']}**", TEXT)


if __name__ == "__main__":
    unittest.main()
