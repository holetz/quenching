"""No shipped text sends anyone to a `cq specs migrate` that only refuses, or cites a code nothing emits."""
import pathlib
import re
import unittest

import _paths  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parents[1]
BARE = re.compile(r"cq specs migrate(?! --to\b)")

CODE = r"[a-z]+(?:-[a-z0-9]+)+"
DECLARED = re.compile(rf'(?:"code":\s*|(?:_finding|_refusal)\(\s*)"({CODE})"')
COMPOSED = re.compile(r'finding_code\("([a-z]+)",\s*"([a-z0-9-]+)"')
# Cited, shaped like a code, and emitted nowhere.
NOT_EMITTED = {
    "git-commit",                # a command name in the naming examples, not a finding
}


def shipped():
    for path in ROOT.rglob("*"):
        parts = path.relative_to(ROOT).parts
        if path.is_file() and path.suffix in (".md", ".py", ".json") and parts[0] != "tests" \
                and not any(part.startswith(".") or part == "__pycache__" for part in parts):
            yield path


def unknown_codes():
    """`file:line: code` of each finding code the shipped prose cites and no asset carries."""
    assets = "\n".join(path.read_text(encoding="utf-8", errors="ignore")
                       for path in (ROOT / "assets").rglob("*")
                       if path.is_file() and path.suffix != ".md" and "__pycache__" not in path.parts)
    composed = {f"{prefix}-{name}" for prefix, name in COMPOSED.findall(assets)}
    # `flows` has no module: its codes are the first cells of the table in its `align.md`
    table = (ROOT / "references/flows-align/align.md").read_text(encoding="utf-8")
    flows = set(re.findall(r"^\| `(flow-[a-z0-9-]+)` \|", table, re.MULTILINE))
    known = set(re.findall(CODE, assets)) | composed | flows | NOT_EMITTED
    prefixes = {code.split("-")[0] for code in [*DECLARED.findall(assets), *composed]}
    for folder in ("skills", "references", "agents"):
        for path in sorted((ROOT / folder).rglob("*.md")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for code in re.findall(rf"`({CODE})`", line):
                    if code.split("-")[0] in prefixes and code not in known:
                        yield f"{path.relative_to(ROOT.parent).as_posix()}:{number}: {code}"


class SpecsMigrateCitations(unittest.TestCase):
    def test_every_citation_names_a_destination(self):
        standards = (ROOT.parent / "docs/standards").rglob("*.md")
        bare = [str(path.relative_to(ROOT.parent)) for path in [*shipped(), *standards]
                if BARE.search(" ".join(path.read_text(encoding="utf-8").split()))]
        self.assertEqual([], bare)

    def test_no_text_names_the_retired_backlog_folder(self):
        named = [str(path.relative_to(ROOT)) for path in shipped()
                 if "specs/backlog" in path.read_text(encoding="utf-8")]
        self.assertEqual([], named)

    def test_a_stray_folder_is_sent_to_a_capture(self):
        text = (ROOT / "assets/bin/quenching/specs/commands/validate.py").read_text(encoding="utf-8")
        self.assertIn('remedy="v1 folder? use `/quenching-specs create`"', text)

    def test_every_cited_finding_code_exists(self):
        self.assertEqual([], list(unknown_codes()), "no asset emits these codes")


if __name__ == "__main__":
    unittest.main()
