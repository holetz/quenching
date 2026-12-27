"""Half 3 of `citation-check.sh` over throwaway repositories: what shipped text may cite."""

import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _paths  # noqa: E402,F401
from _tools import bash  # noqa: E402

CHECK = pathlib.Path(__file__).resolve().parents[1] / "assets" / "checks" / "citation-check.sh"
# Joined so half 2 never reads a fixture path as a citation of this file.
PLUGIN = "quenching"
STANDARDS = "/".join(("docs", "standards", ""))
CARRIED = STANDARDS + "agents/communication.md"
BORN = STANDARDS + "automation/skills.md"
ABSENT = STANDARDS + "workflows/only-here.md"
BASE = {
    f"{PLUGIN}/assets/knowledge/standards/agents/communication.md": "# Communication\n",
    f"{PLUGIN}/assets/templates/automation/skills-standard.md": "# Skills\n",
}
TREES = ("skills/s/SKILL.md", "references/r.md", "agents/a.md")


class CitationCheckHalf3(unittest.TestCase):
    def run_check(self, text, tree="references/r.md"):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)
            script = repo / PLUGIN / "assets" / "checks" / CHECK.name
            script.parent.mkdir(parents=True)
            shutil.copy2(CHECK, script)
            for relative, body in {**BASE, f"{PLUGIN}/{tree}": text + "\n"}.items():
                path = repo / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body, encoding="utf-8")
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            return subprocess.run(
                [bash(), str(script), "--half", "3"], cwd=repo, text=True,
                capture_output=True, encoding="utf-8",
            )

    def assert_refused(self, text, cited, tree="references/r.md"):
        result = self.run_check(text, tree)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"{PLUGIN}/{tree}:1: {cited}", result.stdout)

    def assert_passes(self, text):
        result = self.run_check(text)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_refuses_each_spelling_in_each_shipped_tree(self):
        forms = {
            "rooted link": (f"[x](/{ABSENT})", f"/{ABSENT}"),
            "relative link with a fragment": (f"[x](../../{ABSENT}#a)", f"../../{ABSENT}"),
            "bare inline code": (f"see `{ABSENT}` §A", ABSENT),
            "bare rooted": (f"see `/{ABSENT}`", ABSENT),
            "bare plain text": (f"see {ABSENT}.", ABSENT),
        }
        for tree in TREES:
            for name, (text, cited) in forms.items():
                with self.subTest(tree=tree, form=name):
                    self.assert_refused(text, cited, tree)

    def test_link_to_a_template_born_standard_is_refused(self):
        self.assert_refused(f"[x](/{BORN})", f"/{BORN}")

    def test_accepts_what_a_target_can_have(self):
        self.assert_passes(f"[x](/{CARRIED}) `{CARRIED}` `{BORN}`")

    def test_a_placeholder_a_glob_or_a_directory_is_no_claim(self):
        self.assert_passes(
            f"`{CARRIED}` `{STANDARDS}<area>/x.md` `{STANDARDS}git/**.md` `{STANDARDS}git/`")

    def test_no_citation_at_all_is_inconclusive(self):
        self.assertEqual(self.run_check("nothing cited").returncode, 2)


if __name__ == "__main__":
    unittest.main()
