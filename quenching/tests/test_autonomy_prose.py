"""Contract: each consumer names the shared.autonomy key it reads, and the canonical merge text stays."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
CANONICAL = "forced execution, push, PR and merge of every member"


def text(rel):
    return re.sub(r"\s+", " ", (ROOT / rel).read_text(encoding="utf-8"))


class AutonomyProseTests(unittest.TestCase):
    def test_orchestrate_reads_its_keys_from_the_effective_config(self):
        body = text("quenching/skills/quenching-specs/references/orchestrate.md")
        self.assertIn("config_read(verb=\"show\", effective=true)", body)
        for key in ("runAloneUpTo", "merge", "maxWorkers"):
            self.assertIn(f"shared.autonomy.{key}", body)

    def test_orchestrator_consumes_the_three_values_and_keeps_the_merge_text(self):
        body = text("quenching/agents/spec-orchestrator.md")
        for key in ("runAloneUpTo=", "merge=", "maxWorkers"):
            self.assertIn(key, body)
        self.assertIn(CANONICAL, body)

    def test_orchestrator_counts_the_slot_per_spec_across_every_launch(self):
        body = text("quenching/agents/spec-orchestrator.md")
        self.assertIn("The slot belongs to the spec, never to the runner", body)
        self.assertIn("the re-spawn after a FAIL", body)
        self.assertIn("the spec-verifier's window", body)
        self.assertIn("the merge all happen inside that one slot", body)
        self.assertIn("slots occupied < maxWorkers", body)

    def test_autopilot_reads_its_keys_and_the_flag_wins(self):
        body = text("quenching/skills/quenching-specs/references/autopilot.md")
        self.assertIn("shared.autonomy.maxLaunches", body)
        self.assertIn("shared.autonomy.livenessMinutes", body)
        self.assertIn("the flag wins over the key", body)
        self.assertIn(CANONICAL, body)


    def test_autopilot_rechecks_a_stall_before_stopping_the_worker(self):
        body = " ".join(text("quenching/skills/quenching-specs/references/autopilot.md").split())
        self.assertIn("right before `TaskStop`, read the mtime and the child check **again**", body)
        self.assertIn("write both readings (time, mtime, child present) in the round record", body)

if __name__ == "__main__":
    unittest.main()
