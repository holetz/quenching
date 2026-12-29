"""A running `cq mcp` whose code changed on disk answers through the new code (spec 2946).

A real server over a throwaway copy of the package, its sources rewritten while it is up."""

import _paths  # noqa: F401
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.mcp import server, stale  # noqa: E402

# Appended to the catalog: what only the code on disk answers.
NEW_CODE = """

_old_call = call


def call(name, args, root):
    payload, failed = _old_call(name, args, root)
    return {**payload, "newCode": %r}, failed
"""


def children(pid):
    path = pathlib.Path(f"/proc/{pid}/task/{pid}/children")
    return path.read_text().split() if path.exists() else []


def alive(pid):
    try:
        return pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1][0] != "Z"
    except OSError:
        return False


class Server:
    def __init__(self, plugin, repo, env=None):
        self.process = subprocess.Popen(
            [sys.executable, str(plugin / "assets" / "bin" / "cq"), "mcp", "--only", "git"],
            cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env={**os.environ, **(env or {})})
        self.ids = 0
        self.request("initialize", {})

    def send(self, method, params):
        self.ids += 1
        self.process.stdin.write(json.dumps(
            {"jsonrpc": "2.0", "id": self.ids, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()

    def request(self, method, params):
        self.send(method, params)
        reply = json.loads(self.process.stdout.readline())
        assert reply["id"] == self.ids, reply
        return reply

    def call(self, tool, **arguments):
        reply = self.request("tools/call", {"name": tool, "arguments": arguments})
        if "error" in reply:
            return reply["error"], True
        result = reply["result"]
        return json.loads(result["content"][0]["text"]), result["isError"]

    def read(self):
        return self.call("git_read", verb="base")

    def write(self):
        return self.call("git_write", verb="workarea", subject="scratch", slug="probe")

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=30)
        self.process.stdout.close()


class Stale(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = pathlib.Path(temporary.name)
        self.plugin, self.repo = root / "plugin", root / "repo"
        shutil.copytree(PLUGIN_ROOT / "assets" / "bin", self.plugin / "assets" / "bin",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(PLUGIN_ROOT / "assets" / "modules.json", self.plugin / "assets")
        shutil.copy(PLUGIN_ROOT / "VERSION", self.plugin)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        self.bin = self.plugin / "assets" / "bin"
        self.catalog = self.bin / "quenching" / "mcp" / "catalog.py"
        self.original = self.catalog.read_text(encoding="utf-8")

    def server(self, env=None):
        running = Server(self.plugin, self.repo, env)
        self.addCleanup(running.close)
        return running

    def install(self, mark):
        self.catalog.write_text(self.original + NEW_CODE % mark, encoding="utf-8")

    def test_the_code_on_disk_answers_each_stale_call_and_leaves_no_child(self):
        running = self.server()
        fresh = running.read()[0]
        self.assertNotIn("serverStale", fresh)

        self.install("second")
        told = []
        for tool in (running.read, running.write):
            payload, failed = tool()
            self.assertFalse(failed, payload)
            self.assertEqual("second", payload["newCode"])
            told.append("reopen" in payload.get("serverStale", ""))
        self.assertEqual([True, False], told)   # said once per server process
        self.install("third, longer")
        self.assertEqual("third, longer", running.read()[0]["newCode"])
        # `root` goes through as written.
        self.assertEqual("third, longer",
                         running.call("git_read", verb="base", root=str(self.repo))[0]["newCode"])
        # A tool the new code does not have is the new server's own error.
        error, _ = running.call("gone_read", verb="base")
        self.assertEqual(-32602, error["code"])
        self.assertIn("reopen", error["message"])
        self.assertEqual([], children(running.process.pid))

        self.catalog.write_text(self.original, encoding="utf-8")   # rolled back, byte for byte
        self.assertEqual(fresh, running.read()[0])

    def test_a_deploy_in_progress_refuses_the_write_and_warns_the_read(self):
        running = self.server()
        self.install("half")
        (self.bin / ".deploying").touch()
        self.assert_refused(running, "a deploy is writing it")

    def test_new_code_that_cannot_run_refuses_the_write_and_warns_the_read(self):
        running = self.server()
        self.catalog.write_text("def broken(:\n", encoding="utf-8")
        self.assert_refused(running, "ended with exit")

    def test_a_server_that_is_itself_a_child_starts_no_other(self):
        running = self.server({stale.CHILD: "1"})
        self.install("again")
        self.assert_refused(running, "changed again")

    def assert_refused(self, running, why):
        payload, failed = running.write()
        self.assertTrue(failed)
        self.assertEqual("mcp-server-stale", payload["code"])
        self.assertIn(why, payload["message"])
        self.assertIn("nothing was written", payload["message"])
        self.assertIn("git workarea --help", payload["cli"])
        self.assertFalse((self.repo / ".quenching").exists())
        payload, failed = running.read()
        self.assertFalse(failed, payload)
        self.assertNotIn("newCode", payload)
        self.assertIn(why, payload["serverStale"])
        self.assertEqual([], children(running.process.pid))

    @unittest.skipUnless(os.path.isdir("/proc/self/task"), "lists children through /proc")
    def test_terminating_the_server_kills_the_child_of_a_long_call(self):
        running = self.server()
        self.catalog.write_text(self.original + "\n\ndef call(*_):\n    import time\n"
                                "    time.sleep(60)\n", encoding="utf-8")
        running.send("tools/call", {"name": "git_read", "arguments": {"verb": "base"}})
        deadline = time.monotonic() + 20
        while not (spawned := children(running.process.pid)) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(1, len(spawned))
        time.sleep(0.5)   # inside the call
        running.process.send_signal(signal.SIGTERM)
        self.assertEqual(128 + signal.SIGTERM, running.process.wait(timeout=20))
        self.assertFalse(alive(spawned[0]))


FAKE_SERVER = """
import json, sys
def line():
    return json.loads(sys.stdin.readline())
def send(message):
    print(json.dumps(message), flush=True)
send({"jsonrpc": "2.0", "id": line()["id"], "result": {}})
call = line()
send({"jsonrpc": "2.0", "id": "elicit-1", "method": "elicitation/create",
      "params": {"message": "approve?"}})
%s
"""
ANSWER = """reply = line()
send({"jsonrpc": "2.0", "id": call["id"], "result": {"content": [
    {"type": "text", "text": json.dumps(reply["result"])}], "isError": False}})"""


class Relay(unittest.TestCase):
    def guard(self, tail):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = pathlib.Path(temporary.name)
        (base / "cq").write_text(textwrap.dedent(FAKE_SERVER % tail), encoding="utf-8")
        return stale.Guard([], str(base))

    def call(self, guard, tool):
        asked = []
        session = server.Session(
            ask=lambda m: asked.append(m) or {"action": "accept", "content": {"confirm": True}},
            elicitation=True)
        message = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                   "params": {"name": tool, "arguments": {"verb": "record"}}}
        return guard.answer(message, ".", session, None), asked

    def test_the_child_question_reaches_the_client_and_the_answer_goes_back(self):
        reply, asked = self.call(self.guard(ANSWER), "specs_write")
        self.assertEqual((7, ["approve?"]), (reply["id"], asked))
        payload = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual("accept", payload["action"])

    def test_a_child_that_dies_after_the_call_never_claims_nothing_was_written(self):
        reply, _ = self.call(self.guard("sys.exit(3)"), "specs_write")
        payload = json.loads(reply["result"]["content"][0]["text"])
        self.assertIn("may have happened", payload["message"])


if __name__ == "__main__":
    unittest.main()
