"""Structure: no instruction body teaches a wait loop over `pgrep -f`.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. A loop over
`pgrep -f` matches the waiting shell's own command line and never ends, so the detector below
refuses it anywhere in the instruction surface. The behavior once pinned as the runner's
sentences — waiting on the foreground with an explicit `timeout` or on a completion notification,
identifying a process by the PID it launched, and leaving no gate or suite running in the
background on return — moves to evals (spec 2618 task 1.5).
"""
from __future__ import annotations

import _paths  # noqa: F401
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "quenching"
LOOP_WITH_PGREP = re.compile(r"\b(until|while)\b[^;\n]*pgrep\s+-f")
SURFACE = ("agents", "skills", "references")


class SpecRunnerWaitTests(unittest.TestCase):
    def test_no_surface_body_waits_with_pgrep(self):
        offenders = [
            str(path.relative_to(ROOT))
            for folder in SURFACE
            for path in (PLUGIN / folder).rglob("*.md")
            if LOOP_WITH_PGREP.search(path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(offenders, [])

    def test_the_surface_folders_exist(self):
        # A renamed folder would turn the scan above into a silent pass.
        for folder in SURFACE:
            self.assertTrue(any((PLUGIN / folder).rglob("*.md")), folder)

    def test_detector_catches_the_incident_line(self):
        line = "until ! pgrep -f verify_repo.sh >/dev/null; do sleep 3; done"
        self.assertTrue(LOOP_WITH_PGREP.search(line))


if __name__ == "__main__":
    unittest.main()
