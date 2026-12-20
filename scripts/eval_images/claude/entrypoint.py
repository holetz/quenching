#!/usr/bin/env python3
"""Run the harness in its arguments, keeping the provider credential out of its environment.

The credential arrives as one environment variable of this process. It stays here: the harness gets a
placeholder in the same variable and `ANTHROPIC_BASE_URL` pointing at a loopback relay, which puts the
real header on the model calls and refuses every other path. The process is made non-dumpable before the
harness starts, so a shell running as the same user cannot read it back from `/proc`.
"""
from __future__ import annotations

import ctypes
import http.client
import http.server
import json
import os
import subprocess
import sys
import threading
from urllib.parse import urlsplit

PLACEHOLDER = "held-by-the-eval-entrypoint"
DEFAULT_UPSTREAM = "https://api.anthropic.com"
# How each accepted variable authenticates a request.
CREDENTIALS = {
    "ANTHROPIC_API_KEY": lambda value: ("x-api-key", value),
    "ANTHROPIC_AUTH_TOKEN": lambda value: ("Authorization", f"Bearer {value}"),
    "CLAUDE_CODE_OAUTH_TOKEN": lambda value: ("Authorization", f"Bearer {value}"),
}
MODEL_PATHS = {"POST": ("/v1/messages", "/v1/messages/count_tokens"), "GET": ("/v1/models",)}
NOT_FORWARDED = {"host", "connection", "content-length", "transfer-encoding", "authorization", "x-api-key"}
PR_SET_DUMPABLE = 4


def relay(upstream: str, header: tuple[str, str]) -> type[http.server.BaseHTTPRequestHandler]:
    """The handler that forwards the model calls to `upstream` with the real credential."""
    target = urlsplit(upstream)
    connect = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection

    class Relay(http.server.BaseHTTPRequestHandler):
        def forward(self) -> None:
            self.close_connection = True
            if urlsplit(self.path).path not in MODEL_PATHS[self.command]:
                self.send_error(403, "the eval relay forwards model calls only")
                return
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in NOT_FORWARDED}
            connection = connect(target.netloc, timeout=600)
            try:
                connection.request(self.command, target.path.rstrip("/") + self.path, body or None,
                                   {**headers, header[0]: header[1]})
                response = connection.getresponse()
            except (OSError, http.client.HTTPException) as exc:
                self.send_error(502, f"the upstream call failed: {type(exc).__name__}")
                return
            try:
                self.send_response_only(response.status)
                for name, value in response.getheaders():
                    if name.lower() not in ("connection", "transfer-encoding"):
                        self.send_header(name, value)
                self.send_header("Connection", "close")
                self.end_headers()
                while chunk := response.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException):
                pass  # the harness sees the cut stream and retries on its own
            finally:
                connection.close()

        do_GET = do_POST = forward

        def log_message(self, *_: object) -> None:
            """Stay silent: stderr belongs to the harness."""

    return Relay


def main(argv: list[str]) -> int:
    given = [name for name in CREDENTIALS if os.environ.get(name)]
    if not argv or len(given) != 1:
        wanted = ", ".join(CREDENTIALS)
        print(f"eval entrypoint: needs a command and exactly one of {wanted}; got {given or 'none'}", file=sys.stderr)
        return 2
    name = given[0]
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0):
        print("eval entrypoint: could not protect the credential from the agent's shell", file=sys.stderr)
        return 2
    upstream = os.environ.get("ANTHROPIC_BASE_URL") or DEFAULT_UPSTREAM
    handler = relay(upstream, CREDENTIALS[name](os.environ[name]))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if k not in CREDENTIALS}
    env.update({name: PLACEHOLDER, "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{server.server_port}"})
    # Claude Code refuses a temporary directory another uid created, which a bind mount under /tmp can do.
    env["CLAUDE_CODE_TMPDIR"] = os.path.join(env["HOME"], "tmp")
    os.makedirs(env["CLAUDE_CODE_TMPDIR"], exist_ok=True)
    # The operator chose this fixture: without the trust entry the project's own permission rules are ignored.
    with open(os.path.join(env["HOME"], ".claude.json"), "w", encoding="utf-8") as handle:
        json.dump({"projects": {os.getcwd(): {"hasTrustDialogAccepted": True}}}, handle)
    try:
        return subprocess.run(argv, env=env, check=False).returncode
    except OSError as exc:
        print(f"eval entrypoint: {argv[0]}: {exc.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
