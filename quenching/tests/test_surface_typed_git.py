"""No shipped text tells an agent to type `git push` or `git branch -d`/`-D` (spec 2872): the guard
asks before them, or denies them where no one can answer. A mention that is not an instruction is
listed here with its file; a new one fails until it moves to a `cq` verb or is listed."""

import _paths  # noqa: F401
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SURFACE = ("quenching/skills", "quenching/references", "quenching/agents", ".agents/skills/release")
TYPED = re.compile(r"(?<![-\w/])(?<!cq )git(?:\s+-C\s+\S+)?\s+(?:push\b|branch\s+(?:-[A-Za-z]*[dD]\b|--delete\b))[^`\n]*")
# (file name, what the text after the match starts with): a prohibition, or what a `cq` verb runs.
MENTIONS = {
    "cleanup.md": ("git branch -d <branch>", "git push <remote> --delete <branch>", "git branch -D",
                   "git push --force"),
    "spec-runner.md": ("git push --force",),
    "spec-verifier.md": (),
    "conclude.md": ("git branch -d",),
    "step-8-archive.md": ("git branch -d",),
    "abandoned.md": ("git branch -d",),
}


def texts():
    for base in SURFACE:
        yield from sorted((ROOT / base).rglob("*.md"))


class TypedGit(unittest.TestCase):
    def test_every_mention_is_a_listed_one(self):
        seen, found = 0, []
        for path in texts():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for match in TYPED.finditer(line):
                    seen += 1
                    listed = MENTIONS.get(path.name, ())
                    if not any(match.group().startswith(text) for text in listed):
                        found.append(f"{path.relative_to(ROOT)}:{number}: {match.group()}")
        self.assertEqual([], found)
        self.assertTrue(seen, "the walk matched nothing: the pattern or the folders moved")

    def test_no_shell_block_runs_one(self):
        found = []
        for path in texts():
            inside = False
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("```"):
                    inside = not inside
                elif inside and TYPED.search(line):
                    found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        self.assertEqual([], found)

    def test_no_grant_allows_a_typed_one(self):
        for path in texts():
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"Bash\(git (push|branch -[dD])", str(path.relative_to(ROOT)))


if __name__ == "__main__":
    unittest.main()
