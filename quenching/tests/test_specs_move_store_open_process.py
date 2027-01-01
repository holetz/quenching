"""An MCP server that was open while the specs moved writes nothing on the store that was left, in the
clone that moved them and in another one, which still names it."""
import json
import shutil
import subprocess
import sys
import time
import unittest

import _paths  # noqa: F401
from _move_repo import MoveRepo
from _pg_repo import CQ

from quenching.specs.backends.git import TIP_MEMO_S

OTHER = {"git": "postgres", "postgres": "git"}
WRITES = (
    ("specs_write", {"verb": "section_write", "spec": "1", "heading": "Problem", "body": "late\n"}),
    ("specs_write", {"verb": "discover", "spec": "1", "text": "decision: late"}),
    ("specs_write", {"verb": "create", "name": "late", "title": "Late", "sections": [{"heading": "Problem", "body": "late\n"}]}),
    ("specs_write", {"verb": "milestone_set", "milestone": "m1", "name": "Late"}),
    ("specs_write", {"verb": "finding_new", "title": "Late", "severity": "low", "effect": "e",
                     "recommendation": "r", "stage": "build"}),
    ("config_write", {"verb": "set", "layer": "branch", "key": "specs.subjects", "value": '{"late": {"name": "Late", "description": "Late"}}'}),
    ("specs_external", {"verb": "claim_acquire", "claim_id": "1"}),
    ("specs_external", {"verb": "push"}))


class Server:
    """A real `cq mcp` over its pipes."""

    def __init__(self, root: str) -> None:
        self.asked = 0
        self.process = subprocess.Popen([sys.executable, CQ, "mcp", "--root", root], cwd=root, text=True,
                                        encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
        self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "test", "version": "1"}})

    def ask(self, method: str, params: dict) -> dict:
        self.asked += 1
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.asked, "method": method,
                                             "params": params}) + "\n")
        self.process.stdin.flush()
        for line in self.process.stdout:
            said = json.loads(line)
            if said.get("id") == self.asked:
                return said["result"]
        raise AssertionError("the server is gone")

    def call(self, tool: str, arguments: dict) -> dict:
        return json.loads(self.ask("tools/call", {"name": tool, "arguments": arguments})["content"][0]["text"])

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait(30)
        self.process.stdout.close()


class OpenProcess(MoveRepo):
    def another_clone(self) -> str:
        """A clone with the file of before the move, which its own branch keeps."""
        other = self.top / "other"
        self.git("clone", "-q", str(self.origin), str(other), cwd=self.top)
        for key, value in (("user.name", "Bia"), ("user.email", "bia@example.com")):
            self.git("config", key, value, cwd=other)
        shutil.copy(self.repo / ".agents" / "quenching.json", other / ".agents" / "quenching.json")
        return str(other)

    def serve(self, root: str) -> Server:
        """A server that has read and written the store before the move."""
        server = Server(root)
        self.addCleanup(server.close)
        said = server.call("specs_read", {"verb": "list", "phase": "all"})
        self.assertEqual(4, len(said.get("specs", ())), said)
        return server

    def held(self, kind: str):
        """Everything of one store that another clone can see."""
        if kind == "git":
            return self.git("for-each-ref", cwd=self.origin)
        return self.ask("select jsonb_build_array((select to_jsonb(r) from quenching.repository r where r.name = {name}), "
                        + ", ".join(f"(select jsonb_agg(to_jsonb(x) order by to_jsonb(x)::text) from quenching.{table} x "
                                    "where x.repository = {name})" for table in (
                                        "spec", "spec_section", "store_file", "store_log", "claim", "event")) + ")")

    def start(self, left: str) -> tuple[Server, Server]:
        """A server in the clone that moves the specs, and one in another clone; then the move."""
        other = self.another_clone()
        here, there = self.serve(self.root), self.serve(other)
        self.move(OTHER[left], "--write")
        time.sleep(TIP_MEMO_S)      # a read may still answer from the tip this long
        self.kept = self.held(left)
        return here, there

    def call(self, left: str, server: Server, tool: str, arguments: dict) -> dict:
        said = server.call(tool, arguments)
        self.assertNotIn(said.get("code"), ("mcp-bad-arguments", "cq-config-value-invalid"), said)
        self.assertEqual(self.kept, self.held(left), (arguments, said))
        return said

    def follows(self, left: str, server: Server) -> None:
        """One refusal that names the new store, and then every write is there: its file names it."""
        said = self.call(left, server, "specs_read", {"verb": "list"})
        self.assertEqual(("sp-store-moved", OTHER[left]), (said["code"], said["other"]))
        for tool, arguments in WRITES:
            with self.subTest(here=arguments["verb"]):
                self.assertTrue(self.call(left, server, tool, arguments)["ok"])
        files = self.whole(OTHER[left]).files
        self.assertIn(b"decision: late", files["specs/1.md"])
        self.assertIn(b"late", files["quenching.json"])
        self.assertIn("specs/5.md", files)
        listed = self.cq("specs", "list")[1]["specs"]           # by a new process
        self.assertIn("Late", [spec["title"] for spec in listed])

    def test_on_the_branch(self):
        here, there = self.start("git")
        # A clone that read the branch moments ago keeps its write, which the branch never takes.
        for verb in ("section_write", "discover"):
            arguments = next(given for _, given in WRITES if given["verb"] == verb)
            self.call("git", there, "specs_write", arguments)
        for tool, arguments in WRITES[2:]:
            with self.subTest(there=arguments["verb"]):
                said = self.call("git", there, tool, arguments)
                self.assertFalse(said["ok"], said)
                self.assertIn("moved to the `postgres` store", said["message"])
        self.follows("git", here)

    def test_in_the_database(self):
        self.move("postgres", "--write")
        here, there = self.start("postgres")
        for tool, arguments in (("specs_read", {"verb": "list"}), *WRITES):
            with self.subTest(there=arguments["verb"]):
                said = self.call("postgres", there, tool, arguments)
                self.assertFalse(said["ok"], said)
                self.assertIn("moved to the `git` store", said["message"])
        self.follows("postgres", here)


if __name__ == "__main__":
    unittest.main()
