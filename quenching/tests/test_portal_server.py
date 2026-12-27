"""The project portal's server (`quenching.portal.server`, spec 2691): the shell, the panels and every
security guarantee of `specs-portal.md` §Security guarantees, ported from `test_specs_portal.py`."""
import argparse
import contextlib
import http.client
import io
import json
import os
import pathlib
import shutil
import socket
import tempfile
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import lent
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal import words
from quenching.portal.panels.reading import shown_reason
from quenching.specs.backends.memory import MemoryBackend

TOKEN = "t0ken"
PORT = 4321
HOST = {"Host": f"127.0.0.1:{PORT}"}
AUTH = {**HOST, "X-Quenching-Token": TOKEN}
ORIGIN = {"Origin": f"http://127.0.0.1:{PORT}"}
JSON = {**AUTH, **ORIGIN, "Content-Type": "application/json"}


def busy_port(case):
    """A loopback port another socket holds, exclusively on Windows, where reuse would share it."""
    sock = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    case.addCleanup(sock.close)
    return sock.getsockname()[1]


class Lender:
    """The `portal.store` loan, recorded: which actions the server guarded and what it answered."""

    def __init__(self, blocked="", refusal=None, warning=None):
        self.blocked, self.refusal, self.warning, self.guarded = blocked, refusal, warning, []

    def writes_blocked(self):
        return self.blocked

    def guard(self, action, root):
        self.guarded.append((action, root))
        return self.warning, self.refusal


class Notes(pm.Panel):
    id, title, section, screen = "notes", "Notas", "work", True

    def __init__(self):
        self.seen = []

    def summary(self, ctx):
        return pm.Summary("attention", waiting=len(self.seen), text="notas")

    def inbox(self, ctx):
        return [pm.InboxItem(self.id, str(i), n) for i, n in enumerate(self.seen)]

    def today(self, ctx):
        return [pm.Event(f"2026-01-01T00:00:{n:02}Z", str(n)) for n in range(10)]

    def reads(self):
        return {"list": lambda ctx, q: {"notes": list(self.seen), "q": dict(q)},
                "stale": self._stale}

    def writes(self):
        return {"add": pm.Action(self._add, action="capture"),
                "free": pm.Action(lambda ctx, body: {"free": True}, action=""),
                "refuse": pm.Action(self._refuse, action="")}

    @staticmethod
    def _refuse(ctx, body):
        raise pm.Refused(409, "sp-extra", "no", {"remedy": "do y", "plan": {"id": "p2"}})

    def _add(self, ctx, body):
        if not body.get("text"):
            raise pm.Refused(400, "sp-note-empty", "a note needs text")
        self.seen.append(body["text"])
        return {"count": len(self.seen)}

    @staticmethod
    def _stale(ctx, q):
        raise pm.Refused(409, "sp-stale", "changed")


class Broken(pm.Panel):
    id, title, section = "broken", "Quebrado", "settings"

    def summary(self, ctx):
        raise RuntimeError("boom")


class Case(unittest.TestCase):
    read_only = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-portal-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.assets = pathlib.Path(self.tmp, "shell")
        (self.assets / "screens").mkdir(parents=True)
        (self.assets / "js").mkdir()
        (self.assets / "index.html").write_text("<!doctype html><title>portal</title>", "utf-8")
        (self.assets / "js" / "shell.js").write_text("export {};", "utf-8")
        (self.assets / "screens" / "notes.js").write_text("export default 1;", "utf-8")
        (self.assets / "screens" / "broken.js").write_text("export default 1;", "utf-8")
        self.root = os.path.join(self.tmp, "proj")
        os.mkdir(self.root)
        self.lender = Lender()
        self.notes = Notes()
        self.portal = srv.Portal(self.root, TOKEN, store=MemoryBackend(), lender=self.lender,
                                 read_only=self.read_only, port=PORT, nonce="n0nce",
                                 panels=[self.notes, Broken()], assets=self.assets)

    def get(self, target, headers=AUTH):
        return self.portal.handle("GET", target, headers)

    def post(self, target, body, headers=JSON):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return self.portal.handle("POST", target, headers, raw)

    def code(self, answer):
        return json.loads(answer[2]).get("code")


