"""`validate_spec` warns on an open task that edits a deploy source without its generated mirror.

`cq deploy --target . --write` rewrites `.agents/` (and `.claude/skills/`) from `quenching/`, the
execute chain stages only the declared `files:`, and `## Tasks` freezes at `approved`: a mirror
left out costs an extra task. The rule fires only where the mirror exists on disk, so it is a
warning, never an error, and silent in a repository with no deploy source."""
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # run by path from the root too
import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.validate import validate_spec
from quenching.specs.schema import capture_form

CODE = "sp-deploy-mirror-undeclared"
GUARD = "quenching/assets/bin/quenching/common/opencode_guard.py"
GUARD_MIRROR = ".agents/quenching/assets/bin/quenching/common/opencode_guard.py"
NEW = "fresh.py"  # a file that never exists: built, never spelled, so no citation names it


class DeployMirror(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        for rel in (GUARD_MIRROR, ".agents/quenching/references/specs-develop/artifacts.md",
                    ".agents/skills/quenching-specs/SKILL.md",
                    ".claude/skills/quenching-specs/SKILL.md"):
            os.makedirs(os.path.join(self.repo, os.path.dirname(rel)), exist_ok=True)
            open(os.path.join(self.repo, rel), "w").close()

    def tearDown(self):
        self._tmp.cleanup()

    def _findings(self, tasks_body: str, repo: str | None = "") -> list[dict]:
        doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
               .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
        doc += "\n## Tasks\n\n### 1. Build\n\n" + tasks_body + "\n"
        b = MemoryBackend()
        b.create_spec("plans", doc)
        found = validate_spec(b, b.list_specs()[0], repo=self.repo if repo == "" else repo)
        return [f for f in found if f["code"] == CODE]

    def test_the_2333_task_without_its_mirror_is_warned(self):
        found = self._findings(f"- [ ] 1.1 Guard\n      files: {GUARD}, "
                               "quenching/tests/test_opencode_guard_report.py\n")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warn")
        self.assertEqual(found[0]["task"], "1.1")
        self.assertEqual(found[0]["mirrors"], [GUARD_MIRROR])
        self.assertIn(GUARD_MIRROR, found[0]["remedy"])

    def test_the_declared_mirror_clears_the_warning(self):
        self.assertEqual(self._findings(f"- [ ] 1.1 Guard\n      files: {GUARD}, {GUARD_MIRROR}\n"), [])

    def test_a_reference_and_a_skill_name_every_mirror(self):
        found = self._findings(
            "- [ ] 1.1 Ref\n      files: quenching/references/specs-develop/artifacts.md, "
            "quenching/skills/quenching-specs/SKILL.md, .agents/skills/quenching-specs/SKILL.md\n")
        self.assertEqual(found[0]["mirrors"], [".agents/quenching/references/specs-develop/artifacts.md",
                                               ".claude/skills/quenching-specs/SKILL.md"])

    def test_a_new_source_warns_when_the_mirror_directory_exists(self):
        common = "quenching/assets/bin/quenching/common/"
        found = self._findings(f"- [ ] 1.1 New\n      files: {common}{NEW} (new)\n")
        self.assertEqual(found[0]["mirrors"], [f".agents/{common}{NEW}"])

    def test_a_source_the_deploy_never_installs_is_silent(self):
        self.assertEqual(self._findings("- [ ] 1.1 Check\n      files: "
                                        "quenching/assets/checks/functional-checks.sh\n"), [])

    def _manifest(self, *keys: str, raw: str | None = None) -> None:
        path = os.path.join(self.repo, ".agents", ".quenching-deploy.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps({"files": {k: "source" for k in keys}}))

    def test_a_mirror_the_deploy_manifest_lists_is_implicit_and_silent(self):
        hook_mirror = ".agents/quenching/assets/hooks/guard-shell.py"
        os.makedirs(os.path.join(self.repo, os.path.dirname(hook_mirror)))
        open(os.path.join(self.repo, hook_mirror), "w").close()
        self._manifest(hook_mirror, GUARD_MIRROR)
        self.assertEqual(self._findings("- [ ] 1.1 Hook\n      files: quenching/assets/hooks/guard-shell.py, "
                                        f"{GUARD}\n"), [])

    def test_a_mirror_outside_the_manifest_still_warns_with_the_aligned_remedy(self):
        self._manifest(".agents/quenching/references/specs-develop/artifacts.md")
        found = self._findings("- [ ] 1.1 Ref\n      files: quenching/references/specs-develop/artifacts.md, "
                               "quenching/skills/quenching-specs/SKILL.md\n")
        self.assertEqual(found[0]["mirrors"], [".agents/skills/quenching-specs/SKILL.md",
                                               ".claude/skills/quenching-specs/SKILL.md"])
        self.assertIn("manifest does not list", found[0]["remedy"])

    def test_an_unreadable_manifest_discounts_nothing(self):
        for raw in ("{not json", "[]", '{"files": []}'):
            self._manifest(raw=raw)
            self.assertEqual(len(self._findings(f"- [ ] 1.1 Guard\n      files: {GUARD}\n")), 1, raw)

    def test_a_new_source_is_silent_where_the_manifest_lists_the_mirror_folder(self):
        common = "quenching/assets/bin/quenching/common/"
        self._manifest(GUARD_MIRROR)
        self.assertEqual(self._findings(f"- [ ] 1.1 New\n      files: {common}{NEW} (new)\n"), [])

    def test_a_new_source_warns_where_the_manifest_lists_nothing_in_the_folder(self):
        common = "quenching/assets/bin/quenching/common/"
        self._manifest(".agents/quenching/assets/hooks/guard-shell.py")
        found = self._findings(f"- [ ] 1.1 New\n      files: {common}{NEW} (new)\n")
        self.assertEqual(found[0]["mirrors"], [f".agents/{common}{NEW}"])

    def test_a_new_source_whose_copy_is_on_disk_but_not_a_key_still_warns(self):
        common = "quenching/assets/bin/quenching/common/"
        self._manifest(GUARD_MIRROR)
        open(os.path.join(self.repo, ".agents", common, NEW), "w").close()
        self.assertEqual(len(self._findings(f"- [ ] 1.1 New\n      files: {common}{NEW} (new)\n")), 1)

    def test_a_checked_task_and_a_repo_less_call_are_silent(self):
        self.assertEqual(self._findings(f"- [x] 1.1 Guard\n      files: {GUARD}\n"), [])
        self.assertEqual(self._findings(f"- [ ] 1.1 Guard\n      files: {GUARD}\n", repo=None), [])


if __name__ == "__main__":
    unittest.main()
