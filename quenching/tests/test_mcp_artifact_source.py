"""A tool call has no stdin: a verb whose source is stdin asks for another, and stores nothing."""
from __future__ import annotations

import io
import json
import os
import pathlib
import re
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.commands import cli
from test_specs_git_backend import GitStoreFixture

CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"


class LocalStore(GitStoreFixture):
    """A git store on a local bare remote, driven by the real server over stdio."""

    def setUp(self):
        super().setUp()
        self.path = self.clone("work")
        os.makedirs(os.path.join(self.path, ".claude"))
        with open(os.path.join(self.path, ".claude", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)

    def mcp(self, tool: str, *calls: dict) -> list[dict]:
        """One server process; the payload of each call, in order."""
        lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18"}}]
        lines += [{"jsonrpc": "2.0", "id": n, "method": "tools/call",
                   "params": {"name": tool, "arguments": call}} for n, call in enumerate(calls, 1)]
        done = subprocess.run([sys.executable, str(CQ), "--root", self.path, "mcp"],
                              input="".join(json.dumps(line) + "\n" for line in lines),
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, done.returncode, done.stderr)
        replies = sorted(map(json.loads, done.stdout.splitlines()), key=lambda r: r["id"])
        return [json.loads(r["result"]["content"][0]["text"]) for r in replies[1:]]


class TheArtifactSource(LocalStore):
    def setUp(self):
        super().setUp()
        pathlib.Path(self.path, "map.txt").write_text("the map\n", encoding="utf-8")
        [first] = self.mcp("specs_write", self.write(from_path="map.txt"))
        self.assertEqual((True, 8), (first["ok"], first.get("bytes")), first)

    def write(self, **extra) -> dict:
        return {"verb": "artifact_write", "name": "map.md", **extra}

    def stored(self) -> str:
        [got] = self.mcp("specs_read", {"verb": "artifact_read", "name": "map.md"})
        return got["text"]

    def test_a_call_without_a_source_keeps_the_stored_text(self):
        for extra in ({}, {"from_path": "-"}, {"from_path": ""}, {"from_path": None},
                      *([] if os.name == "nt" else [{"from_path": "/dev/stdin"}])):
            with self.subTest(extra):
                [got] = self.mcp("specs_write", self.write(**extra))
                self.assertFalse(got["ok"], got)
                self.assertEqual("mcp-bad-arguments", got["code"])
                self.assertIn("`from_path` is required", got["message"])
                self.assertIn("pass its path", got["message"])
                self.assertEqual("the map\n", self.stored())

    def test_the_schema_requires_the_source(self):
        [got] = self.mcp("specs_write", {"verb": "help", "of": "artifact_write"})
        schema = got["verbs"][0]["inputSchema"]
        self.assertEqual(["name", "from_path"], schema["required"])
        self.assertNotIn("stdin", schema["properties"]["from_path"]["description"])

    def cli(self, *argv: str, stdin: str = "") -> int:
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), \
                mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            return cli.main(["--root", self.path, "artifact", "write", "--name", "map.md", *argv])

    def test_the_cli_refuses_an_empty_stdin_and_takes_an_empty_file(self):
        for argv in ((), ("--from", "-")):
            self.assertEqual(2, self.cli(*argv))
            self.assertEqual("the map\n", self.stored())
        self.assertEqual(0, self.cli(stdin="new\n"))
        self.assertEqual("new\n", self.stored())
        empty = pathlib.Path(self.path, "empty.txt")
        empty.touch()
        self.assertEqual(0, self.cli("--from", str(empty)))
        self.assertEqual("", self.stored())


class TheLeakScan(LocalStore):
    def test_no_scan_of_an_empty_push_answers_clean(self):
        [got] = self.mcp("security_read", {"verb": "leak", "pre_push": True, "generic_only": True})
        self.assertFalse(got["ok"], got)

    def test_both_refusals_name_the_command_that_works(self):
        """The printed command is run as printed, with the stdin line the message describes."""
        refusals = self.mcp("security_read", {"verb": "leak", "pre_push": True}, {"verb": "leak"})
        self.commit("clean\n")
        clean = self.sha()
        self.commit("hidden \u200b character\n")
        for got in refusals:
            with self.subTest(got["message"]):
                self.assertFalse(got["ok"], got)
                [command] = re.findall(r"`(cq [^`]+)`", got["message"])
                self.assertIn("`<local ref> <local sha> <remote ref> <remote sha>`", got["message"])
                self.assertEqual(0, self.run_printed(command, clean))
                self.assertEqual(1, self.run_printed(command, self.sha()))

    def commit(self, text: str) -> None:
        pathlib.Path(self.path, "note.txt").write_text(text, encoding="utf-8")
        for argv in (("add", "note.txt"), ("commit", "--quiet", "-m", "note")):
            subprocess.run(["git", *argv], cwd=self.path, check=True)

    def sha(self) -> str:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.path, check=True,
                              capture_output=True, text=True).stdout.strip()

    def run_printed(self, command: str, sha: str) -> int:
        done = subprocess.run([sys.executable, str(CQ), *command.split()[1:]], cwd=self.path,
                              input=f"refs/heads/x {sha} refs/heads/x {'0' * 40}\n",
                              capture_output=True, text=True, encoding="utf-8")
        self.assertIn("leak gate (pre-push)", done.stdout, done.stderr)
        return done.returncode


if __name__ == "__main__":
    unittest.main()
