#!/usr/bin/env python3
"""Validate the repository harness: AGENTS.md is the source; CLAUDE.md is legacy, not required.

Checks meaning, not size: the import exists, the `Language:` and `Ephemeral writes:` lines exist,
the single gate is stated, every scoped rule source carries `paths:`, and every repository path the
harness cites resolves.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS_MD = ROOT / "AGENTS.md"
CLAUDE_MD = ROOT / "CLAUDE.md"
# The source of a path-scoped rule; `.claude/rules/` and `.github/instructions/` are the deploy's
# generated projections of it.
RULES_DIR = ROOT / ".agents" / "rules"

REQUIRED_AGENTS = {
    "Language line": r"(?m)^Language: [A-Za-z]{2,3}(-[A-Za-z0-9]+)* — the contract is /docs/standards/agents/[a-z-]+\.md\.?$",
    "Ephemeral writes line": r"(?m)^Ephemeral writes: \.quenching/ — the contract is /docs/standards/agents/[a-z-]+\.md$",
    "single gate": r"bash scripts/verify_repo\.sh",
}
STALE = ("stale-doc` is advisory", "This size check measures CLAUDE.md only")
CITED = re.compile(
    r"\]\((?!https?:|#)([^)#\s]+)|`((?:quenching|integrations|docs|scripts)/[^`\s*]+)`|`(/docs/[^`\s*]+)`"
)


def check() -> list[str]:
    errors: list[str] = []
    if not AGENTS_MD.is_file():
        return ["AGENTS.md is missing"]
    agents = AGENTS_MD.read_text(encoding="utf-8")
    if CLAUDE_MD.is_file():
        # A pointer-only file is legacy residue, not the conformant layout; a content-bearing
        # file left on purpose is reported so it does not silently shadow AGENTS.md.
        if not re.search(r"(?m)^@AGENTS\.md\s*$", CLAUDE_MD.read_text(encoding="utf-8")):
            errors.append("CLAUDE.md is legacy and does not import @AGENTS.md; remove it or make it the pointer")
    for name, pattern in REQUIRED_AGENTS.items():
        if not re.search(pattern, agents):
            errors.append(f"AGENTS.md is missing: {name}")
    for text in STALE:
        if text in agents:
            errors.append(f"AGENTS.md carries a stale or proxy statement: {text}")
    for rule in sorted(RULES_DIR.glob("*.md")):
        body = rule.read_text(encoding="utf-8")
        if not body.startswith("---\n") or "paths:" not in body.split("---", 2)[1]:
            errors.append(f".agents/rules/{rule.name} has no `paths:` frontmatter")
    for match in CITED.finditer(agents):
        cited = next(group for group in match.groups() if group)
        target = ROOT / cited.lstrip("/")
        if not target.exists():
            errors.append(f"AGENTS.md cites a path that does not exist: {cited}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="accepted for compatibility")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    errors = check()
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors}, indent=2))
    else:
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        if not errors:
            print("harness ok")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
