"""Structure: a spawn that dies without a report is resumed from its status, never parked as `blocked`.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the schema level `interrupted`, the orchestrator's `run` stamp that writes it, the
`resume` word the orchestrator sends and the runner reads, the status calls both make and the
`git-index-lock` refusal the runner handles. The behavior once pinned as sentences — one resume per
crash, the resumed runner finishing the open task and running its `verify:` before committing, and
the index lock belonging to the dead run — moves to evals (spec 2618 task 1.5).
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "quenching"
ORCHESTRATOR = PLUGIN / "agents/spec-orchestrator.md"
RUNNER = PLUGIN / "agents/spec-runner.md"
ORCHESTRATE = PLUGIN / "skills/quenching-specs/references/orchestrate.md"
SCHEMA = PLUGIN / "assets/specs/schema.json"
COMMIT_VERB = PLUGIN / "assets/bin/quenching/git/commit.py"


def flat(path):
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


class SchemaTests(unittest.TestCase):
    def test_schema_run_state_admits_interrupted(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        levels = schema["frontmatter"]["records"]["run"]["state"]["levels"]
        self.assertIn("interrupted", levels)


class FlowTextTests(unittest.TestCase):
    def test_orchestrator_stamps_the_dead_spawn_and_resumes_it(self):
        body = flat(ORCHESTRATOR)
        assert_tool_call(self, body, "specs_write", verb="record",
                         contains=('name="run"', '"state": "interrupted"'))
        assert_tool_call(self, body, "git_read", verb="state", contains=("root=<worktree>",))
        # Contract: the spec-runner reads the word `resume` in its prompt ("Given `resume`").
        assert_contract(self, body, "`resume`", reader="spec-runner")

    def test_runner_reads_the_resume_word_and_the_status(self):
        body = flat(RUNNER)
        self.assertIn("Given `resume`", body)
        assert_tool_call(self, body, "specs_read", verb="status", contains=("spec=<id>",))

    def test_runner_handles_the_commit_verbs_index_lock_refusal(self):
        self.assertIn("`git-index-lock`", flat(RUNNER))
        self.assertIn("git-index-lock", COMMIT_VERB.read_text(encoding="utf-8"))

    def test_orchestrate_relay_names_the_resume(self):
        body = flat(ORCHESTRATE)
        self.assertIn("`resume`", body)
        assert_tool_call(self, body, "specs_read", verb="status")


if __name__ == "__main__":
    unittest.main()
