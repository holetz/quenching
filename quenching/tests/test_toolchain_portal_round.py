"""`scripts/portal_round.py`: the throwaway store is served without a browser, and `round` without
playwright says what is missing."""
from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import http.client
import io
import pathlib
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

    def test_round_without_playwright_refuses_and_names_it(self):
        said = io.StringIO()
        with mock.patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}), \
                mock.patch.object(portal_round, "served") as served, contextlib.redirect_stderr(said):
            self.assertEqual(2, portal_round.main(["round", "#/"]))
        self.assertIn("uv run --no-project --with playwright", said.getvalue())
        served.assert_not_called()


if __name__ == "__main__":
    unittest.main()
