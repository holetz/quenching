"""The `probes` field of `cq git audit`: which lines count and where the threshold sits (spec 2904)."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _surface import assert_contract
from quenching.git import audit

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CQ = str(PLUGIN_ROOT / "assets" / "bin" / "cq")


def _git(cwd: str, *argv: str) -> None:
    subprocess.run(["git", "-C", cwd, *argv], check=True, capture_output=True, text=True)


def _write(root: str, rel: str, lines: int) -> None:
    path = pathlib.Path(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{rel} {n}\n" for n in range(lines)), encoding="utf-8")


class AuditProbes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = str(pathlib.Path(tmp.name, "repo"))
        self.wt = str(pathlib.Path(tmp.name, "wt"))
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")
        manifest = pathlib.Path(self.repo, ".agents", ".quenching-deploy.json")
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"files": {".claude/skills/copy.md": "x"}}), encoding="utf-8")
        _write(self.repo, "old.py", 40)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")
        _git(self.repo, "worktree", "add", "-q", "-b", "spec/1", self.wt)

    def _probes(self) -> dict:
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "task")
        proc = subprocess.run([sys.executable, CQ, "git", "audit", "--worktree", self.wt,
                               "--base", "main", "--json"],
                              cwd=self.repo, capture_output=True, text=True, check=True)
        return json.loads(proc.stdout)["probes"]

    def test_one_line_below_the_threshold_requires_none(self):
        _write(self.wt, "src/a.py", 99)
        self.assertEqual(self._probes(), {"lines": 99, "threshold": 100, "required": False})

    def test_the_threshold_itself_requires_probes(self):
        _write(self.wt, "src/a.py", 100)
        self.assertEqual(self._probes(), {"lines": 100, "threshold": 100, "required": True})

    def test_tests_changelogs_and_deploy_copies_do_not_count(self):
        for rel in ("tests/test_a.py", "pkg/test_b.py", "changelog.d/1.md", "CHANGELOG.md",
                    ".claude/skills/copy.md"):
            _write(self.wt, rel, 200)
        _write(self.wt, "docs/index.md", 3)
        self.assertEqual(self._probes(), {"lines": 3, "threshold": 100, "required": False})

    def test_removed_lines_count_and_a_pure_rename_does_not(self):
        _git(self.wt, "mv", "old.py", "new ç.py")
        self.assertEqual(self._probes()["lines"], 0)
        pathlib.Path(self.wt, "new ç.py").unlink()
        self.assertEqual(self._probes()["lines"], 40)

    def test_an_attribute_that_calls_code_binary_does_not_hide_it(self):
        pathlib.Path(self.wt, ".gitattributes").write_text("*.py -diff\n", encoding="utf-8")
        _write(self.wt, "src/a.py", 300)
        self.assertEqual(self._probes(), {"lines": 301, "threshold": 100, "required": True})

    def test_a_nul_byte_does_not_hide_the_file(self):
        path = pathlib.Path(self.wt, "src", "a.py")
        path.parent.mkdir()
        path.write_bytes(b"# \0\n" + b"x = 1\n" * 299)
        self.assertEqual(self._probes(), {"lines": 300, "threshold": 100, "required": True})

    def test_a_failed_text_read_leaves_required_unknown(self):
        real = audit._git_run

        def failing(cwd, *argv, **kw):
            return (128, "", "boom") if "--text" in argv else real(cwd, *argv, **kw)

        pathlib.Path(self.wt, "a.bin").write_bytes(b"\0\n")
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "task")
        errors: list = []
        with mock.patch.object(audit, "_git_run", failing):
            got = audit._probes(self.wt, "main", "spec/1", [], dict(os.environ), errors, {})
        self.assertEqual(got, {"lines": None, "threshold": 100, "required": None})
        self.assertEqual(len(errors), 1)


class ProbeProse(unittest.TestCase):
    """The readers of the `probes:` line: the verifier that writes it and who holds the merge."""

    def _text(self, rel: str) -> str:
        return " ".join((PLUGIN_ROOT / rel).read_text(encoding="utf-8").split())

    def test_the_verifier_returns_the_probes_line_and_limits_where_it_writes(self):
        text = self._text("agents/spec-verifier.md")
        assert_contract(self, text, "probes: ok|fail|not-run — <reason>|n/a — <lines>",
                        reader="spec-orchestrator, reading the verifier's fixed return format")
        section = text.split("## Behavior probes", 1)[1].split("## Not checked here", 1)[0]
        for mark in ("`probes`", "`mktemp -d`", "`-C <dir>`", "`set -euo pipefail`", "bare repositories"):
            self.assertIn(mark, section)

    def test_who_conducts_reads_not_run(self):
        for rel in ("agents/spec-orchestrator.md", "skills/quenching-specs/references/autopilot.md"):
            self.assertIn("`probes: not-run`", self._text(rel), rel)


if __name__ == "__main__":
    unittest.main()
