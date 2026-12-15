"""A text that calls a name legacy must not cite the current name beside it.

A mass rename once turned "`.claude/quenching.json` (legacy)" into "`.agents/quenching.json`
(legacy: `.agents/quenching.json`)" and "`CLAUDE.md` is legacy" into "`AGENTS.md` is legacy".
The code still reads `.claude/quenching.json` first and exempts `CLAUDE.md`, so the legacy
side must name the old file, never the current one.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = ("quenching/skills", "quenching/references", "quenching/assets/knowledge")

# Current name in the wrapped legacy position: "legacy[:] `X`", "`X` is legacy", "`X` read as legacy".
CONFIG = r"`\.agents/quenching\.json`"
HARNESS = r"`AGENTS\.md`"
PATTERNS = [re.compile(rf"legacy(?: root| pointer-only)?:?\s+{name}|{name}\s+(?:is|read as)\s+legacy")
            for name in (CONFIG, HARNESS)]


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
        self.assertFalse(_hits("(legacy `.claude/quenching.json`) and legacy `CLAUDE.md`"))

    def test_sources_keep_the_old_name_on_the_legacy_side(self) -> None:
        bad = []
        for root in ROOTS:
            for path in sorted((REPO / root).rglob("*.md")):
                text = path.read_text(encoding="utf-8")
                bad += [f"{path.relative_to(REPO)}:{line}" for line in _hits(text)]
        self.assertEqual(bad, [], "legacy names the current file: " + ", ".join(bad))


if __name__ == "__main__":
    unittest.main()
