"""A host that mounts the portal (`quenching.portal.host`, spec 3078): the two ways in, what an extension serves, what a
person may do, and what never passes from one person to another."""
import asyncio
import contextlib
import email
import io
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_server as base
from test_specs_lost_config import STRICT, Hosted
from test_specs_notes import Store
from quenching.common import lent
from quenching.portal import extension as ex
from quenching.portal import host
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import all_panels
from quenching.specs import directory, store_loan
from quenching.specs.backends.base import READING_ONLY, BackendRefusal, refuse_write
from quenching.specs.backends.memory import MemoryBackend

REPO = pathlib.Path(__file__).resolve().parents[2]
JSON = {"Content-Type": "application/json"}
WHO = "X-Who"


class Token:
    """A credential that is an object of the host's."""


class Jobs(pm.Panel):
    """An extension's panel that keeps what it was asked and by whom."""

    id, title, section, order = "jobs", "Jobs", "engineering", 1

    def __init__(self):
        self.asked, self.wrote, self.renewed = [], [], []

    def summary(self, ctx):
        self.asked.append(ctx)
        return pm.Summary("attention", waiting=1, text=ctx.caller.id if ctx.caller else "here")

    def inbox(self, ctx):
        return [pm.InboxItem("jobs", "1", "Failed run", action={"label": "Repair", "write": "repair"})]

    def renew(self, ctx):
        self.renewed.append(ctx.caller and ctx.caller.id)

    def reads(self):
        return {"list": self.list, "boom": self.boom, "odd": lambda ctx, q: {"n": float("nan")}}

    def writes(self):
        return {"repair": pm.Action(self.repair, "acme:operate"), "loose": pm.Action(self.repair, ""),
                "stamp": pm.Action(self.repair, "acme:operate", also=("approve",)), "plan": pm.Action(self.repair, "plan")}

    @staticmethod
    def list(ctx, query):
        return {"who": ctx.caller and ctx.caller.id, "store": ctx.store, "read_only": ctx.read_only}

    @staticmethod
    def boom(ctx, query):
        raise RuntimeError("token=abc")

    def repair(self, ctx, body):
        self.wrote.append((ctx.caller and ctx.caller.id, body))
        return {"n": len(self.wrote)}


class Lender(base.Lender):
    """The loan of `test_portal_server`, which also records who each request was answered for."""

    def __init__(self):
        super().__init__()
        self.acted, self.sent = [], []

    @contextlib.contextmanager
    def acting(self, caller, person=""):
        self.acted.append((caller, person))
        yield

    def send_soon(self, root, delay=None):
        self.sent.append(root)


@contextlib.contextmanager
def checked():
    """As `host.respond` leaves a request whose header lines `host.StrictHeaders` read."""
    token = srv._CHECKED.set(True)
    try:
        yield
    finally:
        srv._CHECKED.reset(token)


class Case(base.Case):
    """The core of `test_portal_server` (`notes`, `broken`) with the extension `acme` beside it."""

    people = {"ana": pm.Caller("ana", {"acme:operate"}, person="ana"), "bia": pm.Caller("bia")}

    def setUp(self):
        super().setUp()
        self.lender = Lender()
        self.jobs = Jobs()
        (pathlib.Path(self.tmp) / "jobs.js").write_text("export default 2;", "utf-8")
        (pathlib.Path(self.tmp) / "jobs.css").write_text("p{}", "utf-8")
        (pathlib.Path(self.tmp) / "common.js").write_text("export {};", "utf-8")
        self.jobs.screen, self.jobs.style = (pathlib.Path(self.tmp) / name for name in ("jobs.js", "jobs.css"))
        said = contextlib.redirect_stderr(io.StringIO())
        self.said = said.__enter__()
        self.addCleanup(said.__exit__, None, None, None)

    def extension(self, *panels, **over):
        return ex.Extension("acme", ex.CONTRACT, panels or (self.jobs,), (ex.Section("engineering", "Engineering"),),
                            {"common.js": pathlib.Path(self.tmp) / "common.js"}, **over)

    def make(self, *panels, **over):
        given = {"store": MemoryBackend(), "lender": self.lender, "port": base.PORT, "nonce": "n0nce",
                 "panels": [self.notes, base.Broken()], "assets": self.assets, "extensions": [self.extension(*panels)]}
        return srv.Portal(self.root, **{**given, **over})

    def embedded(self, *panels, **over):
        return self.make(*panels, caller=lambda request: self.people.get(request.headers.get("x-who")), **over)

    def ask(self, portal, target, who="ana", body=None, **headers):
        method = "GET" if body is None else "POST"
        given = {WHO: who, **JSON, **headers} if who else {**JSON, **headers}
        with checked():
            status, head, raw = portal.handle(method, target, given, b"" if body is None else json.dumps(body).encode())
        return status, json.loads(raw) if head["Content-Type"].startswith("application/json") and raw else raw


class WaysIn(Case):
    def test_a_portal_with_no_way_in_or_with_both_refuses_to_run(self):
        for given in ({}, {"token": ""}, {"token": "t", "caller": lambda request: None}, {"caller": "ana"}):
            with self.subTest(given=given), self.assertRaises(ex.HostRefused) as refused:
                self.make(**given)
            self.assertEqual("sp-portal-no-gate", refused.exception.code)

    def test_a_token_never_leaves_loopback(self):
        with self.assertRaises(ex.HostRefused) as refused:
            self.make(token="t", host="0.0.0.0")
        self.assertEqual("sp-serve-host", refused.exception.code)

    def test_a_store_that_cannot_tell_people_apart_refuses(self):
        with self.assertRaises(ex.HostRefused):
            self.make(caller=lambda request: None, lender=base.Lender())

    def test_every_route_asks_who_is_calling_and_nobody_is_a_401(self):
        portal = self.embedded()
        for target in ("/", "/static/js/shell.js", "/screens/notes.js", "/screens/jobs.js", "/extensions/acme/common.js",
                       "/favicon.ico", "/brand/brand.css", "/api/frame", "/api/shell", "/api/panels/jobs/list", "/nope",
                       "/?nonce=n0nce"):
            for who in ("", "stranger"):
                with self.subTest(target=target, who=who):
                    status, body = self.ask(portal, target, who, **{"X-Quenching-Token": "", "Cookie": "qtoken="})
                    self.assertEqual((401, "sp-portal-no-caller"), (status, body["code"]))
        for target in ("/api/refresh", "/api/send", "/api/panels/jobs/repair"):
            self.assertEqual(401, self.ask(portal, target, "stranger", {})[0])
        self.assertEqual(([], []), (self.jobs.wrote, self.lender.acted))

    def test_an_answer_that_is_no_caller_or_a_failure_of_the_host_lets_nobody_in(self):
        for answer in (True, "ana", {"id": "ana"}, pm.Caller):
            self.assertEqual(401, self.ask(self.make(caller=lambda request, a=answer: a), "/api/frame")[0])

        def failing(request):
            raise RuntimeError("token=abc")

        def refusing(request):
            raise pm.Refused(403, "acme-origin", "another origin")
        status, body = self.ask(self.make(caller=failing), "/api/frame")
        self.assertEqual((500, "sp-portal-failure"), (status, body["code"]))
        self.assertNotIn("abc", json.dumps(body) + self.said.getvalue())
        self.assertEqual(500, self.ask(self.embedded(), "//[")[0], "a target that cannot be parsed is answered too")
        self.ask(self.make(caller=failing), "/api/\nforged line")
        self.assertNotIn("\nforged", self.said.getvalue())
        self.assertEqual((403, "acme-origin"), (lambda s, b: (s, b["code"]))(*self.ask(self.make(caller=refusing), "/")))

    def test_the_host_replaces_the_loopback_checks_with_its_own(self):
        seen = []
        portal = self.make(caller=lambda request: seen.append(request) or self.people["ana"])
        status, _ = self.ask(portal, "/api/panels/jobs/repair?x=1", body={}, Host="app.example", Origin="https://app.example")
        self.assertEqual(200, status)
        self.assertEqual(("POST", "/api/panels/jobs/repair?x=1", "https://app.example"),
                         (seen[0].method, seen[0].target, seen[0].headers["origin"]))
        self.assertEqual(415, portal.handle("POST", "/api/panels/jobs/repair", {}, b"{}")[0])

    def test_the_loopback_gates_stand_with_an_extension_mounted(self):
        self.portal = self.make(token=base.TOKEN)
        for headers, status in ((base.HOST, 401), ({**base.AUTH, "Host": "evil:1"}, 403), (base.AUTH, 200)):
            for target in ("/screens/jobs.js", "/screens/jobs.css", "/extensions/acme/common.js", "/api/panels/jobs/list"):
                with self.subTest(status=status, target=target):
                    self.assertEqual(status, self.get(target, headers)[0])
        self.assertEqual(403, self.post("/api/panels/jobs/repair", {}, {**base.AUTH, **JSON})[0], "no Origin")
        self.assertEqual(200, self.post("/api/panels/jobs/repair", {})[0])

    def test_the_command_takes_no_extension(self):
        from quenching.portal import build_parser
        actions = build_parser()._subparsers._group_actions[0].choices["serve"]._actions
        self.assertEqual({"help", "port", "host", "read_only", "open", "json"}, {a.dest for a in actions})
        with mock.patch.object(srv, "borrow", return_value=mock.Mock(open_store=mock.Mock(return_value=(MemoryBackend(), {})))), \
                mock.patch.object(srv, "make_server", side_effect=OSError("stop")) as made, \
                contextlib.redirect_stdout(io.StringIO()):
            srv.cmd_serve(mock.Mock(host="127.0.0.1", port=0, read_only=False, json=True))
        self.assertEqual({"store", "lender"}, set(made.call_args.kwargs))


