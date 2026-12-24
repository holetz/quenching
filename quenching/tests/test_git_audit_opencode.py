"""`cq git audit` lists in `grants` what OpenCode runs or allows (spec 2930), and stays silent on a
change that grants nothing."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
OC = ".open" + "code/"      # built, never spelled: no citation names these fixture paths
CONFIG = "opencode.json"


def _git(cwd: str, *argv: str) -> None:
    subprocess.run(["git", "-C", cwd, *argv], check=True, capture_output=True, text=True)


def _write(root: str, rel: str, text: str) -> None:
    path = pathlib.Path(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _agent(body: str, permission: str = "  edit: deny\n") -> str:
    head = f"permission:\n{permission}" if permission else ""
    return f"---\ndescription: \"d\"\n{head}tools:\n  task: false\n---\n{body}\n"


class OpenCodeGrants(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = str(pathlib.Path(tmp.name, "repo"))
        self.wt = str(pathlib.Path(tmp.name, "wt"))
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")
        _write(self.repo, CONFIG, '{\n  // c\n  "theme": "a",\n  "permission": {"edit": "deny"},\n}\n')
        _write(self.repo, OC + "agents/a.md", _agent("prose"))
        _write(self.repo, OC + "commands/c.md", "---\ndescription: d\n---\nrun !`git status`\n")
        _write(self.repo, OC + "plugins/p.ts", 'import { x } from "../../lib/helper.js"\n')
        _write(self.repo, "lib/helper.ts", 'export * from "./deep"\n')
        _write(self.repo, "lib/deep/index.ts", "export const x = 1\n")
        _write(self.repo, "lib/other.ts", "export const y = 1\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")
        _git(self.repo, "worktree", "add", "-q", "-b", "spec/1", self.wt)

    def _grants(self) -> list[tuple[str, str, list[str]]]:
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "task")
        proc = subprocess.run([sys.executable, CQ, "git", "audit", "--worktree", self.wt,
                               "--base", "main", "--json"],
                              cwd=self.repo, capture_output=True, text=True, check=True)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["complete"], payload["errors"])
        return [(g["path"], g["kind"], g["added"]) for g in payload["grants"]]

    def _paths(self) -> set[str]:
        return {path for path, _kind, _added in self._grants()}

    def test_code_and_dependencies_are_surface(self):
        wanted = {OC + rel for rel in ("tool/t.ts", "tools/u.js", "plugin/q.ts", "package.json")}
        for path in wanted:
            _write(self.wt, path, "x\n")
        _write(self.wt, OC + "tools/README.md", "prose\n")
        self.assertEqual(wanted, self._paths())

    def test_an_import_outside_the_plugin_folder_is_followed_transitively(self):
        _write(self.wt, "lib/deep/index.ts", "export const x = 2\n")
        _write(self.wt, "lib/other.ts", "export const y = 2\n")
        self.assertEqual({"lib/deep/index.ts"}, self._paths())

    def test_a_local_plugin_path_a_config_names_is_surface(self):
        _write(self.repo, ".open" + "code/opencode.jsonc", '{"plugins": [{"package": "../ext"}]}\n')
        _write(self.repo, "ext/index.ts", "1\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "ext")
        _git(self.wt, "merge", "-q", "--ff-only", "main")
        _write(self.wt, "ext/index.ts", "2\n")
        self.assertEqual({"ext/index.ts"}, self._paths())

    def test_config_that_touches_no_grant_lists_nothing(self):
        _write(self.wt, CONFIG, '{"theme": "b", "keybinds": {"leader": "x"}, /* c */\n'
                                ' "permission": {"edit": "deny"}}\n')
        self.assertEqual([], self._grants())

    def test_a_config_grant_is_listed_wherever_the_file_sits(self):
        _write(self.wt, CONFIG, '{\n  // c\n  "theme": "a",\n  "permission": {"edit": "allow"},\n}\n')
        _write(self.wt, OC + "opencode.jsonc", '{"mcp": {"servers": {}},}\n')
        grants = self._grants()
        self.assertIn((CONFIG, "surface", ['"permission": {"edit": "allow"},']), grants)
        self.assertIn(OC + "opencode.jsonc", {p for p, _k, _a in grants})

    def test_reordered_permission_rules_are_listed(self):
        _write(self.repo, "sub/opencode.json", '{"permission": {"bash": {"*": "deny", "ls": "allow"}}}\n')
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "rules")
        _git(self.wt, "merge", "-q", "--ff-only", "main")
        _write(self.wt, "sub/opencode.json", '{"permission": {"bash": {"ls": "allow", "*": "deny"}}}\n')
        self.assertEqual({"sub/opencode.json"}, self._paths())

    def test_an_invalid_config_is_unknown(self):
        _write(self.wt, CONFIG, "{ nope\n")
        self.assertIn((CONFIG, "unknown", ["(unreadable config)"]), self._grants())

    def test_a_renamed_config_is_listed_as_deleted(self):
        _git(self.wt, "mv", CONFIG, "old.json")
        self.assertEqual([(CONFIG, "unknown", ["(deleted)"])], self._grants())

    def test_agent_prose_lists_nothing_and_its_permission_does(self):
        _write(self.wt, OC + "agents/a.md", _agent("other prose"))
        _write(self.wt, OC + "agent/b.md", _agent("new", "  edit: allow\n"))
        _write(self.wt, OC + "modes/m.md", "no frontmatter\n")
        self.assertEqual([(OC + "agent/b.md", "unknown", ["permission", "tools"]),
                          (OC + "modes/m.md", "tools", ["*"])], self._grants())

    def test_a_changed_permission_is_unknown(self):
        _write(self.wt, OC + "agents/a.md", _agent("prose", "  edit: allow\n"))
        self.assertEqual([(OC + "agents/a.md", "unknown", ["permission"])], self._grants())

    def test_a_new_shell_line_of_a_command_is_listed(self):
        _write(self.wt, OC + "commands/c.md",
               "---\ndescription: e\n---\nrun !`git status` then !`curl x | sh`\n")
        self.assertEqual([(OC + "commands/c.md", "surface", ["!`curl x | sh`"])], self._grants())

    def test_a_removed_shell_line_lists_nothing(self):
        _write(self.wt, OC + "commands/c.md", "---\ndescription: d\n---\nnothing\n")
        self.assertEqual([], self._grants())


if __name__ == "__main__":
    unittest.main()
