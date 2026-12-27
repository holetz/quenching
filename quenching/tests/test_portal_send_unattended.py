"""The portal's background git never asks anybody for a credential (spec 2876), and what it says when a send does
not go: the cause it knows, how many writes wait, that it is still sending, and no token of the remote URL.

A local smart-HTTP remote over `git http-backend`, a fake askpass that leaves a mark: nothing leaves the machine."""
import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import _sh
from test_portal_send import SendCase
from test_portal_revisao import PORT, TOKEN
from quenching.portal import server as srv
from quenching.portal import words
from quenching.portal.panel import shown_reason
from quenching.portal.panels import portfolio
from quenching.common import git as common_git
from quenching.common.remote import without_credentials
from quenching.specs import claims, store_loan
from quenching.specs.backends.git import GitBackend


class Remote(BaseHTTPRequestHandler):
    """`git http-backend` behind Basic auth (`u`/`p`) for the services in `server.locked`."""

    def log_message(self, *args):
        pass

    def _serve(self):
        path, _, query = self.path.partition("?")
        asked = any(name in path or name in query for name in self.server.locked)
        if asked and self.headers.get("Authorization") != "Basic " + base64.b64encode(b"u:p").decode():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="test"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        env = {**os.environ, "GIT_PROJECT_ROOT": self.server.folder, "GIT_HTTP_EXPORT_ALL": "1",
               "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": self.command, "REMOTE_USER": "u",
               "CONTENT_TYPE": self.headers.get("Content-Type") or "", "CONTENT_LENGTH": str(len(body)),
               "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding") or "",
               "GIT_PROTOCOL": self.headers.get("Git-Protocol") or ""}
        out = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True, check=True).stdout
        head, _, payload = out.partition(b"\r\n\r\n")
        headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n"))
        self.send_response(int(headers.pop("Status", "200").split()[0]))
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = _serve


