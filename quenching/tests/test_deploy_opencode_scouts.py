"""The OpenCode map of `quenching-spec-scout`, read from the generated file (spec 3161)."""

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


if __name__ == "__main__":
    unittest.main()
