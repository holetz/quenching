"""Every flow that reads this session through the MCP server names it (call structure).

The server does not inherit the harness's session variable, so a call without an id lets the tool
choose, and the choice may be another conversation. A surface test pins what breaks, never how a
sentence reads (`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin):
the published call's `transcript=` argument and the environment variables it is read from. The
behavior once pinned as a sentence — with neither variable set, skip the read and say so in the
report — moves to an eval (spec 2618 task 1.5)."""
import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_tool_call

ROOT = Path(__file__).resolve().parents[1]
SWEEP = ROOT / "skills/quenching-specs/references/specs-conclude/step-6-sweep.md"
CALL = re.compile(r'components_read\(verb="session_(?:digest|cost|context|list)"[^)]*\)')
# Prose that names the verb as the source of a number and instructs no call.
DESCRIBES = {("agents/spec-runner.md", "reports the role budgets"),
             ("references/specs-align/plugin-configuration.md", "shared.contextBudgets"),
             ("references/specs-develop/report-mold.md", "(epic 1627 S3)")}


def flat(text):
    return re.sub(r"\s+", " ", text)


def unnamed(text):
    """The calls that neither pass `transcript=` nor have it in the words around them."""
    return [text[max(0, m.start() - 160):m.end() + 160] for m in CALL.finditer(text)
            if "transcript=" not in text[m.start():m.end() + 160]]


class SessionIdInFlows(unittest.TestCase):
    def test_no_flow_call_leaves_the_session_to_the_tool(self):
        found = []
        for folder in ("skills", "references", "agents"):
            for path in sorted((ROOT / folder).rglob("*.md")):
                name = path.relative_to(ROOT).as_posix()
                for around in unnamed(flat(path.read_text(encoding="utf-8"))):
                    if not any(name == f and mark in around for f, mark in DESCRIBES):
                        found.append(f"{name}: {around}")
        self.assertEqual([], found)

    def test_the_sweep_reads_the_id_from_the_shell_or_skips_and_says_so(self):
        text = flat(SWEEP.read_text(encoding="utf-8"))
        # Structure: the published call passes the session id; the id comes from these variables,
        # OpenCode's first.
        assert_tool_call(self, text, "components_read", verb="session_digest",
                         contains=("transcript=<session id>",))
        opencode, claude = text.find("$OPENCODE_SESSION_ID"), text.find("$CLAUDE_CODE_SESSION_ID")
        self.assertNotEqual(-1, opencode)
        self.assertLess(opencode, claude)


if __name__ == "__main__":
    unittest.main()
