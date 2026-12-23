"""`cq --root <repository>` chooses the budgets `session context` and `session cost` judge by."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"


class RootBudget(unittest.TestCase):
    def test_the_declared_budget_of_root_judges_the_peak_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = pathlib.Path(tmp)
            (top / "repo" / ".agents").mkdir(parents=True)
            (top / "repo" / ".agents" / "quenching.json").write_text(
                '{"shared":{"contextBudgets":{"worker":123456}}}')
            (top / "elsewhere").mkdir()
            agents = top / "session" / "subagents"
            agents.mkdir(parents=True)
            (top / "session.jsonl").write_text("")
            (agents / "agent-a1.meta.json").write_text('{"agentType":"spec-runner"}')
            (agents / "agent-a1.jsonl").write_text(json.dumps(
                {"type": "assistant", "message": {"id": "m1", "model": "m", "usage": {
                    "input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 0,
                    "cache_creation_input_tokens": 0}}}) + "\n")
            env = {k: v for k, v in os.environ.items() if not k.endswith("SESSION_ID")}
            for argv, read in (
                    (["context", str(agents / "agent-a1.jsonl")], lambda out: out["budget"]),
                    (["cost", str(top / "session.jsonl")], lambda out: out["agents"][0]["budget"])):
                with self.subTest(verb=argv[0]):
                    run = subprocess.run(
                        [sys.executable, str(CQ), "--root", str(top / "repo"), "components",
                         "session", *argv, "--json"], cwd=top / "elsewhere", env=env,
                        capture_output=True, text=True, timeout=60)
                    self.assertEqual(read(json.loads(run.stdout)), 123456, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
