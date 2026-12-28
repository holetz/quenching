"""The `review` rows of `cq config check` (spec 3165): one rule per test, over real repositories."""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.config import review as review_mod

TODAY = datetime.date.today().isoformat()
LONG_AGO = int(time.time()) - 200 * 86400


def git(cwd, *argv, stamp: int | None = None, stdin: str | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    if stamp is not None:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"{stamp} +0000"
    return subprocess.run(["git", "-C", str(cwd), *argv], check=True, capture_output=True,
                          text=True, env=env, input=stdin).stdout.strip()


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name).resolve()
        self.origin = self.tmp / "origin.git"
        self.repo = self.tmp / "repo"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.tmp, "init", "-q", "-b", "main", str(self.repo))
        git(self.repo, "remote", "add", "origin", str(self.origin))

    def declare(self, document: dict, stamp: int | None = None) -> dict:
        path = self.repo / ".agents" / "quenching.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(document))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "config", stamp=stamp)
        return document

    def store(self, *frontmatters: str) -> None:
        """The store branch with one spec per frontmatter, as a clone holds it after a fetch."""
        writer = self.tmp / "writer"
        git(self.tmp, "init", "-q", "-b", "quenching", str(writer))
        folder = writer / "specs"
        folder.mkdir()
        for number, fields in enumerate(frontmatters, 1):
            (folder / f"{number}.md").write_text(f"---\ntitle: s{number}\n{fields}\n---\n\n## Problem\n")
        git(writer, "add", "-A")
        git(writer, "commit", "-q", "-m", "specs")
        git(writer, "push", "-q", str(self.origin), "quenching")
        git(self.repo, "fetch", "-q", "origin",
            "+refs/heads/quenching:refs/remotes/origin/quenching")

    def history(self, merges: int, direct: int = 0, branch: str = "main") -> None:
        """`branch` with a first-parent line of `merges` merge commits and `direct` plain ones."""
        tree = git(self.repo, "write-tree")
        root = git(self.repo, "commit-tree", tree, "-m", "root", stamp=LONG_AGO)
        side = git(self.repo, "commit-tree", tree, "-p", root, "-m", "side", stamp=LONG_AGO)
        head = root
        for number in range(merges + direct):
            parents = ["-p", head] + (["-p", side] if number < merges else [])
            head = git(self.repo, "commit-tree", tree, *parents, "-m", f"c{number}")
        git(self.repo, "update-ref", f"refs/heads/{branch}", head)

    def rows(self, document: dict, code: str | None = None) -> list[dict]:
        found = review_mod.review_rows(str(self.repo), document)
        return found if code is None else [row for row in found if row.get("code") == code]


class Redundant(Repo):
    def test_a_default_valued_key_nothing_seeds_is_removed_under_the_run(self):
        document = self.declare({"shared": {"portal": {"language": "pt-BR"}}})
        row, = self.rows(document, "flow-config-redundant")
        self.assertEqual(("shared.portal.language", "remove", "run"),
                         (row["key"], row["proposal"], row["part"]))
        self.assertEqual("flow-config-redundant|shared.portal.language|remove|1", row["declineAs"])

    def test_seeded_store_guard_and_rights_keys_are_never_removed(self):
        document = self.declare({"backend": "git", "shared": {
            "autonomy": {"merge": "policy", "runAloneUpTo": "low"}, "ci": {"enforce": "required"},
            "git": {"protectBranches": False}, "workHost": {"minFreeGb": 10},
            "machineGuard": {"enabled": True}}})
        self.assertEqual([], self.rows(document, "flow-config-redundant"))

    def test_a_key_another_layer_would_change_stays(self):
        user = self.tmp / "user.json"
        user.write_text(json.dumps({"shared": {"portal": {"language": "en"}}}))
        document = self.declare({"shared": {"portal": {"language": "pt-BR"}}})
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(user)}):
            self.assertEqual([], self.rows(document, "flow-config-redundant"))

    def test_the_target_of_a_rename_stays(self):
        document = self.declare({"shared": {"portal": {"language": "pt-BR", "languag": "en"}}})
        self.assertEqual([], self.rows(document, "flow-config-redundant"))

    def test_the_rows_stay_under_the_byte_ceiling(self):
        rows = [review_mod._proposal("flow-config-redundant", f"shared.key{n}", "remove", 1, "run",
                                     {"equalsDefault": True}) for n in range(40)]
        fitted = review_mod._fit(rows)
        self.assertLessEqual(len(json.dumps(fitted, indent=2).encode()), review_mod.MAX_BYTES)
        self.assertEqual(40, len(fitted) - 1 + fitted[-1]["more"])