class Core(Case):
    def test_the_installation_is_never_served_to_other_people(self):
        shipped = [p.id for p in all_panels()]
        ids = [p.id for p in self.embedded(panels=None).panels]
        self.assertEqual([p for p in shipped if p not in ("configuracao", "deploy")] + ["jobs"], ids)
        for asked in (["configuracao"], ("inicio", "deploy"), "deploy"):
            with self.subTest(asked=asked), self.assertRaises(ex.HostRefused) as refused:
                self.embedded(panels=None, core=asked)
            self.assertEqual("sp-portal-core", refused.exception.code)

    def test_a_host_chooses_the_core_panels_and_a_wrong_name_refuses(self):
        self.assertEqual(["inicio", "deploy", "jobs"], [p.id for p in self.make(token="t", panels=None, core=["deploy", "inicio"]).panels])
        self.assertEqual(["jobs"], [p.id for p in self.make(token="t", core=[]).panels])
        with self.assertRaises(ex.HostRefused):
            self.make(token="t", core=["nope"])

    def test_the_id_of_a_core_panel_left_out_stays_the_cores(self):
        class Deploy(Jobs):
            id = "deploy"
        guest = self.embedded(Deploy(), panels=None).panels[-1]
        self.assertEqual("acme-panel-1", guest.id)

    def test_the_cores_panels_come_first_in_a_section_they_share(self):
        class First(Jobs):
            id, section, order = "aaa", "work", -1
        frame = self.ask(self.embedded(First(), self.jobs), "/api/frame")[1]
        self.assertEqual(["overview", "work", "engineering", "settings"], frame["sections"])
        self.assertEqual({"engineering": "Engineering"}, frame["section_titles"])
        self.assertEqual(["notes", "aaa", "jobs", "broken"], [p["id"] for p in frame["panels"]])

    def test_where_the_project_is_on_disk_is_not_told_to_a_caller(self):
        portal = self.embedded(panels=None)
        self.assertNotIn(self.root, json.dumps(self.ask(portal, "/api/frame")[1]))
        self.assertNotIn(self.root, json.dumps(self.ask(portal, "/api/panels/sobre/info")[1]))
        shutil.rmtree(self.root)
        status, body = self.ask(portal, "/api/shell")
        self.assertEqual(410, status)
        self.assertNotIn(self.root, body["message"])


class Files(Case):
    def test_only_declared_files_are_served_under_the_same_policy(self):
        portal = self.embedded()
        (pathlib.Path(self.tmp) / "secret.js").write_text("x", "utf-8")
        for target, kind in (("/screens/jobs.js", "text/javascript"), ("/screens/jobs.css", "text/css"),
                             ("/extensions/acme/common.js", "text/javascript")):
            status, headers, _ = portal.handle("GET", target, {WHO: "ana"})
            self.assertEqual((200, srv.CSP, "nosniff"), (status, headers["Content-Security-Policy"], headers["X-Content-Type-Options"]))
            self.assertTrue(headers["Content-Type"].startswith(kind))
        for target in ("/extensions/acme/secret.js", "/extensions/acme/../secret.js", "/extensions/acme/%2e%2e/secret.js",
                       "/extensions/acme/", "/extensions/other/common.js", "/screens/notes.css", "/screens/secret.js",
                       "/extensions/acme/common%2ejs"):
            with self.subTest(target=target):
                self.assertEqual(404, self.ask(portal, target)[0])
        self.jobs.screen.unlink()
        self.assertEqual(404, self.ask(portal, "/screens/jobs.js")[0])


    def test_a_name_that_is_no_file_is_a_404_for_anybody(self):
        """Second review, L1; a name the system cannot even look up answered a 500 with the folder in it."""
        portal, mine = self.embedded(), self.make(token=base.TOKEN)
        for name in ("screens", "screens/", "js", "", "%00", "a" * 5000, "screens/%00.js"):
            with self.subTest(name=name[:20]):
                self.assertEqual(404, self.ask(portal, f"/static/{name}")[0])
                self.assertEqual(404, mine.handle("GET", f"/static/{name}", base.HOST)[0])

    def test_a_link_is_judged_by_what_it_leads_to(self):
        folder = pathlib.Path(self.tmp)
        (folder / "key.pem").write_text("PRIVATE", "utf-8")
        link = folder / "linked.js"
        try:
            link.symlink_to(folder / "key.pem")
        except OSError:
            self.skipTest("this system makes no links")
        self.jobs.screen = link
        self.assertIn("leads to a file that is not .js", self.embedded().mounted.panels[0].rule)
        with self.assertRaises(ex.HostRefused):
            self.make(token="t", extensions=[ex.Extension("acme", ex.CONTRACT, files={"a.js": link})])
        link.unlink()
        link.symlink_to(folder / "common.js")
        portal = self.embedded()
        self.assertEqual(200, self.ask(portal, "/screens/jobs.js")[0])
        link.unlink()
        link.symlink_to(folder / "key.pem")         # moved after the start
        self.assertEqual(404, self.ask(portal, "/screens/jobs.js")[0])

    def test_the_files_of_a_screen_that_is_not_mounted_are_not_served(self):
        portal = self.embedded(panels=None, assets=srv.assets_dir(), core=["inicio", "tarefas"])
        for name, status in (("inicio.js", 200), ("tarefas.js", 200), ("tarefas/detail.js", 200), ("deploy.js", 404),
                             ("configuracao.js", 404), ("portfolio.js", 404), ("portfolio/gantt.js", 404),
                             ("%64eploy.js", 404), ("tarefas/../deploy.js", 404), ("../screens/deploy.js", 404)):
            with self.subTest(name=name):
                self.assertEqual(status, self.ask(portal, f"/static/screens/{name}")[0])
        self.assertEqual(404, self.ask(portal, "/static/js/../screens/deploy.js")[0])
        whole = self.make(token="t", panels=None, assets=srv.assets_dir())
        self.assertEqual(200, whole.handle("GET", "/static/screens/deploy.js", {"Host": f"127.0.0.1:{base.PORT}"})[0])

    def test_every_answer_carries_the_policy(self):
        portal = self.embedded()
        for target, who in (("/api/frame", "ana"), ("/api/shell", "ana"), ("/nope", "ana"), ("/api/frame", "stranger")):
            headers = portal.handle("GET", target, {WHO: who})[1]
            self.assertEqual(srv.CSP, headers["Content-Security-Policy"], (target, who))

    def test_a_repeated_header_never_picks_one_of_its_values(self):
        portal = self.embedded()
        status, _, raw = portal.handle("GET", "/api/frame", {"X-Who": "ana", "x-who": "bia"})
        self.assertEqual((400, "sp-portal-repeated-header"), (status, json.loads(raw)["code"]))
        message = email.message_from_string("X-Who: ana\nx-who: bia\nCookie: a=1\nCookie: b=2\n\n")
        self.assertEqual({"x-who": "ana, bia", "cookie": "a=1; b=2"}, srv._joined(message))


