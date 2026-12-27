"""The three flows that launch heavy work ask the machine guard first, and say what exit 75 means."""
from __future__ import annotations

import pathlib
import unittest

import _paths  # noqa: F401  — the suite's isolation; see its docstring
from quenching.deploy.translate import transform_tools

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
ASK = "cq config machine --wait"


def prose(name: str) -> str:
    return " ".join((PLUGIN / name).read_text(encoding="utf-8").split())


class TheFlowsAsk(unittest.TestCase):
    def test_execute_asks_retries_once_and_never_reports_a_red_test(self):
        text = prose("references/specs-execute/execution.md")
        self.assertIn(f"{ASK} && <verify>", text)
        for words in ("Exit 75", "run it once more", "the task is not done",
                      "returns that line as its reason", "Never report it as a red test"):
            self.assertIn(words, text)

    def test_the_conductors_launch_nothing_or_one_when_none_runs(self):
        for name in ("agents/spec-orchestrator.md",
                     "skills/quenching-specs/references/autopilot.md"):
            with self.subTest(name):
                text = prose(name)
                self.assertIn(ASK, text)
                for words in ("Exit 75: launch nothing", "ask again when a worker returns",
                              "with no worker running, launch ONE and say why"):
                    self.assertIn(words, text)

    def test_the_orchestrator_holds_the_grant(self):
        tools = next(line for line in (PLUGIN / "agents" / "spec-orchestrator.md")
                     .read_text(encoding="utf-8").splitlines() if line.startswith("tools:"))
        self.assertIn("Bash(cq config machine:*)", tools)

    def test_the_grant_survives_the_deploy_that_drops_what_a_tool_replaces(self):
        narrowed = transform_tools("Bash(cq config machine:*)", narrow=True)
        self.assertIn("Bash(.agents/quenching/bin/cq config machine:*)", narrowed)


if __name__ == "__main__":
    unittest.main()
