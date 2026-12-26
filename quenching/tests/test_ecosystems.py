"""Which dependency ecosystems a repository declares (spec 3063)."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.ecosystems import action_uses, declared

SHA = "a" * 40


class DeclaredEcosystems(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def read(self) -> dict[str, tuple[list[str], list[str]]]:
        return {name: (item.exact, item.loose) for name, item in declared(self.root).items()}

    def test_a_repository_with_no_dependency_declares_nothing(self):
        self.write({"README.md": "x", "pyproject.toml": "[tool.ruff]\nline-length = 88\n",
                    "package.json": '{"name": "x"}'})
        self.assertEqual({}, self.read())

    def test_locks_are_exact_and_a_manifest_without_one_is_loose(self):
        self.write({
            "pyproject.toml": "[project]\nname='a'\ndependencies=['x']\n",
            "uv.lock": '[[package]]\nname="a"\nsource={virtual="."}\n'
                       '[[package]]\nname="m"\nsource={editable="libs/m"}\n',
            "libs/m/pyproject.toml": "[project]\nname='m'\ndependencies=['x']\n",
            "other/pyproject.toml": "[dependency-groups]\ndev=['x']\n",
            "web/package.json": '{"dependencies": {"x": "1"}}',
            "web/package-lock.json": json.dumps({"packages": {"": {}, "ui": {}}}),
            "web/ui/package.json": '{"dependencies": {"x": "1"}}',
            "tool/package.json": '{"devDependencies": {"x": "1"}}'})
        self.assertEqual({"uv": (["uv.lock"], ["other/pyproject.toml"]),
                          "npm": (["web/package-lock.json"], ["tool/package.json"])}, self.read())

    def test_another_lock_above_a_manifest_names_its_own_ecosystem(self):
        self.write({"yarn.lock": "", "apps/a/package.json": '{"dependencies": {"x": "1"}}',
                    "Cargo.toml": "", "Dockerfile": "FROM x"})
        self.assertEqual({"cargo": ([], ["Cargo.toml"]), "docker": ([], ["Dockerfile"]),
                          "yarn": ([], ["yarn.lock"])}, self.read())

    def test_only_an_action_pinned_by_sha_is_exact(self):
        self.write({
            ".github/workflows/ci.yml": f"steps:\n  - uses: a/b@{SHA} # v1.2.3\n"
                                        f"  - uses: 'c/d/sub@{SHA}'\n  - uses: ./local\n"
                                        "  - uses: docker://alpine:3\n",
            ".github/workflows/tag.yaml": "steps:\n  - name: x\n    uses: a/b@v1\n"})
        self.assertEqual({"github-actions": ([".github/workflows/ci.yml"],
                                             [".github/workflows/tag.yaml: a/b@v1"])}, self.read())
        self.assertEqual([("a/b", SHA), ("c/d", SHA)],
                         action_uses(self.root, ".github/workflows/ci.yml"))

    def test_installed_copies_fixtures_and_untracked_files_are_not_declared(self):
        manifest = '{"dependencies": {"x": "1"}}'
        self.write({".agents/.quenching-deploy.json":
                    '{"files": {".opencode/plugins/g/package.json": "source"}}',
                    ".opencode/plugins/g/package.json": manifest,
                    ".agents/quenching/assets/g/package.json": manifest,
                    "tests/fixtures/package.json": manifest, "package.json": manifest})
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        self.write({"scratch/package.json": manifest})
        self.assertEqual({"npm": ([], ["package.json"])}, self.read())


if __name__ == "__main__":
    unittest.main()
