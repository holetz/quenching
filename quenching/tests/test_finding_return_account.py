"""The account that reaches quenching when a finding is returned (spec 3132), read off the requests
by a local HTTP git server: the one of `gh` alone, whatever the person's git configuration says."""

import base64
import http.server
import os
import pathlib
import subprocess
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_finding_return_copy as copy_test
from test_specs_git_backend import _sh
from quenching.specs import finding_return as model
from quenching.specs.backends.base import BackendRefusal

OWN, OTHER = "gh-account", "other-account"


class Host(http.server.ThreadingHTTPServer):
    """`git http-backend` behind Basic authentication; `seen` is `(service, account)` of each
    request, None for one that named nobody."""

    daemon_threads = True

    def __init__(self, folder: str) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.seen: list[tuple[str, str | None]] = []
        # Taken now: the copy replaces the environment of this process while it runs. The host reads
        # no configuration of the person.
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_PROJECT_ROOT": folder,
                    "GIT_HTTP_EXPORT_ALL": "1"}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_) -> None:
        pass

    def answer(self) -> None:
        path, _, query = self.path.partition("?")
        service = "push" if "receive-pack" in self.path else "fetch"
        scheme, _, held = self.headers.get("Authorization", "").partition(" ")
        account = base64.b64decode(held).decode().partition(":")[0] if scheme == "Basic" else None
        self.server.seen.append((service, account))
        if account is None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="test"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        run = subprocess.run(["git", "http-backend"], input=body, capture_output=True, env={
            **self.server.env, "PATH_INFO": path, "QUERY_STRING": query, "REMOTE_USER": account,
            "REQUEST_METHOD": self.command, "CONTENT_LENGTH": str(len(body)),
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
            "GIT_PROTOCOL": self.headers.get("Git-Protocol", "")})
        head, _, content = run.stdout.partition(b"\r\n\r\n")
        rows = [row.split(": ", 1) for row in head.decode().split("\r\n") if row]
        status = next((value for key, value in rows if key == "Status"), "200")
        self.send_response(int(status.split()[0]))
        for key, value in rows:
            if key != "Status":
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = do_POST = answer


