"""The declared artifact language (spec 3060) reaches the three answers given before an artifact is
written: `cq git conventions`, `cq git release draft` and `cq specs new` (with `--check`)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

CQ = str(Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq")

ANSWERS = {
    "conventions": ["git", "conventions"],
    "draft": ["git", "release", "draft", "1.1.0"],
    "check": ["specs", "new", "A title", "--check"],
    "new": ["specs", "new", "A title"],
}


class ArtifactLanguage(unittest.TestCase):
    def repo(self, shared: str | None = None, specs: str | None = None) -> str:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.join(tmp.name, "repo")
        origin = os.path.join(tmp.name, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
        document = {"backend": "git"}
        if shared:
            document["shared"] = {"artifactLanguage": shared}
        if specs:
            document["specs"] = {"artifactLanguage": specs}
        os.makedirs(os.path.join(root, ".agents"))
        Path(root, ".agents", "quenching.json").write_text(json.dumps(document), encoding="utf-8")
        Path(root, "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- a fix\n",
                                             encoding="utf-8")
        for args in (["init", "-q"], ["config", "user.email", "t@example.com"],
                     ["config", "user.name", "T"], ["add", "-A"], ["commit", "-qm", "Start"],
                     ["remote", "add", "origin", origin]):
            subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
        return root

    def cq(self, root: str, argv: list[str], *extra: str) -> str:
        done = subprocess.run([sys.executable, CQ, *argv, *extra], cwd=root, capture_output=True,
                              input="## Problem\n\nSomething breaks.\n", text=True,
                              encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def tags(self, root: str) -> dict:
        return {name: json.loads(self.cq(root, argv, "--json")).get("artifactLanguage")
                for name, argv in ANSWERS.items()}

    def test_the_shared_key_is_in_every_answer(self):
        self.assertEqual(dict.fromkeys(ANSWERS, "en"), self.tags(self.repo(shared="en")))

    def test_the_specs_key_alone_is_still_honoured(self):
        self.assertEqual(dict.fromkeys(ANSWERS, "pt-BR"), self.tags(self.repo(specs="pt-BR")))

    def test_the_shared_key_wins(self):
        root = self.repo(shared="en", specs="pt-BR")
        self.assertEqual(dict.fromkeys(ANSWERS, "en"), self.tags(root))
        self.assertEqual("en", json.loads(self.cq(root, ["specs", "config"], "--json"))
                         ["artifactLanguage"])

    def test_nothing_declared_adds_nothing(self):
        root = self.repo()
        for name, argv in ANSWERS.items():
            with self.subTest(name):
                self.assertNotIn("artifactLanguage", self.cq(root, argv, "--json"))
        self.assertNotIn("artifact language", self.cq(root, ANSWERS["conventions"]))

    def test_the_specs_key_on_the_store_branch_is_read(self):
        from quenching.specs.backends.git import open_git_backend
        root = self.repo()
        self.cq(root, ANSWERS["new"], "--json")
        backend, _ = open_git_backend(root)
        backend.write_config({**backend.read_config(), "artifactLanguage": "ja"})
        self.assertEqual("ja", json.loads(self.cq(root, ANSWERS["conventions"], "--json"))
                         ["artifactLanguage"])


if __name__ == "__main__":
    unittest.main()
