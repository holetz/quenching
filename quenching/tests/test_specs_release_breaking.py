"""A release refuses a breaking change that ships no upgrade action and states no reason."""
import json
import unittest
from pathlib import Path

import _paths  # noqa: F401

import test_specs_release as base


# The fragment of spec 3129, verbatim: both lines are list items.
FRAGMENT_3129 = """\
- `cq specs migrate --to git` only reads the tracker, can be run again after a stop, and sets `backend` to `git` in the repository file as its last step; `--from github|azure-boards` reads a tracker the configuration does not name, and no card is turned on unless the file declares one. The new `cq specs tracker-store` says whether specs are still kept in a tracker (exit 1 yes, 0 no, 2 unknown) (spec 3129).
- Breaking: `cq specs migrate --thin-open-cards` is gone: the migration no longer writes to the tracker, so the old items stay as they were (spec 3129).
- No upgrade action: the flag belonged to a command run once by hand.
"""


class Breaking(unittest.TestCase):
    """Borrows the disposable release repository without rerunning its tests."""

    def setUp(self):
        self.repo = base.CmdReleaseCommit("release")
        self.repo.setUp()
        self.addCleanup(self.repo.doCleanups)

    def commit(self, rel: str, text: str) -> None:
        path = Path(self.repo.tmp, *rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.repo.git("add", "-f", str(path))
        self.repo.git("commit", "-q", "-m", rel, "--", str(path))

    def fragment(self, key: int, text: str) -> None:
        self.commit(f"changelog.d/{key}.md", text)

    def action(self, spec: int, version: str = "next") -> None:
        check = {"cq": ["config", "check"], "yes": 0}
        self.commit(f"quenching/assets/{'upgrades'}/{spec}-a.json", json.dumps(
            {"version": version, "title": "t", "runner": "person", "applies": check,
             "done": check, "do": ["x"]}))

    def outcome(self) -> str:
        code, payload = self.repo._release_payload()
        if code == 0:
            return "released"
        self.assertEqual((payload["partial"], self.repo.git("tag", "-l").strip()), (False, ""),
                         payload)
        return payload["code"]

    def test_a_marked_breaking_change_with_nothing_is_refused(self):
        self.fragment(7, "- A change.\n- Breaking: the key is gone.\n")
        self.action(8)
        self.action(7, "9.0.0")   # an earlier release's action answers nothing
        self.assertEqual(self.outcome(), "sp-release-breaking")
        self.assertEqual(Path(self.repo.tmp, "quenching/VERSION").read_text().strip(), "9.9.9")

    def test_an_action_of_the_same_spec_answers(self):
        self.fragment(7, "Breaking: the key is gone.\n")
        self.action(7)
        self.assertEqual(self.outcome(), "released")

    def test_a_stated_reason_answers_and_an_empty_one_does_not(self):
        self.fragment(7, "- Breaking: gone.\n- No upgrade action:   \n")
        self.assertEqual(self.outcome(), "sp-release-breaking")
        self.fragment(7, "- Breaking: gone.\n- No upgrade action: nothing to change.\n")
        self.assertEqual(self.outcome(), "released")

    def test_a_real_fragment_with_bulleted_lines_releases(self):
        self.fragment(3129, FRAGMENT_3129)
        self.assertEqual(self.outcome(), "released")

    def test_the_bulleted_breaking_line_alone_or_with_an_empty_reason_is_refused(self):
        unanswered = "".join(line for line in FRAGMENT_3129.splitlines(keepends=True)
                             if not line.startswith("- No upgrade action:"))
        for text in (unanswered, unanswered + "- No upgrade action:\n"):
            with self.subTest(text[-30:]):
                self.fragment(3129, text)
                self.assertEqual(self.outcome(), "sp-release-breaking")

    def test_a_fragment_of_an_earlier_release_is_not_asked_again(self):
        self.fragment(7, "Breaking: gone.\n")
        self.repo.git("tag", "-a", "9.9.9", "-m", "released")
        code, payload = self.repo._release_payload()
        self.assertEqual(code, 0, payload)

    def test_a_major_bump_needs_a_marked_change_or_an_action(self):
        from quenching.specs.release import breaking_refusal
        self.assertIn("major", breaking_refusal(self.repo.tmp, "9.9.9", "10.0.0"))
        self.assertIsNone(breaking_refusal(self.repo.tmp, "9.9.9", "9.10.0"))
        self.action(7)
        self.assertIsNone(breaking_refusal(self.repo.tmp, "9.9.9", "10.0.0"))


if __name__ == "__main__":
    unittest.main()