class Wire(Case):
    """What a request says on the socket, which `Portal.handle` never sees (second review, M1 and L3)."""

    #: A line in the middle of the headers that hides, or may hide, the one after it.
    HIDING = (b"bad line", b"X-B : 1", b"X-A: x\r", b"From x", b": empty")

    def served(self, handle):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self): host.respond(self, "GET", handle)
            def do_POST(self): host.respond(self, "POST", handle)

            def log_message(self, *args):
                pass
        return self.listening(Handler)

    def listening(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    @staticmethod
    def say(port, *lines, method=b"GET", body=b"", target=b"/api/frame"):
        """`(status, code, whether the server closed)` of one request written byte by byte."""
        with socket.create_connection(("127.0.0.1", port), timeout=10) as conn:
            conn.sendall(b"\r\n".join([method + b" " + target + b" HTTP/1.1", *lines, b"", body]))
            raw = b""
            while b"\r\n\r\n" not in raw:
                raw += conn.recv(65536)
            head, rest = raw.split(b"\r\n\r\n", 1)
            size = int(next(line for line in head.split(b"\r\n") if line.lower().startswith(b"content-length")).split(b":")[1])
            while len(rest) < size:
                rest += conn.recv(65536)
            closed = b"connection: close" in head.lower() and conn.recv(1) == b""
        return int(head.split()[1]), json.loads(rest).get("code"), closed

    def test_a_header_line_that_hides_the_next_one_is_refused_before_the_host_is_asked(self):
        asked = []

        def who(request):
            asked.append(request.headers["x-who"])
            return self.people.get(asked[-1])
        port = self.served(self.make(caller=who).handle)
        for bad in self.HIDING:
            for method, body in ((b"GET", b""), (b"POST", b"{}")):
                with self.subTest(bad=bad, method=method):
                    said = self.say(port, b"X-Who: ana", b"Content-Length: %d" % len(body), bad, b"X-Who: bia", method=method, body=body)
                    self.assertEqual((400, "sp-portal-bad-header", True), said)
        self.assertEqual([], asked)
        self.assertEqual((200, None, False), self.say(port, b"X-Who: ana", b"X-B: 1"))
        self.assertEqual((401, "sp-portal-no-caller", False), self.say(port, b"X-Who: ana", b"X-Who: bia"))

    def test_a_host_with_writes_open_writes_only_where_the_strict_check_ran(self):
        """Without `host.StrictHeaders`, or with it after the standard handler, a bare LF is never seen."""
        class Second(BaseHTTPRequestHandler, host.StrictHeaders):
            pass

        class Bare(BaseHTTPRequestHandler):
            pass

        class First(host.StrictHeaders, BaseHTTPRequestHandler):
            pass

        caller = pm.Caller("ana", {"acme:operate"}, person="ana", writes=("capture",))
        store = MemoryBackend()
        store.commits_at_once = True
        opened = self.make(caller=lambda request: caller, store=store, writes=("capture",), origin="https://p.example")
        closed = self.make(caller=lambda request: caller)
        sent = (b"Origin: https://p.example", b"Content-Type: application/json", b"Content-Length: 2")

        def served(base_class, portal):
            def answer(handler):
                host.respond(handler, handler.command, portal.handle)
            return self.listening(type("Handler", (base_class,), {
                "protocol_version": "HTTP/1.1", "do_GET": answer, "do_POST": answer, "log_message": lambda *a: None}))

        def post(port, *lines):
            return self.say(port, *sent, *lines, method=b"POST", body=b"{}", target=b"/api/panels/jobs/repair")[:2]

        for base_class in (Bare, Second):
            with self.subTest(bases=base_class.__name__):
                port = served(base_class, opened)
                self.assertEqual((403, "sp-portal-unchecked-headers"), post(port))
                self.assertEqual((403, "sp-portal-unchecked-headers"), post(port, b"X-A: 1\nX-B: 2"))
                self.assertEqual((200, None), self.say(port)[:2], "a read stays")
                self.assertEqual((200, None), post(served(base_class, closed)), "a host with no write open")
        self.assertEqual(2, len(self.jobs.wrote))
        self.assertEqual((200, None), post(served(First, opened)))
        status, head, raw = opened.handle("POST", "/api/panels/jobs/repair",
                                          {"Origin": "https://p.example", "Content-Type": "application/json"}, b"{}")
        said = json.loads(raw)
        self.assertEqual((403, "sp-portal-unchecked-headers"), (status, said["code"]), "handle called by itself")
        self.assertIn("class Handler(host.StrictHeaders, BaseHTTPRequestHandler)", said["error"] if "error" in said else said["message"])
        self.assertEqual(3, len(self.jobs.wrote))

    def loopback(self):
        """`(port, the headers it takes)` of the core's own server."""
        server = srv.make_server(self.root, store=MemoryBackend(), lender=self.lender, token=base.TOKEN)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.portal.port
        return port, (b"Host: 127.0.0.1:%d" % port, b"X-Quenching-Token: " + base.TOKEN.encode())

    def test_loopback_refuses_it_too(self):
        port, given = self.loopback()
        for bad in self.HIDING:
            with self.subTest(bad=bad):
                self.assertEqual((400, "sp-portal-bad-header", True), self.say(port, *given, bad, b"Origin: http://evil"))
        self.assertEqual((200, None, False), self.say(port, *given))

    def test_the_cores_server_refuses_a_line_that_a_bare_lf_or_cr_ends(self):
        """Spec 3128, the second fault: two bare LFs end the headers, and what the proxy added after them is not seen."""
        port, given = self.loopback()
        for bad in (b"X-A: 1\nX-Who: ana\n\n", b"X-A: 1\nX-B: 2", b"X-A: 1\rX-B: 2", b"X-A: 1\r\r",
                    b"Content-Type: multipart/mixed; boundary=b\r\nX-A: 1\r\r\n--b--"):    # the parser drops the rest unseen
            with self.subTest(bad=bad):
                self.assertEqual((400, "sp-portal-bad-header", True), self.say(port, *given, bad, b"Origin: http://evil"))
        self.assertEqual((200, None, False), self.say(port, *given))

    def test_the_host_of_the_how_to_refuses_it_before_it_asks_who_is_calling(self):
        """The handler is the one docs/how-to/host-the-portal.md gives, run as it is written there."""
        page = (pathlib.Path(__file__).resolve().parents[2] / "docs/how-to/host-the-portal.md").read_text("utf-8")
        handler = page[page.index("class Handler("):page.index("ThreadingHTTPServer((")]
        asked = []

        def who(request):
            asked.append(request.headers["x-who"])
            return self.people.get(asked[-1])
        names = {"host": host, "BaseHTTPRequestHandler": BaseHTTPRequestHandler, "portal": self.make(caller=who)}
        exec(handler, names)
        names["Handler"].log_message = lambda *args: None
        port = self.listening(names["Handler"])
        for bad in (b"X-Who: ana\n\n", b"X-Who: ana\nX-B: 2", b"X-Who: ana\rX-B: 2", b"X-Who: ana\r\r"):
            for method, body in ((b"GET", b""), (b"POST", b"{}")):
                with self.subTest(bad=bad, method=method):
                    self.assertEqual((400, "sp-portal-bad-header", True),
                                     self.say(port, b"Content-Length: %d" % len(body), bad, b"X-Who: bia", method=method, body=body))
        self.assertEqual([], asked)
        self.assertEqual((200, None, False), self.say(port, b"X-Who: ana"))

    def test_loopback_refuses_a_repeated_host_or_origin(self):
        port, given = self.loopback()
        origin = b"Origin: http://127.0.0.1:%d" % port
        self.assertEqual((200, None, False), self.say(port, *given, origin))
        self.assertEqual((403, "sp-portal-bad-host", False), self.say(port, *given, given[0]))
        self.assertEqual((403, "sp-portal-bad-origin", False), self.say(port, *given, origin, origin))

    #: Types whose body the parser notes a defect about, or reads as a message of its own: a request has none of it yet.
    WITH_PARTS = (b"multipart/form-data; boundary=b", b"multipart/form-data", b"multipart/mixed; boundary=b\r\nContent-Transfer-Encoding: base64",
                  b"message/rfc822", b"message/delivery-status")

    def test_a_multipart_request_gets_the_codes_of_its_content_type(self):
        """Spec 3128, the fourth fault: each one was a 400 `sp-portal-bad-header`."""
        body = b"--b\r\nContent-Disposition: form-data; name=f\r\n\r\nx\r\n--b--\r\n"
        got = []

        def upload(method, target, headers, sent):
            got.append((headers["x-who"], sent))
            return srv._json(200, {"ok": True})
        mine, theirs = self.served(self.embedded().handle), self.served(upload)
        for kind in self.WITH_PARTS:
            lines = b"X-Who: ana", b"Content-Type: " + kind, b"Content-Length: %d" % len(body)
            with self.subTest(kind=kind):
                self.assertEqual((415, "sp-portal-content-type", False),
                                 self.say(mine, *lines, method=b"POST", body=body, target=b"/api/panels/jobs/repair"))
                self.assertEqual((200, None, False), self.say(theirs, *lines, method=b"POST", body=body))
                self.assertEqual((200, None, False), self.say(mine, b"X-Who: ana", b"Content-Type: " + kind))
        self.assertEqual([("ana", body)] * len(self.WITH_PARTS), got)
        self.assertEqual([], self.jobs.wrote)

    def test_a_type_with_parts_hides_no_header_line(self):
        asked = []
        port = self.served(self.make(caller=lambda request: asked.append(request)).handle)
        for kind in self.WITH_PARTS:
            for bad in (*self.HIDING, b"--b", b"--b--", b"X-A: x\r\r\n--b"):
                with self.subTest(kind=kind, bad=bad):
                    self.assertEqual((400, "sp-portal-bad-header", True),
                                     self.say(port, b"X-Who: ana", b"Content-Type: " + kind, bad, b"X-Who: bia"))
        self.assertEqual([], asked)

    def test_only_the_media_type_itself_is_json(self):
        portal, mine = self.embedded(), self.make(token=base.TOKEN)
        self.lender.refresh = lambda root: None
        for kind, status in (("text/plain; application/json", 415), ("text/plain;a=application/json", 415), ("application/jsonp", 415),
                             ("application/json, text/plain", 415), ("", 415), ("application/json", 200),
                             ("Application/JSON ; charset=utf-8", 200)):
            for target in ("/api/panels/jobs/repair", "/api/refresh"):
                with self.subTest(kind=kind, target=target):
                    self.assertEqual(status, portal.handle("POST", target, {WHO: "ana", "Content-Type": kind}, b"{}")[0])
                    self.assertEqual(status, mine.handle("POST", target, {**base.JSON, "Content-Type": kind}, b"{}")[0])

    def test_a_failure_that_reaches_the_socket_is_answered_without_its_message(self):
        for failure in (OSError(5, "s3cret", "/srv/s3cret"), asyncio.CancelledError("s3cret"), SystemExit("s3cret")):
            for stderr in (self.said, mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))):
                with self.subTest(failure=failure), mock.patch.object(sys, "stderr", stderr):
                    request = mock.Mock(headers=email.message_from_string("Content-Length: 0\n\n"), path="/")
                    host.respond(request, "GET", mock.Mock(side_effect=failure))
                    request.send_response.assert_called_once_with(500)
                    body = request.wfile.write.call_args[0][0].decode()
                    self.assertIn(type(failure).__name__, body)
                    self.assertNotIn("s3cret", body + self.said.getvalue())


