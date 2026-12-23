"""`build_tree` renders hidden-pillar tool citations as CLI lines under a named mount only."""
import pathlib
import re
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.components.mcp_citations import exempt_lines
from quenching.deploy import tree as deploy_tree

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HIDDEN = re.compile(r"\b(?:config|knowledge|ops|proof|delivery|toolchain|design|security|opensource)"
                    r"_(?:read|write|external)\(")


class CitationTreeTest(unittest.TestCase):
    def build(self, mcp):
        with tempfile.TemporaryDirectory() as tmp:
            return deploy_tree.build_tree(PLUGIN_ROOT, pathlib.Path(tmp), ["quenching-specs"],
                                          ["claude"], mcp=mcp)["tree"]

    def hits(self, built):
        """Bodies citing a hidden pillar outside the lines a `cli:` marker keeps as written."""
        out = set()
        for rel, (data, _) in built.items():
            if rel.endswith(".md"):
                lines = data.decode("utf-8").splitlines()
                skip = exempt_lines(lines)
                if any(HIDDEN.search(line) for i, line in enumerate(lines) if i not in skip):
                    out.add(rel)
        return out

    def test_core_mount_leaves_no_hidden_tool_citation_and_all_keeps_the_source(self):
        everything = self.build({"mount": "all", "command": ["python3"]})
        self.assertTrue(self.hits(everything), "the source must cite a hidden pillar for this test")
        core = self.build({"mount": "core", "command": ["python3"]})
        self.assertEqual(self.hits(core), set())
        orchestrate = core[".agents/skills/quenching-specs/references/orchestrate.md"][0].decode()
        self.assertIn(".agents/quenching/bin/cq config show --effective", orchestrate)
        resolution = core[".agents/quenching/references/align/tool-resolution.md"][0].decode()
        self.assertIn('`knowledge_write(verb="project")` is `cq knowledge project`', resolution)

    def test_all_and_absent_mount_are_byte_for_byte_the_same_text(self):
        everything = self.build({"mount": "all", "command": ["python3"]})
        absent = self.build(None)
        docs = {rel for rel in absent if rel.endswith(".md") and rel.startswith(".agents/")}
        self.assertTrue(docs)
        for rel in docs:
            self.assertEqual(everything[rel][0], absent[rel][0], rel)

    def test_rewrite_changes_only_the_citations(self):
        everything = self.build({"mount": "all", "command": ["python3"]})
        core = self.build({"mount": "core", "command": ["python3"]})
        changed = {rel for rel in everything
                   if rel.endswith(".md") and not rel.startswith(".claude/agents/")  # grants differ by mount
                   and everything[rel][0] != core[rel][0]}
        self.assertEqual(changed, {rel for rel in self.hits(everything)
                                   if not rel.startswith(".claude/agents/")})


if __name__ == "__main__":
    unittest.main()
