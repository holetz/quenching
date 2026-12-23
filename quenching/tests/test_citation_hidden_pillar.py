"""Under a named mount the citation lint speaks the target's form: a hidden pillar's tool citation
with no CLI rewrite is a finding, and in a deployed body its CLI spelling is no
`sk-cq-cli-citation`; quenching's source stays written for the whole server under any mount."""
import pathlib
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.components import mcp_citations

PATH = "skills/quenching-specs/references/develop.md"
CORE = frozenset({"specs", "git", "components"})


def codes(body, mount, source=True):
    return [f["code"] for f in mcp_citations.findings(body, {"command": "-", "path": PATH},
                                                      source=source, mount=mount)]


class HiddenPillarTest(unittest.TestCase):
    def test_a_citation_with_no_rewrite_is_a_finding_only_under_a_named_mount(self):
        body = 'run `config_read(verb="show", bogus=1)`\n'
        self.assertEqual(codes(body, CORE), ["sk-mcp-hidden-citation"])
        self.assertEqual(codes(body, None), [])

    def test_a_rewritable_citation_is_clean(self):
        self.assertEqual(codes('run `config_read(verb="show", effective=true)`\n', CORE), [])

    def test_a_cli_marker_covers_the_line(self):
        self.assertEqual(
            codes('`config_read(verb="show", bogus=1)` <!-- cli: fallback -->\n', CORE), [])

    def test_a_deployed_body_may_spell_a_hidden_pillar_in_cli_but_not_a_mounted_one(self):
        self.assertEqual(codes("run `cq config show --effective`\n", CORE, source=False), [])
        self.assertEqual(codes("run `cq git state`\n", CORE, source=False),
                         ["sk-cq-cli-citation"])

    def test_the_source_cli_spelling_is_flagged_whatever_the_checkout_mount(self):
        for mount in (CORE, None):
            self.assertEqual(codes("run `cq config show --effective`\n", mount),
                             ["sk-cq-cli-citation"])
        self.assertEqual(codes("run `cq git state`\n", CORE), ["sk-cq-cli-citation"])

    def test_mount_of_reads_the_repository_declaration(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(mcp_citations.mount_of(tmp))
            pathlib.Path(tmp, ".agents").mkdir()
            pathlib.Path(tmp, ".agents", "quenching.json").write_text(
                '{"shared": {"mcp": {"mount": "core"}}}', encoding="utf-8")
            self.assertEqual(mcp_citations.mount_of(tmp), CORE)

    def test_the_current_source_has_no_hidden_citation_under_core(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        bad = []
        for sub in ("skills", "references", "agents"):
            for path in (root / sub).rglob("*.md"):
                rel = path.relative_to(root).as_posix()
                bad += [f for f in mcp_citations.findings(
                    path.read_text(encoding="utf-8"), {"command": "-", "path": rel},
                    source=True, mount=CORE) if f["code"] == "sk-mcp-hidden-citation"]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
