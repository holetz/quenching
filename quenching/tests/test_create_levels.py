"""The create flow reads the level and offers a parent (spec 3144).

What the file keeps is the machinery: the parent read run as written over a sample listing, the
declared-epic argument and the router's pt-BR eval case.
"""
import json
import pathlib
import re
import shlex
import subprocess
import sys
import unittest

import _paths  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parent.parent
STEPS = ROOT / "skills/quenching-specs/references/specs-create"


def text(path):
    return path.read_text(encoding="utf-8")


class Levels(unittest.TestCase):
    def test_the_parent_read_keeps_only_open_epics_and_features(self):
        line = re.search(r"^\.agents/quenching/bin/cq specs list --json \| (.+?)  # cli: \w+$",
                         text(STEPS / "step-6-screen.md"), re.M).group(1)
        rows = [{"id": i, "title": f"t{i}", "level": level, "records": records}
                for i, (level, records) in enumerate((
                    ("story", []), ("epic", ["spec:epic"]), ("feature", []), ("release", []),
                    (None, ["spec:feature"]), (None, [])))]
        out = subprocess.run([sys.executable, *shlex.split(line)[1:]], input=json.dumps({"specs": rows}),
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual([row.split()[0] for row in out.splitlines()], ["1", "2", "4"])

    def test_the_capture_declares_an_epic_on_create(self):
        self.assertIn('level=<"epic"', text(STEPS / "step-5-capture.md"))

    def test_the_router_evals_cover_crie_um_epico(self):
        evals = json.loads(text(ROOT / "assets/evals/specs/router/evals.json"))
        self.assertIn("crie um épico", evals["triggers"]["shouldTrigger"])
        self.assertTrue(any(c["prompt"].startswith("Crie um épico") for c in evals["cases"]))


if __name__ == "__main__":
    unittest.main()