class ShownReason(unittest.TestCase):
    """A screen gets the sentence of a cause and none of the refusal's words; the terminal gets the words."""

    def said(self, message, code="", language="en"):
        out = io.StringIO()
        with words.speaking(language), contextlib.redirect_stderr(out):
            reason = shown_reason(message, code)
        return reason.partition(";")[0], out.getvalue()

    def test_each_cause_has_one_sentence_and_no_piece_of_the_refusal(self):
        for message, code, cause in (
                ("git@host.example: Permission denied (publickey).\nfatal: Could not read from remote repository.",
                 "sp-git-fetch-failed", "no permission"),
                ("ssh: connect to 'host.example:acme/specs.git': Could not resolve host", "", "no network to the "
                 "remote repository"),
                ("fatal: '/srv/my repos/acme specs.git' does not appear to be a git repository", "", "not found"),
                ("ssh: connect to host host.example port 22: Connection timed out", "", "the answer timed out"),
                ("! [rejected] quenching -> quenching (non-fast-forward)", "", "conflict with another write"),
                ("unexpected /srv/my repos of host.example", "", "the store refused the request"),
                ("anything at all", "sp-git-stale-write", "conflict with another write")):
            with self.subTest(message=message):
                reason, told = self.said(message, code)
                self.assertEqual(cause, reason)
                self.assertIn(" ".join(message.split()), told)

    def test_the_sentence_is_in_the_language_of_the_page_and_is_not_judged_twice(self):
        with contextlib.redirect_stderr(io.StringIO()):
            first = shown_reason("Permission denied")
        self.assertEqual("sem permissão; o detalhe está no terminal do portal", first)
        with contextlib.redirect_stderr(io.StringIO()) as out:
            self.assertEqual((first, ""), (shown_reason(first), out.getvalue()))

    def test_a_long_refusal_is_read_only_from_its_two_ends(self):
        reason, told = self.said("@/a. " * 8000 + "Connection refused")
        self.assertEqual("no network to the remote repository", reason)
        self.assertLess(len(told), 2200)


