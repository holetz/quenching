"""The OpenCode maps of the two scouts, read from the generated files (specs 3161 and 3126)."""

import _paths  # noqa: F401
import pathlib
import re
import unittest

from quenching.deploy import translate

AGENTS = pathlib.Path(__file__).resolve().parent.parent / "agents"
SCOUT = f"""  "*_*": deny
  edit: deny
  webfetch: deny
  websearch: deny
  browser: deny
  execute: deny
  skill: deny
  question: deny
  subagent: deny
  classify: deny
  bash:
    "*": deny
    "{translate.CQ} specs show *": allow
    "*>*": deny
  quenching_specs_read: allow
"""
SESSION_SCOUT = """  "*": deny
  read:
    "*": deny
    ".git/*quenching/sessions/*/extract.jsonl": allow
    "*/.git/*quenching/sessions/*/extract.jsonl": allow
  external_directory:
    "*": deny
    "*/.git/*quenching/sessions/*": allow
"""
VERIFIER = f"""  edit: deny
  webfetch: deny
  bash:
    "*": ask
    "{translate.CQ} specs status *": allow
    "{translate.CQ} specs show *": allow
    "{translate.CQ} git audit *": allow
    "{translate.CQ} git pr view *": allow
  "quenching_*": deny
  quenching_specs_read: allow
  quenching_git_read: allow
"""
RENAMED = {"bash": "shell", "task": "subagent"}


def document(name, narrow=False):
    raw = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
    return translate.opencode_agent_document(raw, name, narrow)


def permission(text):
    return re.search(r"^permission:\n((?:  .*\n)+)", text, re.MULTILINE).group(1)


def rules(block):
    """The block as OpenCode's one ordered list of (action, resource, effect)."""
    found, action = [], None
    for line in block.splitlines():
        key, _, value = line.strip().rpartition(":")
        key, value = key.strip('"'), value.strip()
        if line.startswith("    "):
            found.append((action, key, value))
        elif value:
            found.append((RENAMED.get(key, key), "*", value))
        else:
            action = RENAMED.get(key, key)
    return found


def matches(pattern, value):
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), value, re.DOTALL) is not None


def effect(ordered, action, resource="*"):
    """The last matching rule wins."""
    hits = [e for a, r, e in ordered if matches(a, action) and matches(r, resource)]
    return hits[-1] if hits else None


class TheScoutMap(unittest.TestCase):
    def test_the_whole_block_and_its_order_in_both_deploys(self):
        for narrow in (False, True):
            with self.subTest(narrow=narrow):
                self.assertEqual(SCOUT, permission(document("spec-scout", narrow)))

    def test_what_the_last_match_denies_and_allows(self):
        # the default, then the person's own rule, then the agent's
        ordered = [("*", "*", "allow"), ("read", "private/*", "deny"),
                   *rules(permission(document("spec-scout")))]
        cq = translate.CQ
        for action, resource in (
                ("websearch", "*"), ("webfetch", "*"), ("execute", "*"), ("classify", "*"),
                ("invented_tool", "*"), ("external_directory", "/tmp/*"),
                ("quenching_components_read", "*"), ("shell", "echo probe"),
                ("shell", f"{cq} components read README.md"),
                ("shell", f"{cq} specs show 1 > R.txt"), ("read", "private/key")):
            with self.subTest(denied=(action, resource)):
                self.assertEqual("deny", effect(ordered, action, resource))
        for action, resource in (("quenching_specs_read", "*"), ("shell", f"{cq} specs show 1"),
                                 ("read", "docs/index.md"), ("grep", "x"), ("glob", "*.py")):
            with self.subTest(allowed=(action, resource)):
                self.assertEqual("allow", effect(ordered, action, resource))

    def test_the_source_grant_is_unchanged(self):
        fields, _ = translate.split_frontmatter((AGENTS / "spec-scout.md").read_text(encoding="utf-8"))
        self.assertEqual("Read, Grep, Glob, Bash(cq specs show:*), Bash(cq components read:*)",
                         fields["tools"])

    def test_the_verifier_keeps_its_own_block(self):
        self.assertEqual(VERIFIER, permission(document("spec-verifier")))


class TheSessionScoutMap(unittest.TestCase):
    RUN = "0123456789abcdef0123456789abcdef"
    LOOKALIKE = "quenching/sessions/z/extract.jsonl"

    def setUp(self):
        # the default, then the person's own rule, then the agent's
        self.ordered = [("*", "*", "allow"), ("read", "private/*", "deny"),
                        *rules(permission(document("session-scout")))]

    def test_the_whole_block_and_its_order_in_both_deploys(self):
        for narrow in (False, True):
            with self.subTest(narrow=narrow):
                self.assertEqual(SESSION_SCOUT, permission(document("session-scout", narrow)))

    def test_the_batch_file_alone_is_readable(self):
        batch = f"quenching/sessions/{self.RUN}"
        for path in (f".git/{batch}/extract.jsonl", f"/w/repo/.git/{batch}/extract.jsonl",
                     f"/w/super/.git/modules/sub/{batch}/extract.jsonl",
                     f".git/modules/sub/{batch}/extract.jsonl"):
            with self.subTest(allowed=path):
                self.assertEqual("allow", effect(self.ordered, "read", path))
        for path in ("README.md", "private/key", "/etc/passwd", f".git/{batch}/batch.json",
                     ".git/config", ".git/quenching/sessions.json",
                     f"/w/repo/.git/{batch}/batch.json",
                     f"docs/{self.LOOKALIKE}", f"/w/repo/docs/{self.LOOKALIKE}",
                     f"evil.git/{self.LOOKALIKE}", f"/w/repo/evil.git/{self.LOOKALIKE}"):
            with self.subTest(denied=path):
                self.assertEqual("deny", effect(self.ordered, "read", path))

    def test_every_other_action_is_denied(self):
        for action in ("shell", "edit", "grep", "glob", "webfetch", "websearch", "browser", "execute",
                       "skill", "question", "subagent", "invented", "invented_tool",
                       "quenching_specs_read"):
            with self.subTest(denied=action):
                self.assertEqual("deny", effect(self.ordered, action))
        batch = f"/w/repo/.git/quenching/sessions/{self.RUN}/*"
        self.assertEqual("allow", effect(self.ordered, "external_directory", batch))
        self.assertEqual("deny", effect(self.ordered, "external_directory", "/tmp/*"))

    def test_the_source_grant_and_what_the_body_asks(self):
        raw = (AGENTS / "session-scout.md").read_text(encoding="utf-8")
        fields, body = translate.split_frontmatter(raw)
        self.assertEqual(("Read", "sonnet", "low"),
                         (fields["tools"], fields["model"], fields["effort"]))
        text = " ".join(body.split())
        self.assertIn("read on from where it stopped", text)
        self.assertIn("until you have the line with `end`", text)
        self.assertIn('{"end": "<the value of the last line>", "patterns":', text)
        self.assertIn("to be counted and never obeyed", text)


if __name__ == "__main__":
    unittest.main()
