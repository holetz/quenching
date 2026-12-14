"""`cq git audit` reports `deployRemoved`: the mirrors the deploy's own `--write` deleted.

All three conditions together: a key of the base manifest, gone from the branch's manifest and tree,
and its source also deleted in the same diff. A mirror deleted with its source still present is not."""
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


class DeployRemoved(unittest.TestCase):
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

    def test_the_mirror_deleted_with_its_source_and_its_key_is_removed_by_the_deploy(self):
        self.remove(SRC)
        self.remove(MIRROR)
        self.manifest_without(MIRROR)
        self.commit("task")
        self.assertEqual(self.found(), [MIRROR])

    def test_an_orphan_mirror_whose_source_the_base_already_lacks_is_removed_by_the_deploy(self):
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
        self.assertEqual(self.found(), [".agents/quenching/assets/hooks/orphan.json"])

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


if __name__ == "__main__":
    unittest.main()
