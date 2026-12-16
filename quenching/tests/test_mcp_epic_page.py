"""`next` of an epic pages its ready members: following `nextOffset` reaches every one, once."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli
from test_specs_git_backend import GitStoreFixture

CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"


def doc(title: str, extra: str = "", tasks: str = "") -> str:
    return f"---\ntitle: {title}\ndate: 2026-12-16\n{extra}---\n\n## Problem\n\nOne.\n{tasks}"


class TheEpicPages(GitStoreFixture):
    """A git store on a local bare remote: epic 1 and its four ready members, 2 to 5."""

    def setUp(self):
        super().setUp()
        self.path = self.clone("work")
        os.makedirs(os.path.join(self.path, ".claude"))
        with open(os.path.join(self.path, ".claude", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)
        backend = GitBackend(self.path)
        backend.create_spec("plans", doc("Epic", "workItemType: epic\n", "\n## Tasks\n\n"))
        for n in range(2, 6):
            backend.create_spec("plans", doc(f"Member {n}", "approved: yes\n"))
        git_mod._STORES.clear()   # each command is its own process: no store read before the creates
        for n in range(2, 6):
            code, linked = self.cli("link", "add", "1", str(n))
            self.assertEqual(0, code, linked)

    def cli(self, *argv: str) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def mcp(self, **args) -> dict:
        """The payload of one `specs_read(verb="next")`, from the real server over stdio."""
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18"}},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "specs_read", "arguments": {"verb": "next", **args}}}]
        done = subprocess.run([sys.executable, str(CQ), "--root", self.path, "mcp"],
                              input="".join(json.dumps(line) + "\n" for line in lines),
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, done.returncode, done.stderr)
        [reply] = [r for r in map(json.loads, done.stdout.splitlines()) if r["id"] == 2]
        return json.loads(reply["result"]["content"][0]["text"])

    def test_the_pages_reach_every_member_once(self):
        seen, offset = [], 0
        while offset is not None and len(seen) < 8:
            page = self.mcp(epic=1, limit=2, offset=offset)
            self.assertEqual((2, 4), (page["count"], page["readyTotal"]))
            seen += [row["spec"] for row in page["ready"]]
            offset = page["nextOffset"]
        self.assertEqual([2, 3, 4, 5], sorted(map(int, seen)))

    def test_the_default_page_names_no_next_one(self):
        page = self.mcp(epic=1)
        self.assertEqual((4, 4, None), (page["count"], page["readyTotal"], page["nextOffset"]))

    def test_the_cli_pages_alike_and_without_a_page_answers_as_before(self):
        _, page = self.cli("next", "--epic", "1", "--limit", "3", "--offset", "3")
        self.assertEqual((1, 4, None), (page["count"], page["readyTotal"], page["nextOffset"]))
        _, whole = self.cli("next", "--epic", "1")
        self.assertEqual(4, whole["count"])
        self.assertNotIn("nextOffset", whole)

    def test_an_offset_outside_an_epic_is_refused(self):
        code, refused = self.cli("next", "--front", "--offset", "2")
        self.assertEqual((2, "sp-bad-offset"), (code, refused["code"]))


if __name__ == "__main__":
    unittest.main()