class Shell(Case):
    def test_the_shell_lists_panels_in_section_order_with_summaries_and_the_inbox(self):
        self.post("/api/panels/notes/add", {"text": "um"})
        status, headers, raw = self.get("/api/shell")
        self.assertEqual(status, 200)
        shell = json.loads(raw)
        self.assertEqual(shell["sections"], ["overview", "work", "settings"])
        self.assertEqual([p["id"] for p in shell["panels"]], ["notes", "broken"])
        self.assertEqual(shell["panels"][0]["summary"]["waiting"], 1)
        self.assertEqual(shell["panels"][0]["screen"], "/screens/notes.js")
        self.assertEqual(shell["inbox"], [{"panel": "notes", "id": "0", "title": "um",
                                           "state": "attention", "href": "", "since": "",
                                           "kind": "", "text": "", "action": {}, "unread": False}])
        self.assertEqual((shell["brand"], shell["store"]), ({"name": "proj", "logo": ""}, "memory"))
        self.assertEqual([e["title"] for e in shell["today"]], [str(n) for n in range(9, 9 - srv.MAX_TODAY, -1)])
        self.assertEqual((shell["project"], shell["read_only"]), ("proj", False))

    def test_a_failing_summary_is_that_panels_unknown_state_never_the_shells(self):
        shell = json.loads(self.get("/api/shell")[2])
        broken = shell["panels"][1]["summary"]
        self.assertEqual(broken["state"], "unknown")
        self.assertIn("RuntimeError", broken["reason"])

    def test_a_refused_inbox_leaves_the_panel_partial_and_a_refused_today_is_named_with_a_clean_reason(self):
        def refuse(ctx):
            raise pm.Refused(422, "sp-x", "https://forge.example/acme/specs.git and /opt/mirror were refused")

        self.notes.inbox = self.notes.today = refuse
        shell = json.loads(self.get("/api/shell")[2])
        self.assertTrue(shell["panels"][0]["summary"]["partial"])
        self.assertEqual([{"panel": "Notas", "reason": shown_reason("")}], shell["today_unread"])
        self.assertNotIn("today_since", shell)

    def test_a_today_that_left_events_out_says_from_what_time_it_covers(self):
        events = pm.Events()
        events.since = "2026-01-01T08:00:00Z"
        self.notes.today = lambda ctx: events
        shell = json.loads(self.get("/api/shell")[2])
        self.assertEqual("2026-01-01T08:00:00Z", shell["today_since"])
        self.assertNotIn("today_unread", shell)
        self.assertFalse(shell["panels"][0]["summary"]["partial"])

    def test_the_shell_answers_a_matching_etag_with_304_and_moves_with_content(self):
        status, headers, _ = self.get("/api/shell")
        again = self.get("/api/shell", {**AUTH, "If-None-Match": headers["ETag"]})
        self.assertEqual((again[0], again[2]), (304, b""))
        self.post("/api/panels/notes/add", {"text": "dois"})
        moved = self.get("/api/shell", {**AUTH, "If-None-Match": headers["ETag"]})
        self.assertEqual(moved[0], 200)
        self.assertNotEqual(moved[1]["ETag"], headers["ETag"])

    def test_the_frame_lists_the_same_navigation_without_asking_any_panel(self):
        with mock.patch.object(Notes, "summary", side_effect=AssertionError("read the store")), \
                mock.patch.object(Notes, "inbox", side_effect=AssertionError("read the store")):
            status, _, raw = self.get("/api/frame")
        frame, shell = json.loads(raw), json.loads(self.get("/api/shell")[2])
        self.assertEqual(200, status)
        self.assertEqual((frame["inbox"], frame["today"]), ([], []))
        self.assertEqual({(p["summary"]["state"], p["summary"]["reason"]) for p in frame["panels"]}, {("unknown", "")})
        for side in (frame, shell):
            for panel in side["panels"]:
                panel.pop("summary")
        self.assertEqual({k: frame[k] for k in frame if k not in ("inbox", "today")},
                         {k: shell[k] for k in frame if k not in ("inbox", "today")})

    def test_the_frame_waits_for_no_read_in_progress(self):
        done = threading.Event()
        with self.portal.lock:      # a slow read of another screen
            thread = threading.Thread(target=lambda: (self.get("/api/frame"), done.set()), daemon=True)
            thread.start()
            self.assertTrue(done.wait(60))

    def test_the_page_is_told_no_period_to_poll_at(self):
        self.assertNotIn("refresh_seconds", json.loads(self.get("/api/shell")[2]))

    def test_a_304_still_needs_the_token_and_the_host(self):
        tag = self.get("/api/shell")[1]["ETag"]
        self.assertEqual(self.get("/api/shell", {**HOST, "If-None-Match": tag})[0], 401)
        self.assertEqual(self.get("/api/shell", {"Host": "evil:1", "X-Quenching-Token": TOKEN,
                                                 "If-None-Match": tag})[0], 403)

    def test_a_panel_read_passes_the_query_and_carries_an_etag(self):
        status, headers, raw = self.get("/api/panels/notes/list?x=1&x=2")
        self.assertEqual((status, json.loads(raw)["q"]), (200, {"x": "2"}))
        self.assertIn("ETag", headers)

    def test_unknown_panels_reads_writes_and_routes_are_404(self):
        for target in ("/api/panels/nope/list", "/api/panels/notes/nope", "/api/nope",
                       "/api/panels/notes", "/api/panels/Notes/list", "/api/panels/notes/list/x"):
            with self.subTest(target=target):
                self.assertEqual(self.get(target)[0], 404)
        self.assertEqual(self.post("/api/panels/notes/nope", {})[0], 404)

    def test_a_refusal_raised_by_a_panel_is_its_status_and_code(self):
        answer = self.get("/api/panels/notes/stale")
        self.assertEqual((answer[0], self.code(answer)), (409, "sp-stale"))
        answer = self.post("/api/panels/notes/add", {})
        self.assertEqual((answer[0], self.code(answer)), (400, "sp-note-empty"))