class Allowed(Case):
    def test_the_further_actions_of_a_write_are_judged_each_time(self):
        """The class of the second review's L2: `also` given as an iterator was judged at the start and never again."""
        self.jobs.writes = lambda: {"stamp": pm.Action(self.jobs.repair, "acme:operate", also=iter(("approve",)))}
        self.lender.refusal = {"code": "sp-role-forbidden", "message": "no", "allowed": ["po"]}
        self.portal = self.make(token=base.TOKEN)
        for _ in range(2):
            self.assertEqual(403, self.post("/api/panels/jobs/stamp", {})[0])
        self.assertEqual([], self.jobs.wrote)

    def test_an_extensions_write_needs_its_action_from_the_host(self):
        portal = self.embedded()
        self.assertEqual((200, 1), (lambda s, b: (s, b["n"]))(*self.ask(portal, "/api/panels/jobs/repair", body={"run": 1})))
        for who, write, code in (("bia", "repair", "sp-portal-not-allowed"), ("ana", "loose", "sp-portal-not-allowed"),
                                 ("ana", "stamp", "sp-read-only"), ("ana", "plan", "sp-read-only")):
            with self.subTest(who=who, write=write):
                status, body = self.ask(portal, f"/api/panels/jobs/{write}", who, {})
                self.assertEqual((403, code), (status, body["code"]))
        self.assertEqual([("ana", {"run": 1})], self.jobs.wrote)

    def test_no_write_of_a_work_screen_runs_whatever_the_host_allows(self):
        self.people = {"ana": pm.Caller("ana", {"", "acme:operate"}, person="ana")}
        portal = self.embedded()
        for write in ("add", "free", "refuse", "nope"):
            status, body = self.ask(portal, f"/api/panels/notes/{write}", body={"text": "x"})
            self.assertEqual((403, "sp-read-only"), (status, body["code"]))
        self.assertEqual(403, self.ask(portal, "/api/send", body={})[0])
        self.ask(portal, "/api/panels/jobs/repair", body={})
        self.assertEqual(([], [], []), (self.notes.seen, self.lender.guarded, self.lender.sent))
        self.assertTrue(self.ask(portal, "/api/frame")[1]["read_only"])

    def test_the_real_core_refuses_each_write_it_has(self):
        portal = self.embedded(panels=None)
        writes = [(p.id, name) for p in portal.panels if not isinstance(p, ex.Guest) for name in p.writes()]
        self.assertGreater(len(writes), 15)
        for panel, name in writes:
            self.assertEqual("sp-read-only", self.ask(portal, f"/api/panels/{panel}/{name}", body={})[1]["code"], (panel, name))

    def test_a_host_may_open_it_all_to_read_only(self):
        portal = self.embedded(read_only=True)
        self.assertEqual("sp-read-only", self.ask(portal, "/api/panels/jobs/repair", body={})[1]["code"])
        self.assertTrue(self.ask(portal, "/api/panels/jobs/list")[1]["read_only"])

    def test_a_screen_is_told_what_this_person_is_refused(self):
        portal = self.embedded()
        for who, refused in (("ana", {"jobs/loose", "jobs/stamp", "jobs/plan"}),
                             ("bia", {"jobs/loose", "jobs/stamp", "jobs/plan", "jobs/repair"})):
            for target in ("/api/frame", "/api/shell", "/api/panels/jobs/list"):
                self.assertEqual(refused, set(self.ask(portal, target, who)[1]["denied"]), (who, target))
        actions = {who: self.ask(portal, "/api/shell", who)[1]["inbox"][0]["action"] for who in ("ana", "bia")}
        self.assertEqual({"ana": {"label": "Repair", "write": "repair"}, "bia": {}}, actions)

    def test_on_loopback_the_role_policy_judges_every_store_action_of_an_extension(self):
        self.portal = self.make(token=base.TOKEN)
        self.assertEqual(200, self.post("/api/panels/jobs/repair", {})[0])
        self.assertEqual([], self.lender.guarded)
        self.assertEqual(200, self.post("/api/panels/jobs/stamp", {})[0])
        self.assertEqual([("approve", self.root)], self.lender.guarded)
        self.lender.refusal = {"code": "sp-role-forbidden", "message": "no"}
        self.assertEqual(403, self.post("/api/panels/jobs/stamp", {})[0])


    def test_an_action_of_the_core_in_a_callers_actions_is_refused_and_not_ignored(self):
        for action in pm.ACTIONS:
            with self.subTest(action=action):
                status, body = self.ask(self.make(caller=lambda r, a=action: pm.Caller("ana", {a, "acme:operate"})),
                                        "/api/frame")
                self.assertEqual((500, "sp-portal-core-action"), (status, body["code"]))
                self.assertIn(action, body["message"])


