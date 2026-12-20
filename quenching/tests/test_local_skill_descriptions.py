"""The skills local to this repository stay inside the resident description budget.

`quenching/skills/` is measured by the lint; the repository's own skills (`.agents/skills/<name>/`
and the `.claude/skills/<name>/` mirror), every one not generated from `quenching/`, are not, and
each one is listed in every session opened here. This test applies the lint's own cap to the parsed
description, and requires the `Not for:` boundary the lint requires of a command.
"""
from __future__ import annotations

import pathlib
import unittest

import _paths  # noqa: F401
from quenching.common.frontmatter import parse_frontmatter
from quenching.components.commands.lint import BOUNDARY_MARKER, CAP_DESCRIPTION_BUDGET

ROOT = pathlib.Path(__file__).resolve().parents[2]
DIRS = (ROOT / ".agents" / "skills", ROOT / ".claude" / "skills")


def local_skills() -> list[pathlib.Path]:
    return sorted(p for d in DIRS for p in d.glob("*/SKILL.md") if not p.parent.name.startswith("quenching-"))


class LocalSkillDescriptions(unittest.TestCase):
    def test_local_skills_are_found(self):
        names = {p.parent.name for p in local_skills()}
        self.assertTrue({"release", "skill-map", "surface-tighten"} <= names, names)

    def test_every_local_description_is_within_the_budget_and_ends_on_the_boundary(self):
        for path in local_skills():
            with self.subTest(skill=str(path.relative_to(ROOT))):
                description = str(parse_frontmatter(path.read_text(encoding="utf-8")).get("description", ""))
                self.assertLessEqual(len(description), CAP_DESCRIPTION_BUDGET)
                self.assertIn(BOUNDARY_MARKER, description)
                self.assertTrue(description.rstrip().endswith("."))


if __name__ == "__main__":
    unittest.main()
