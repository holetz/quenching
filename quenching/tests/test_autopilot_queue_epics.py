"""Contract: the autopilot queue takes every open epic and the worker ceiling is read, not fixed."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"


def body():
    return re.sub(r"\s+", " ", AUTOPILOT.read_text(encoding="utf-8"))


class AutopilotQueueEpicsTests(unittest.TestCase):
    def test_queue_covers_every_open_epic_and_closes_terminal_ones(self):
        text = body()
        self.assertIn("every other open epic", text)
        self.assertIn('specs_read(verb="epic_progress", epic=<id>)', text)
        self.assertIn("every member terminal", text)
        self.assertIn('outcome="abandoned"', text)
        self.assertIn("reused as is by steps 4–5, never re-composed", text)
        self.assertIn("An epic taken from the queue is reused as it stands", text)

    def test_worker_ceiling_is_the_flag_then_the_key(self):
        text = body()
        self.assertIn("`--max-workers <n>`", text)
        self.assertIn("shared.autonomy.maxWorkers", text)
        self.assertIn("`maxWorkers=<n>`", text)
        self.assertNotIn("At most 3 workers", text)
        self.assertNotIn("never more than 3 workers", text)

    def test_worker_flag_takes_the_key_range_and_falls_back(self):
        text = body()
        self.assertNotIn("the flag wins over the key. `--max-launches", text)
        for anchor in ("`--max-workers <n>` sets the worker ceiling",
                       "At most `maxWorkers` workers at a time"):
            start = text.index(anchor)
            clause = text[start:start + 400]
            self.assertIn("1–8", clause)
            self.assertIn("ignored", clause)
            self.assertIn("report", clause)


if __name__ == "__main__":
    unittest.main()