class Apart(Case):
    """Nothing kept between requests passes from one person to another."""

    def test_each_request_is_answered_for_its_own_person(self):
        portal = self.embedded()
        for who in ("ana", "bia", "ana"):
            shell = self.ask(portal, "/api/shell", who)[1]
            self.assertEqual(who, next(p for p in shell["panels"] if p["id"] == "jobs")["summary"]["text"])
            self.assertEqual({"who": who, "store": None, "read_only": False}, {
                k: v for k, v in self.ask(portal, "/api/panels/jobs/list", who)[1].items() if k != "denied"})
        self.assertEqual([("ana", "ana"), ("ana", "ana"), ("bia", ""), ("bia", ""), ("ana", "ana"), ("ana", "ana")], self.lender.acted)
        self.assertIsNone(srv._CALLER.get())

    def test_an_answered_form_answers_only_the_one_who_sent_it(self):
        self.people = {who: pm.Caller(who, {"acme:operate"}) for who in ("ana", "bia")}
        portal = self.embedded()
        body = {"form_key": "k", "text": "one"}
        answers = [self.ask(portal, "/api/panels/jobs/repair", who, body)[1]["n"] for who in ("ana", "ana", "bia", "bia", "ana")]
        self.assertEqual([1, 1, 2, 2, 1], answers)
        status, reused = self.ask(portal, "/api/panels/jobs/repair", "bia", {**body, "text": "two"})
        self.assertEqual((409, "sp-portal-key-reused", []), (status, reused["code"], reused["created"]))

    #: One login, and what makes two of its callers different.
    ONE = (dict(credential="secret-a"), dict(credential="secret-b"), dict(credential=b"secret-a"), dict(person="ana"),
           dict(actions={"acme:operate", "acme:more"}), dict(credential=Token()), dict(credential=Token()),
           dict(credential={"token": "a"}))

    def test_one_login_with_another_credential_person_or_actions_replays_no_form(self):
        portal = self.embedded()
        for n, given in enumerate(self.ONE, 1):
            self.people = {"x": pm.Caller("x", **{"actions": {"acme:operate"}, **given})}
            with self.subTest(given=given):
                self.assertEqual(n, self.ask(portal, "/api/panels/jobs/repair", "x", {"form_key": "k"})[1]["n"])
        kept = repr([(k, v[0]) for k, v in portal._answered.items()])
        self.assertNotIn("secret", kept, "a credential is never kept in clear")
        self.people = {"x": pm.Caller("x", {"acme:operate"}, credential="secret-a")}
        self.assertEqual(1, self.ask(portal, "/api/panels/jobs/repair", "x", {"form_key": "k"})[1]["n"], "the same one is")

    def test_one_login_with_another_credential_person_or_actions_shares_no_summary(self):
        release, asked = threading.Event(), []
        self.addCleanup(release.set)

        class Held(Jobs):
            def summary(self, ctx):
                asked.append(ctx.caller)
                release.wait(20)
                return pm.Summary("ok")
        portal = self.embedded(Held())
        callers = [pm.Caller("x", **given) for given in self.ONE]
        with mock.patch.object(srv, "GUEST_WAIT", 0.05):
            for caller in [*callers, *callers[:-1]]:        # a mapping cannot be told apart, so it is never the same
                self.people = {"x": caller}
                self.ask(portal, "/api/shell", "x")
        self.assertEqual(callers, asked)
        self.assertEqual([c.credential for c in callers], [c.credential for c in asked])

    def test_one_persons_forms_push_out_only_their_own(self):
        self.people = {who: pm.Caller(who, {"acme:operate"}) for who in ("ana", "bia")}
        portal = self.embedded()
        send = lambda who, key: self.ask(portal, "/api/panels/jobs/repair", who, {"form_key": key})[1]["n"]  # noqa: E731
        first = send("bia", "mine")
        for n in range(300):
            self.people["ana"] = pm.Caller("ana", {"acme:operate"}, credential=str(n))
            send("ana", f"k{n}")
        self.assertEqual(first, send("bia", "mine"))
        self.assertLessEqual(len(portal._answered), 40)
        for n in range(1200):
            self.people = {"p": pm.Caller(f"p{n}", {"acme:operate"})}
            send("p", "k")
        self.assertLessEqual(len(portal._answered), 1024)

    def test_the_answered_forms_have_a_ceiling_in_bytes_for_each_person_and_for_all(self):
        """Second review, L6."""
        big = "x" * 1000
        self.jobs.repair = lambda ctx, body: self.jobs.wrote.append(body["form_key"]) or {"n": len(self.jobs.wrote), "text": big}
        self.jobs.writes = lambda: {"repair": pm.Action(self.jobs.repair, "acme:operate")}
        self.people = {f"p{n}": pm.Caller(f"p{n}", {"acme:operate"}) for n in range(9)}
        portal = self.embedded()
        send = lambda who, key: self.ask(portal, "/api/panels/jobs/repair", who, {"form_key": key})[1]["n"]  # noqa: E731
        with mock.patch.multiple(srv, MAX_KEYS_BYTES=8000, MAX_KEYS_BYTES_EACH=3500):
            first = send("p1", "mine")
            for n in range(20):
                last = send("p0", f"k{n}")
            self.assertEqual((first, last), (send("p1", "mine"), send("p0", "k19")), "one person's push out only their own")
            self.assertEqual(3, sum(key[0][0] == "p0" for key in portal._answered))
            for n in range(2, 9):
                send(f"p{n}", "k")
            self.assertLessEqual(sum(held[2] for held in portal._answered.values()), 8000)
            wrote = len(self.jobs.wrote)
            self.assertEqual(self.GONE, self.form(portal, "p1", "mine"), "the oldest text went first, and nothing is written again")
            with mock.patch.object(srv, "MAX_KEYS_BYTES_EACH", 10):
                self.assertEqual(wrote + 1, send("p3", "alone"), "an answer over the ceiling is given once")
                self.assertEqual(self.GONE, self.form(portal, "p3", "alone"))
            self.assertEqual(wrote + 1, len(self.jobs.wrote))

    #: What a form sent again is answered once the text of its answer is gone.
    GONE = (200, "sp-portal-answer-dropped")

    def form(self, portal, who, key="k", **body):
        status, said = self.ask(portal, "/api/panels/jobs/repair", who, {"form_key": key, **body})
        return status, said.get("code")

    def writing(self, answer):
        """A portal whose write answers `answer(body)` to anybody, and who it wrote for."""
        wrote = []

        def run(ctx, body):
            wrote.append(ctx.caller and ctx.caller.id)
            return answer(body)
        self.jobs.writes = lambda: {"repair": pm.Action(run, "acme:operate")}
        return self.make(caller=lambda request: pm.Caller(request.headers["x-who"], {"acme:operate"})), wrote

    def test_an_answer_over_the_ceiling_makes_nobody_write_twice(self):
        """Spec 3128, the first fault: one answer of 17 MB dropped the kept forms of everybody."""
        portal, wrote = self.writing(lambda body: {"text": "x" * body.get("size", 1), "n": len(wrote)})
        self.assertEqual((200, None), self.form(portal, "ana"))
        self.assertEqual((200, None), self.form(portal, "bia", size=17_000_000), "it is given once")
        self.assertEqual((200, None), self.form(portal, "ana"), "and drops nobody else's answer")
        self.assertEqual(self.GONE, self.form(portal, "bia", size=17_000_000))
        self.assertEqual(["ana", "bia"], wrote)

    def test_the_answers_of_others_make_nobody_write_twice(self):
        """Spec 3128, the first fault: nine people with an answer of 1.9 MB each did the same."""
        portal, wrote = self.writing(lambda body: {"text": "x" * body.get("size", 1), "spec": 7})
        self.form(portal, "ana")
        for n in range(9):
            self.form(portal, f"p{n}", size=1_900_000)
        status, said = self.ask(portal, "/api/panels/jobs/repair", "ana", {"form_key": "k"})
        self.assertEqual((*self.GONE, 7), (status, said["code"], said["spec"]), "what it created is still named")
        self.assertIn("não está mais guardada", said["message"])
        self.assertEqual(["ana", *(f"p{n}" for n in range(9))], wrote)
        self.assertLessEqual(sum(held[2] for held in portal._answered.values()), srv.MAX_KEYS_BYTES)
        status, reused = self.ask(portal, "/api/panels/jobs/repair", "ana", {"form_key": "k", "text": "two"})
        self.assertEqual((409, "sp-portal-key-reused", [7]), (status, reused["code"], reused["created"]))

    def test_on_loopback_a_form_whose_answer_was_dropped_writes_nothing_either(self):
        _, wrote = self.writing(lambda body: {"text": "x" * body.get("size", 1)})
        self.portal = self.make(token=base.TOKEN)
        self.post("/api/panels/jobs/repair", {"form_key": "mine"})
        for n in range(9):
            self.post("/api/panels/jobs/repair", {"form_key": str(n), "size": 1_900_000})
        again = self.post("/api/panels/jobs/repair", {"form_key": "mine"})
        self.assertEqual(self.GONE, (again[0], self.code(again)))
        self.assertEqual(10, len(wrote))

    def test_a_refusal_that_wrote_keeps_its_status_once_its_text_is_dropped(self):
        def half(body):
            raise pm.Refused(502, "sp-half", "x" * 5000, {"created": [7]})
        portal, wrote = self.writing(half)
        with mock.patch.object(srv, "MAX_KEYS_BYTES_EACH", 1000):
            self.assertEqual((502, "sp-half"), self.form(portal, "ana"))
            status, said = self.ask(portal, "/api/panels/jobs/repair", "ana", {"form_key": "k"})
        self.assertEqual((502, "sp-portal-answer-dropped", [7]), (status, said["code"], said["created"]))
        self.assertIn("#7", said["message"])
        self.assertEqual(["ana"], wrote)

    def test_an_answer_that_is_no_json_leaves_only_its_failure(self):
        """Spec 3128, the third fault: 300 of 1 MB were counted as 180 bytes each and kept 270 MB."""
        def refused(body):
            raise pm.Refused(502, "sp-half", "half", {"created": [7], "log": "x" * 100_000, "odd": object()})
        for answer in (lambda body: {"text": "x" * 100_000, "odd": object()}, refused):
            portal, wrote = self.writing(answer)
            for _ in range(2):
                for n in range(20):
                    self.assertEqual((500, "sp-portal-failure"), self.form(portal, f"p{n}"))
            self.assertEqual(20, len(wrote), "a failed answer is still a form that wrote")
            self.assertLess(len(repr(portal._answered)), 20_000)
            self.assertNotIn("x" * 1000, repr(portal._answered))

    def test_what_is_kept_is_counted_as_it_is_sent(self):
        portal, _ = self.writing(lambda body: {"rows": [["é", 1000]] * 50})
        sent = portal.handle("POST", "/api/panels/jobs/repair", {WHO: "ana", **JSON}, b'{"form_key": "k"}')[2]
        (_, _, size, _), = portal._answered.values()
        self.assertEqual(len(sent), size)

    def test_an_answer_the_panel_changes_afterwards_is_replayed_as_it_was(self):
        rows = [1]
        portal, _ = self.writing(lambda body: {"rows": rows})
        first = self.ask(portal, "/api/panels/jobs/repair", "ana", {"form_key": "k"})
        rows.append(2)
        self.assertEqual(first, self.ask(portal, "/api/panels/jobs/repair", "ana", {"form_key": "k"}))

    def test_the_text_of_a_form_is_not_kept(self):
        self.portal = self.make(token=base.TOKEN)
        for n in range(20):
            self.assertEqual(200, self.post("/api/panels/jobs/repair", {"form_key": str(n), "text": "s3cret" * 1000})[0])
        self.assertLess(len(repr(self.portal._answered)), 10_000)
        self.assertEqual(409, self.post("/api/panels/jobs/repair", {"form_key": "1", "text": "another"})[0])

        def half(ctx, body):
            raise pm.Refused(502, "sp-half", "half of it", {"created": [7]})
        self.jobs.writes = lambda: {"repair": pm.Action(half, "acme:operate")}
        self.portal = self.make(token=base.TOKEN)
        for _ in range(3):
            self.assertEqual((502, "sp-half"), (lambda a: (a[0], self.code(a)))(self.post("/api/panels/jobs/repair", {"form_key": "k"})))
        (_, refused, _, _), = self.portal._answered.values()
        self.assertIsNone(refused.__traceback__, "its frames hold the form")

    def test_a_form_still_running_is_answered_once_whatever_the_others_send(self):
        running, release, ran, got = threading.Event(), threading.Event(), [], []
        self.addCleanup(release.set)

        def slow(ctx, body):
            ran.append(1)
            running.set()
            release.wait(20)
            return {"n": len(ran)}

        class Slow(Jobs):
            id = "slow"

            def writes(self):
                return {"go": pm.Action(slow, "acme:operate")}
        self.people = {who: pm.Caller(who, {"acme:operate"}) for who in ("ana", "bia")}
        portal = self.embedded(Slow(), self.jobs)
        send = lambda: got.append(self.ask(portal, "/api/panels/slow/go", "ana", {"form_key": "k"})[1]["n"])  # noqa: E731
        twice = [threading.Thread(target=send) for _ in range(2)]
        with mock.patch.multiple(srv, MAX_KEYS_ALL=2, MAX_KEYS_BYTES=60):
            twice[0].start()
            self.assertTrue(running.wait(10))
            twice[1].start()
            for n in range(10):
                self.ask(portal, "/api/panels/jobs/repair", "bia", {"form_key": str(n)})
            release.set()
            for thread in twice:
                thread.join(10)
        self.assertEqual(([1, 1], [1]), (got, ran))

    def test_people_asking_at_once_get_their_own_answers(self):
        both = threading.Barrier(2, timeout=5)

        class Slow(Jobs):
            def summary(self, ctx):
                both.wait()
                return pm.Summary("ok", text=ctx.caller.id)
        portal, got = self.embedded(Slow()), {}

        def ask(who):
            got[who] = next(p for p in self.ask(portal, "/api/shell", who)[1]["panels"] if p["id"] == "jobs")["summary"]["text"]
        threads = [threading.Thread(target=ask, args=(who,)) for who in ("ana", "bia")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual({"ana": "ana", "bia": "bia"}, got)

    def test_reading_again_drops_what_the_panel_keeps_for_the_one_who_asked(self):
        self.lender.refresh = lambda root: None
        self.assertEqual(200, self.ask(self.embedded(), "/api/refresh", "bia", {})[0])
        self.assertEqual(["bia"], self.jobs.renewed)


class SearchAndCardApart(Case):
    """What an extension's panel lists for the search and draws on Home is answered for the person who asked."""

    class Listed(Jobs):
        def search(self, ctx):
            return pm.Search((pm.SearchItem("jobs", "1", ctx.caller.id),))

        def card(self, ctx):
            return pm.Card("Runs", (pm.CardRow(ctx.caller.id),))

    def answered(self, portal, who):
        search = self.ask(portal, "/api/search", who)[1]
        cards = self.ask(portal, "/api/shell", who)[1]["cards"]
        return [i["title"] for i in search["items"]], [r["text"] for c in cards for r in c["rows"]]

    def test_each_request_gets_its_own_persons_search_and_card(self):
        portal = self.embedded(self.Listed())
        for who in ("ana", "bia", "ana"):
            self.assertEqual(([who], [who]), self.answered(portal, who))

    def test_nobody_is_a_401_on_the_search(self):
        status, said = self.ask(self.embedded(self.Listed()), "/api/search", "stranger")
        self.assertEqual((401, "sp-portal-no-caller"), (status, said["code"]))

    def test_one_login_with_another_credential_waits_for_no_answer_of_the_first(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class Held(Jobs):
            def search(self, ctx):
                if ctx.caller.credential == "first":
                    release.wait(20)
                return pm.Search((pm.SearchItem("jobs", "1", ctx.caller.credential),))

            def card(self, ctx):
                if ctx.caller.credential == "first":
                    release.wait(20)
                return pm.Card("Runs", (pm.CardRow(ctx.caller.credential),))
        portal = self.embedded(Held())
        self.people = {"x": pm.Caller("x", credential="first")}
        with mock.patch.object(srv, "GUEST_WAIT", 0.05):
            self.assertEqual(([], []), self.answered(portal, "x"))
        self.people = {"x": pm.Caller("x", credential="second")}
        self.assertEqual((["second"], ["second"]), self.answered(portal, "x"))


class Contained(Case):
    def test_a_panel_that_does_not_mount_or_answer_leaves_the_portal_standing(self):
        def missing():
            raise ImportError("no databricks")

        class Dead(Jobs):
            id = "dead"

            def summary(self, ctx):
                raise SystemExit(3)
        shell = self.ask(self.embedded(missing, Dead(), self.jobs), "/api/shell")[1]
        said = {p["id"]: p["summary"]["reason"] for p in shell["panels"]}
        self.assertEqual("não foi montado: ImportError", said["acme-panel-1"])
        self.assertIn("SystemExit", said["dead"])
        self.assertEqual("", said["jobs"])

    def test_a_panel_that_hangs_delays_no_other_screen_and_is_asked_once(self):
        release, asked = threading.Event(), []
        self.addCleanup(release.set)

        class Hung(Jobs):
            id = "hung"

            def summary(self, ctx):
                asked.append(ctx.caller.id)
                release.wait(20)
                return pm.Summary("ok")
        portal = self.embedded(Hung(), self.jobs)
        with mock.patch.object(srv, "GUEST_WAIT", 0.2):
            for _ in range(3):
                rows = {p["id"]: p["summary"] for p in self.ask(portal, "/api/shell")[1]["panels"]}
        self.assertEqual((True, "", "attention"), (rows["hung"]["partial"], rows["hung"]["reason"], rows["jobs"]["state"]))
        self.assertEqual(["ana"], asked)
        self.assertEqual(200, self.ask(portal, "/api/panels/notes/list")[0])

    def hung(self, **methods):
        """A panel that answers nothing until the test ends, and the event that lets it go."""
        release = threading.Event()
        self.addCleanup(release.set)
        return type("Hung", (Jobs,), {"id": "hung", **{name: lambda self, ctx: release.wait(20) and None
                                                       for name in methods}})(), release

    @staticmethod
    def threads():
        return [t for t in threading.enumerate() if t.name == "quenching-panel-hung"]

    def test_a_panel_that_hangs_holds_a_bounded_number_of_threads(self):
        """Second review, M3: with a credential made for each request, 60 reads held 60 threads."""
        panel, release = self.hung(summary=True)
        portal = self.embedded(panel, self.jobs)
        with mock.patch.object(srv, "GUEST_WAIT", 0.01):
            def ask(who):
                self.people = {who: pm.Caller(who, credential={"token": object()})}
                return {p["id"]: p["summary"] for p in self.ask(portal, "/api/shell", who)[1]["panels"]}
            for _ in range(60):
                rows = ask("ana")
            self.assertEqual(srv.MAX_THREADS_EACH, len(self.threads()))
            self.assertEqual(("unknown", True, ""), (rows["hung"]["state"], rows["hung"]["partial"], rows["hung"]["reason"]))
            self.assertIn("pedidos anteriores", rows["hung"]["text"])
            ask("bia")
            self.assertEqual(srv.MAX_THREADS_EACH + 1, len(self.threads()), "one person takes nobody else's place")
            for n in range(srv.MAX_THREADS_ALL + 5):
                ask(f"p{n}")
            self.assertEqual(srv.MAX_THREADS_ALL, len(self.threads()))
        release.set()
        for thread in self.threads():
            thread.join(10)
        self.assertIn("o resumo falhou", ask("ana")["hung"]["reason"], "it is asked again once it let go")
        for thread in self.threads():
            thread.join(10)
        self.assertEqual({}, dict(portal._threads))

    def test_a_renew_that_hangs_stops_no_refresh(self):
        """Second review, L5."""
        panel, release = self.hung(renew=True)
        done = []
        self.lender.refresh = lambda root: done.append(("store", list(self.jobs.renewed)))
        with mock.patch.object(srv, "GUEST_WAIT", 0.2):
            portal, until = self.embedded(panel, self.jobs), time.monotonic() + 10
            for who in ("ana", "ana", "bia"):
                self.assertEqual(200, self.ask(portal, "/api/refresh", who, {})[0])
            self.assertLess(time.monotonic(), until)
        self.assertEqual(("store", []), done[0], "the store of the core comes first")
        self.assertEqual(["ana", "ana", "bia"], self.jobs.renewed)
        self.assertEqual(2, len(self.threads()), "one for each person, asked once while it hangs")

    def test_a_cancelled_task_of_the_host_or_of_a_panel_ends_no_request(self):
        """Second review, L4."""
        def cancelled(*_):
            raise asyncio.CancelledError
        self.jobs.boom = cancelled
        self.portal = self.make(token=base.TOKEN)
        for stderr in (self.said, mock.Mock(write=mock.Mock(side_effect=BrokenPipeError))):
            with mock.patch.object(sys, "stderr", stderr):
                self.assertEqual(500, self.ask(self.make(caller=cancelled), "/api/frame")[0])
                self.assertEqual(500, self.ask(self.embedded(), "/api/panels/jobs/boom")[0])
                self.assertEqual(500, self.get("/api/panels/jobs/boom")[0])
                with mock.patch.object(self.notes, "reads", return_value={"go": cancelled}):
                    self.assertEqual(500, self.get("/api/panels/notes/go")[0])

    def test_a_read_that_raises_is_that_screens_error_without_its_message(self):
        self.portal = self.make(token=base.TOKEN)
        portal = self.embedded()
        for read in ("boom", "odd"):
            status, body = self.ask(portal, f"/api/panels/jobs/{read}")
            self.assertEqual((500, "sp-portal-failure"), (status, body["code"]))
            self.assertNotIn("abc", json.dumps(body))
            mine = self.get(f"/api/panels/jobs/{read}")      # the same on loopback
            self.assertEqual(500, mine[0])
            self.assertNotIn("abc", str(mine))
        self.assertNotIn("abc", self.said.getvalue())
        self.assertEqual(200, self.ask(portal, "/api/shell")[0])

    def test_sys_exit_in_the_code_of_a_project_ends_no_request_and_ctrl_c_goes_through(self):
        def leave(*_):
            raise SystemExit(3)

        def stop(*_):
            raise KeyboardInterrupt

        class Leaving(Jobs):
            def reads(self):
                return {"go": leave, "stop": stop}

            def writes(self):
                return {"go": pm.Action(leave, "acme:operate")}
            available = inbox = today = renew = leave
        self.portal = self.make(leave, Leaving(), token=base.TOKEN)
        embedded = self.embedded(leave, Leaving())
        self.assertEqual("SystemExit", self.portal.mounted.panels[0].rule)
        for target, body in (("/api/panels/jobs/go", None), ("/api/panels/jobs/go", {})):
            self.assertEqual((500, "sp-portal-failure"), (lambda s, b: (s, b["code"]))(*self.ask(embedded, target, body=body)))
        self.assertEqual((500, 500), (self.get("/api/panels/jobs/go")[0], self.post("/api/panels/jobs/go", {})[0]))
        self.lender.refresh = lambda root: None
        self.assertEqual(200, self.ask(embedded, "/api/refresh", body={})[0])
        self.assertEqual(500, self.ask(self.make(caller=leave), "/api/frame")[0])
        with mock.patch.object(self.notes, "reads", return_value={"go": leave}):
            self.assertEqual((500, 500), (self.get("/api/panels/notes/go")[0], self.ask(embedded, "/api/panels/notes/go")[0]))
        with self.assertRaises(KeyboardInterrupt):
            self.ask(embedded, "/api/panels/jobs/stop")

    def test_a_panel_whose_name_cannot_be_read_is_a_placeholder(self):
        class Shy(Jobs):
            @property
            def id(self):
                raise RuntimeError("token=abc")
            title = section = id

        class Mute(RuntimeError):
            def __str__(self):
                raise SystemExit(1)

        def mute():
            raise Mute
        guests = self.make(Shy(), mute, self.jobs, token="t").mounted.panels
        self.assertEqual([("acme-panel-1", "RuntimeError"), ("acme-panel-2", "Mute"),
                          ("jobs", "")], [(g.id, g.rule) for g in guests])

    def test_a_refusal_built_wrong_is_a_failure_and_escapes_nowhere(self):
        for wrong in (pm.Refused(403, "c", "m", {"x": object()}), pm.Refused(200, "c", "m"), pm.Refused("403", "c", "m"),
                      pm.Refused(403, "c", object())):
            def refusing(*_, wrong=wrong):
                raise wrong
            self.jobs.boom = refusing
            for portal, target in ((self.make(caller=refusing), "/api/frame"), (self.embedded(), "/api/panels/jobs/boom")):
                status, body = self.ask(portal, target)
                self.assertEqual((500, "sp-portal-failure"), (status, body["code"]))

    def test_another_contract_refuses_the_portal(self):
        with self.assertRaises(ex.HostRefused):
            self.make(token="t", extensions=[ex.Extension("acme", "99.0")])


class Ordered(pm.Panel):
    """A core panel with a write and a read."""

    id, title, section, order = "board", "Board", "work", 1

    def reads(self):
        return {"cards": lambda ctx, query: {"writable": not ctx.read_only}}

    def writes(self):
        return {"capture": pm.Action(lambda ctx, body: {}, "capture")}


class Grants(Case):
    """`rank`, the name of before, is still accepted with its `origin` and grants nothing."""

    ORIGIN = "https://portal.example.com"
    people = {"ana": pm.Caller("ana", person="ana", writes={"rank"}), "bia": pm.Caller("bia", person="bia")}

    def hosted(self, **over):
        given = {"writes": ("rank",), "origin": self.ORIGIN, "name": "Portal"}
        return self.embedded(panels=[Ordered()], extensions=(), **{**given, **over})

    def post(self, portal, who="ana", origin=ORIGIN, target="/api/panels/board/capture"):
        return self.ask(portal, target, who, body={"spec": "1"}, **({"Origin": origin} if origin else {}))

    def test_rank_is_accepted_and_any_other_write_or_a_bad_origin_refused(self):
        for code, given in (("sp-portal-writes", {"writes": ("rank", "all")}), ("sp-portal-writes", {"writes": "note"}),
                            ("sp-portal-origin", {"origin": "portal.example.com"}),
                            ("sp-portal-origin", {"origin": "https://a@portal.example.com"}),
                            ("sp-portal-origin", {"origin": "https://portal.example.com/app"})):
            with self.subTest(given=given), self.assertRaises(ex.HostRefused) as refused:
                self.hosted(**given)
            self.assertEqual(code, refused.exception.code)
        self.assertEqual(self.ORIGIN, self.hosted(origin="HTTPS://Portal.Example.com:443/").origin)
        self.assertEqual("", self.hosted(origin="", name="").origin)

    def test_a_caller_names_no_other_write(self):
        for writes in (("all",), ("rank", "note"), ("acme:operate",)):
            with self.subTest(writes=writes), self.assertRaises(pm.Refused) as refused:
                pm.Caller("a", writes=writes)
            self.assertEqual("sp-portal-core-write", refused.exception.code)
        with self.assertRaises(ValueError):
            pm.Caller("a", writes="rank")
        self.assertEqual(frozenset(), pm.Caller("a").writes)

    def test_the_grant_gives_nothing(self):
        portal = self.hosted()
        for target in ("/api/panels/board/capture", "/api/send", "/api/panels/board/rank"):
            with self.subTest(target=target):
                status, body = self.post(portal, target=target)
                self.assertEqual((403, "sp-read-only"), (status, body["code"]))
        self.assertEqual({"writable": False}, self.ask(portal, "/api/panels/board/cards")[1])

    def test_every_post_of_a_host_with_an_origin_carries_it(self):
        portal = self.hosted()
        for origin in ("", "null", "https://elsewhere.example", "http://portal.example.com",
                       "https://portal.example.com.evil.example", f"{self.ORIGIN}, {self.ORIGIN}"):
            for target in ("/api/panels/board/capture", "/api/refresh", "/api/send"):
                with self.subTest(origin=origin, target=target):
                    status, body = self.post(portal, origin=origin, target=target)
                    self.assertEqual((403, "sp-portal-bad-origin"), (status, body["code"]))


class RealStore(Store):
    """Every read of the real core, over a real git store with two people, for a host's callers."""

    def setUp(self):
        super().setUp()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        held = dict(lent._LENT)
        self.addCleanup(lambda: (lent._LENT.clear(), lent._LENT.update(held)))
        lent._LENT.clear()
        self.note(self.a, "1", "first")
        self.enterContext(mock.patch.object(store_loan, "serve_in_background"))     # process-wide state
        self.enterContext(mock.patch.object(store_loan, "warm"))

    def test_the_work_screens_read_and_the_notes_are_the_callers(self):
        people = {"b@x": pm.Caller("b@x", person="bruno"), "a@x": pm.Caller("a@x", person="ana"), "c@x": pm.Caller("c@x")}
        portal = host.embed(self.a, lambda request: people.get(request.headers.get("x-who")))

        def ask(target, who):
            status, _, raw = portal.handle("GET", target, {WHO: who})
            self.assertEqual(200, status, (target, raw[:300]))
            return json.loads(raw)
        for who, name in (("b@x", "Bruno"), ("a@x", "Ana"), ("c@x", None), ("b@x", "Bruno")):
            self.assertEqual(name, ask("/api/panels/revisao/notes", who)["reader"]["name"], who)
        shell = ask("/api/shell", "b@x")
        self.assertEqual([], [p["id"] for p in shell["panels"] if p["summary"]["reason"]])
        for panel in portal.panels:
            for read in panel.reads():
                with self.subTest(panel=panel.id, read=read):
                    status, _, raw = portal.handle("GET", f"/api/panels/{panel.id}/{read}?id=1", {WHO: "b@x"})
                    self.assertIn(status, (200, 400, 404, 422), raw[:300])
                    self.assertFalse(json.loads(raw).get("writable"))
                    self.assertNotIn(self.a.encode(), raw)
        self.assertTrue(ask("/api/panels/tarefas/spec?id=1", "b@x"))

    def test_a_login_that_equals_somebodys_handle_is_not_them(self):
        config = {"people": [{"id": "joao", "name": "Joao", "roles": ["po"], "handles": {"github": "maria"}},
                             {"id": "ana", "name": "Ana", "roles": ["dev"]}]}
        found = []
        for person in ("maria", "joao", "ana", "Ana", ""):
            with store_loan.acting("x", person):
                actor = directory.resolve_actor(self.a, config)
                found.append((actor["actor"] and actor["actor"]["id"], actor["via"]))
        self.assertEqual([(None, None), ("joao", "host"), ("ana", "host"), (None, None), (None, None)], found)

    def test_a_host_in_a_process_of_its_own_loads_the_deployed_core(self):
        """What a project does: the core of its `.agents/quenching`, in its own interpreter, with one extension.
        This repository deploys no copy of the core, so the source it would copy is loaded."""
        with tempfile.TemporaryDirectory() as tmp:
            screen = pathlib.Path(tmp, "jobs.js")
            screen.write_text("export default 1;", "utf-8")
            code = f"""
import json, sys, pathlib
sys.path.insert(0, {str(REPO / "quenching" / "assets" / "bin")!r})
from quenching.portal import host

class Jobs(host.Panel):
    id, title, section, screen = "jobs", "Jobs", "engineering", pathlib.Path({str(screen)!r})
    def summary(self, ctx): return host.Summary("ok", text=ctx.caller.id if ctx.caller else "here")

extension = host.Extension("acme", host.CONTRACT, (Jobs(),), (host.Section("engineering", "Engineering"),))
portal = host.embed({self.a!r}, lambda r: host.Caller(r.headers["x-who"]) if "x-who" in r.headers else None, extensions=[extension])
out = [portal.handle("GET", "/api/shell", {{}})[0]]
for who in ("ana", "bia"):
    shell = json.loads(portal.handle("GET", "/api/shell", {{"X-Who": who}})[2])
    out.append([p["summary"]["text"] for p in shell["panels"] if p["id"] == "jobs"])
out.append(portal.handle("GET", "/screens/jobs.js", {{"X-Who": "ana"}})[0])
server = host.serve({self.a!r}, extensions=[extension])
out.append(host.url_of(server.portal).startswith("http://127.0.0.1:"))
server.server_close()
print(json.dumps(out))
"""
            run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=tmp,
                                 env={**os.environ, "QUENCHING_SPECS_NO_FETCH": "1"})
        self.assertEqual(0, run.returncode, run.stderr[-3000:])
        self.assertEqual([401, ["ana"], ["bia"], 200, True], json.loads(run.stdout.splitlines()[-1]))


class UnreadPolicy(Hosted):
    """A role policy nobody could read (specs 3089, 3098, 3105) refuses a write under a host too, and before the write:
    the store gains nothing, whoever the host names."""

    #: What is wrong -> (the file when the portal opens, the file after it).
    BROKEN = {"unreadable": ({"backend": "git", "specs": STRICT}, "{broken"),
              "of the wrong type": ({"specs": STRICT}, {"backend": "git", "specs": "x"})}

    def setUp(self):
        super().setUp()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        self.enterContext(mock.patch.dict(lent._LENT, {srv.STORE: host._LENDER}))
        self.enterContext(mock.patch.object(host, "_start"))        # process-wide state
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.store_branch()

    @contextlib.contextmanager
    def broken(self, label, mount):
        """What `mount()` opened, once its policy is lost; at the end nothing was written."""
        opened, left = self.BROKEN[label]
        self.new_process()
        self.file(opened)
        mounted = mount()
        self.file(left)
        self.asked.clear()
        yield mounted
        self.assertEqual([], self.writes())
        self.assertIsNone(store_loan.open_store(self.path)[0]._pending())

    def test_a_work_screen_writes_nothing_for_anybody(self):
        people = {"ana": pm.Caller("ana", person="ana"), "bruno": pm.Caller("bruno", person="bruno"), "zed": pm.Caller("zed")}

        def mount():
            return host.embed(self.path, lambda request: people.get(request.headers.get("x-who")))
        for label in self.BROKEN:
            with self.subTest(label), self.broken(label, mount) as portal:
                for who in people:
                    status, _, raw = portal.handle("POST", "/api/panels/tarefas/capture", {WHO: who, **JSON},
                                                   b'{"title": "By a host", "problem": "x"}')
                    self.assertEqual((403, "sp-read-only"), (status, json.loads(raw)["code"]), who)

    def test_the_policy_refuses_under_the_server_and_apart_from_the_read_only_guard(self):
        """With the guard of the request lifted, as spec 3080 will, what refuses is the policy, for a person it admits
        too; with the guard on, the transport answers that it only reads."""
        for label in self.BROKEN:
            with self.subTest(label), self.broken(label, lambda: host.embed(self.path, lambda r: None)):
                store = store_loan.open_store(self.path)[0]
                for person in ("ana", "bruno", ""):
                    with store_loan.acting("x", person):
                        self.assertEqual("the specs store is read-only", store.write_blocker())
                        with self.assertRaises(BackendRefusal) as refused:
                            refuse_write("gh", ("issue", "create"))
                        self.assertEqual("sp-read-only", refused.exception.err["code"])
                        for only_reads in (True, False):
                            held = READING_ONLY.set(only_reads)
                            try:
                                code, said = store_loan.verb(self.path, ["new", "by-a-host"])
                                _, refusal = store_loan.guard("approve", self.path)
                            finally:
                                READING_ONLY.reset(held)
                            self.assertEqual((2, "sp-role-policy-unread"), (code, said["code"]), said)
                            self.assertEqual("sp-role-policy-unread", refusal["code"])

    def test_on_loopback_an_extension_that_writes_to_the_store_never_runs(self):
        jobs = Jobs()
        extension = ex.Extension("acme", ex.CONTRACT, (jobs,), (ex.Section("engineering", "Engineering"),))

        def mount():
            server = host.serve(self.path, extensions=[extension])
            self.addCleanup(server.server_close)
            return server.portal
        for label in self.BROKEN:
            with self.subTest(label), self.broken(label, mount) as portal:
                place = f"127.0.0.1:{portal.port}"
                given = {"Host": place, "Origin": f"http://{place}", srv.TOKEN_HEADER: portal.token, **JSON}
                for write in ("jobs/stamp", "jobs/plan", "tarefas/capture"):
                    status, _, raw = portal.handle("POST", f"/api/panels/{write}", given, b'{"title": "x", "problem": "x"}')
                    self.assertEqual((403, "sp-role-policy-unread"), (status, json.loads(raw)["code"]), write)
                self.assertEqual([], jobs.wrote)
                denied = json.loads(portal.handle("GET", "/api/frame", given)[2])["denied"]
                self.assertIn(".agents/quenching.json", denied["jobs/stamp"])


if __name__ == "__main__":
    unittest.main()
