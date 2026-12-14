"""`cq git audit` reports `deployRemoved`: the mirrors the deploy's own `--write` deleted.

All three conditions together: a key of the base manifest, gone from the branch's manifest and tree,
and its source present in the base tree and absent from the tip's (deleted in the same diff). A mirror
deleted with its source still present is not, and neither is one whose source the base never had."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # run by path from the root too
import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import audit
from quenching.specs.commands import validate

MANIFEST = ".agents/.quenching-deploy.json"
Q = "quen" + "ching/"  # built, never spelled: no citation names these fixture paths
SRC = Q + "assets/hooks/guard-edits.json"
MIRROR = ".agents/quenching/assets/hooks/guard-edits.json"
KEEP = ".agents/quenching/assets/hooks/rules.json"
LOOSE = (Q + "assets/hooks/loose.json", ".agents/quenching/assets/hooks/loose.json")  # no manifest key
SKILL = (Q + "skills/x/SKILL.md", ".agents/skills/x/SKILL.md", ".claude/skills/x/SKILL.md")
SKILL_KEYS = {k: "source" for k in SKILL[1:]}


# The keys of the real `.agents/.quenching-deploy.json` whose source the mirror table computes but
# that never existed: a generated file, the OpenCode guard, the local skills' `.claude/` copies.
NO_SOURCE = (
    ".agents/quenching/assets/hooks/rules.json",
    ".agents/quenching/assets/opencode-guard/README.md",
    ".agents/quenching/assets/opencode-guard/package.json",
    ".agents/quenching/assets/opencode-guard/src/guard.ts",
    ".agents/quenching/assets/opencode-guard/src/index.ts",
    ".agents/quenching/assets/opencode-guard/src/judge.ts",
    ".agents/quenching/assets/opencode-guard/src/probe.ts",
    ".agents/quenching/assets/opencode-guard/src/rules.ts",
    ".agents/quenching/assets/opencode-guard/src/shell.ts",
    ".claude/skills/.generated-files.json",
    ".claude/skills/commands-tighten/SKILL.md",
    ".claude/skills/references-tighten/SKILL.md",
    ".claude/skills/release/SKILL.md",
    ".claude/skills/skill-map/SKILL.md",
)
DECLARED = Q + "references/specs-develop/artifacts.md"


class Fixture(unittest.TestCase):
    """A repository on `work` over `develop`, with a manifest, a source and its mirror."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        self.git("init", "-q", "-b", "develop")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.write(SRC, "{}")
        self.write(Q + "assets/hooks/rules.json", "{}")
        self.write(MIRROR, "{}")
        self.write(KEEP, "{}")
        for rel in LOOSE + SKILL:
            self.write(rel, "x")
        self.write(MANIFEST, json.dumps({"files": {MIRROR: "source", KEEP: "source", **SKILL_KEYS}}))
        self.commit("base")
        self.git("checkout", "-q", "-b", "work")

    def tearDown(self):
        self._tmp.cleanup()

    def git(self, *argv):
        subprocess.run(["git", *argv], cwd=self.repo, check=True, capture_output=True)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def remove(self, rel):
        os.remove(os.path.join(self.repo, rel))

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)

    def found(self):
        env = audit._inert_env(self.repo, [])
        base = subprocess.run(["git", "rev-parse", "develop"], cwd=self.repo, capture_output=True,
                              text=True).stdout.strip()
        tip = subprocess.run(["git", "rev-parse", "work"], cwd=self.repo, capture_output=True,
                             text=True).stdout.strip()
        raw = audit._raw(self.repo, f"{base}...{tip}", env, {})
        return audit._deploy_removed(self.repo, base, tip, raw, env, {})

    def manifest_without(self, *keys):
        files = {k: "source" for k in (MIRROR, KEEP, *SKILL[1:]) if k not in keys}
        self.write(MANIFEST, json.dumps({"files": files}))


