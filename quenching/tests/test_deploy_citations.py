"""The deploy renders a tool citation as the CLI line when the target's mount hides its pillar."""
import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import citations

CORE = frozenset({"specs", "git", "components"})
CQ = ".agents/quenching/bin/cq"


class RewriteTest(unittest.TestCase):
    def test_config_show_effective(self):
        self.assertEqual(citations.rewrite('`config_read(verb="show", effective=true)`', CORE),
                         f"`{CQ} config show --effective`")

    def test_proof_readme_write_with_root(self):
        self.assertEqual(
            citations.rewrite('proof_write(verb="readme", write=true, root="<worktree>")', CORE),
            f"{CQ} --root <worktree> proof readme --write")

    def test_ops_registry_check_with_variable_root(self):
        self.assertEqual(
            citations.rewrite('ops_write(verb="registry", check=true, root="$TARGET_ROOT")', CORE),
            f'{CQ} --root "$TARGET_ROOT" ops registry --check')

    def test_design_genre_new_positional_and_ellipsis(self):
        self.assertEqual(citations.rewrite('design_write(verb="genre_new", slug=<slug>, …)', CORE),
                         f"{CQ} design genre new <slug> …")

    def test_false_flag_is_omitted(self):
        self.assertEqual(citations.rewrite('config_read(verb="show", effective=false)', CORE),
                         f"{CQ} config show")

    def test_multiline_call_in_a_fence(self):
        text = 'a\n```text\nproof_write(verb="readme",\n   write=true)   # why\n```\n'
        self.assertEqual(citations.rewrite(text, CORE),
                         f"a\n```text\n{CQ} proof readme --write   # why\n```\n")

    def test_pillar_inside_the_mount_is_untouched(self):
        text = 'git_read(verb="state")\nspecs_read(verb="status", spec=<id>)'
        self.assertEqual(citations.rewrite(text, CORE), text)

    def test_no_mount_is_the_identical_text(self):
        text = 'config_read(verb="show", effective=true)'
        self.assertIs(citations.rewrite(text, None), text)
        self.assertEqual(citations.unrewritable(text, None), [])

    def test_a_cli_marker_keeps_the_span_as_written(self):
        example = '`knowledge_write(verb="project")` is `cq knowledge project`'
        for text in (example + " <!-- cli: fallback -->\n",
                     "<!-- cli: fallback -->\n" + example + ",\nstill the paragraph.\n",
                     "```text\nconfig_read(verb=\"show\")   # cli: fallback\n```\n"):
            with self.subTest(text=text):
                self.assertEqual(citations.rewrite(text, CORE), text)
                self.assertEqual(citations.unrewritable(text, CORE), [])
        after = "<!-- cli: fallback -->\n" + example + "\n\n" + example + "\n"
        self.assertEqual(citations.rewrite(after, CORE),
                         "<!-- cli: fallback -->\n" + example + "\n\n"
                         f"`{CQ} knowledge project` is `cq knowledge project`\n")

    def test_idempotent(self):
        once = citations.rewrite('config_read(verb="show", effective=true)', CORE)
        self.assertEqual(citations.rewrite(once, CORE), once)


class UnrewritableTest(unittest.TestCase):
    def test_argument_without_a_flag(self):
        text = "x\nconfig_read(verb=\"show\", bogus=1)"
        self.assertEqual(citations.rewrite(text, CORE), text)
        (line, head, why), = citations.unrewritable(text, CORE)
        self.assertEqual((line, head), (2, "config_read"))
        self.assertIn("bogus", why)

    def test_help_unknown_verb_and_unclosed_call(self):
        for text in ('config_read(verb="help")', 'config_read(verb="nope")',
                     'config_read(verb="show"'):
            with self.subTest(text=text):
                self.assertEqual(citations.rewrite(text, CORE), text)
                self.assertEqual(len(citations.unrewritable(text, CORE)), 1)

    def test_every_current_source_citation_has_a_rewrite(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        bad = []
        for sub in ("skills", "references", "agents"):
            for path in (root / sub).rglob("*.md"):
                bad += [(str(path), *item) for item in
                        citations.unrewritable(path.read_text(encoding="utf-8"), CORE)]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
