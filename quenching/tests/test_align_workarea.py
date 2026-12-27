"""The knowledge align offers the shared work area to a target that declares none, as a choice of its
own. That a session asks it apart is a behavior; this test holds the text and the three edits to what
the product reads."""

import json
import pathlib
import re
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import
from _surface import heading_titles
from quenching.common.config import load_config, namespace
from quenching.common.workarea import declared
from quenching.components.harness import workarea_findings
from quenching.config import main as config_main

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALIGN = ROOT / "references" / "knowledge-align" / "align.md"


def _section(text, prefix):
    """The body under the `### <prefix>` heading, up to the next `###` heading."""
    start = text.index(f"\n### {prefix}")
    end = text.find("\n### ", start + 1)
    return text[start:end if end != -1 else len(text)]


class WorkAreaOffer(unittest.TestCase):
    def setUp(self):
        self.align = ALIGN.read_text(encoding="utf-8")
        self.step = _section(self.align, "5b.")
        self.flat = " ".join(self.step.split())

    def test_it_is_offered_once_and_only_without_the_key(self):
        self.assertIn("Ask **once**, and only when `.agents/quenching.json` declares no "
                      "`shared.workArea`", self.flat)
        self.assertIn("**Declining is a complete answer**", self.flat)
        titles = [title.split(" ", 1)[0] for title in heading_titles(self.align)]
        self.assertEqual(titles.index("5b."), titles.index("5.") + 1)

    def test_the_batch_ok_never_covers_it(self):
        self.assertIn("The batch OK of step 3 never covers it", self.flat)
        self.assertIn("a cycle authorization does not answer it", self.flat)
        self.assertIn("silence is a no", self.flat)
        self.assertIn("no batch OK, cycle authorization or silence declares it",
                      _section(self.align, "9."))
        for step in ("2.", "3.", "4."):
            with self.subTest(step=step):
                self.assertNotIn("workArea", _section(self.align, step))
                self.assertNotIn("work area", _section(self.align, step))

    def test_it_moves_nothing_and_says_so(self):
        self.assertIn("it moves, renames and removes nothing", self.flat)
        self.assertIn("`.quenching/` is not a value for the key", self.flat)

    def test_a_refusal_is_remembered_and_the_second_run_offers_nothing(self):
        """The offer is prose, so the run is its stated condition read over a real repository: the
        key `config check` answers about, and the code in `shared.align.declined`."""
        code = "docs-work-area"
        skill = " ".join((ROOT / "skills" / "quenching-align" / "SKILL.md").read_text(
            encoding="utf-8").split())
        self.assertIn(f"`{code}`, no `shared.workArea`", skill)
        self.assertIn(f"add `{code}`", self.flat)
        self.assertIn("`shared.align.declined` that holds `docs-work-area`", self.flat)
        self.assertIn("unattended: one report line each, nothing asked or recorded", skill)
        self.assertIn("asks nothing and records nothing", self.flat)
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve()
            (repo / ".agents").mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            path = repo / ".agents" / "quenching.json"
            path.write_text(json.dumps({"shared": {"align": {"declined": ["flow-changelog-shared"]}}}),
                            encoding="utf-8")

            def declined():
                return namespace(load_config(str(repo)), "shared")["align"]["declined"]

            def pending():
                absent = config_main(["--root", str(repo), "check", "shared.workArea"]) == 1
                return absent and code not in declined()

            self.assertTrue(pending())
            self.assertEqual(config_main(["--root", str(repo), "set", "shared.align.declined",
                                          json.dumps([*declined(), code]), "--layer", "project"]), 0)
            self.assertFalse(pending())
            self.assertEqual(declined(), ["flow-changelog-shared", code])

    def test_the_three_edits_are_what_the_product_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve() / "repo"
            (repo / ".agents").mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / ".agents" / "quenching.json").write_text(json.dumps({"shared": {}}),
                                                             encoding="utf-8")
            command = re.search(r"`cq config (set [^`]+)`", self.step).group(1)
            self.assertEqual(config_main(["--root", str(repo), *command.split()]), 0)
            self.assertEqual(declared(namespace(load_config(str(repo)), "shared")), ".tmp")
            line = re.search(r"^ +(Ephemeral writes: .+)$", self.step, re.M).group(1)
            (repo / "AGENTS.md").write_text(f"# AGENTS\n\n{line}\n", encoding="utf-8")
            self.assertEqual(workarea_findings(str(repo)), [])
            rule = re.search(r"the ignore rule `([^`]+)`", self.step).group(1)
            (repo / ".gitignore").write_text(rule + "\n", encoding="utf-8")
            (repo / ".tmp").symlink_to(repo.parent, target_is_directory=True)
            done = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", ".tmp"])
            self.assertEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
