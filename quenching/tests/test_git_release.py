"""The release notes (spec 2630): the changelog entry as the one source, and the `cq git release`
verbs that draft it, tag with it and publish it on the repository's provider."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.changelog import (
    entry_body, has_entry, insert_entry, tag_message, unreleased_body,
)
from quenching.git import main as git_main
from quenching.git.release import merge_line, notes_for

CQ = str(Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq")

LOG = "# Changelog\n\nPreamble.\n\n## Unreleased\n\n- a fix (2601)\n\n## 1.0.0\n\nFirst.\n"


class ChangelogEntry(unittest.TestCase):
    def test_entry_body_stops_at_the_next_heading(self):
        self.assertEqual(entry_body(LOG, "1.0.0"), "First.")
        self.assertEqual(unreleased_body(LOG), "- a fix (2601)")

    def test_an_absent_entry_is_none_and_an_absent_unreleased_is_empty(self):
        self.assertIsNone(entry_body(LOG, "2.0.0"))
        self.assertEqual(unreleased_body("# Changelog\n\n## 1.0.0\n\nx\n"), "")

    def test_a_subheading_stays_inside_the_body(self):
        text = "## 2.0.0\n\n### Added\n\n- x\n\n## 1.0.0\n"
        self.assertEqual(entry_body(text, "2.0.0"), "### Added\n\n- x")

    def test_dated_and_bracketed_headings_are_the_entry_of_their_version(self):
        for heading in ("## 1.0.0 - 2026-01-01", "## [1.0.0] - 2026-01-01", "## [1.0.0]",
                        "## 1.0.0 \u2013 2026-01-01"):
            text = f"## Unreleased\n\n- new\n\n{heading}\n\nFirst.\n"
            self.assertEqual((unreleased_body(text), entry_body(text, "1.0.0"),
                              has_entry(text, "1.0.0")), ("- new", "First.", True), heading)
        self.assertEqual(unreleased_body("## [Unreleased]\n\n- new\n\n## [1.0.0]\n"), "- new")

    def test_a_heading_line_inside_a_fence_or_a_comment_ends_nothing(self):
        fences = {
            "backticks": "```sh\n## install the deps\nmake\n```",
            "tildes": "~~~\n## Unreleased\nmake\n~~~~",
            "nested": "- b\n\n  ```sh\n  ## install the deps\n  ```",
            "bulleted": "- ```sh\n  ## install the deps\n  ```",
            "deep": "- b\n  - c\n\n        ```\n        ## install the deps\n        ```",
            "outer": "````md\n```sh\n## install the deps\n```\n## still inside\n````",
            "comment": "<!--\n## template heading\n-->",
        }
        for name, fence in fences.items():
            body = f"- a (22)\n\n{fence}\n\n- after fence"
            for text in (f"## Unreleased\n\n{body}\n\n## 1.0.0\n\nFirst.\n",
                         f"## Unreleased\n\n{body}\n\n## 1.0.0\n\nFirst.\n".replace("\n", "\r\n")):
                self.assertEqual((unreleased_body(text).replace("\r", ""), entry_body(text, "1.0.0")),
                                 (body, "First."), name)
                out = insert_entry(text, "1.1.0", unreleased_body(text) + "\n- new")
                self.assertEqual(entry_body(out, "1.1.0").replace("\r", ""), body + "\n- new", name)

    def test_a_fence_that_never_closes_is_ordinary_text(self):
        for opener in ("```sh", "~~~", "- a\n\n  ```", "<!--", "``` not `a fence`"):
            text = f"## 2.0.0\n\n{opener}\n\n## 1.0.0\n\nFirst.\n"
            self.assertEqual((entry_body(text, "2.0.0"), entry_body(text, "1.0.0")), (opener, "First."), opener)
        # an item's open fence ends with the item, so a later block does not close it
        text = "## 2.0.0\n\n- a\n\n  ```\n\n## 1.0.0\n\n```\nx\n```\n"
        self.assertEqual((entry_body(text, "2.0.0"), entry_body(text, "1.0.0")), ("- a\n\n  ```", "```\nx\n```"))

    def test_any_level_two_line_ends_an_entry(self):
        text = "## 2.0.0\n\n- x\n\n## Older releases\n\nSee git.\n"
        self.assertEqual(entry_body(text, "2.0.0"), "- x")

    def test_insert_goes_before_the_first_version_whatever_its_heading(self):
        for heading in ("## 1.0.0 - 2026-01-01", "## [1.0.0](https://x) (2026-01-01)"):
            out = insert_entry(f"## About this file\n\nx\n\n{heading}\n\nFirst.\n", "1.1.0", "- y")
            self.assertEqual(out, f"## About this file\n\nx\n\n## 1.1.0\n\n- y\n\n{heading}\n\nFirst.\n")

    def test_insert_promotes_unreleased_in_place(self):
        out = insert_entry(LOG, "1.1.0", "- a fix (2601)\n- #12 merged")
        self.assertNotIn("## Unreleased", out)
        self.assertEqual(entry_body(out, "1.1.0"), "- a fix (2601)\n- #12 merged")
        self.assertLess(out.index("## 1.1.0"), out.index("## 1.0.0"))
        self.assertTrue(out.startswith("# Changelog\n\nPreamble.\n\n## 1.1.0"))

    def test_insert_goes_before_the_first_entry_without_unreleased(self):
        out = insert_entry("# Changelog\n\n## 1.0.0\n\nFirst.\n", "1.1.0", "- y")
        self.assertEqual(out, "# Changelog\n\n## 1.1.0\n\n- y\n\n## 1.0.0\n\nFirst.\n")

    def test_insert_into_a_file_with_no_entry_appends(self):
        self.assertEqual(insert_entry("# Changelog\n", "0.1.0", "- z"),
                         "# Changelog\n\n## 0.1.0\n\n- z\n\n")
        self.assertEqual(insert_entry("", "0.1.0", "- z"), "## 0.1.0\n\n- z\n\n")

    def test_insert_is_idempotent(self):
        once = insert_entry(LOG, "1.1.0", "- x")
        self.assertEqual(insert_entry(once, "1.1.0", "- other"), once)
        self.assertTrue(has_entry(once, "1.1.0"))

    def test_tag_message_carries_the_body_after_the_subject(self):
        self.assertEqual(tag_message("release: 1.0.0 -> 1.1.0", "- x\n"),
                         "release: 1.0.0 -> 1.1.0\n\n- x\n")
        self.assertEqual(tag_message("release 1.1.0", ""), "release 1.1.0\n")


def _run(cwd, *argv, env=None):
    return subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True, text=True,
                          env=env).stdout


class MergeLine(unittest.TestCase):
    def test_github_merge_takes_the_title_from_the_body(self):
        self.assertEqual(merge_line("Merge pull request #12 from o/plan/2630-x", "Release nativo\n"),
                         {"pr": 12, "spec": "2630", "title": "Release nativo"})

    def test_a_typed_branch_carries_the_spec_and_a_mention_in_the_body_does_not(self):
        self.assertEqual(merge_line("Merge pull request #12 from o/feat/2630-x", "feat(git): Release\n"),
                         {"pr": 12, "spec": "2630", "title": "feat(git): Release"})
        self.assertEqual(merge_line("fix/2630-x: merge (merge)", ""),
                         {"pr": None, "spec": "2630", "title": "merge (merge)"})
        self.assertIsNone(merge_line("Merge pull request #12 from o/topic", "Ver fix/7-guia")["spec"])

    def test_squash_and_azure_subjects(self):
        self.assertEqual(merge_line("plan/2630-x: 1.1 Fazer y (#13)", ""),
                         {"pr": 13, "spec": "2630", "title": "1.1 Fazer y"})
        self.assertEqual(merge_line("Merged PR 77: Ajustar z", ""),
                         {"pr": 77, "spec": None, "title": "Ajustar z"})


class ReleaseVerbs(unittest.TestCase):
    """The verbs in-process over a disposable repository whose `origin` is a local bare one; the
    provider and `gh` are stand-ins, so nothing leaves the machine."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.origin = os.path.join(tmp.name, "origin.git")
        self.repo = os.path.join(tmp.name, "repo")
        subprocess.run(["git", "init", "-q", "--bare", self.origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for key, value in (("user.name", "T"), ("user.email", "t@example.com"),
                           ("init.defaultBranch", "main"), ("core.hooksPath", "/dev/null"),
                           ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
            _run(self.repo, "config", key, value)
        _run(self.repo, "remote", "add", "origin", self.origin)
        Path(self.repo, "CHANGELOG.md").write_text(
            "# Changelog\n\n## Unreleased\n\n- a fix\n\n## 1.0.0\n\nFirst.\n", encoding="utf-8")
        _run(self.repo, "add", "CHANGELOG.md")
        _run(self.repo, "commit", "-q", "-m", "init")
        _run(self.repo, "tag", "-a", "1.0.0", "-m", "1.0.0")
        _run(self.repo, "checkout", "-q", "-b", "plan/7-work")
        Path(self.repo, "w.txt").write_text("w\n", encoding="utf-8")
        _run(self.repo, "add", "w.txt")
        _run(self.repo, "commit", "-q", "-m", "work")
        _run(self.repo, "checkout", "-q", "main")
        _run(self.repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #5 from o/plan/7-work",
             "-m", "Fazer o trabalho", "plan/7-work")
        os.chdir(self.repo)

    def cq(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = git_main(["release", *argv, "--json"])
        return code, json.loads(out.getvalue())

    def changelog(self):
        return Path(self.repo, "CHANGELOG.md").read_text(encoding="utf-8")

    def test_draft_prints_unreleased_and_the_merges_without_writing(self):
        code, got = self.cq("draft", "1.1.0")
        self.assertEqual(code, 0)
        self.assertEqual(got["since"], "1.0.0")
        self.assertEqual(got["body"], "- a fix\n\n### Pull requests\n\n- Fazer o trabalho (#5, spec 7)")
        self.assertFalse(got["written"])
        self.assertIn("## Unreleased", self.changelog())

    def test_draft_write_promotes_unreleased_and_is_idempotent(self):
        self.cq("draft", "1.1.0", "--write")
        text = self.changelog()
        self.assertNotIn("## Unreleased", text)
        self.assertIn("## 1.1.0\n\n- a fix", text)
        code, got = self.cq("draft", "1.1.0", "--write")
        self.assertEqual((code, got["exists"], got["written"]), (0, True, False))
        self.assertEqual(self.changelog(), text)

    def _commit_files(self, **files):
        Path(self.repo, "changelog.d").mkdir(exist_ok=True)
        for name, text in files.items():
            Path(self.repo, "changelog.d", name).write_text(text, encoding="utf-8")
        _run(self.repo, "add", "changelog.d")
        _run(self.repo, "commit", "-q", "-m", "fragments")

    def test_draft_adds_the_fragments_new_since_the_previous_tag(self):
        self._commit_files(**{"3.md": "- released (3)\n"})
        _run(self.repo, "tag", "-a", "1.0.1", "-m", "1.0.1")
        self._commit_files(**{"10.md": "- tenth (10)\n", "9-later.md": "- ninth (9)\n",
                              "12.feature.md": "towncrier\n", "README.md": "about\n"})
        code, got = self.cq("draft", "1.1.0", "--write")
        self.assertEqual(code, 0)
        self.assertEqual(got["body"], "- a fix\n- ninth (9)\n- tenth (10)")
        self.assertIn("## 1.1.0\n\n- a fix\n- ninth (9)", self.changelog())
        self.assertTrue(Path(self.repo, "changelog.d", "10.md").exists())

    def test_draft_starts_at_the_last_version_tag_and_ignores_the_others(self):
        self._commit_files(**{"3.md": "- third (3)\n"})
        _run(self.repo, "tag", "deploy-prod")
        _run(self.repo, "tag", "-a", "2024-deploy", "-m", "x")
        got = self.cq("draft", "1.1.0")[1]
        self.assertEqual(got["since"], "1.0.0")
        self.assertIn("third (3)", got["body"])
        _run(self.repo, "tag", "-d", "1.0.0")
        got = self.cq("draft", "1.1.0")[1]
        self.assertIsNone(got["since"])
        self.assertIn("third (3)", got["body"])

    def test_draft_without_a_previous_tag_takes_every_fragment(self):
        _run(self.repo, "tag", "-d", "1.0.0")
        self._commit_files(**{"3.md": "- third (3)\n"})
        self.assertIn("- a fix\n- third (3)", self.cq("draft", "1.1.0")[1]["body"])

    def test_a_draft_on_the_tagged_tip_leaves_out_what_arrived_after_the_promote(self):
        _run(self.repo, "checkout", "-q", "-b", "develop")
        self._commit_files(**{"3.md": "- promoted (3)\n"})
        _run(self.repo, "checkout", "-q", "main")
        _run(self.repo, "merge", "-q", "--no-ff", "-m", "promote", "develop")
        _run(self.repo, "checkout", "-q", "develop")
        self._commit_files(**{"4.md": "- late (4)\n"})
        _run(self.repo, "checkout", "-q", "main")
        self.assertIn("late (4)", self.cq("draft", "1.1.0", "--to", "develop")[1]["body"])
        self.cq("draft", "1.1.0", "--write")
        self.assertIn("promoted (3)", self.changelog())
        self.assertNotIn("late (4)", self.changelog())
        _run(self.repo, "commit", "-q", "-am", "release: 1.1.0")
        _run(self.repo, "tag", "-a", "1.1.0", "-m", "1.1.0")
        _run(self.repo, "merge", "-q", "--no-ff", "-m", "next promote", "develop")
        body = self.cq("draft", "1.2.0")[1]["body"]
        self.assertIn("late (4)", body)
        self.assertNotIn("promoted (3)", body)

    def test_a_fragment_in_the_hotfix_tag_is_not_listed_again(self):
        _run(self.repo, "branch", "develop")
        self._commit_files(**{"5.md": "- hotfix (5)\n"})
        _run(self.repo, "tag", "-a", "1.0.1", "-m", "1.0.1")
        _run(self.repo, "checkout", "-q", "develop")
        self._commit_files(**{"6.md": "- feature (6)\n"})
        _run(self.repo, "merge", "-q", "--no-ff", "-m", "back-merge", "main")
        body = self.cq("draft", "1.1.0", "--since", "1.0.1", "--to", "develop")[1]["body"]
        self.assertIn("feature (6)", body)
        self.assertNotIn("hotfix (5)", body)

    def test_the_real_cli_drafts_too(self):
        proc = subprocess.run([sys.executable, CQ, "git", "release", "draft", "1.1.0"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("## 1.1.0", proc.stdout)

    def test_tag_commits_the_changelog_and_annotates_with_the_entry(self):
        self.cq("draft", "1.1.0", "--write")
        code, got = self.cq("tag", "1.1.0")
        self.assertEqual(code, 0, got)
        self.assertTrue(got["committed"])
        self.assertEqual(_run(self.repo, "status", "--porcelain"), "")
        self.assertEqual(_run(self.repo, "log", "-1", "--format=%s"), "release: 1.1.0\n")
        message = _run(self.repo, "tag", "-l", "--format=%(contents)", "1.1.0")
        self.assertTrue(message.startswith("release: 1.1.0\n\n- a fix"))
        self.assertIn("### Pull requests", message)
        self.assertEqual(_run(self.repo, "rev-list", "-n1", "1.1.0"), _run(self.repo, "rev-parse", "HEAD"))

    def test_tag_refuses_a_new_fragment_the_entry_does_not_carry(self):
        self.cq("draft", "1.1.0", "--write")
        _run(self.repo, "commit", "-qam", "entry")
        self._commit_files(**{"31.md": "- late   fix\n"})
        head = _run(self.repo, "rev-parse", "HEAD")
        code, got = self.cq("tag", "1.1.0")
        self.assertEqual((2, "git-release-fragment-missing", ["changelog.d/31.md"]),
                         (code, got.get("code"), got.get("paths")), got)
        self.assertEqual((head, "1.0.0\n"), (_run(self.repo, "rev-parse", "HEAD"), _run(self.repo, "tag", "-l")))
        text = self.changelog()
        for added, code in (("see 1.31.0 and #310", 2), ("- late fix", 0), ("reworded (31)", 0)):
            Path(self.repo, "CHANGELOG.md").write_text(
                text.replace("## 1.1.0\n\n", f"## 1.1.0\n\n{added}\n"), encoding="utf-8")
            got = self.cq("tag", "1.1.0")
            self.assertEqual(got[0], code, (added, got))
            if not code:
                _run(self.repo, "tag", "-d", "1.1.0")
                _run(self.repo, "reset", "-q", "--hard", head.strip())

    def test_tag_takes_an_entry_without_a_fragment_under_the_flag(self):
        self.cq("draft", "1.1.0", "--write")
        _run(self.repo, "commit", "-qam", "entry")
        self._commit_files(**{"31.md": "- late fix\n"})
        self.assertEqual(self.cq("tag", "1.1.0", "--allow-missing-fragments")[0], 0)

    def test_a_fence_in_an_entry_reaches_the_tag_and_the_publish_body_whole(self):
        entry = "- a (22)\n\n```sh\n## install the deps\nmake\n```\n\n- after fence"
        Path(self.repo, "CHANGELOG.md").write_text(f"## Unreleased\n\n{entry}\n\n## 1.0.0\n\nFirst.\n",
                                                   encoding="utf-8")
        _run(self.repo, "commit", "-qam", "log")
        self._commit_files(**{"31.md": "- fragment (31)\n"})
        self.cq("draft", "1.1.0", "--write")
        whole = f"{entry}\n- fragment (31)"
        self.assertTrue(entry_body(self.changelog(), "1.1.0").startswith(whole), self.changelog())
        self.assertEqual(self.cq("tag", "1.1.0")[0], 0)
        self.assertIn(whole, _run(self.repo, "tag", "-l", "--format=%(contents)", "1.1.0"))
        self.assertTrue(notes_for(self.repo, "1.1.0").startswith(whole))

    def test_a_maintenance_tag_does_not_bring_released_fragments_back(self):
        _run(self.repo, "branch", "maintenance")
        self._commit_files(**{"3.md": "- released (3)\n"})
        _run(self.repo, "tag", "-a", "1.0.1", "-m", "1.0.1")
        _run(self.repo, "checkout", "-q", "maintenance")
        Path(self.repo, "m.txt").write_text("m\n", encoding="utf-8")
        _run(self.repo, "add", "m.txt")
        _run(self.repo, "commit", "-q", "-m", "maintenance")
        _run(self.repo, "tag", "-a", "0.9.1", "-m", "0.9.1")
        _run(self.repo, "checkout", "-q", "main")
        _run(self.repo, "merge", "-q", "--no-ff", "-m", "merge maintenance", "maintenance")
        got = self.cq("draft", "1.1.0")[1]
        self.assertEqual(got["since"], "0.9.1")
        self.assertNotIn("released (3)", got["body"])
        self.assertIn("released (3)", self.cq("draft", "1.1.0", "--since", "0.9.1")[1]["body"])
        self.cq("draft", "1.1.0", "--write")
        self.assertEqual(self.cq("tag", "1.1.0")[0], 0)

    def test_an_explicit_since_is_honoured_across_later_version_tags(self):
        for name, tag in (("10", "1.0.5"), ("20", "1.1.0-rc.1"), ("21", "1.1.0")):
            self._commit_files(**{f"{name}.md": f"- change ({name})\n"})
            if name != "21":
                _run(self.repo, "tag", "-a", tag, "-m", tag)

        def listed(version, *argv):
            got = self.cq("draft", version, *argv)[1]
            return got["since"], [n for n in ("10", "20", "21", "22") if f"({n})" in got["body"]]

        since = ("--since", "1.0.5")
        self.assertEqual(listed("1.1.0", *since), ("1.0.5", ["20", "21"]))
        self.assertEqual(listed("1.1.0"), ("1.1.0-rc.1", ["21"]))
        _run(self.repo, "tag", "-a", "1.1.0", "-m", "1.1.0")
        self.assertEqual(listed("1.1.0", *since, "--to", "1.1.0"), ("1.0.5", ["20", "21"]))
        self.assertEqual(listed("1.2.0", "--to", "1.1.0"), ("1.1.0", []))   # nothing follows the tag
        self._commit_files(**{"22.md": "- change (22)\n"})
        self.assertEqual(listed("1.2.0", *since), ("1.0.5", ["20", "21", "22"]))
        self.assertEqual(listed("1.2.0"), ("1.1.0", ["22"]))

    def test_tag_refusals_write_nothing(self):
        self.assertEqual(self.cq("tag", "1.x")[1]["code"], "git-release-bad-version")
        self.assertEqual(self.cq("tag", "1.1.0")[1]["code"], "git-release-no-entry")
        self.cq("draft", "1.1.0", "--write")
        Path(self.repo, "stray.txt").write_text("x", encoding="utf-8")
        code, got = self.cq("tag", "1.1.0")
        self.assertEqual((code, got["code"], got["paths"]), (2, "git-release-dirty", ["stray.txt"]))
        os.remove("stray.txt")
        _run(self.repo, "checkout", "-q", "-b", "other")
        self.assertEqual(self.cq("tag", "1.1.0")[1]["code"], "git-release-wrong-branch")
        _run(self.repo, "checkout", "-q", "main")
        self.assertEqual(_run(self.repo, "tag", "-l"), "1.0.0\n")

    def test_tag_refuses_an_entry_with_no_body_and_writes_nothing(self):
        Path(self.repo, "CHANGELOG.md").write_text("## 1.1.0\n\n## 1.0.0\n\nFirst.\n", encoding="utf-8")
        head = _run(self.repo, "rev-parse", "HEAD")
        code, got = self.cq("tag", "1.1.0")
        self.assertEqual((2, "git-release-empty-entry"), (code, got.get("code")), got)
        self.assertEqual((head, "1.0.0\n"), (_run(self.repo, "rev-parse", "HEAD"), _run(self.repo, "tag", "-l")))

    def test_tag_refuses_an_existing_tag(self):
        Path(self.repo, "CHANGELOG.md").write_text("## 1.0.0\n\nFirst.\n", encoding="utf-8")
        _run(self.repo, "commit", "-qam", "x")
        self.assertEqual(self.cq("tag", "1.0.0")[1]["code"], "git-release-tag-exists")

    def _published(self, provider):
        self.cq("draft", "1.1.0", "--write")
        self.cq("tag", "1.1.0")
        _run(self.repo, "push", "-q", "origin", "main", "1.1.0")
        return mock.patch("quenching.git.release.load_config", return_value={"provider": provider})

    def test_publish_creates_a_github_release_with_the_entry(self):
        calls = []

        def gh(*argv, stdin=None):
            calls.append((argv, stdin))
            if argv[:2] == ("release", "view"):
                return 1, "", "release not found"
            return 0, "https://github.com/o/r/releases/tag/1.1.0\n", ""
        with self._published("github"), mock.patch("quenching.git.release._gh", gh):
            code, got = self.cq("publish", "1.1.0", "--draft")
        self.assertEqual(code, 0, got)
        self.assertEqual((got["kind"], got["action"], got["annotated"]), ("release", "create", True))
        self.assertEqual(got["url"], "https://github.com/o/r/releases/tag/1.1.0")
        argv, notes = calls[-1]
        self.assertEqual(argv, ("release", "create", "1.1.0", "--verify-tag", "--title", "1.1.0",
                                "--notes-file", "-", "--draft"))
        self.assertTrue(notes.startswith("- a fix"))

    def test_publish_edits_an_existing_github_release(self):
        calls = []

        def gh(*argv, stdin=None):
            calls.append(argv)
            return 0, "https://github.com/o/r/releases/tag/1.1.0\n", ""
        with self._published("github"), mock.patch("quenching.git.release._gh", gh):
            code, got = self.cq("publish", "1.1.0")
        self.assertEqual((code, got["action"]), (0, "edit"))
        self.assertEqual(calls[-1], ("release", "edit", "1.1.0", "--notes-file", "-"))

    def test_a_gh_failure_is_exit_1_and_names_the_action(self):
        with self._published("github"), mock.patch("quenching.git.release._gh",
                                                   lambda *a, stdin=None: (1, "", "HTTP 403")):
            code, got = self.cq("publish", "1.1.0")
        self.assertEqual((code, got["code"], got["action"]), (1, "git-release-gh-failed", "create"))

    def test_publish_on_azure_is_the_annotated_tag_and_its_link(self):
        with self._published("azure-boards"), mock.patch(
                "quenching.git.release._remote_url", return_value="https://dev.azure.com/org/Proj/_git/repo"):
            code, got = self.cq("publish", "1.1.0")
        self.assertEqual(code, 0, got)
        self.assertEqual((got["kind"], got["annotated"]), ("tag", True))
        self.assertEqual(got["url"], "https://dev.azure.com/org/Proj/_git/repo?version=GT1.1.0")

    def test_publish_refuses_an_unpushed_tag_and_an_unknown_provider(self):
        self.cq("draft", "1.1.0", "--write")
        self.cq("tag", "1.1.0")
        with mock.patch("quenching.git.release.load_config", return_value={"provider": "github"}):
            self.assertEqual(self.cq("publish", "1.1.0")[1]["code"], "git-release-tag-unpushed")
        with mock.patch("quenching.git.release.load_config", return_value={"provider": None}):
            code, got = self.cq("publish", "1.1.0")
        self.assertEqual((code, got["code"]), (2, "git-release-no-provider"))


if __name__ == "__main__":
    unittest.main()
