"""The closed OpenCode maps were seen to hold on a real OpenCode (specs 3161 and 3126).

CI has no OpenCode, so it checks that `docs/standards/automation/agents.md` carries a proof line for
the map generated today. The line is written from a passing `test_opencode_scouts_live.py`.
"""

import _paths  # noqa: F401
import hashlib
import pathlib
import re
import unittest

from quenching.deploy import translate

ROOT = pathlib.Path(__file__).resolve().parents[2]


def scout_hash():
    blocks = []
    for name in sorted(translate.OPENCODE_CLOSED_AGENTS):
        raw = (ROOT / "quenching" / "agents" / f"{name}.md").read_text(encoding="utf-8")
        text = translate.opencode_agent_document(raw, name)
        blocks.append(name + "\n" + re.search(r"^permission:\n(?:  .*\n)+", text, re.MULTILINE)[0])
    return hashlib.sha256("".join(blocks).encode()).hexdigest()[:16]


class TheProofLine(unittest.TestCase):
    def test_the_standard_proves_the_generated_maps(self):
        standard = (ROOT / "docs/standards/automation/agents.md").read_text(encoding="utf-8")
        digest = scout_hash()
        self.assertRegex(standard, rf"(?m)^scout-proof: {digest} \S+ pass \d{{4}}-\d{{2}}-\d{{2}}$",
                         f"no proof for map {digest}: run test_opencode_scouts_live.py")


if __name__ == "__main__":
    unittest.main()
