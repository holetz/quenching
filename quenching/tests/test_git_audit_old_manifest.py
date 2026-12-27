"""A schema-1 module manifest at the base clears no copied grant in `cq git audit` (spec 3241).

The source copy of a path under a published module root is compared too, only to add rows: a deny
rule or a key the copy drops is still listed."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
# built, never spelled: no citation names these fixture paths
SRC = "quen" + "ching"
MOD = "integrations/published"
AGENT = "---\nname: w\ntools: Agent(quen" + "ching:w), Read\n---\nbody\n"
SKILL = "---\nname: s\nallowed-tools: Read, Bash\n---\nbody\n"
COMMAND = "---\nallowed-tools: Bash\n---\nbody\n"
DENYING = "---\nname: s\ndisallowedTools: Bash\nmodel: haiku\n---\nbody\n"
DROPPED = "---\nname: s\n---\nbody\n"
CONFIG = "opencode.json"
DENIES = '{"permission":{"bash":"deny"}}\n'


def _git(cwd: str, *argv: str) -> None:
    subprocess.run(["git", "-C", cwd, *argv], check=True, capture_output=True, text=True)


def _write(root: str, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = pathlib.Path(root, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


class OldManifest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "repo")
        self.wt = os.path.join(tmp.name, "wt")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")
        manifest = {"source": SRC, "modules": [{"name": "m", "path": MOD, "published": True,
                                                "owned": {"commands": ["specs"], "agents": True}}]}
        _write(self.repo, {f"{SRC}/assets/modules.json": json.dumps(manifest),
                           f"{SRC}/agents/w.md": AGENT, f"{SRC}/skills/s/SKILL.md": SKILL,
                           f"{SRC}/commands/specs.md": COMMAND, f"{SRC}/skills/d/SKILL.md": DENYING,
                           f"{SRC}/{CONFIG}": DENIES, f"{SRC}/bad/{CONFIG}": "{\n"})
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "base")
        _git(self.repo, "worktree", "add", "-q", "-b", "spec/1", self.wt)

    def grants(self, files: dict[str, str]) -> list[tuple[str, str, list[str]]]:
        _write(self.wt, files)
        _git(self.wt, "add", ".")
        _git(self.wt, "commit", "-q", "-m", "task")
        proc = subprocess.run([sys.executable, CQ, "git", "audit", "--worktree", self.wt, "--base",
                               "main", "--branch", "spec/1", "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["complete"], payload["errors"])
        return [(g["path"], g["kind"], g["added"]) for g in payload["grants"]]

    def test_a_copied_agent_is_listed(self):
        self.assertEqual(self.grants({f"{MOD}/agents/w.md": AGENT}),
                         [(f"{MOD}/agents/w.md", "tools", ["Agent(quen" + "ching:w)", "Read"])])

    def test_a_copied_skill_is_listed(self):
        self.assertEqual(self.grants({f"{MOD}/skills/s/SKILL.md": SKILL}),
                         [(f"{MOD}/skills/s/SKILL.md", "tools", ["Bash", "Read"])])

    def test_a_copied_command_is_listed(self):
        self.assertEqual(self.grants({f"{MOD}/commands/specs.md": COMMAND}),
                         [(f"{MOD}/commands/specs.md", "tools", ["Bash"])])

    def test_a_copy_that_drops_a_deny_rule_and_a_key_is_still_listed(self):
        got = self.grants({f"{MOD}/skills/d/SKILL.md": DROPPED})
        self.assertEqual(got, [(f"{MOD}/skills/d/SKILL.md", "unknown", ["model"]),
                               (f"{MOD}/skills/d/SKILL.md", "deny", ["Bash"])])

    def test_a_config_copy_that_drops_a_permission_is_listed(self):
        self.assertEqual(self.grants({f"{MOD}/{CONFIG}": "{}\n"}),
                         [(f"{MOD}/{CONFIG}", "surface", ["{}"])])

    def test_a_config_copy_of_an_unreadable_source_is_listed_as_unreadable(self):
        self.assertIn((f"{MOD}/bad/{CONFIG}", "unknown", ["(unreadable config)"]),
                      self.grants({f"{MOD}/bad/{CONFIG}": "{}\n"}))


if __name__ == "__main__":
    unittest.main()
