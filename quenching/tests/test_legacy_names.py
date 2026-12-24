"""A text that calls a name legacy must not cite the current name beside it.

A mass rename once turned "`.claude/quenching.json` (legacy)" into "`.agents/quenching.json`
(legacy: `.agents/quenching.json`)" and "`CLAUDE.md` is legacy" into "`AGENTS.md` is legacy".
The code still reads `.claude/quenching.json` first and exempts `CLAUDE.md`, so the legacy
side must name the old file, never the current one.
"""
from __future__ import annotations

import _paths  # noqa: F401
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
MARKDOWN_ROOTS = ("quenching/skills", "quenching/references")
# Every tracked text here reaches a target or a command: templates, docstrings, help, messages.
ASSETS = "quenching/assets"

# Current name in the legacy position: "legacy[:] X", "X is legacy", "X read as legacy", "X (legacy)".
# Outside markdown the name has no backticks and the phrase wraps across comments or literals.
GAP = r"[\s\"'#*]+"
PATTERNS = [re.compile(rf"legacy(?: root| pointer-only)?:?{GAP}`?{name}|{name}`?{GAP}"
                       rf"(?:(?:is|read{GAP}as){GAP}(?:the{GAP})?legacy\b|\((?:the )?legacy\))")
            for name in (r"\.agents/quenching\.json", r"AGENTS\.md")]


def _sources() -> list[Path]:
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--", ASSETS],
                            capture_output=True, check=True, encoding="utf-8").stdout
    if not listed:
        raise AssertionError(f"`git ls-files -- {ASSETS}` lists nothing: no text would be read")
    markdown = [path for root in MARKDOWN_ROOTS for path in (REPO / root).rglob("*.md")]
    return sorted(markdown + [REPO / name for name in listed.split("\0") if name])


def _hits(text: str) -> list[int]:
    found = []
    for pattern in PATTERNS:
        for match in pattern.finditer(text):
            found.append(text.count("\n", 0, match.start()) + 1)
    return sorted(found)


class LegacyNames(unittest.TestCase):
    def test_pattern_catches_the_bad_wording(self) -> None:
        self.assertTrue(_hits("the legacy\n`.agents/quenching.json`"))
        self.assertTrue(_hits("(`AGENTS.md`; legacy `AGENTS.md`)"))
        self.assertTrue(_hits("`AGENTS.md` is legacy"))
        self.assertTrue(_hits("`.agents/quenching.json` read as legacy"))
        self.assertTrue(_hits("`.agents/quenching.json` (legacy)"))
        self.assertTrue(_hits('"the legacy "\n    ".agents/quenching.json is still read"'))
        self.assertTrue(_hits("# the legacy\n# AGENTS.md"))

    def test_pattern_accepts_the_right_wording(self) -> None:
        self.assertFalse(_hits("(legacy `.claude/quenching.json`) and legacy `CLAUDE.md`"))
        self.assertFalse(_hits("`.agents/quenching.json` (legacy: `.claude/quenching.json`)"))
        self.assertFalse(_hits("`.agents/quenching.json` (or the legacy `.claude/quenching.json`)"))
        self.assertFalse(_hits("(`AGENTS.md`, legacy `CLAUDE.md`)"))
        self.assertFalse(_hits("legacy @AGENTS.md pointer; AGENTS.md is read directly"))

    def test_sources_keep_the_old_name_on_the_legacy_side(self) -> None:
        bad = []
        for path in _sources():
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, FileNotFoundError):  # an image, or deleted but still tracked
                continue
            bad += [f"{path.relative_to(REPO)}:{line}" for line in _hits(text)]
        self.assertEqual(bad, [], "legacy names the current file: " + ", ".join(bad))

    def test_an_untracked_tree_is_not_a_pass(self) -> None:
        empty = subprocess.CompletedProcess([], 0, stdout="")
        with mock.patch.object(subprocess, "run", return_value=empty), \
                self.assertRaisesRegex(AssertionError, "lists nothing"):
            _sources()

    def test_doctor_setup_names_the_file_it_uses(self) -> None:
        def doctor(*args: str) -> str:
            done = subprocess.run([sys.executable, str(REPO / "quenching/assets/bin/cq"), "doctor", *args],
                                  capture_output=True, encoding="utf-8")
            return " ".join((done.stdout + done.stderr).split())

        self.assertIn("preview a minimal .agents/quenching.json", doctor("--help"))
        with tempfile.TemporaryDirectory() as root:
            for folder in (".agents", ".claude"):  # the legacy file wins once it exists
                config = Path(root, folder, "quenching.json")
                config.parent.mkdir()
                config.write_text("{}", encoding="utf-8")
                refusal = json.loads(doctor("--root", root, "--setup", "--json"))
                for key in ("message", "remedy"):
                    self.assertIn(str(Path(folder, "quenching.json")), refusal[key])


if __name__ == "__main__":
    unittest.main()
