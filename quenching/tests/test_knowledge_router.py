"""The knowledge router names every flow it routes ."""
import pathlib
import re
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
ROUTER = REPO / "quenching/skills/quenching-knowledge/SKILL.md"
FLOWS = ('add', 'learn', 'define', 'glossary-backfill', 'import', 'import-memory', 'status', 'documentation-plan', 'documentation-write', 'documentation-review', 'documentation-build', 'documentation-produce')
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


class KnowledgeRouter(unittest.TestCase):
    def setUp(self):
        self.text = ROUTER.read_text(encoding="utf-8")

    def test_every_flow_has_a_row_and_a_reference(self):
        for flow in FLOWS:
            with self.subTest(flow=flow):
                self.assertRegex(self.text, rf"\| `{flow}` \| \[references/{flow}\.md\]\(\.agents/skills/quenching-knowledge/references/{flow}\.md\)")
                ref = ROUTER.parent / "references" / f"{flow}.md"
                self.assertTrue(ref.is_file())

    def test_unscoped_bash_states_its_reason(self):
        front = self.text.split("---")[1]
        if re.search(r"(^|, )Bash(,|$)", front):
            self.assertIn("**Why `Bash` is unrestricted here.**", self.text)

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

    def test_the_since_ref_is_resolved_by_a_cq_verb_never_raw_git(self):
        """`--desde` once ran `git rev-parse` with no git grant and degraded to the full run."""
        for flow in ("documentation-produce", "documentation-plan"):
            with self.subTest(flow=flow):
                ref = (ROUTER.parent / "references" / f"{flow}.md").read_text(encoding="utf-8")
                tools = re.search(r"^allowed-tools: (.*)$", ref, re.M).group(1)
                self.assertNotIn("Bash(git", tools)
                self.assertNotIn("git rev-parse", ref)
                self.assertIn('git_read(verb="history_diff", revs=["<ref>"], name_only=true)', ref)
        produce = (ROUTER.parent / "references" / "documentation-produce.md").read_text(encoding="utf-8")
        self.assertIn("never an invalid ref", produce)

    def test_review_verdict_and_produce_report_are_returned_never_written(self):
        """review and produce grant no `Write`: neither may order a file nor point at one nobody writes."""
        refs = ROUTER.parent / "references"
        review = (refs / "documentation-review.md").read_text(encoding="utf-8")
        produce = (refs / "documentation-produce.md").read_text(encoding="utf-8")
        for flow, body in (("review", review), ("produce", produce)):
            tools = re.search(r"^allowed-tools: (.*)$", body, re.M).group(1)
            self.assertNotIn("Write", tools, flow)
        for path in sorted(refs.rglob("*.md")):
            if path.parent.name == "knowledge-documentation" or path.name.startswith("documentation-"):
                text = path.read_text(encoding="utf-8")
                for stale in ("review-<n>", "documentation/report.md", "scorecard paths"):
                    self.assertNotIn(stale, text, f"{path.name}: {stale}")
        self.assertNotRegex(review, r"(?i)\b(persist|write)\b[^.\n]*(verdict|scorecard|table)")
        self.assertNotRegex(produce, r"(?i)\bpersist\b")
        # every field the files carried stays in the returned text
        for field in ("scope", "round", "coverage", "gaps", "verdict"):
            self.assertIn(field, review.split("### 5.")[1].lower(), field)
        step4 = produce.split("### 4.")[1].split("### 5.")[0]
        for phrase in ("keeps each round's returned verdict", "round number", "earlier verdict", "reviews again"):
            self.assertIn(phrase, step4.replace("\n", " "), phrase)
        review_input = review.split("**Input**")[1].split("## Doctrine")[0].replace("\n", " ")
        for phrase in ("round number", "absent", "earlier round's returned verdict"):
            self.assertIn(phrase, review_input, phrase)
        for field in ("`ref`", "`timestamp`", "incremental scope", "files by owner", "review rounds",
                      "strict-build/static-QA", "coverage", "source gaps", "versioning"):
            self.assertIn(field, produce.split("### 6.")[1], field)


if __name__ == "__main__":
    unittest.main()
