"""Each changelog fragment says how its gain reaches a target repository, in one `Targets:` line.

The rule is this repository's own, stated in `docs/standards/ci-cd/versioning-release.md`. The
fragments that were in `develop` when it landed are named in a closed list and never read.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
EXEMPT = Path(__file__).resolve().parent / "changelog_targets_exempt.txt"

CANDIDATE = re.compile(r"^[\s>*+-]*targets:", re.IGNORECASE)
LINE = re.compile(r"Targets: (?:deploy"
                  r"|align (?P<front>[a-z][a-z0-9-]*): (?P<check>[a-z0-9_.-]+)"
                  r"|upgrade action (?P<action>[0-9]+-[a-z0-9-]+)"
                  r"|none — \S.*)")


def _names(folder: Path, token: str) -> bool:
    whole = re.compile(rf"(?<![\w.-]){re.escape(token)}(?![\w-]|\.\w)")
    return any(whole.search(path.read_text(encoding="utf-8", errors="replace"))
               for path in folder.rglob("*")
               if path.is_file() and "__pycache__" not in path.parts)


def problem(text: str, root: Path) -> str | None:
    """Why `text` breaks the rule against the tree at `root`, or None."""
    lines = [line.rstrip() for line in text.splitlines() if CANDIDATE.match(line)]
    if len(lines) != 1:
        return f"expected one `Targets:` line, found {len(lines)}"
    found = LINE.fullmatch(lines[0])
    if not found:
        return f"not one of the four forms: {lines[0]!r}"
    front, check, action = found.group("front", "check", "action")
    if front:
        prose = root / "quenching/references" / f"{front}-align"
        if not prose.is_dir():
            return f"no align front {front!r}"
        if not (_names(prose, check) or _names(root / "quenching/assets/bin/quenching", check)):
            return f"the align front {front!r} has no check {check!r}"
    if action and not (root / "quenching/assets" / "upgrades" / f"{action}.json").is_file():
        return f"no upgrade action {action!r}"
    return None


class Grammar(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for path, text in (("quenching/references/ops-align/bands.md", "reads `op-check`.\n"),
                           ("quenching/assets/bin/quenching/ops/doctor.py", 'CODE = "op-code"\n'),
                           (Path("quenching/assets", "upgrades", "12-move.json"), "{}\n")):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")

    def judge(self, *lines: str) -> str | None:
        return problem("\n".join(("- A change.", *lines)) + "\n", self.root)

    def test_the_four_forms_are_accepted(self):
        for line in ("Targets: deploy", "Targets: align ops: op-check", "Targets: align ops: op-code",
                     "Targets: upgrade action 12-move", "Targets: none — tests only", "Targets: deploy  "):
            with self.subTest(line=line):
                self.assertIsNone(self.judge(line))

    def test_no_line_and_two_lines_are_refused(self):
        self.assertIn("found 0", self.judge())
        self.assertIn("found 2", self.judge("Targets: deploy", "- targets: deploy"))

    def test_a_line_outside_the_grammar_is_refused(self):
        for line in ("- Targets: deploy", "targets: deploy", "Targets: none", "Targets: none — ",
                     "Targets: none - tests only", "Targets: deploy, align ops: op-check",
                     "Targets: align ops", "Targets: upgrade action move", "  Targets: deploy",
                     "**Targets:** deploy"):
            with self.subTest(line=line):
                self.assertIsNotNone(self.judge(line))

    def test_a_check_or_an_action_the_tree_lacks_is_refused(self):
        self.assertIn("no align front", self.judge("Targets: align git: op-check"))
        self.assertIn("has no check", self.judge("Targets: align ops: op"))
        self.assertIn("no upgrade action", self.judge("Targets: upgrade action 13-gone"))


class Fragments(unittest.TestCase):
    def test_every_fragment_outside_the_closed_list_states_its_targets(self):
        exempt = set(EXEMPT.read_text(encoding="utf-8").split())
        broken = {path.name: why for path in sorted((ROOT / "changelog.d").glob("*.md"))
                  if path.name not in exempt
                  and (why := problem(path.read_text(encoding="utf-8"), ROOT))}
        self.assertEqual({}, broken, "docs/standards/ci-cd/versioning-release.md "
                                     "§This repository writes one fragment per spec")

    def test_the_closed_list_names_only_fragments_that_exist(self):
        for name in EXEMPT.read_text(encoding="utf-8").split():
            self.assertTrue((ROOT / "changelog.d" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