class Refresh(Case):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.lender.refresh = self.asked.append

    def test_a_refresh_asks_the_store_once_and_guards_no_role(self):
        status, _, raw = self.post("/api/refresh", {})
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True}))
        self.assertEqual(([self.root], []), (self.asked, self.lender.guarded))

    def test_a_read_only_portal_refreshes_too(self):
        self.lender.blocked = "read-only store"
        self.assertEqual(200, self.post("/api/refresh", {})[0])
        self.assertEqual([self.root], self.asked)

    def test_the_pages_answer_while_it_waits_for_the_network(self):
        waiting, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        self.lender.refresh = lambda root: (waiting.set(), release.wait(60))
        thread = threading.Thread(target=self.post, args=("/api/refresh", {}), daemon=True)
        thread.start()
        self.assertTrue(waiting.wait(60))
        self.assertEqual(200, self.get("/api/panels/notes/list")[0])
        self.assertTrue(thread.is_alive())

    def test_a_store_that_did_not_answer_is_said(self):
        notice = {"code": "sp-store-read-refused", "refusal": "sp-git-fetch-failed", "message": "no"}
        self.portal.store.read_notice = lambda: notice
        self.assertEqual({**notice, "message": shown_reason("no")}, json.loads(self.post("/api/refresh", {})[2])["storeRead"])

    def test_the_gates_of_a_post_hold(self):
        for headers, status in ((HOST, 403), ({**HOST, **ORIGIN}, 401), ({**AUTH, **ORIGIN}, 415)):
            with self.subTest(status=status):
                self.assertEqual(status, self.post("/api/refresh", {}, headers)[0])
        self.assertEqual(404, self.get("/api/refresh")[0])
        self.assertEqual([], self.asked)


class Writes(Case):
    def test_a_write_runs_after_the_role_policy_of_its_action(self):
        status, _, raw = self.post("/api/panels/notes/add", {"text": "um"})
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "count": 1}))
        self.assertEqual(self.lender.guarded, [("capture", self.root)])

    def test_a_role_refusal_is_403_and_writes_nothing(self):
        self.lender.refusal = {"code": "sp-role-forbidden", "exit": 2, "message": "no"}
        status, _, raw = self.post("/api/panels/notes/add", {"text": "um"})
        self.assertEqual((status, json.loads(raw)["code"]), (403, "sp-role-forbidden"))
        self.assertNotIn("exit", json.loads(raw))
        self.assertEqual(self.notes.seen, [])

    def test_a_role_warning_rides_on_the_answer(self):
        self.lender.warning = {"why": "unknown actor"}
        self.assertEqual(json.loads(self.post("/api/panels/notes/add", {"text": "a"})[2])["roles"],
                         {"why": "unknown actor"})

    def test_a_write_with_no_role_action_skips_the_role_policy_and_keeps_the_other_gates(self):
        self.lender.refusal = {"code": "sp-role-forbidden", "exit": 2, "message": "no"}
        status, _, raw = self.post("/api/panels/notes/free", {})
        self.assertEqual((status, json.loads(raw)), (200, {"ok": True, "free": True}))
        self.assertEqual(self.lender.guarded, [])
        answer = self.post("/api/panels/notes/free", {}, {**AUTH, **ORIGIN})
        self.assertEqual((answer[0], self.code(answer)), (415, "sp-portal-content-type"))
        answer = self.post("/api/panels/notes/free", {}, {**HOST, **ORIGIN, "Content-Type": "application/json"})
        self.assertEqual(answer[0], 401)
        self.lender.blocked = "read-only"
        self.assertEqual(self.code(self.post("/api/panels/notes/free", {})), "sp-read-only")

    def test_a_refusal_with_extra_fields_carries_them_in_the_error_body(self):
        status, _, raw = self.post("/api/panels/notes/refuse", {})
        body = json.loads(raw)
        self.assertEqual((status, body["code"], body["remedy"], body["plan"]), (409, "sp-extra", "do y", {"id": "p2"}))
        self.assertFalse(body["ok"])

    def test_a_post_without_json_content_type_is_415(self):
        answer = self.post("/api/panels/notes/add", {"text": "a"}, {**AUTH, **ORIGIN})
        self.assertEqual((answer[0], self.code(answer)), (415, "sp-portal-content-type"))

    def test_a_body_above_max_body_is_413(self):
        answer = self.post("/api/panels/notes/add", b"{" + b" " * srv.MAX_BODY + b"}")
        self.assertEqual((answer[0], self.code(answer)), (413, "sp-portal-too-large"))

    def test_json_nested_too_deep_or_with_a_lone_surrogate_is_400_and_reaches_no_write(self):
        deep = b'{"text": ' + b"[" * 10_000 + b"]" * 10_000 + b"}"
        for raw in (deep, b'{"text": [[[' + b"[" * 40 + b"]" * 43 + b"}", rb'{"text": "a\ud800"}'):
            answer = self.post("/api/panels/notes/add", raw)
            self.assertEqual((answer[0], self.code(answer)), (400, "sp-portal-bad-json"))
        self.assertEqual(self.notes.seen, [])

    def test_a_body_that_is_not_a_json_object_is_400(self):
        for raw in (b"{", b"[1]", b"\xff"):
            with self.subTest(raw=raw):
                answer = self.post("/api/panels/notes/add", raw)
                self.assertEqual((answer[0], self.code(answer)), (400, "sp-portal-bad-json"))

    def test_a_read_only_store_refuses_every_write(self):
        self.lender.blocked = "the specs backend is read-only"
        answer = self.post("/api/panels/notes/add", {"text": "a"})
        self.assertEqual((answer[0], self.code(answer)), (403, "sp-read-only"))
        self.assertTrue(json.loads(self.get("/api/shell")[2])["read_only"])


