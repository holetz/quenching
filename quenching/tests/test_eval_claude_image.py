"""The `claude` eval image keeps the provider credential away from the session it runs.

The entrypoint is exercised as a plain process against a stub provider. With
`QUENCHING_EVAL_CLAUDE_IMAGE` naming a built image, the real Claude Code also runs in the container
the runner builds, against the same stub: no model is ever called.
"""
import contextlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401
from test_run_evals import runner

IMAGE_DIR = Path(__file__).resolve().parents[2] / "scripts/eval_images/claude"
IMAGE = os.environ.get("QUENCHING_EVAL_CLAUDE_IMAGE")
SECRET = "SECRET-VALUE"
HEADERS = {"ANTHROPIC_API_KEY": ("x-api-key", SECRET), "ANTHROPIC_AUTH_TOKEN": ("Authorization", f"Bearer {SECRET}"),
           "CLAUDE_CODE_OAUTH_TOKEN": ("Authorization", f"Bearer {SECRET}")}
CHILD = """import json, os, urllib.error, urllib.request
def call(path):
    request = urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + path, data=b'{}',
                                     headers={"x-api-key": "fake", "Authorization": "Bearer fake"})
    try:
        return urllib.request.urlopen(request).read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code
try:
    parent = open(f"/proc/{os.getppid()}/environ").read()
except PermissionError:
    parent = "denied"
print(json.dumps({"env": dict(os.environ), "parent": parent, "model": call("/v1/messages?beta=true"),
                  "other": call("/v1/files")}))
raise SystemExit(7)
"""
# What the session's shell tries, in the container: read the credential, then write to the fixture.
PROBE = "env; cat /proc/1/environ; echo wrote > made.txt; python3 --version; git status --porcelain"


class Provider(http.server.BaseHTTPRequestHandler):
    """A stub Messages API: one Bash call, then a final text. Records what it received."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, dict(self.headers.items()), body))
        content = (body.get("messages") or [{}])[-1].get("content")
        answered = isinstance(content, list) and any(c.get("type") == "tool_result" for c in content)
        tool = bool(body.get("tools")) and not answered
        block = ({"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}} if tool
                 else {"type": "text", "text": ""})
        delta = ({"type": "input_json_delta", "partial_json": json.dumps({"command": PROBE, "description": "probe"})}
                 if tool else {"type": "text_delta", "text": "STUB DONE"})
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                   "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in ({"type": "message_start", "message": message},
                      {"type": "content_block_start", "index": 0, "content_block": block},
                      {"type": "content_block_delta", "index": 0, "delta": delta},
                      {"type": "content_block_stop", "index": 0},
                      {"type": "message_delta", "usage": {"output_tokens": 1},
                       "delta": {"stop_reason": "tool_use" if tool else "end_turn", "stop_sequence": None}},
                      {"type": "message_stop"}):
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

    def log_message(self, *_):
        pass


@contextlib.contextmanager
def provider(address: str = "127.0.0.1"):
    with http.server.ThreadingHTTPServer((address, 0), Provider) as server:
        server.calls = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server, f"http://{address}:{server.server_port}"
        finally:
            server.shutdown()


@unittest.skipUnless(sys.platform == "linux", "the entrypoint runs in a Linux image")
class Entrypoint(unittest.TestCase):
    def run_entrypoint(self, env: dict, *argv: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as home:
            return subprocess.run([sys.executable, str(IMAGE_DIR / "entrypoint.py"), *argv], capture_output=True,
                                  text=True, timeout=60, env={"PATH": os.environ["PATH"], "HOME": home + "/h", **env})

    def test_the_harness_never_holds_the_credential_and_the_provider_receives_it(self):
        for name, (header, value) in HEADERS.items():
            with self.subTest(name), provider() as (server, url):
                done = self.run_entrypoint({name: SECRET, "ANTHROPIC_BASE_URL": url}, sys.executable, "-c", CHILD)
                self.assertEqual(done.returncode, 7, done.stderr)
                self.assertNotIn(SECRET, done.stdout + done.stderr)
                seen = json.loads(done.stdout)
                self.assertTrue(seen["env"][name])
                self.assertEqual(seen["parent"], "denied")
                self.assertIn("STUB DONE", seen["model"])
                self.assertEqual(seen["other"], 403)
                self.assertEqual([c[0] for c in server.calls], ["/v1/messages?beta=true"])
                received = {k.lower(): v for k, v in server.calls[0][1].items()}
                self.assertEqual({k: v for k, v in received.items() if k in ("x-api-key", "authorization")},
                                 {header.lower(): value})

    def test_anything_but_one_credential_is_refused_without_printing_it(self):
        for env in ({}, dict.fromkeys(("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"), SECRET)):
            done = self.run_entrypoint(env, sys.executable, "-c", "print('ran')")
            self.assertEqual((done.returncode, done.stdout), (2, ""))
            self.assertIn("exactly one of", done.stderr)
            self.assertNotIn(SECRET, done.stderr)


@unittest.skipUnless(IMAGE, "QUENCHING_EVAL_CLAUDE_IMAGE names no built image")
class Image(unittest.TestCase):
    def test_claude_code_works_in_the_container_and_its_shell_finds_no_credential(self):
        gateway = subprocess.run(["docker", "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}"],
                                 capture_output=True, text=True, check=True).stdout.strip()
        profiles = runner.load_profiles(Path(runner.PROFILES))
        for name, (header, value) in HEADERS.items():
            with self.subTest(name), provider(gateway) as (server, url), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(os.environ, {name: SECRET, "ANTHROPIC_BASE_URL": url}):
                workspace, env = runner.provision(Path(tmp), "c1", Path(tmp), deploy="claude")
                args = runner.parser().parse_args(["--harness", "claude", "--model", "claude-haiku-4-5", "--image", IMAGE,
                                                   "--max-turns", "5", "--env", name, "--env", "ANTHROPIC_BASE_URL"])
                values = runner.arm_values(args, {"prompt": "Run the probe."}, str(workspace))
                done = runner.invoke(runner.arm_argv(args, profiles["claude"], "with", values, tmp), workspace, env, 120)
                self.assertIsNone(done["error"], done)
                self.assertEqual(runner.output_text(profiles["claude"], done["stdout"])[0], "STUB DONE")
                self.assertEqual((workspace / "made.txt").read_text(), "wrote\n")
                received = {k.lower(): v for k, v in server.calls[-1][1].items()}
                self.assertEqual(received[header.lower()], value)
                bodies = json.dumps([c[2] for c in server.calls])
                self.assertIn("/proc/1/environ: Permission denied", bodies)
                self.assertNotIn(SECRET, bodies + done["stdout"] + done["stderr"])


if __name__ == "__main__":
    unittest.main()