class TheAccount(copy_test.Returns):
    def setUp(self):
        super().setUp()
        backend = pathlib.Path(_sh(self.tmp, "--exec-path").strip(), "git-http-backend")
        self.assertTrue(any(backend.with_suffix(end).is_file() for end in ("", ".exe")),
                        "this test needs `git http-backend`, which git ships")
        for name in [n for n in os.environ if n.lower().endswith("_proxy")]:
            del os.environ[name]                 # restored with the rest of the environment
        self.host = Host(self.tmp)
        threading.Thread(target=self.host.serve_forever, daemon=True).start()
        self.addCleanup(self.host.server_close)
        self.addCleanup(self.host.shutdown)
        self.base = f"http://127.0.0.1:{self.host.server_port}"
        bin_dir = os.path.join(self.tmp, "bin")
        os.mkdir(bin_dir)
        gh = pathlib.Path(bin_dir, "gh")
        gh.write_text('#!/bin/sh\n[ "$1 $2 $3" = "auth git-credential get" ] || exit 0\n'
                      'cat "$HOME/gh-login" 2>/dev/null || exit 1\n', encoding="utf-8")
        gh.chmod(0o755)
        pathlib.Path(self.person, "gh-login").write_text(
            f"username={OWN}\npassword=token\n", encoding="utf-8")
        for patch in (mock.patch.object(model, "URL", f"{self.base}/home.git"),
                      mock.patch.dict(os.environ, {
                          "PATH": bin_dir + os.pathsep + os.environ["PATH"]})):
            patch.start()
            self.addCleanup(patch.stop)
        self.plant(copy_test.finding())

    def set(self, key, value):
        _sh(self.tmp, "config", "--file", self.config, "--add", key, value)

    def accounts(self, service):
        return {who for asked, who in self.host.seen if asked == service} - {None}

    def by_hand(self):
        """The accounts a plain git of this person shows to the same server."""
        subprocess.run(["git", "ls-remote", model.URL], capture_output=True, stdin=subprocess.DEVNULL,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""})
        found = self.accounts("fetch")
        self.host.seen.clear()
        return found

    def only_its_own(self):
        said = self.give()
        self.assertEqual([{"id": copy_test.F1, "copied": True, "marked": True}], said["results"])
        self.assertEqual(({OWN}, {OWN}), (self.accounts("fetch"), self.accounts("push")))

    def test_a_netrc_of_another_account(self):
        name = "_netrc" if os.name == "nt" else ".netrc"
        netrc = pathlib.Path(self.person, name)
        netrc.write_text(f"machine 127.0.0.1 login {OTHER} password x\n", encoding="utf-8")
        netrc.chmod(0o600)
        self.assertEqual({OTHER}, self.by_hand())
        self.only_its_own()

    def test_a_helper_of_another_account(self):
        self.set("credential.helper",
                 f"!f() {{ echo username={OTHER}; echo password=x; }}; f")
        self.assertEqual({OTHER}, self.by_hand())
        self.only_its_own()

    def test_a_header_of_another_account(self):
        held = base64.b64encode(f"{OTHER}:x".encode()).decode()
        self.set("http.extraHeader", f"Authorization: Basic {held}")
        self.assertEqual({OTHER}, self.by_hand())
        self.only_its_own()

    def test_a_username_a_push_option_and_a_global_hook(self):
        self.set(f"credential.{self.base}.username", OTHER)
        self.set("push.pushOption", copy_test.PLANTED[0])
        hooks = pathlib.Path(self.person, "hooks")
        hooks.mkdir()
        ran = pathlib.Path(self.person, "ran")
        for name in ("reference-transaction", "pre-push"):
            (hooks / name).write_text(f"#!/bin/sh\necho x >> '{ran}'\n", encoding="utf-8")
            (hooks / name).chmod(0o755)
        told = pathlib.Path(self.tmp, "options")
        _sh(self.home, "config", "receive.advertisePushOptions", "true")
        hook = pathlib.Path(self.home, "hooks", "post-receive")
        hook.write_text(f"#!/bin/sh\necho \"options=${{GIT_PUSH_OPTION_COUNT:-0}}\" > '{told}'\n",
                        encoding="utf-8")
        hook.chmod(0o755)
        self.set("core.hooksPath", str(hooks))
        plan = self.plan()
        ran.unlink(missing_ok=True)
        with mock.patch.object(model.GitBackend, "push"), \
                mock.patch.object(model.GitBackend, "update_finding"):      # the origin's own git
            said = self.give(plan=plan)
        self.assertTrue(said["results"][0]["copied"], said)
        self.assertEqual({OWN}, self.accounts("push"))
        self.assertEqual("options=0", told.read_text(encoding="utf-8").strip())
        self.assertFalse(ran.exists())

    def test_a_second_address_to_push_to_gets_nothing(self):
        other = pathlib.Path(self.remote).as_uri()
        tip = self.remote_tip()
        for key, value in ((f"url.{other}.insteadOf", model.URL), ("remote.origin.pushurl", other),
                           (f"url.{other}.pushInsteadOf", model.URL)):
            self.set(key, value)
        with mock.patch.object(model.GitBackend, "push"), \
                mock.patch.object(model.GitBackend, "update_finding"):
            said = self.give()
        self.assertTrue(said["results"][0]["copied"], said)
        self.assertEqual((tip, {OWN}), (self.remote_tip(), self.accounts("push")))

    def test_a_gh_with_no_account_sends_nothing_and_asks_nobody(self):
        os.unlink(os.path.join(self.person, "gh-login"))
        tip = self.tip()
        with self.assertRaises(BackendRefusal) as caught:
            self.give()
        self.assertEqual("sp-git-fetch-failed", caught.exception.err["code"])
        self.nothing_left(caught.exception.err, tip)


if __name__ == "__main__":
    unittest.main()