class DeployRemoved(Fixture):
    def test_the_mirror_deleted_with_its_source_and_its_key_is_removed_by_the_deploy(self):
        self.remove(SRC)
        self.remove(MIRROR)
        self.manifest_without(MIRROR)
        self.commit("task")
        self.assertEqual(self.found(), [MIRROR])

    def test_an_orphan_mirror_whose_source_the_base_already_lacks_stays_in_scope(self):
        for rel in LOOSE:
            self.remove(rel)
        self.commit("source gone")
        self.git("checkout", "-q", "-B", "develop", "work")
        self.git("checkout", "-q", "-b", "work2")
        self.write(".agents/quenching/assets/hooks/orphan.json", "{}")
        self.write(MANIFEST, json.dumps({"files": {MIRROR: "source", KEEP: "source", **SKILL_KEYS,
                                                   ".agents/quenching/assets/hooks/orphan.json": "source"}}))
        self.commit("orphan base")
        self.git("checkout", "-q", "-B", "develop", "work2")
        self.git("checkout", "-q", "-B", "work")
        self.remove(".agents/quenching/assets/hooks/orphan.json")
        self.manifest_without()
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_source_renamed_in_the_diff_removes_its_old_mirror_when_the_new_one_exists(self):
        body = json.dumps({"rule": "x" * 200})
        self.write(SRC, body)
        self.write(MIRROR, body)
        self.commit("content")
        self.git("checkout", "-q", "-B", "develop", "work")
        self.git("checkout", "-q", "-B", "work")
        self.git("mv", SRC, Q + "assets/hooks/guard-renamed.json")
        self.remove(MIRROR)
        self.write(".agents/quenching/assets/hooks/guard-renamed.json", body)
        self.write(MANIFEST, json.dumps({"files": {KEEP: "source", **SKILL_KEYS,
                                                   ".agents/quenching/assets/hooks/guard-renamed.json": "source"}}))
        self.commit("task")
        self.assertEqual(self.found(), [MIRROR])

    def test_a_source_renamed_in_the_diff_without_its_new_mirror_stays_in_scope(self):
        body = json.dumps({"rule": "x" * 200})
        self.write(SRC, body)
        self.write(MIRROR, body)
        self.commit("content")
        self.git("checkout", "-q", "-B", "develop", "work")
        self.git("checkout", "-q", "-B", "work")
        self.git("mv", SRC, Q + "assets/hooks/guard-renamed.json")
        self.remove(MIRROR)
        self.manifest_without(MIRROR)
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_mirror_deleted_with_its_source_present_stays_in_scope(self):
        self.remove(MIRROR)
        self.manifest_without(MIRROR)
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_deleted_mirror_whose_key_stays_in_the_branch_manifest_stays_in_scope(self):
        self.remove(SRC)
        self.remove(MIRROR)
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_deleted_mirror_that_was_never_a_key_of_the_base_stays_in_scope(self):
        for rel in LOOSE:
            self.remove(rel)
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_new_or_changed_mirror_is_never_removed(self):
        self.write(MIRROR, '{"a": 1}')
        self.write(".agents/quenching/assets/hooks/fresh.json", "{}")
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_an_unreadable_branch_manifest_proves_nothing(self):
        self.remove(SRC)
        self.remove(MIRROR)
        self.write(MANIFEST, "{not json")
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_deleted_skill_mirror_is_read_through_both_skill_copies(self):
        for rel in SKILL:
            self.remove(rel)
        self.manifest_without()
        self.write(MANIFEST, json.dumps({"files": {MIRROR: "source", KEEP: "source"}}))
        self.commit("task")
        self.assertEqual(self.found(), list(SKILL[1:]))

    def test_the_mirror_table_matches_the_validate_one(self):
        self.assertEqual(tuple((p, tuple(t)) for p, t in validate._DEPLOY_MIRRORS),
                         tuple((p, tuple(t)) for p, t in audit.DEPLOY_MIRRORS))


class NeverASource(Fixture):
    """The keys whose computed source the base never had: deleted by hand, never in `deployRemoved`."""

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "develop")
        for rel in NO_SOURCE:
            self.write(rel, "x")
        self.write(DECLARED, "a\n")
        self.write(MANIFEST, json.dumps({"files": {**{k: "source" for k in NO_SOURCE},
                                                   MIRROR: "source", KEEP: "source", **SKILL_KEYS}}))
        self.commit("generated mirrors")
        self.git("checkout", "-q", "-B", "work")

    def drop(self, *keys):
        with open(os.path.join(self.repo, MANIFEST), encoding="utf-8") as fh:
            files = json.load(fh)["files"]
        for key in keys:
            del files[key]
        self.write(MANIFEST, json.dumps({"files": files}))

    def test_the_hand_deletion_of_the_problem_stays_in_scope(self):
        gone = (".claude/skills/release/SKILL.md", ".agents/quenching/assets/hooks/rules.json",
                ".agents/quenching/assets/opencode-guard/src/guard.ts")
        self.write(DECLARED, "a\nb\n")
        for rel in gone:
            self.remove(rel)
        self.drop(*gone)
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_each_key_without_a_source_deleted_by_hand_stays_in_scope(self):
        for key in NO_SOURCE:
            with self.subTest(key=key):
                self.git("checkout", "-q", "-B", "work", "develop")
                self.remove(key)
                self.drop(key)
                self.commit("task")
                self.assertEqual(self.found(), [])

    def test_every_key_without_a_source_deleted_together_stays_in_scope(self):
        for key in NO_SOURCE:
            self.remove(key)
        self.drop(*NO_SOURCE)
        self.commit("task")
        self.assertEqual(self.found(), [])

    def test_a_source_that_existed_at_the_base_still_removes_its_mirror(self):
        self.remove(SRC)
        self.remove(MIRROR)
        self.drop(MIRROR)
        self.commit("task")
        self.assertEqual(self.found(), [MIRROR])


class TheTextSaysTheCode(unittest.TestCase):
    """The check 4, the runner and the authoring doctrine state condition (c) as the code reads it."""

    ROOT = pathlib.Path(__file__).resolve().parents[2]
    STRICT = "existed at the base and was deleted in the diff"

    def read(self, rel):
        return " ".join((self.ROOT / rel).read_text(encoding="utf-8").split())

    def test_each_text_names_the_source_present_at_the_base_and_deleted_in_the_diff(self):
        for rel in (Q + "agents/spec-verifier.md", Q + "references/specs-develop/artifacts.md"):
            with self.subTest(rel=rel):
                self.assertIn(self.STRICT, self.read(rel))

    def test_the_runner_makes_implicit_only_the_deletions_the_audit_lists(self):
        self.assertIn("a deletion only as `deployRemoved`", self.read(Q + "agents/spec-runner.md"))

    def test_no_text_keeps_the_wide_condition(self):
        self.assertNotIn("its source is gone at the tip", self.read(Q + "agents/spec-verifier.md"))
        self.assertNotIn("deletions included", self.read(Q + "agents/spec-runner.md"))
        self.assertNotIn("a deleted source's deleted mirror",
                         self.read(Q + "references/specs-develop/artifacts.md"))


if __name__ == "__main__":
    unittest.main()
