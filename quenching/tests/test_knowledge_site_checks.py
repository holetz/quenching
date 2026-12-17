"""The site checkers the knowledge flows cite exist, and run, in a deployed target."""
from __future__ import annotations

import contextlib
import io
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.deploy.cli import main as deploy_main

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "assets/checks/fixtures"
CHECKS = ".agents/quenching/assets/checks/"
CITED = re.compile(r"([\w-]+-check\.py)\b|" + re.escape(CHECKS) + r"([\w.-]+\.\w+)")


class SiteChecks(unittest.TestCase):
    def deploy(self, modules: str) -> pathlib.Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = pathlib.Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(target)], check=True)
        with (mock.patch("quenching.deploy.cli._precompile", return_value=None),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            self.assertEqual(0, deploy_main(["--target", tmp.name, "--modules", modules, "--write"]))
        return target

    def cited(self, target: pathlib.Path) -> set[str]:
        return {name or path for home in (".agents/skills", ".agents/quenching/references")
                for doc in (target / home).rglob("*.md")
                for name, path in CITED.findall(doc.read_text(encoding="utf-8"))}

    def test_every_citation_is_the_installed_path(self) -> None:
        plugin = FIXTURES.parents[2]
        for home in ("skills", "references"):
            for doc in (plugin / home).rglob("*.md"):
                text = doc.read_text(encoding="utf-8")
                with self.subTest(doc=doc.name):
                    self.assertNotIn("<plugin>/", text)
                    self.assertEqual(len(re.findall(r"[\w-]+-check\.py\b", text)),
                                     len(re.findall(re.escape(CHECKS) + r"[\w-]+-check\.py\b", text)))

    def run_check(self, target: pathlib.Path, name: str, *argv: str) -> int:
        return subprocess.run([sys.executable, CHECKS + name, *argv], cwd=target,
                              capture_output=True).returncode

    def test_every_cited_checker_is_installed_and_runs(self) -> None:
        target = self.deploy("all")
        cited = self.cited(target)
        self.assertIn("documentation-site-check.py", cited)
        installed = {path.name for path in (target / CHECKS).glob("*")}
        self.assertEqual(cited, installed)
        site = FIXTURES / "documentation-site-check"
        for name, argv, code in (
                ("documentation-site-check.py", [str(site / "healthy")], 0),
                ("documentation-site-check.py", [str(site / "asset-missing")], 1),
                ("zensical-capability-check.py",
                 [str(FIXTURES / "zensical-capabilities/healthy"), "--enabled", "tags"], 0),
                ("catalog-publication-check.py",
                 [str(FIXTURES / "catalog-publication/healthy")], 0),
                ("catalog-publication-check.py",
                 [str(FIXTURES / "catalog-publication/healthy-project")], 0),
                ("catalog-publication-check.py", [str(FIXTURES / "catalog-publication")], 1)):
            with self.subTest(name=name, code=code):
                self.assertEqual(code, self.run_check(target, name, *argv))

    def test_a_target_without_the_knowledge_module_gets_none(self) -> None:
        self.assertFalse((self.deploy("specs") / CHECKS).exists())


if __name__ == "__main__":
    unittest.main()
