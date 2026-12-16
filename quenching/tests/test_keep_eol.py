"""A verb that rewrites a person's file keeps the line ending of every line it did not change."""
from __future__ import annotations

import contextlib
import io
import os
import pathlib
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401
from quenching.components.commands.cli import main as components_main
from quenching.components.commands.registry import REGISTRY_RELPATH, cmd_registry
from quenching.config import main as config_main
from quenching.knowledge import cli as knowledge_cli
from quenching.ops.model import EntryPoint, Inventory, Router
from quenching.ops.registry import write_registry

LISTING = ("# Standards\n\nProse.\n\n<!-- BEGIN GENERATED: rebuilt from disk -->\n\n### code/\n\n"
           "| Doc | Covers |\n| --- | --- |\n| [a.md](code/a.md) | Old |\n\n"
           "<!-- END GENERATED -->\n\nAfter.\n")


def crlf(text: str) -> bytes:
    return text.replace("\n", "\r\n").encode()


class KeepEol(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(os.path.realpath(tmp.name))

    def put(self, rel: str, data: bytes | str) -> pathlib.Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        return path

    def quiet(self, call, *args) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return call(*args)

    def git(self, *argv: str) -> None:
        subprocess.run(["git", "-C", str(self.root), "-c", "user.email=t@t", "-c", "user.name=t",
                        "-c", "core.autocrlf=false", *argv], check=True, capture_output=True)

    def assert_all_crlf(self, path: pathlib.Path, *texts: str) -> None:
        data = path.read_bytes()
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), data)
        self.assertNotIn(b"\r\r", data)
        for text in texts:
            self.assertIn(text.encode(), data)

    def listing(self, data: bytes) -> pathlib.Path:
        for name, described in (("a", "New"), ("b", "Added")):
            self.put(f"docs/standards/code/{name}.md",
                     f"---\ntype: standard\ndescription: {described}\n---\n\n# {name}\n")
        path = self.put("docs/standards/index.md", data)
        self.assertEqual(self.quiet(knowledge_cli.run_listing,
                                    ["--root", str(self.root), "docs", "--write"]), 0)
        return path

    def test_listing(self) -> None:
        self.assert_all_crlf(self.listing(crlf(LISTING)), "| New |", "| Added |")

    def test_listing_in_lf_stays_lf(self) -> None:
        self.assertNotIn(b"\r", self.listing(LISTING.encode()).read_bytes())

    def test_listing_in_a_mixed_file_keeps_each_line(self) -> None:
        data = self.listing(crlf(LISTING).replace(b"Prose.\r\n", b"Prose.\n")).read_bytes()
        self.assertIn(b"# Standards\r\n\r\nProse.\n\r\n", data)
        self.assertIn(b"| Added |\r\n", data)
        self.assertEqual(data.count(b"\n") - data.count(b"\r\n"), 1)

    def nav(self, config: bytes) -> pathlib.Path:
        self.put("docs/index.md", "# Home\n")
        self.put("docs/how-to/index.md", "# How\n")
        path = self.put("zensical.toml", config)
        argv = ["--root", str(self.root), "docs", "--config", "zensical.toml"]
        self.assertEqual(self.quiet(knowledge_cli.run_nav, [*argv, "--write"]), 0)
        self.assertEqual(self.quiet(knowledge_cli.run_nav, argv), 0)
        return path

    def test_nav(self) -> None:
        self.assert_all_crlf(self.nav(crlf('[project]\nnav = [\n  "index.md",\n]\ntheme = "x"\n')),
                             "how-to/index.md", 'theme = "x"')

    def test_nav_that_gains_a_final_line_break_in_a_mixed_file_is_current_after_the_write(self) -> None:
        self.nav(b'# a\n[project]\r\nnav = [\r\n  "index.md",\r\n]')

    def test_ops_registry(self) -> None:
        inventory = Inventory(str(self.root), Router("pyproject.toml", "python-console-script", True),
                              (EntryPoint("run.py", "run", "/run", "Run it.", lifecycle="active"),))
        path = self.put("registry.md", crlf("# Ops\n\nProse.\n"))
        self.assertTrue(write_registry(path, inventory))
        self.assert_all_crlf(path, "Prose.", "Run it.")
        self.assertFalse(write_registry(path, inventory))

    def test_config_set_and_unset(self) -> None:
        self.git("init", "-q")
        path = self.put(".agents/quenching.json", crlf('{\n  "backend": "git"\n}\n'))
        key = "shared.autonomy.maxWorkers"
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.root / "none.json")}):
            for argv in (["set", key, "5"], ["unset", key]):
                self.assertEqual(self.quiet(config_main, ["--root", str(self.root), *argv,
                                                          "--layer", "project", "--json"]), 0)
                self.assert_all_crlf(path, '"backend": "git"')
                self.assertEqual("maxWorkers" in path.read_text(), argv[0] == "set")

    def test_components_registry(self) -> None:
        self.git("init", "-q")
        self.put("commands/x/y.md", '---\ndescription: do it. Use for "run y".\n---\n\nBody.\n')
        path = self.put("/".join(REGISTRY_RELPATH),
                        crlf("# A\n\n<!-- GENERATED:BEGIN -->\nold\n<!-- GENERATED:END -->\n"))
        self.assertEqual(self.quiet(cmd_registry, SimpleNamespace(registry=None, json=True),
                                    str(self.root)), 0)
        self.assert_all_crlf(path, "/x:y")

    def migrate(self, *argv: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", "before")
        self.assertEqual(self.quiet(components_main,
                                    ["migrate", "--target", str(self.root), "--write", *argv]), 0)

    def test_components_migrate(self) -> None:
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        self.put(".claude/commands/a/b.md", crlf("---\ndescription: B.\n---\nRun /a:b.\n\nEnd.\n"))
        self.migrate()
        self.assert_all_crlf(self.root / ".agents/skills/a-b/SKILL.md", "name: a-b", "Run /a-b.")

    def test_components_migrate_router(self) -> None:
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        for flow in ("alfa", "beta", "gama"):
            self.put(f".agents/skills/bi-{flow}/SKILL.md",
                     crlf(f"---\nname: bi-{flow}\ndescription: Do {flow}.\n---\n\nBody.\n"))
        cites = self.put("AGENTS.md", crlf("# A\n\nUse /bi-alfa.\n"))
        self.migrate("--router", "bi")
        self.assert_all_crlf(cites, "Use /bi alfa.")
        self.assert_all_crlf(self.root / ".agents/skills/bi/references/alfa.md", "Do alfa.")


if __name__ == "__main__":
    unittest.main()