class Declined(Repo):
    def declined(self, document: dict, row: dict) -> dict:
        return {**document, "shared": {**document.get("shared", {}),
                                       "align": {"declined": [row["declineAs"]]}}}

    def test_a_declined_row_stays_out_until_the_proposal_or_twice_the_sample(self):
        document = self.declare({"shared": {"portal": {"language": "pt-BR"}}})
        row, = self.rows(document, "flow-config-redundant")
        self.assertEqual([], self.rows(self.declined(document, row), "flow-config-redundant"))
        other = {**row, "declineAs": row["declineAs"].replace("|remove|", "|true|")}
        self.assertEqual(1, len(self.rows(self.declined(document, other), "flow-config-redundant")))
        base = {"code": "flow-catalog-unused", "key": "specs.areas", "proposal": "remove"}
        stored = {"shared": {"align": {"declined": ["flow-catalog-unused|specs.areas|remove|60"]}}}
        self.assertTrue(review_mod._declined({**base, "sample": 119}, stored))
        self.assertFalse(review_mod._declined({**base, "sample": 120}, stored))

    def test_a_declined_guard_reopens_on_the_first_new_direct_commit(self):
        document = self.declare({"shared": {"git": {"worktreeGuard": True}}})
        self.history(merges=50)
        row, = self.rows(document, "flow-guard-off")
        document = self.declined(document, row)
        self.assertEqual([], self.rows(document, "flow-guard-off"))
        head = git(self.repo, "rev-parse", "main")
        tree = git(self.repo, "write-tree")
        git(self.repo, "update-ref", "refs/heads/main",
            git(self.repo, "commit-tree", tree, "-p", head, "-m", "direct"))
        reopened, = self.rows(document, "flow-guard-off")
        self.assertNotIn("proposal", reopened)

    def test_a_malformed_entry_declines_nothing(self):
        document = self.declare({"shared": {"portal": {"language": "pt-BR"}, "align": {
            "declined": ["flow-config-redundant", "flow-config-redundant|shared.portal.language|x|y"]}}})
        self.assertEqual(1, len(self.rows(document, "flow-config-redundant")))


class FromTheStore(Repo):
    AREAS = {"specs": {"areas": [{"id": "a", "globs": ["x/**"]}]}}

    def test_a_catalog_no_recent_spec_uses_is_told_with_its_sample(self):
        document = self.declare(self.AREAS, stamp=LONG_AGO)
        self.store(*[f"date: {TODAY}"] * 50)
        row, = self.rows(document, "flow-catalog-unused")
        self.assertEqual(("specs.areas", "own", {"specs": 50, "uses": 0}),
                         (row["key"], row["part"], row["evidence"]))

    def test_one_use_a_young_catalog_or_a_small_sample_gives_no_row(self):
        for name, stamp, fields in (("used", LONG_AGO, [f"date: {TODAY}\narea: a"] + [f"date: {TODAY}"] * 50),
                                    ("young", None, [f"date: {TODAY}"] * 50),
                                    ("small", LONG_AGO, [f"date: {TODAY}"] * 49)):
            with self.subTest(name):
                self.setUp()
                document = self.declare(self.AREAS, stamp=stamp)
                self.store(*fields)
                self.assertEqual([], self.rows(document, "flow-catalog-unused"))

    def test_keys_of_rights_are_listed_with_evidence_and_no_value(self):
        document = self.declare({"specs": {"people": [{"id": "ana", "name": "Ana"},
                                                      {"id": "bo", "name": "Bo"}]}})
        self.store(*[f"date: {TODAY}\nowner: ana\napproved: {{date: {TODAY}, by: human}}"] * 50)
        rows = [row for row in self.rows(document) if row.get("part") == "rights"]
        self.assertEqual({"shared.autonomy.runAloneUpTo", "shared.autonomy.merge", "specs.people"},
                         {row["key"] for row in rows})
        for row in rows:
            self.assertNotIn("proposal", row)
            self.assertNotIn("declineAs", row)
        self.assertEqual({"people": 2, "unused": 1, "specs": 50}, rows[-1]["evidence"])

    def test_rights_below_the_sample_are_not_listed(self):
        document = self.declare({"specs": {"people": [{"id": "bo", "name": "Bo"}]}})
        self.store(*[f"date: {TODAY}\napproved: {{date: {TODAY}, by: human}}"] * 49)
        self.assertEqual([], [row for row in self.rows(document) if row.get("part") == "rights"])


