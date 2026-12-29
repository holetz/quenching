"""The git router names every flow it routes, and grants the union of what they call.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. The routing
rules once pinned as sentences — `push`, `revert`, `cleanup` and `promote` run only on an explicit
mention, and a running flow may call only `push`, under `push`'s own confirmation — are behavior
and move to evals (spec 2618 task 1.5); what stays is the structure the second rule names: the
one flow said to call `push` does publish that call as a step.
"""
import _paths  # noqa: F401
import pathlib
import re
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
ROUTER = REPO / "quenching/skills/quenching-git/SKILL.md"
FLOWS = ('branch', 'commit', 'merge', 'sync', 'pr-create', 'pr-review', 'pr-status',
         'cleanup', 'commit-incremental', 'push', 'revert', 'conflict-resolve', 'promote', 'release')
EXPLICIT_MENTION = ('push', 'revert', 'cleanup', 'promote', 'release')
STAGES = ("select", "test", "promote", "publish", "after-deploy", "return")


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


class GitRouter(unittest.TestCase):
    def setUp(self):
        self.text = ROUTER.read_text(encoding="utf-8")

    def test_every_flow_has_a_row_and_a_reference(self):
        for flow in FLOWS:
            with self.subTest(flow=flow):
                self.assertRegex(self.text, rf"\| `{flow}` \| \[references/{flow}\.md\]\(\.agents/skills/quenching-git/references/{flow}\.md\)")
                ref = ROUTER.parent / "references" / f"{flow}.md"
                self.assertTrue(ref.is_file())

    def test_the_flow_named_as_calling_push_publishes_that_call(self):
        # Structure: the router names `pr-review` as the flow whose reference calls
        # `/quenching-git push`, and that reference does call it as a step.
        self.assertIn("(`pr-review`)", self.text)
        review = (ROUTER.parent / "references" / "pr-review.md").read_text(encoding="utf-8")
        self.assertIn("/quenching-git push", review)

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

    def test_the_release_conductor_routes_every_stage_the_status_names(self):
        # Structure: `cq git release status` answers `next` with a stage name; each one has a row in
        # the conductor's table, and the step it points at has a file the conductor links.
        body = (ROUTER.parent / "references" / "release.md").read_text(encoding="utf-8")
        for stage in STAGES:
            with self.subTest(stage=stage):
                step = re.search(rf"^\| {stage} \|.*\| (\d[a-z]?) \|$", body, re.M)
                self.assertIsNotNone(step)
                self.assertRegex(body, rf"release-stages/step-{step.group(1)}-{stage}\.md\)")
        for name in re.findall(r"references/(release-stages/[\w.-]+)\)", body):
            self.assertTrue((ROUTER.parent / "references" / name).is_file(), name)

    def test_commit_hook_block_does_not_travel(self):
        self.assertNotIn("hooks:", self.text.split("---")[1])


if __name__ == "__main__":
    unittest.main()
