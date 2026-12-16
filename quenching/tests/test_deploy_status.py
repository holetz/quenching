"""Every module's `status` answers in a target that received only that module, by CLI and by MCP."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy.cli import main as deploy_main

CQ = ".agents/quenching/bin/cq"
CATALOG = ".agents/quenching/assets/opensource/controls.json"
OWNERS = ("knowledge", "proof", "toolchain", "delivery", "security")
# The selection each target receives, and the fronts whose `status` it must answer.
SELECTIONS = {
    None: ("knowledge", "components"),
    **{front: (front,) for front in (*OWNERS, "components", "design", "ops", "opensource")},
}


class StatusPerModule(unittest.TestCase):
    def target(self) -> pathlib.Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        # `proof status` refuses before it reaches the catalog when the proof root is absent.
        (root / "tests").mkdir()
        (root / "tests" / "test_one.py").write_text("def test_one():\n    assert True\n",
                                                    encoding="utf-8")
        return root

    def deploy(self, root: pathlib.Path, modules: str | None) -> None:
        argv = ["--target", str(root), "--write", "--json"]
        if modules:
            argv += ["--modules", modules]
        with mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, deploy_main(argv))

    def cli(self, root: pathlib.Path, front: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, CQ, front, "status", "--json"], cwd=root,
                              capture_output=True, text=True, encoding="utf-8")

    def mcp(self, root: pathlib.Path, front: str) -> str:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": f"{front}_read", "arguments": {"verb": "status"}}},
        ]
        done = subprocess.run([sys.executable, CQ, "mcp"], cwd=root, capture_output=True,
                              input="".join(json.dumps(item) + "\n" for item in requests),
                              text=True, encoding="utf-8")
        replies = {reply.get("id"): reply for reply in map(json.loads, done.stdout.splitlines())}
        self.assertIn("result", replies.get(2, {}), done.stdout + done.stderr)
        return json.dumps(replies[2]["result"])

    def test_every_status_answers_with_its_module_alone(self):
        for modules, fronts in SELECTIONS.items():
            root = self.target()
            self.deploy(root, modules)
            for front in fronts:
                with self.subTest(modules=modules or "default", front=front, door="cli"):
                    done = self.cli(root, front)
                    self.assertNotIn("Traceback", done.stderr)
                    payload = json.loads(done.stdout)
                    if front in OWNERS:
                        self.assertEqual(front, payload["controls"]["owner"])
                        self.assertTrue(payload["controls"]["controls"])
                with self.subTest(modules=modules or "default", front=front, door="mcp"):
                    answer = self.mcp(root, front)
                    self.assertNotIn("mcp-core-failure", answer)
                    if front in OWNERS:
                        self.assertIn("controls", answer)

    def test_leaving_the_opensource_module_keeps_the_catalog_its_neighbours_read(self):
        root = self.target()
        self.deploy(root, "all")
        self.deploy(root, "core")
        self.assertEqual(["controls.json"],
                         [path.name for path in (root / CATALOG).parent.rglob("*") if path.is_file()])
        self.assertNotIn("Traceback", self.cli(root, "knowledge").stderr)


if __name__ == "__main__":
    unittest.main()
