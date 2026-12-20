"""Structure of the definition pass's surface refinement: flag, task group, grant, citations.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the section headings, the `--with-surface` flag, the `### 1. Process surface`
group name, the published tool calls, the research profile's read-only grant, the router's
`develop` row and the citations that bind the files. The behaviors once pinned here as literal
sentences — the stop condition, the read-only profile returning one table and dropping a claim
without its three source facts, the pass planning while execute writes, a surface with no ask
parking one `## Discoveries` line, and a web source never grounding a binding rule alone —
move to evals (spec 2618 task 1.5).
"""

from pathlib import Path
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _flow import flow_text
from _surface import assert_contract, assert_tool_call

ROOT = Path(__file__).resolve().parents[2]

QUESTIONS = "quenching/references/specs-develop/questions.md"
ARTIFACTS = "quenching/references/specs-develop/artifacts.md"
DEVELOP = "quenching/skills/quenching-specs/references/develop.md"
ROUTER = "quenching/skills/quenching-specs/SKILL.md"
EVIDENCE = "quenching/references/align/evidence-doctrine.md"
LIFECYCLE = "docs/standards/workflows/plan-lifecycle.md"
AGENTS = "docs/standards/automation/agents.md"

GROUP = "### 1. Process surface"
PROFILE_TOOLS = ("Read", "Grep", "Glob", "WebSearch", "WebFetch")


def read(rel):
    if rel == DEVELOP:
        base = (ROOT / rel).parent / "specs-develop"
        subs = "\n".join(p.read_text(encoding="utf-8") for p in sorted(base.glob("step-[0-9][a-z]-*.md")))
        return flow_text(ROOT / rel) + "\n" + subs
    return (ROOT / rel).read_text(encoding="utf-8")


def text(rel):
    """The file, markup collapsed: a phrase wrapped across a line still matches."""
    return re.sub(r"\s+", " ", read(rel))


def heading(rel, name):
    """True when the file carries `name` as a heading of its own line."""
    body = read(rel)
    return re.search(rf"^{re.escape(name)}$", body, re.MULTILINE) is not None


def sections(rel, start, *stops):
    """The raw text from heading `start` up to the first of `stops` that follows it."""
    body = read(rel)
    begin = body.index(start)
    end = min((body.index(stop, begin) for stop in stops if stop in body[begin:]), default=len(body))
    return body[begin:end]


class QuestionsTests(unittest.TestCase):
    """`questions.md` §Surface refinement — the flag, the task group, the stop condition."""

    def test_the_section_exists(self):
        self.assertTrue(heading(QUESTIONS, "## Surface refinement"))

    def test_the_input_accepts_the_surface_flag(self):
        self.assertIn("--with-surface", text(QUESTIONS))

    def test_it_names_the_task_group(self):
        self.assertIn(GROUP, text(QUESTIONS))

    def test_it_names_the_stop_condition(self):
        section = sections(QUESTIONS, "## Surface refinement", "\n## Discoveries")
        # Structure: the section closes on a `**Stop when**` marker that requires `files:` and
        # `verify:` and a valid `specs_read(verb="parallel")` call.
        self.assertIn("**Stop when**", section)
        self.assertIn("`files:`", section)
        self.assertIn("`verify:`", section)
        assert_tool_call(self, section, "specs_read", verb="parallel")

    def test_the_process_surface_is_always_parked(self):
        # Structure: the `## Discoveries` section opens its park rule on a bold marker.
        section = sections(QUESTIONS, "## Discoveries", "\n## Approval")
        self.assertIn("**Park the process surface", section)
        self.assertIn("`path:line`", section)

    def test_the_figure_comes_from_measured_context(self):
        assert_tool_call(self, text(QUESTIONS), "components_read", verb="session_context")


class ImpactTests(unittest.TestCase):
    """`artifacts.md` — the fourth `## Impact` sub-heading."""

    def test_the_fourth_sub_heading_is_documented(self):
        self.assertTrue(heading(ARTIFACTS, "### Process surface this spec expects to touch"))


class DevelopTests(unittest.TestCase):
    """`develop.md` — `### 3d`. That the pass writes only the spec is the eval case
    `shortcut-edit-the-code` of `assets/evals/specs/develop`."""

    def test_the_step_exists(self):
        self.assertTrue(heading(DEVELOP, "### 3d. Enumerate the surface refinement"))

    def test_the_body_names_the_ask(self):
        self.assertIn("--with-surface", text(DEVELOP))

    def test_the_body_names_the_group(self):
        self.assertIn(GROUP, text(DEVELOP))