class ReadOnly(Case):
    read_only = True

    def test_read_only_refuses_every_write_before_the_body_is_read(self):
        answer = self.post("/api/panels/notes/add", b"not json")
        self.assertEqual((answer[0], self.code(answer)), (403, "sp-read-only"))
        self.assertIn("--read-only", json.loads(answer[2])["message"])
        self.assertEqual((self.notes.seen, self.lender.guarded), ([], []))

    def test_reads_still_answer(self):
        self.assertEqual(self.get("/api/panels/notes/list")[0], 200)


class Gates(Case):
    def test_missing_or_wrong_token_is_401_on_every_api_route(self):
        for target in ("/api/shell", "/api/panels/notes/list"):
            for headers in (HOST, {**HOST, "X-Quenching-Token": "wrong"},
                            {**HOST, "Cookie": "qtoken=wrong"}, {**HOST, "Cookie": "\x00bad"}):
                with self.subTest(target=target, headers=headers):
                    answer = self.get(target, headers)
                    self.assertEqual((answer[0], self.code(answer)), (401, "sp-portal-token"))
        self.assertEqual(self.post("/api/panels/notes/add", {"text": "a"},
                                   {**HOST, **ORIGIN, "Content-Type": "application/json"})[0], 401)

    def test_the_cookie_carries_the_token(self):
        self.assertEqual(self.get("/api/shell", {**HOST, "Cookie": f"qtoken={TOKEN}"})[0], 200)

    def test_the_query_token_is_never_accepted(self):
        self.assertEqual(self.get(f"/api/shell?token={TOKEN}", HOST)[0], 401)
        self.assertEqual(self.get(f"/?token={TOKEN}", HOST)[0], 401)

    def test_bad_host_is_refused_even_with_a_valid_token(self):
        for host in ("evil.example:4321", "127.0.0.1:9999", ""):
            with self.subTest(host=host):
                answer = self.get("/api/shell", {"Host": host, "X-Quenching-Token": TOKEN})
                self.assertEqual((answer[0], self.code(answer)), (403, "sp-portal-bad-host"))
        self.assertEqual(self.get("/api/shell", {"Host": f"localhost:{PORT}",
                                                 "X-Quenching-Token": TOKEN})[0], 200)

    def test_bad_origin_is_refused_and_a_matching_one_passes(self):
        answer = self.get("/api/shell", {**AUTH, "Origin": "http://evil.example"})
        self.assertEqual((answer[0], self.code(answer)), (403, "sp-portal-bad-origin"))
        self.assertEqual(self.get("/api/shell", {**AUTH, **ORIGIN})[0], 200)

    def test_a_post_without_origin_is_refused_even_with_a_valid_token(self):
        answer = self.post("/api/panels/notes/add", {"text": "a"},
                           {**AUTH, "Content-Type": "application/json"})
        self.assertEqual((answer[0], self.code(answer)), (403, "sp-portal-bad-origin"))

    def test_only_get_and_post_reach_the_api_and_static_files_are_read_only(self):
        self.assertEqual(self.portal.handle("PUT", "/api/shell", AUTH)[0], 405)
        self.assertEqual(self.portal.handle("POST", "/static/js/shell.js", {**AUTH, **ORIGIN})[0], 405)

    def test_a_vanished_root_is_410(self):
        shutil.rmtree(self.root)
        answer = self.get("/api/shell")
        self.assertEqual((answer[0], self.code(answer)), (410, "sp-portal-root-missing"))