class Guards(Repo):
    def guard(self, key: str, document: dict) -> dict:
        row, = [r for r in self.rows(document, "flow-guard-off") if r["key"] == f"shared.git.{key}"]
        return row

    def test_a_branch_that_only_merged_would_lose_nothing_under_the_guard(self):
        document = self.declare({})
        self.history(merges=50)
        row = self.guard("protectBranches", document)
        self.assertEqual(("true", "own"), (row["proposal"], row["part"]))
        self.assertEqual((0, 50), (row["evidence"]["direct"], row["evidence"]["merges"]))

    def test_below_the_sample_or_with_a_direct_commit_the_guard_is_only_reported(self):
        for merges, direct in ((49, 0), (50, 1), (10, 90)):
            with self.subTest(merges=merges, direct=direct):
                self.setUp()
                document = self.declare({})
                self.history(merges=merges, direct=direct)
                row = self.guard("protectBranches", document)
                self.assertNotIn("proposal", row)
                self.assertEqual(direct, row["evidence"]["direct"])

    def test_a_guard_that_is_on_has_no_row(self):
        document = self.declare({"shared": {"git": {"protectBranches": True, "worktreeGuard": True}}})
        self.assertEqual([], self.rows(document, "flow-guard-off"))

    def test_the_worktree_guard_needs_three_linked_worktrees(self):
        document = self.declare({})
        git(self.repo, "switch", "-q", "-c", "other")
        git(self.repo, "switch", "-q", "main")
        for number in range(1, 4):
            self.assertNotIn("proposal", self.guard("worktreeGuard", document))
            git(self.repo, "worktree", "add", "-q", "-b", f"w{number}",
                str(self.tmp / f"repo-slot-{number}"))
        row = self.guard("worktreeGuard", document)
        self.assertEqual(("true", {"linked": 3, "moves": 1}), (row["proposal"], row["evidence"]))
        told, = [r for r in self.rows(document) if r["part"] == "told"]
        self.assertEqual({"limit": 12, "slots": 3, "free": 3}, told["evidence"])

    def test_the_slot_fact_shows_the_limit_of_the_primary_from_a_linked_worktree(self):
        document = self.declare({})
        (self.repo / ".agents" / "quenching.local.json").write_text(
            json.dumps({"shared": {"worktreeSlots": {"max": 26}}}))
        slot = self.tmp / "repo-slot-1"
        git(self.repo, "worktree", "add", "-q", "-b", "w1", str(slot))
        told, = [r for r in review_mod.review_rows(str(slot), document) if r["part"] == "told"]
        self.assertEqual(26, told["evidence"]["limit"])

    def test_it_writes_nothing_and_fetches_nothing(self):
        document = self.declare({})
        self.history(merges=50)
        self.store(f"date: {TODAY}")
        git(self.repo, "remote", "set-url", "origin", str(self.tmp / "gone.git"))

        def state():
            return (git(self.repo, "status", "--porcelain"), git(self.repo, "for-each-ref"),
                    sorted(p.name for p in (self.repo / ".git").iterdir()))

        before = state()
        self.assertTrue(self.rows(document))
        self.assertEqual(before, state())


if __name__ == "__main__":
    unittest.main()