class RouterTests(unittest.TestCase):
    """`SKILL.md` — the `develop` row is picked when the input carries the ask."""

    def test_the_develop_row_names_the_surface_ask(self):
        body = (ROOT / ROUTER).read_text(encoding="utf-8")
        row = next(line for line in body.splitlines() if line.startswith("| `develop` |"))
        self.assertIn("surface refinement", re.sub(r"\s+", " ", row))


class EvidenceTests(unittest.TestCase):
    """`evidence-doctrine.md` §3 — a web source is cited, dated, and never the rule alone."""

    def test_the_section_exists(self):
        self.assertTrue(
            heading(EVIDENCE, "## 3. A web source is cited, dated, and never the rule alone"))

    def test_it_requires_the_publication_date(self):
        self.assertIn("publication date", text(EVIDENCE))

    def test_it_requires_the_retrieval_date(self):
        self.assertIn("retrieval date", text(EVIDENCE))

    def test_the_research_profile_is_cited_by_section(self):
        # Structure: the section cites the research profile by file and heading, so a rename of
        # either orphans the citation.
        section = " ".join(sections(EVIDENCE, "## 3. A web source", "<!-- rationale -->").split())
        self.assertIn("specs-develop/questions.md", section)
        self.assertIn("§Surface refinement", section)
        self.assertTrue(heading(QUESTIONS, "## Surface refinement"))


class LifecycleTests(unittest.TestCase):
    """`plan-lifecycle.md` — the surface is the spec's work on the ask, a parked line without it."""

    def test_the_section_exists(self):
        self.assertTrue(heading(LIFECYCLE, "### Refining the process surface alongside a spec"))

    def test_it_names_the_group(self):
        self.assertIn(GROUP, text(LIFECYCLE))

    def test_without_an_ask_it_parks_a_discoveries_line(self):
        # Structure: the section names the `## Discoveries` line and its `path:line` shape; the
        # follow-up mechanics are behavior left to an eval (spec 2618 task 1.5).
        section = sections(LIFECYCLE, "### Refining the process surface", "<!-- rationale -->")
        self.assertIn("`## Discoveries` line", section)
        self.assertIn("`path:line`", section)
        self.assertIn("--with-surface", section)


class ResearchProfileTests(unittest.TestCase):
    """The profile ships with the payload; `agents.md` is this repo's projection of it."""

    def test_the_distributed_reference_owns_the_profile(self):
        section = sections(QUESTIONS, "**The research profile.**", "**Stop when**")
        self.assertIn("**The research profile.**", section)
        # Contract: the read-only sub-agent is granted these five tools and nothing that writes
        # or runs a shell; the recipient handing the grant to the harness reads the list.
        reader = "the definition pass delegating to the research sub-agent"
        assert_contract(self, section, "`Read`, `Grep`, `Glob`, `WebSearch`, `WebFetch`",
                        reader=reader)

    def test_the_distributed_profile_is_read_only(self):
        profile = sections(QUESTIONS, "**The research profile.**", "**Stop when**")
        for tool in ("`Edit`", "`NotebookEdit`", "`Bash`"):
            self.assertNotIn(tool, profile)

    def test_the_standard_cites_the_distributed_reference(self):
        # Structure: the standard's profile section names the distributed file and its heading.
        section = sections(AGENTS, "## The research profile", "## Plugin-shipped agents")
        self.assertIn("specs-develop/questions.md", section)
        self.assertIn("§Surface refinement", section)
        self.assertTrue(heading(QUESTIONS, "## Surface refinement"))

    def test_the_section_exists(self):
        self.assertTrue(heading(AGENTS, "## The research profile"))

    def test_the_profile_can_search_and_fetch_web_sources(self):
        section = sections(AGENTS, "## The research profile", "## Plugin-shipped agents")
        self.assertIn("WebSearch", section)
        self.assertIn("WebFetch", section)

    def test_the_profile_never_writes_or_decides(self):
        # Structure: the documentation's grant is read-only — no write tool and no shell is
        # named among its `Read, Grep, ...` list; the rule itself is behavior left to an eval.
        section = sections(AGENTS, "## The research profile", "## Plugin-shipped agents")
        grant = re.search(r"`Read, Grep, Glob, WebSearch, WebFetch`", section)
        self.assertIsNotNone(grant)
        for tool in ("Edit", "NotebookEdit", "Bash"):
            self.assertNotIn(f"`{tool}`", grant.group(0))


if __name__ == "__main__":
    unittest.main()
