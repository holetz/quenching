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
# The short spellings of ABSENT: a path without the bundle root, and the file name alone.
SHORT = "/".join(("workflows", "only-here.md"))
NAME = "only-here.md"
BASE = {
    ABSENT: "# Only here\n",
    CARRIED: "# Communication\n",
    BORN: "# Skills\n",
    f"{PLUGIN}/assets/knowledge/standards/agents/communication.md": "# Communication\n",
    f"{PLUGIN}/assets/templates/automation/skills-standard.md": "# Skills\n",
}
# One prose file beside the assets above, so neither side of the sweep is empty unless a test says so.
PROSE = f"{PLUGIN}/references/base.md"
BASE[PROSE] = "# Base\n"
TREES = ("skills/s/SKILL.md", "references/r.md", "agents/a.md")


class CitationCheckHalf3(unittest.TestCase):
    def run_check(self, text, tree="references/r.md", extra=None, drop=()):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)
            script = repo / PLUGIN / "assets" / "checks" / CHECK.name
            script.parent.mkdir(parents=True)
            shutil.copy2(CHECK, script)
            files = {**BASE, **(extra or {}), f"{PLUGIN}/{tree}": text + "\n"}
            for relative, body in files.items():
                if drop and relative.startswith(drop):
                    continue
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

    def assert_passes(self, text, tree="references/r.md", extra=None):
        result = self.run_check(text, tree, extra)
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

    def test_accepts_a_standard_the_design_brand_pack_installs(self):
        pack = f"{PLUGIN}/assets/design/brand-pack/docs/standards/design/production.md"
        cited = STANDARDS + "design/production.md"
        self.assert_passes(f"[x](/{cited}) `{cited}` `design/production.md`",
                           extra={cited: "# P\n", pack: "# P\n"})

    def test_a_placeholder_a_glob_or_a_directory_is_no_claim(self):
        self.assert_passes(
            f"`{CARRIED}` `{STANDARDS}<area>/x.md` `{STANDARDS}git/**.md` `{STANDARDS}git/`")

    def test_refuses_a_path_cited_without_the_bundle_root(self):
        for cited in (SHORT, "standards/" + SHORT, "/standards/" + SHORT):
            for tree in TREES + ("assets/bin/m.py",):
                with self.subTest(tree=tree, cited=cited):
                    self.assert_refused(f"see `{cited}` §A", cited, tree)

    def test_refuses_a_standard_cited_by_its_file_name(self):
        for tree in TREES + ("assets/bin/m.py",):
            with self.subTest(tree=tree):
                self.assert_refused(f"see `{NAME}` §A", NAME, tree)

    def test_refuses_a_path_in_every_installed_file_under_assets(self):
        for tree in ("assets/bin/m.py", "assets/specs/schema.json", "assets/templates/t.md",
                     "assets/hooks/h.sh"):
            with self.subTest(tree=tree):
                self.assert_refused(f"# see {ABSENT}", ABSENT, tree)
        self.assert_refused(f"[x](/{ABSENT})", ABSENT, "assets/templates/t.md")

    def test_a_template_may_link_what_is_born_with_it(self):
        self.assert_passes(f"[x](/{BORN}) [y](/{CARRIED})", "assets/templates/t.md")

    def test_what_is_not_installed_under_assets_is_not_read(self):
        for tree in ("assets/checks/c.sh", "assets/evals/e.md", "assets/README.md",
                     "assets/templates/README.md"):
            with self.subTest(tree=tree):
                self.assert_passes(f"`{CARRIED}`", extra={f"{PLUGIN}/{tree}": f"see {ABSENT}\n"})

    def test_a_short_form_beside_the_citing_file_is_that_file(self):
        for extra, tree in (
                ({f"{PLUGIN}/references/{SHORT}": "# R\n"}, "references/r.md"),
                ({f"{PLUGIN}/references/{SHORT}": "# R\n"}, "skills/s/SKILL.md"),
                ({f"{PLUGIN}/{SHORT}": "# R\n"}, "agents/a.md"),
                ({f"{PLUGIN}/assets/bin/{NAME}": "# R\n"}, "assets/bin/m.py")):
            with self.subTest(tree=tree):
                cited = NAME if tree == "assets/bin/m.py" else SHORT
                self.assert_passes(f"`{CARRIED}` `{cited}`", tree, extra)

    def test_a_name_another_shipped_file_carries_is_not_only_a_standard(self):
        self.assert_passes(f"`{CARRIED}` `{NAME}`", extra={f"{PLUGIN}/references/sub/{NAME}": "# R\n"})

    def test_a_short_form_a_target_can_have_passes(self):
        self.assert_passes("`agents/communication.md` `standards/automation/skills.md` "
                           "`communication.md` `skills.md`")

    def test_a_short_form_that_names_no_standard_is_no_claim(self):
        self.assert_passes(f"`{CARRIED}` `pkg/notes.md` `notes.md` `<area>/{NAME}`")

    def assert_inconclusive(self, reason, text, tree="references/r.md", extra=None, drop=()):
        result = self.run_check(text, tree, extra, drop)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(reason, result.stdout)

    def test_no_tracked_standard_is_inconclusive(self):
        self.assert_inconclusive("no standard is tracked", f"`{CARRIED}`", drop=("docs/",))

    def test_no_prose_swept_is_inconclusive(self):
        self.assert_inconclusive("no prose file was swept", f"`{CARRIED}`", "assets/bin/m.py",
                                 drop=(PROSE,))

    def test_no_installed_asset_swept_is_inconclusive(self):
        self.assert_inconclusive(
            "no file under assets/ was swept", f"`{SHORT}`",
            extra={f"{PLUGIN}/references/{SHORT}": "# R\n"},
            drop=(f"{PLUGIN}/assets/knowledge/", f"{PLUGIN}/assets/templates/"))

    def test_no_citation_at_all_is_inconclusive(self):
        self.assertEqual(self.run_check("nothing cited").returncode, 2)


if __name__ == "__main__":
    unittest.main()
