"""Contract: a session the harness already isolated adopts that worktree instead of cutting one.

A test over the instruction surface (`quenching/agents/`, `quenching/references/`) pins what breaks,
never how a sentence reads; see `docs/standards/quality/prose-verify-pins-wording.md` §What a
surface test may pin. What it keeps there is the commands the runner and the orchestrator run, the
refusal code they branch on, the grant that admits `adopt`, and the heading of the doctrine. The
behaviors once pinned as sentences — the runner working in the one worktree it adopted and using a
slot as it stands, the orchestrator holding one worker at a time in an adopted worktree and naming
the adopted path in every worker prompt — move to evals (spec 2618 task 1.5); linking without
overwriting is the adopt verb's own test
(`test_git_worktree_adopt.py::test_shared_paths_and_regenerable_directories_are_linked_without_overwriting`).
The manual and the `/docs/` standards below are not the instruction surface and keep their checks."""
from pathlib import Path
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import heading_titles

ROOT = Path(__file__).resolve().parents[2]
WORKTREE_CLI = ROOT / "quenching/assets/bin/quenching/git/worktree.py"


def text(rel):
    body = (ROOT / rel).read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", body).replace("`", "")


def grants(rel):
    """The `tools:` entries of an agent's frontmatter; a comma inside parentheses never separates."""
    front = (ROOT / rel).read_text(encoding="utf-8").split("---")[1]
    line = re.search(r"^tools: (.*)$", front, re.M).group(1)
    return [entry.strip() for entry in re.split(r",\s*(?![^()]*\))", line)]


class TheRunnerAdopts(unittest.TestCase):
    def test_the_runner_checks_for_a_linked_worktree_before_cutting(self):
        # Structure: the commands that tell a linked worktree apart, then the adopt verb.
        body = text("quenching/agents/spec-runner.md")
        for command in ("git rev-parse --git-dir", "git rev-parse --git-common-dir",
                        "cq git worktree adopt --json"):
            self.assertIn(command, body)
        self.assertLess(body.index("git rev-parse --git-common-dir"),
                        body.index("cq git worktree adopt --json"))

    def test_a_slot_refusal_is_a_code_the_adopt_verb_emits(self):
        # Structure: the runner branches on the refusal code the verb really returns.
        body = text("quenching/agents/spec-runner.md")
        self.assertIn("git-worktree-slot", body)
        self.assertIn('"code": "git-worktree-slot"', WORKTREE_CLI.read_text(encoding="utf-8"))


class TheOrchestratorAdopts(unittest.TestCase):
    def test_the_orchestrator_calls_adopt_and_holds_its_grant(self):
        # Structure: the body calls the verb and the frontmatter grant admits it.
        body = text("quenching/agents/spec-orchestrator.md")
        self.assertIn("cq git worktree adopt --json", body)
        self.assertIn("Bash(cq git worktree adopt:*)", grants("quenching/agents/spec-orchestrator.md"))


class TheDoctrine(unittest.TestCase):
    def test_the_isolation_reference_names_adoption_and_its_two_sources(self):
        # Structure: the doctrine's heading, the verb and the two config keys it reads.
        source = (ROOT / "quenching/references/git/isolation.md").read_text(encoding="utf-8")
        self.assertIn("A worktree the harness cut is adopted, never cut again", heading_titles(source))
        body = text("quenching/references/git/isolation.md")
        for term in ("cq git worktree adopt", "sharedPaths", "shared.regenerablePaths"):
            self.assertIn(term, body)

    def test_the_manual_recommends_new_worktree_and_the_hook(self):
        body = text("quenching/README.md")
        self.assertIn("New Worktree", body)
        self.assertIn("cq git worktree adopt", body)
        self.assertIn("never cuts a second one", body)
        self.assertNotIn("Open a Copilot session with Branch isolation, not", body)

class TheHookStandard(unittest.TestCase):
    def test_hooks_md_declares_the_session_start_adoption_at_rung_4(self):
        body = text("docs/standards/automation/hooks.md")
        self.assertIn("adopt-worktree", body)
        self.assertIn("rung-4", body)
        self.assertIn("SessionStart", body)
        self.assertIn("discards the answer", body)
        self.assertIn("zero tokens", body)

    def test_a_session_start_adoption_is_not_a_worktree_create(self):
        body = text("docs/standards/automation/hooks.md")
        self.assertIn("A SessionStart hook is not a WorktreeCreate", body)
        self.assertIn("it cuts nothing and takes no slot", body)


class TheSetupStandard(unittest.TestCase):
    def test_adopt_and_the_copilot_setup_are_the_preparation_entry_points(self):
        body = text("docs/standards/workflows/worktree-setup.md")
        self.assertIn("cq git worktree adopt", body)
        self.assertIn("once per worktree the harness cut", body)
        self.assertIn("copilot-setup-steps.yml", body)
        self.assertIn("No other entry point exists", body)

    def test_the_adopted_tree_shares_the_declared_regenerable_directories(self):
        body = text("docs/standards/workflows/worktree-setup.md")
        self.assertIn("shared.regenerablePaths", body)
        self.assertIn("shares the primary's", body)
        self.assertIn("never replaced", body)


if __name__ == "__main__":
    unittest.main()
