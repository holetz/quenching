"""The three flows that launch heavy work ask the machine guard first, and say what exit 75 means."""
from __future__ import annotations

import json
import pathlib
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — the suite's isolation; see its docstring
from _surface import heading_titles
from quenching.common.config import load_config, namespace
from quenching.config import main as config_main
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


class TheProofAlignOffersTheLine(unittest.TestCase):
    CODE = "proof-machine-guard"
    LINE = f".agents/quenching/bin/{ASK} && <test command>"

    def setUp(self):
        contract = (PLUGIN / "references/proof-align/gate-contract.md").read_text(encoding="utf-8")
        self.assertIn("The machine guard", heading_titles(contract))
        self.section = contract.split("## The machine guard", 1)[1].split("\n## ", 1)[0]
        self.flat = " ".join(self.section.split())

    def test_the_conductor_and_the_clean_probe_reach_the_section(self):
        self.assertIn(f"`{self.CODE}`", prose("skills/quenching-align/SKILL.md"))
        self.assertIn('"§The machine guard"', prose("references/proof-align/align.md"))
        self.assertIn("asks nothing and records nothing", self.flat)

    def test_a_refusal_is_remembered_and_the_second_run_offers_nothing(self):
        """The offer is prose, so the run is its stated condition read over a real repository."""
        self.assertIn(f"add `{self.CODE}`", self.flat)
        self.assertIn(f"`shared.align.declined` lacks `{self.CODE}`", self.flat)
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve()
            (repo / ".agents").mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / ".agents" / "quenching.json").write_text('{"shared": {}}', encoding="utf-8")
            agents = repo / "AGENTS.md"
            agents.write_text("Tests: `pytest`\n", encoding="utf-8")

            def declined():
                align = namespace(load_config(str(repo)), "shared").get("align") or {}
                return align.get("declined", [])

            def pending():
                return "config machine" not in agents.read_text(encoding="utf-8") \
                    and self.CODE not in declined()

            self.assertTrue(pending())
            self.assertEqual(config_main(["--root", str(repo), "set", "shared.align.declined",
                                          json.dumps([self.CODE]), "--layer", "project"]), 0)
            self.assertFalse(pending())

    def test_a_yes_leaves_nothing_to_offer(self):
        self.assertIn(self.LINE, self.section)


if __name__ == "__main__":
    unittest.main()