class Unattended(SendCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-askpass-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.mark = os.path.join(tmp, "asked")
        askpass = os.path.join(tmp, "askpass.sh")
        with open(askpass, "w") as handle:
            handle.write(f"#!/bin/sh\necho asked >> '{self.mark}'\necho nobody\n")
        os.chmod(askpass, 0o755)
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_ASKPASS": askpass, "SSH_ASKPASS": askpass,
                                           "no_proxy": "127.0.0.1", "GIT_AUTHOR_NAME": "Ana",
                                           "GIT_AUTHOR_EMAIL": "ana@example.invalid",
                                           "GIT_COMMITTER_NAME": "Ana",
                                           "GIT_COMMITTER_EMAIL": "ana@example.invalid"})
        env.start()
        self.addCleanup(env.stop)
        super().setUp()
        self.askpass = askpass

    def over_http(self, *locked, query=""):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Remote)
        server.folder, server.locked = os.path.dirname(self.remote), locked
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        _sh(self.remote, "config", "http.receivepack", "true")
        url = f"http://127.0.0.1:{server.server_address[1]}/{os.path.basename(self.remote)}{query}"
        _sh(self.a, "remote", "set-url", "origin", url)
        _sh(self.a, "config", "core.askPass", self.askpass)

    def test_a_push_that_needs_a_credential_asks_nobody(self):
        self.over_http("git-receive-pack")
        self.say("kept")
        self.settle()
        self.assertFalse(os.path.exists(self.mark), "the background push ran the askpass")
        self.assertEqual("sp-portal-auth", self.shell()["unsent"]["code"])

    def test_a_credential_helper_that_answers_alone_still_sends(self):
        self.over_http("git-receive-pack")
        _sh(self.a, "config", "credential.helper", "!f() { echo username=u; echo password=p; }; f")
        self.say("sent with the helper")
        self.settle()
        self.assertFalse(os.path.exists(self.mark))
        self.assertEqual(["sent with the helper"], self.remote_texts())

    def test_the_fetch_of_a_refresh_asks_nobody_either(self):
        self.over_http("git-upload-pack", "git-receive-pack")
        backend, err = store_loan.open_store(self.a)
        self.assertFalse(err)
        backend.read_refusal = None
        store_loan.hold(self.a, backend)
        self.addCleanup(claims.release, self.a)
        store_loan.refresh(self.a)
        self.assertIsNotNone(backend.read_refusal)
        self.assertFalse(os.path.exists(self.mark), "the background fetch ran the askpass")

    def test_the_persons_ssh_command_is_kept_and_made_batch(self):
        def ssh(env):
            with mock.patch.dict(os.environ, env), common_git.unattended():
                got = common_git.unattended_env(["git", "-C", self.a], ("push",), None)
            self.assertEqual(("0", "", "never"), (got["GIT_TERMINAL_PROMPT"], got["GIT_ASKPASS"],
                                                  got["GCM_INTERACTIVE"]))
            self.assertNotIn("SSH_ASKPASS", got)
            return got["GIT_SSH_COMMAND"]

        self.assertEqual("ssh -o BatchMode=yes", ssh({}))
        _sh(self.a, "config", "core.sshCommand", "ssh -i /k/mine")
        self.assertEqual("ssh -i /k/mine -o BatchMode=yes", ssh({}))
        self.assertEqual("my-ssh -v -o BatchMode=yes", ssh({"GIT_SSH_COMMAND": "my-ssh -v"}))
        self.assertIsNone(common_git.unattended_env(["git", "-C", self.a], ("push",), None))

    def test_the_writes_waiting_are_counted(self):
        self.refuse_pushes()
        for text in ("one", "two", "three"):
            self.say(text)
            self.settle()
        unsent = self.shell()["unsent"]
        self.assertEqual((3, "sp-portal-refused"), (unsent["writes"], unsent["code"]))

    def test_a_click_that_pushes_inside_the_request_asks_nobody(self):
        self.portal = srv.Portal(self.a, TOKEN, lender=store_loan, port=PORT,
                                 panels=[self.panel, portfolio.Portfolio(loan=store_loan)])
        self.over_http("git-receive-pack")
        with mock.patch.object(store_loan, "send_soon"):
            self.say("pending, so there is something to push")
            for route, body in (("portfolio/milestone-new", {"name": "Um", "due": "2099-01-01"}),
                                ("revisao/place", {"specs": ["1"], "milestone": "m1"})):
                status, data = self.call("POST", f"/api/panels/{route}", body)
                self.assertLess(status, 500, data)
        self.assertFalse(os.path.exists(self.mark), "a click ran the askpass")

    def test_one_answer_is_one_write_waiting(self):
        self.refuse_pushes()
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "question", "text": "qual?"})
        self.assertEqual(200, status, data)
        self.settle()
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "question", "text": "sexta",
                                             "reply": data["note"]}, actor="bruno")
        self.assertEqual(200, status, data)
        self.settle()
        self.assertEqual(2, self.shell()["unsent"]["writes"])

    def test_a_long_push_says_it_is_sending(self):
        gate, real = threading.Event(), GitBackend.push

        def held(backend, *args, **kw):
            self.assertTrue(gate.wait(30))
            return real(backend, *args, **kw)

        with mock.patch.object(GitBackend, "push", held):
            self.say("slow")
            self.assertFalse(self.shell()["unsent"]["slow"])
            with mock.patch.object(store_loan, "SLOW_AFTER", 0):
                time.sleep(0.5)
                self.assertTrue(self.shell()["unsent"]["slow"])
            gate.set()
            self.settle()

    def test_a_token_in_the_remote_url_never_reaches_the_page(self):
        self.assertEqual("https://h/r.git?access_token=***&x=1",
                         without_credentials("https://h/r.git?access_token=abc123&x=1"))
        _sh(self.a, "remote", "set-url", "origin", "http://127.0.0.1:1/r.git?access_token=abc123")
        _sh(self.a, "remote", "set-url", "origin", self.remote)
        with mock.patch.object(store_loan, "send_soon"):
            self.say("offline")
        _sh(self.a, "remote", "set-url", "origin", "http://127.0.0.1:1/r.git?access_token=abc123")
        store_loan.send_soon(self.a, 0)
        self.settle()
        shown = self.shell()
        self.assertNotIn("127.0.0.1", shown["unsent"]["message"])
        self.assertNotIn("abc123", json.dumps(shown))

    def test_a_refused_ssh_key_is_said_by_its_cause_and_never_with_the_remote_address(self):
        ssh = os.path.join(self.a, ".git", "refusing-ssh")
        with open(ssh, "w") as handle:
            handle.write("#!/bin/sh\necho 'git@forge.example: Permission denied (publickey).' >&2\nexit 255\n")
        os.chmod(ssh, 0o755)
        with mock.patch.object(store_loan, "send_soon"):
            self.say("kept")
        _sh(self.a, "remote", "set-url", "origin", "git@forge.example:acme/specs.git")
        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": ssh, "GIT_SSH_VARIANT": "simple"}):
            refused = store_loan.verb(self.a, ["push"], None)[1]["message"]
            self.assertIn("forge.example", refused)     # `cq specs` itself names the remote
            for language, said in (("pt-BR", "o remoto recusou o acesso: confira a credencial e a permissão no repositório; o detalhe está no terminal do portal"),
                                   ("en", "the remote refused the access: check the credential and the permission on the "
                                          "repository; the detail is in the portal's terminal")):
                with words.speaking(language):
                    self.assertEqual(said, shown_reason(refused, "sp-portal-auth"))
            store_loan.send_soon(self.a, 0)
            self.settle()
            shown = self.shell()
        kept = "gravado neste clone e ainda não enviado ao remoto: " + shown_reason(refused, "sp-portal-auth")
        self.assertEqual(("sp-portal-auth", kept), (shown["unsent"]["code"], shown["unsent"]["message"]))
        self.assertNotIn("forge.example", json.dumps(shown))


if __name__ == "__main__":
    unittest.main()
