"""The components router names every flow it routes ."""
import pathlib
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.components.commands import lint

REPO = pathlib.Path(__file__).resolve().parents[2]
ROUTER = REPO / "quenching/skills/quenching-components/SKILL.md"
FLOWS = ('command-new', 'agent-new', 'hook-new', 'entrypoint-new', 'layer-new', 'genre-new',
         'command-eval', 'command-retro')
MODULE_GUARDED = {'entrypoint-new': 'quenching-ops', 'layer-new': 'quenching-proof',
                  'genre-new': 'quenching-design'}
EXPLICIT_MENTION = ()


def covered(tool, granted):
    """A tool is covered when granted verbatim or under a broader `Bash(<prefix>:*)`."""
    entries = [t.strip() for t in re.split(r",\s*(?![^()]*\))", granted)]
    if tool in entries:
        return True
    if not tool.startswith("Bash("):
        return False
    if "Bash" in entries:
        return True
    cmd = tool[len("Bash("):-1]
    for entry in entries:
        if entry.startswith("Bash(") and entry.endswith(":*)"):
            prefix = entry[len("Bash("):-3]
            if cmd.startswith(prefix + " ") or cmd.startswith(prefix + ":"):
                return True
    return False


class ComponentsRouter(unittest.TestCase):
    def setUp(self):
        self.text = ROUTER.read_text(encoding="utf-8")

    def test_every_flow_has_a_row_and_a_reference(self):
        for flow in FLOWS:
            with self.subTest(flow=flow):
                self.assertRegex(self.text, rf"\| `{flow}` \| \[references/{flow}\.md\]\(\.agents/skills/quenching-components/references/{flow}\.md\)")
                ref = ROUTER.parent / "references" / f"{flow}.md"
                self.assertTrue(ref.is_file())

    def test_minting_flows_from_other_fronts_check_their_module_first(self):
        for flow, module in MODULE_GUARDED.items():
            ref = (ROUTER.parent / "references" / f"{flow}.md").read_text(encoding="utf-8")
            first = ref.split("### 1.", 1)[1].split("### 2.", 1)[0]
            with self.subTest(flow=flow):
                self.assertIn("cq modules --json", first)
                self.assertIn(module, first)

    def test_links_to_another_modules_references_say_they_may_be_absent(self):
        for flow in ('entrypoint-new', 'layer-new'):
            ref = (ROUTER.parent / "references" / f"{flow}.md").read_text(encoding="utf-8")
            with self.subTest(flow=flow):
                self.assertRegex(" ".join(ref.split("## Workflow")[0].split()),
                                 rf"Without the `{MODULE_GUARDED[flow]}` module .* absent")

    def test_unscoped_bash_states_its_reason(self):
        front = self.text.split("---")[1]
        if re.search(r"(^|, )Bash(,|$)", front):
            # Contract read by `cq components lint` (`lint.marker_present`, `sk-unscoped-bash`).
            self.assertTrue(lint.marker_present(self.text, "Bash"))

    def test_grant_is_the_union_of_the_flows(self):
        front = self.text.split("---")[1]
        granted = re.search(r"^allowed-tools: (.*)$", front, re.M).group(1)
        self.assertNotIn("disable-model-invocation", front)
        for flow in FLOWS:
            ref = (ROUTER.parent / "references" / f"{flow}.md").read_text(encoding="utf-8")
            tools = re.search(r"^allowed-tools: (.*)$", ref, re.M).group(1)
            for tool in re.split(r",\s*(?![^()]*\))", tools):
                with self.subTest(flow=flow, tool=tool):
                    cmd = tool.strip()
                    self.assertTrue(covered(cmd, granted), cmd)


if __name__ == "__main__":
    unittest.main()
