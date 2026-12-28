"""The declared artifact language (spec 3060) reaches the three answers given before an artifact is
written: `cq git conventions`, `cq git release draft` and `cq specs new` (with `--check`)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

CQ = str(Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq")

ANSWERS = {
    "conventions": ["git", "conventions"],
    "draft": ["git", "release", "draft", "1.1.0"],
    "check": ["specs", "new", "A title", "--check"],
    "new": ["specs", "new", "A title"],
}


class ArtifactLanguage(unittest.TestCase):
    def repo(self, shared: object = None, specs: str | None = None) -> str:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.join(tmp.name, "repo")
        origin = os.path.join(tmp.name, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
        document = {"backend": "git"}
        if shared is not None:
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

    def check(self, root: str) -> dict:
        done = subprocess.run([sys.executable, CQ, "config", "check", "--json"], cwd=root,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        return json.loads(done.stdout)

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

    @unittest.skipIf(os.name == "nt", "the fake `gh` is a script")
    def test_the_users_file_is_read_with_no_repository_file(self):
        root = self.repo()
        os.remove(os.path.join(root, ".agents", "quenching.json"))
        tmp = Path(root).parent
        # Before a write, git is asked whether that remote holds the store branch: the bare folder answers.
        for key, value in (("remote.origin.url", "git@github.com:o/r.git"), ("ssh.variant", "simple"),
                           ("core.sshCommand", f"git upload-pack '{tmp / 'origin.git'}' #")):
            subprocess.run(["git", "config", key, value], cwd=root, check=True)
        user = tmp / "user.json"
        user.write_text(json.dumps({"shared": {"artifactLanguage": "de"}}), encoding="utf-8")
        # With no file the specs live on GitHub: a `gh` that only names the repository, and an
        # empty cache, keep this machine's login and network out of the answer.
        (tmp / "gh").write_text('#!/bin/sh\n[ "$1 $2" = "repo view" ] || exit 1\n'
                                'echo \'{"nameWithOwner": "o/r"}\'\n', encoding="utf-8")
        (tmp / "gh").chmod(0o755)
        argvs = (ANSWERS["conventions"], ANSWERS["check"], ["specs", "config"])
        with mock.patch.dict(os.environ, {
                "QUENCHING_USER_CONFIG": str(user), "XDG_CACHE_HOME": str(tmp / "cache"),
                "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}"}):
            found = [json.loads(self.cq(root, argv, "--json")).get("artifactLanguage")
                     for argv in argvs]
        self.assertEqual(["de"] * 3, found)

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

    def test_a_malformed_value_counts_as_undeclared_and_config_check_names_it(self):
        for value in ("not a tag!!", 5, ["en"], "", "english", "pt_BR"):
            with self.subTest(value=value):
                root = self.repo(shared=value)
                for name, argv in ANSWERS.items():
                    self.assertNotIn("artifactLanguage", self.cq(root, argv, "--json"), name)
                self.assertNotIn("artifactLanguage",
                                 json.loads(self.cq(root, ["specs", "config"], "--json")))
                self.assertEqual(["shared.artifactLanguage"], self.check(root).get("malformed"))

    def test_a_malformed_shared_key_leaves_the_specs_key_in_force(self):
        root = self.repo(shared=["en"], specs="pt-BR")
        self.assertEqual(dict.fromkeys(ANSWERS, "pt-BR"), self.tags(root))

    def test_a_malformed_value_yields_to_the_users_file(self):
        for key in ("shared", "specs"):
            with self.subTest(key=key):
                root = self.repo(**{key: "english"})
                user = os.path.join(os.path.dirname(root), "user.json")
                Path(user).write_text(json.dumps({key: {"artifactLanguage": "es"}}),
                                      encoding="utf-8")
                with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": user}):
                    self.assertEqual(dict.fromkeys(ANSWERS, "es"), self.tags(root))
                    self.assertEqual([f"{key}.artifactLanguage"], self.check(root)["malformed"])

    def test_config_check_is_silent_about_a_tag_and_about_nothing_declared(self):
        for value in (None, "en", "pt-BR", "zh-Hant-TW", "es-419", "x-house"):
            with self.subTest(value=value):
                self.assertNotIn("malformed", self.check(self.repo(shared=value)))


if __name__ == "__main__":
    unittest.main()