class Pages(Case):
    def test_the_nonce_trades_once_for_an_httponly_strict_cookie(self):
        status, headers, page = self.get("/?nonce=n0nce", HOST)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Set-Cookie"], f"qtoken={TOKEN}; HttpOnly; SameSite=Strict; Path=/")
        self.assertIn(b'http-equiv="refresh"', page)
        self.assertNotIn(TOKEN.encode(), page)
        self.assertEqual(self.get("/?nonce=n0nce", HOST)[0], 401)
        self.assertEqual(self.get("/?nonce=other", HOST)[0], 401)

    def test_the_page_needs_the_token_but_assets_and_screens_do_not(self):
        self.assertEqual(self.get("/", HOST)[0], 401)
        status, headers, body = self.get("/", AUTH)
        self.assertEqual((status, body[:15]), (200, b"<!doctype html>"))
        self.assertEqual(self.get("/static/js/shell.js", HOST)[0], 200)
        self.assertEqual(self.get("/screens/notes.js", HOST)[0], 200)

    def test_every_page_and_asset_carries_a_csp_with_no_inline_and_no_other_origin(self):
        for target in ("/", "/static/js/shell.js", "/screens/notes.js"):
            with self.subTest(target=target):
                headers = self.get(target)[1]
                csp = headers["Content-Security-Policy"]
                self.assertIn("default-src 'none'", csp)
                self.assertIn("script-src 'self';", csp)
                self.assertNotIn("unsafe-inline", csp)
                self.assertNotIn("http", csp)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertTrue(self.get("/static/js/shell.js")[1]["Content-Type"].startswith("text/javascript"))

    def test_a_screen_is_served_only_for_a_panel_that_declares_one(self):
        self.assertEqual(self.get("/screens/broken.js")[0], 404)  # Broken declares no screen
        self.assertEqual(self.get("/screens/nope.js")[0], 404)
        self.assertEqual(self.get("/screens/../index.html")[0], 404)

    def test_the_favicon_the_browser_asks_for_is_answered_without_a_token(self):
        status, headers, body = self.get("/favicon.ico", HOST)
        self.assertEqual((status, headers["Content-Type"]), (200, "image/svg+xml"))
        self.assertTrue(body.startswith(b"<svg "), body)
        self.assertNotIn(b"http://", body.replace(b'xmlns="http://www.w3.org/2000/svg"', b""))
        self.assertEqual(self.get("/favicon.ico", {"host": "evil.example"})[0], 403)

    def test_no_asset_escapes_the_assets_directory(self):
        pathlib.Path(self.tmp, "secret.txt").write_text("x", "utf-8")
        for target in ("/static/../secret.txt", "/static/%2e%2e/secret.txt", "/static/missing.js"):
            with self.subTest(target=target):
                self.assertEqual(self.get(target)[0], 404)

    def test_missing_assets_are_500_named(self):
        self.portal.assets = None
        answer = self.get("/", AUTH)
        self.assertEqual((answer[0], self.code(answer)), (500, "sp-portal-assets"))


class Panels(unittest.TestCase):
    def test_a_panel_that_breaks_the_contract_refuses_the_portal(self):
        class Bad(pm.Panel):
            id, title, section = "Bad", "x", "work"
        with self.assertRaises(ValueError):
            srv.Portal("/", TOKEN, panels=[Bad()])

    def test_the_shipped_panels_keep_the_contract_and_sobre_reads_the_store(self):
        portal = srv.Portal("/tmp", TOKEN, store=MemoryBackend(), port=PORT)
        self.assertIn("sobre", [p.id for p in portal.panels])
        ids = [p.id for p in portal.panels]
        self.assertEqual(ids.index("tarefas") + 1, ids.index("okrs"))
        info = json.loads(portal.handle("GET", "/api/panels/sobre/info", AUTH)[2])
        self.assertEqual((info["path"], info["backend"]), ("/tmp", MemoryBackend.name))
        self.assertIn("version", info)

    def test_the_server_never_imports_the_specs_pillar(self):
        for module in (srv, pm):
            text = pathlib.Path(module.__file__).read_text("utf-8")
            self.assertNotIn("from quenching.specs", text)
            self.assertNotIn("import quenching.specs", text)


