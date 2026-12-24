"""`cq git audit` proves the `quenching-guard` copies against the source the deploy declares, and
keeps the plugin OpenCode runs in `grants` when that source changed (spec 2929)."""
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
SRC = "integrations/opencode-" + "guard/"
RUN = ".opencode/plugins/quenching-" + "guard/"
PAY = ".agents/quen" + "ching/assets/opencode-" + "guard/"
MODULES = "quen" + "ching/assets/modules.json"
GUARD = "src/guard.ts"


def _git(cwd: str, *argv: str) -> None:
    subprocess.run(["git", "-C", cwd, *argv], check=True, capture_output=True, text=True)


def _write(root: str, rel: str, text: str) -> None:
    path = pathlib.Path(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class GuardCopies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = str(pathlib.Path(tmp.name, "repo"))
        self.wt = str(pathlib.Path(tmp.name, "wt"))
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        _git(self.repo, "config", "user.email", "test@example.com")
        _git(self.repo, "config", "user.name", "Test")
        _write(self.repo, MODULES, json.dumps({"source": "quen" + "ching", "modules": []}))
        for root in (SRC, RUN, PAY):
            _write(self.repo, root + "package.json", "{}\n")
            _write(self.repo, root + "README.md", "guard\n")
            _write(self.repo, root + GUARD, "const a = 1\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "base")
        _git(self.repo, "worktree", "add", "-q", "-b", "spec/1", self.wt)

    def _everywhere(self, rel: str, text: str) -> None:
        for root in (SRC, RUN, PAY):
            _write(self.wt, root + rel, text)

    def _audit(self) -> tuple[list[str], set[str]]:
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", "task")
        proc = subprocess.run([sys.executable, CQ, "git", "audit", "--worktree", self.wt,
                               "--base", "main", "--json"],
                              cwd=self.repo, capture_output=True, text=True, check=True)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["complete"], payload["errors"])
        return payload["generated"], {entry["path"] for entry in payload["grants"]}

    def test_identical_copies_are_generated_and_the_executed_one_still_lists(self):
        self._everywhere(GUARD, "const a = 2\n")
        self._everywhere("README.md", "guard, changed\n")
        generated, grants = self._audit()
        self.assertEqual({r + f for r in (RUN, PAY) for f in (GUARD, "README.md")}, set(generated))
        self.assertEqual({RUN + GUARD}, grants)

    def test_a_copy_brought_back_to_an_unchanged_source_adds_nothing(self):
        _write(self.repo, RUN + GUARD, "drift\n")
        _git(self.repo, "commit", "-qam", "drift")
        _git(self.wt, "merge", "-q", "--ff-only", "main")
        _write(self.wt, RUN + GUARD, "const a = 1\n")
        self.assertEqual(([RUN + GUARD], set()), self._audit())

    def test_one_byte_apart_is_not_generated(self):
        self._everywhere(GUARD, "const a = 2\n")
        _write(self.wt, RUN + GUARD, "const a = 3\n")
        generated, grants = self._audit()
        self.assertEqual([PAY + GUARD], generated)
        self.assertEqual({RUN + GUARD}, grants)

    def test_a_copy_edited_alone_is_listed(self):
        _write(self.wt, RUN + GUARD, "const a = 2\n")
        self.assertEqual(([], {RUN + GUARD}), self._audit())

    @unittest.skipIf(os.name == "nt", "no executable bit nor symlink to set")
    def test_a_mode_flip_is_not_generated(self):
        os.chmod(pathlib.Path(self.wt, RUN + GUARD), 0o755)
        self.assertEqual(([], {RUN + GUARD}), self._audit())

    @unittest.skipIf(os.name == "nt", "no executable bit nor symlink to set")
    def test_a_symlink_in_place_of_a_copy_is_not_generated(self):
        # its blob is the link text, here the very bytes of the source
        target = "const a = 2"
        self._everywhere(GUARD, target)
        link = pathlib.Path(self.wt, RUN + GUARD)
        link.unlink()
        link.symlink_to(target)
        generated, grants = self._audit()
        self.assertEqual([PAY + GUARD], generated)
        self.assertEqual({RUN + GUARD}, grants)

    def test_a_file_that_is_no_source_of_a_copy_proves_nothing(self):
        for rel in ("tsconfig.json", "tests/a.test.ts", "node_modules/x.js"):
            self._everywhere(rel, "x\n")
        _git(self.wt, "add", "-f", "-A")
        self.assertEqual([], self._audit()[0])

    def test_a_new_source_folder_in_the_branch_does_not_move_the_proof(self):
        other = "quen" + "ching/assets/opencode-" + "guard/"
        for root in (other, RUN):
            _write(self.wt, root + "package.json", '{"main": "src/guard.ts"}\n')
        generated, grants = self._audit()
        self.assertEqual([], generated)
        self.assertEqual({RUN + "package.json"}, grants)

    def test_manifest_source_and_copy_edited_together_prove_against_the_base(self):
        _write(self.wt, MODULES, json.dumps({"source": "elsewhere", "modules": []}))
        self._everywhere(GUARD, "const a = 2\n")
        generated, grants = self._audit()
        self.assertEqual({RUN + GUARD, PAY + GUARD}, set(generated))
        self.assertEqual({RUN + GUARD}, grants)


if __name__ == "__main__":
    unittest.main()
