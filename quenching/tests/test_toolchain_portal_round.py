"""`scripts/portal_round.py`: the throwaway store is served without a browser, and `round` without
playwright says what is missing."""
from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import http.client
import io
import os
import pathlib
import signal
import subprocess
import sys
import unittest
from unittest import mock
from urllib.parse import urlsplit

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from scripts import portal_round  # noqa: E402


def _get(url: str, path: str, cookie: str = "") -> tuple[int, str, bytes]:
    at = urlsplit(url)
    connection = http.client.HTTPConnection(at.hostname, at.port, timeout=30)
    try:
        connection.request("GET", path, headers={"Cookie": cookie} if cookie else {})
        reply = connection.getresponse()
        return reply.status, (reply.getheader("Set-Cookie") or "").split(";")[0], reply.read()
    finally:
        connection.close()


class PortalRound(unittest.TestCase):
    def test_serve_seeds_a_store_the_portal_reads_and_removes_it_after(self):
        with portal_round.served() as (project, payload):
            url = payload["url"]
            start = "/?" + urlsplit(url).query
            status, cookie, _ = _get(url, start)
            self.assertLess(status, 400)
            self.assertEqual(401, _get(url, start)[0], "the nonce works once")
            status, _, body = _get(url, "/api/panels/tarefas/board", cookie)
            self.assertEqual(200, status)
            self.assertIn(portal_round.SPECS[0].encode(), body)
            self.assertIn(b'"unsent": null', _get(url, "/api/send", cookie)[2])
            portal_round._configure(project, "en")
            self.assertIn(b'<html lang="en">', _get(url, "/", cookie)[2])
        self.assertFalse(project.exists())

    def signalled(self, signum: int, ignored: bool = False, group: bool = False) -> tuple[int | None, bool]:
        """`(exit code or None while it runs, the store is still there)` after `signum` reaches `serve`,
        alone or with its `group`."""
        before = (lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN)) if ignored else None
        served = subprocess.Popen([sys.executable, portal_round.__file__, "serve"], stdout=subprocess.PIPE,
                                  text=True, encoding="utf-8", start_new_session=True, preexec_fn=before)
        try:
            project = None
            for line in served.stdout:
                if line.startswith("project: "):
                    project = pathlib.Path(line.split(": ", 1)[1].strip())
                if line.startswith("Ctrl-C"):
                    break
            self.assertIsNotNone(project)
            if group:
                os.killpg(served.pid, signum)
            else:
                served.send_signal(signum)
            try:
                code = served.wait(timeout=3 if ignored else 30)
            except subprocess.TimeoutExpired:
                code = None
            there = project.exists()
            if code is None:
                served.terminate()
                served.wait(timeout=30)
            return code, there
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(served.pid, signal.SIGKILL)   # what is left of this test's own group
            served.wait()
            served.stdout.close()

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_hangup_stops_the_server_and_drops_the_store(self):
        self.assertEqual((0, False), self.signalled(signal.SIGHUP))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_closed_terminal_drops_the_store(self):
        self.assertEqual((0, False), self.signalled(signal.SIGHUP, group=True))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_kill_still_drops_the_store(self):
        self.assertEqual((0, False), self.signalled(signal.SIGTERM))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "the platform has no SIGHUP")
    def test_a_hangup_somebody_chose_to_ignore_keeps_serving(self):
        self.assertEqual((None, True), self.signalled(signal.SIGHUP, ignored=True))

    def test_round_without_playwright_refuses_and_names_it(self):
        said = io.StringIO()
        with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}), \
                mock.patch.object(portal_round, "served") as served, contextlib.redirect_stderr(said):
            self.assertEqual(2, portal_round.main(["round", "#/"]))
        self.assertIn("uv run --no-project --with playwright", said.getvalue())
        served.assert_not_called()


if __name__ == "__main__":
    unittest.main()