class Command(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(srv, "assets_dir", return_value=pathlib.Path("/"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_without_the_assets_the_command_refuses(self):
        with mock.patch.object(srv, "assets_dir", return_value=None):
            code, body = self.run_cmd(self.args())
        self.assertEqual((code, body["code"]), (2, "sp-portal-assets"))

    def args(self, **over):
        return argparse.Namespace(**{"host": "127.0.0.1", "port": 0, "read_only": False,
                                     "open": False, "json": True, **over})

    def run_cmd(self, args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = srv.cmd_serve(args)
        return code, json.loads(out.getvalue())

    def test_a_non_loopback_host_is_refused_before_binding(self):
        with mock.patch.object(srv, "make_server") as made:
            code, body = self.run_cmd(self.args(host="0.0.0.0"))
        self.assertEqual((code, body["code"]), (2, "sp-serve-host"))
        made.assert_not_called()

    def test_without_the_store_loan_the_command_refuses(self):
        with mock.patch.object(srv, "borrow", return_value=None):
            code, body = self.run_cmd(self.args())
        self.assertEqual((code, body["code"]), (2, "portal-no-store"))

    def test_a_busy_port_is_a_refusal_with_json_and_exit_2(self):
        port = busy_port(self)
        lender = mock.Mock(open_store=mock.Mock(return_value=(MemoryBackend(), {})))
        with mock.patch.object(srv, "borrow", return_value=lender):
            code, body = self.run_cmd(self.args(port=port))
        self.assertEqual((code, body["code"], body["port"]), (2, "sp-serve-bind", port))

    def test_the_cli_lends_the_store_and_the_url_carries_the_nonce_never_the_token(self):
        from quenching.specs import store_loan
        lent._LENT["portal.store"] = "quenching.specs.store_loan"
        self.addCleanup(lent._LENT.pop, "portal.store", None)
        opened = []
        backend = MemoryBackend()
        # The real one turns on process-wide state (deferred lookups, kept claims, a refresh thread)
        # that only a process ending with the server may hold.
        with mock.patch.object(store_loan, "open_store", return_value=(backend, {})), \
                mock.patch.object(store_loan, "serve_in_background") as background, \
                mock.patch("webbrowser.open", side_effect=opened.append), \
                mock.patch("http.server.ThreadingHTTPServer.serve_forever",
                           side_effect=KeyboardInterrupt):
            code, body = self.run_cmd(self.args(open=True))
        self.assertEqual(code, 0)
        self.assertEqual(opened, [body["url"]])
        self.assertIn("?nonce=", body["url"])
        self.assertTrue(body["writable"])
        background.assert_called_once_with(mock.ANY, backend)


class Socket(unittest.TestCase):
    def test_a_real_socket_serves_the_shell_and_rejects_a_forged_host(self):
        server = srv.make_server("/tmp", store=MemoryBackend(), token=TOKEN)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.portal.port

        def call(headers, path="/api/shell"):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            self.addCleanup(conn.close)
            conn.request("GET", path, headers=headers)
            reply = conn.getresponse()
            return reply.status, reply.read()

        status, body = call({"Host": f"127.0.0.1:{port}", "X-Quenching-Token": TOKEN})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["panels"][0]["id"], "inicio")
        self.assertEqual(call({"Host": "evil:1", "X-Quenching-Token": TOKEN})[0], 403)

    def test_after_a_413_the_connection_closes_instead_of_reading_the_rest_as_a_request(self):
        server = srv.make_server("/tmp", store=MemoryBackend(), token=TOKEN)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.portal.port
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(conn.close)
        headers = {"Host": f"127.0.0.1:{port}", "X-Quenching-Token": TOKEN, "Content-Type": "application/json",
                   "Origin": f"http://127.0.0.1:{port}"}
        conn.request("POST", "/api/send", body=b"x" * (2 * srv.MAX_BODY), headers=headers)
        reply = conn.getresponse()
        self.assertEqual((413, "close"), (reply.status, reply.headers["Connection"]))
        reply.read()
        conn.request("GET", "/api/shell", headers=headers)      # http.client opens a new connection
        self.assertEqual(200, conn.getresponse().status)


if __name__ == "__main__":
    unittest.main()
