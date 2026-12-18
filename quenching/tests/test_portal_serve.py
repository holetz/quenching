"""`cq portal serve` — two projects behind one loopback server, offline, over the memory fake."""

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
import urllib.error
import urllib.request
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import lent as lent_mod
from quenching.portal import main as portal_main
from quenching.portal import serve as serve_mod
from quenching.session import worktrees as worktrees_mod
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod
from quenching.specs.backends.memory import MemoryBackend

TOKEN = "t0ken"
PORT = 4321
HOST = {"Host": f"127.0.0.1:{PORT}"}
AUTH = {**HOST, "X-Quenching-Token": TOKEN}
JSON = {**AUTH, "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}
DOC = "---\ntitle: {title}\ndate: 2026-01-01\n---\n\n## Problem\n\nSomething is wrong.\n"
TITLES = {"alpha": ("A1", "A2"), "beta b": ("B1", "B2", "B3")}


class CentralCase(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="quenching-central-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.projects, self.backends = [], {}
        for name, titles in TITLES.items():
            root = self.tmp / name.replace(" ", "-")
            (root / ".git").mkdir(parents=True)
            backend = MemoryBackend()
            for title in titles:
                backend.create_spec("plans", DOC.format(title=title))
            backends_mod._BACKEND_CACHE[str(root)] = backend
            self.backends[name] = backend
            self.projects.append({"name": name, "path": str(root)})
        self.central = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, self.projects,
                                         TOKEN, host="127.0.0.1", port=PORT)

    def call(self, method, target, headers=AUTH, data=None):
        body = json.dumps(data).encode() if data is not None else b""
        status, _, out = self.central.handle(method, target, headers, body)
        return status, json.loads(out) if out else None

    @staticmethod
    def prefix(name):
        return "/p/" + urllib.request.quote(name, safe="")


class Routing(CentralCase):
    def test_projects_lists_every_project_with_prefix_and_worktrees(self):
        status, body = self.call("GET", "/api/projects")
        self.assertEqual(status, 200, body)
        rows = {p["name"]: p for p in body["projects"]}
        self.assertEqual(set(rows), set(TITLES))
        self.assertEqual(rows["beta b"]["prefix"], "/p/beta%20b")
        for row in rows.values():
            self.assertEqual(row["worktrees"], [{"path": row["path"], "branch": None,
                                                 "main": True, "slot": False,
                                                 "locked": False}])

    def test_each_prefix_reads_only_its_own_store(self):
        for name, titles in TITLES.items():
            status, body = self.call("GET", self.prefix(name) + "/api/specs")
            self.assertEqual(status, 200, body)
            self.assertEqual(sorted(r["title"] for r in body["specs"]), sorted(titles))

    def test_the_query_string_reaches_the_project(self):
        status, body = self.call("GET", self.prefix("alpha") + "/api/search?q=A2")
        self.assertEqual(status, 200, body)
        self.assertEqual([r["title"] for r in body["results"]], ["A2"])

    def test_unknown_project_and_non_api_paths_are_404(self):
        self.assertEqual(self.call("GET", "/p/nope/api/specs")[1]["code"],
                         "portal-unknown-project")
        self.assertEqual(self.call("GET", "/p/alpha/index.html")[0], 404)
        self.assertEqual(self.call("GET", "/api/specs")[0], 404)

    def test_concurrent_reads_and_captures_never_cross(self):
        errors, seen = [], []

        def work(name):
            for i in range(8):
                try:
                    status, body = self.call("POST", self.prefix(name) + "/api/capture", JSON,
                                             {"title": f"{name}-new-{i}", "problem": "p"})
                    self.assertEqual(status, 200, body)
                    status, body = self.call("GET", self.prefix(name) + "/api/specs?refresh=1")
                    seen.append((name, [r["title"] for r in body["specs"]]))
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

        threads = [threading.Thread(target=work, args=(n,)) for n in TITLES]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        other = {"alpha": "beta b", "beta b": "alpha"}
        for name, titles in seen:
            self.assertFalse([t for t in titles if t.startswith(other[name])
                              or t in TITLES[other[name]]], (name, titles))
        for name, backend in self.backends.items():
            texts = [text for _, text in backend.docs.values()]
            self.assertEqual(sum(f"{name}-new-" in t for t in texts), 8)
            self.assertFalse(any(f"{other[name]}-new-" in t for t in texts))


class Gates(CentralCase):
    def test_api_without_token_is_401(self):
        self.assertEqual(self.call("GET", "/api/projects", HOST)[0], 401)
        self.assertEqual(self.call("GET", "/p/alpha/api/specs", HOST)[0], 401)

    def test_the_door_401_names_the_central_command(self):
        status, _, body = self.central.handle("GET", "/", HOST)
        self.assertEqual(status, 401)
        self.assertIn(b"cq portal serve", body)
        self.assertNotIn(b"cq specs serve", body)

    def test_forged_host_is_403(self):
        forged = {**AUTH, "Host": "evil.example"}
        self.assertEqual(self.call("GET", "/p/alpha/api/specs", forged)[1]["code"],
                         "sp-portal-bad-host")

    def test_post_without_origin_is_403_and_writes_nothing(self):
        headers = {k: v for k, v in JSON.items() if k != "Origin"}
        status, body = self.call("POST", "/p/alpha/api/capture", headers,
                                 {"title": "x", "problem": "y"})
        self.assertEqual((status, body["code"]), (403, "sp-portal-bad-origin"))
        self.assertEqual(len(self.backends["alpha"].docs), 2)

    def test_the_central_redirect_keeps_the_project_the_app_asked_for(self):
        status, _, body = self.central.handle(
            "GET", f"/?nonce={self.central.nonce}&p=alpha", HOST)
        self.assertEqual(status, 200)
        self.assertIn(b'url=/?p=alpha">', body)

    def test_the_nonce_trades_once_for_the_cookie(self):
        nonce = self.central.nonce
        status, headers, _ = self.central.handle("GET", f"/?nonce={nonce}", HOST)
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly; SameSite=Strict; Path=/", headers["Set-Cookie"])
        self.assertEqual(self.central.handle("GET", f"/?nonce={nonce}", HOST)[0], 401)
        cookie = {**HOST, "Cookie": f"{portal_mod.COOKIE_NAME}={TOKEN}"}
        self.assertEqual(self.call("GET", "/api/projects", cookie)[0], 200)

    def test_read_only_reaches_every_project(self):
        central = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, self.projects,
                                    TOKEN, read_only=True, host="127.0.0.1", port=PORT)
        status, _, out = central.handle("POST", "/p/alpha/api/capture", JSON,
                                        json.dumps({"title": "x", "problem": "y"}).encode())
        self.assertEqual((status, json.loads(out)["code"]), (403, "sp-read-only"))


class Compatibility(CentralCase):
    """Decision D14 of epic 732: a 7.x and an 8.x project registered together under an 8.x app."""

    def setUp(self):
        super().setUp()
        from quenching.common.version import VERSION
        self.mine = int(VERSION.split(".")[0])
        for name, major in (("alpha", self.mine - 1), ("beta b", self.mine)):
            root = pathlib.Path(self.central.portals[name].root)
            (root / ".agents" / "quenching").mkdir(parents=True)
            (root / ".agents" / "quenching" / "VERSION").write_text(f"{major}.4.0\n")

    def write(self, name, route, data):
        return self.call("POST", f"{self.prefix(name)}/api/{route}", JSON, data)

    def test_the_current_major_writes_and_the_old_one_is_refused_with_the_update_offer(self):
        status, body = self.write("beta b", "capture", {"title": "New8", "problem": "p"})
        self.assertEqual(status, 200, body)
        before = dict(self.backends["alpha"].docs)
        refusals = [self.write("alpha", "capture", {"title": "New7", "problem": "p"}),
                    self.write("alpha", "section", {"spec": "1", "heading": "Problem", "body": "x"}),
                    self.write("alpha", "settings", {"key": "shared.ci.enforce", "layer": "project",
                                                     "value": "always", "confirm": True})]
        for status, body in refusals:
            self.assertEqual((status, body["code"]), (409, "portal-project-incompatible"), body)
            self.assertEqual(body["installedVersion"], f"{self.mine - 1}.4.0")
            self.assertIn("update the project", body["offer"])
        self.assertEqual(self.backends["alpha"].docs, before)
        self.assertNotEqual(self.write("beta b", "settings", {})[1].get("code"),
                            "portal-project-incompatible")

    def test_the_confirmed_deploy_and_the_chat_pass_the_block(self):
        for route in ("deploy", "chat"):
            body = self.write("alpha", route, {})[1]
            self.assertNotEqual(body.get("code"), "portal-project-incompatible", route)

    def test_reads_stay_open_and_projects_carry_the_mark(self):
        self.assertEqual(self.call("GET", "/p/alpha/api/specs")[0], 200)
        rows = {p["name"]: p for p in self.call("GET", "/api/projects")[1]["projects"]}
        self.assertIs(rows["alpha"]["compatible"], False)
        self.assertIs(rows["beta b"]["compatible"], True)
        self.assertEqual(rows["alpha"]["installedVersion"], f"{self.mine - 1}.4.0")

    def test_a_newer_project_is_refused_and_a_project_without_version_is_not(self):
        (pathlib.Path(self.central.portals["beta b"].root) / ".agents" / "quenching" / "VERSION"
         ).write_text(f"{self.mine + 1}.0.0\n")
        body = self.write("beta b", "capture", {"title": "x", "problem": "y"})[1]
        self.assertEqual(body["code"], "portal-project-incompatible")
        self.assertIn("update the app", body["offer"])
        (pathlib.Path(self.central.portals["beta b"].root) / ".agents" / "quenching" / "VERSION"
         ).unlink()
        self.assertEqual(self.write("beta b", "capture", {"title": "x", "problem": "y"})[0], 200)
        rows = {p["name"]: p for p in self.call("GET", "/api/projects")[1]["projects"]}
        self.assertIsNone(rows["beta b"]["compatible"])


class MissingProject(CentralCase):
    """A registered folder that is gone is refused: its verbs would act on the folder above."""
    WRITE = {"key": "shared.ci.enforce", "layer": "project", "value": "required", "confirm": True}

    def setUp(self):
        super().setUp()
        self.root = pathlib.Path(self.central.portals["alpha"].root)

    def above(self):
        return sorted(p.name for p in self.tmp.iterdir())

    def test_a_confirmed_settings_write_never_lands_in_the_folder_above(self):
        for recreated in (False, True):
            with self.subTest(recreated=recreated):
                shutil.rmtree(self.root)
                if recreated:
                    self.root.mkdir()
                before = self.above()
                status, body = self.call("POST", "/p/alpha/api/settings", JSON, self.WRITE)
                self.assertEqual(self.above(), before)
                self.assertEqual((status, body["code"]), (410, "portal-project-missing"), body)
                self.assertEqual(body["path"], str(self.root))
                self.assertIn(str(self.root), body["message"])
                self.assertIn("`cq portal remove alpha`", body["message"])
                self.root.mkdir(exist_ok=True)

    def test_every_route_is_refused_and_the_other_project_still_answers(self):
        shutil.rmtree(self.root)
        for method, route in (("GET", "specs"), ("GET", "settings"), ("GET", "config"),
                              ("POST", "deploy"), ("POST", "chat"), ("POST", "capture")):
            with self.subTest(route=route):
                status, body = self.call(method, f"/p/alpha/api/{route}",
                                         JSON if method == "POST" else AUTH,
                                         {} if method == "POST" else None)
                self.assertEqual((status, body["code"]), (410, "portal-project-missing"), body)
        self.assertEqual(self.call("GET", self.prefix("beta b") + "/api/specs")[0], 200)

    def test_its_row_never_lists_the_worktrees_of_a_repository_above(self):
        (self.tmp / ".git").mkdir()
        shutil.rmtree(self.root)
        rows = {p["name"]: p for p in self.call("GET", "/api/projects")[1]["projects"]}
        self.assertEqual([w["path"] for w in rows["alpha"]["worktrees"]], [str(self.root)])

    def test_the_list_marks_it_and_a_folder_put_back_is_served_again(self):
        def marks():
            return {p["name"]: p["missing"]
                    for p in self.call("GET", "/api/projects")[1]["projects"]}
        self.assertEqual(marks(), {"alpha": False, "beta b": False})
        away = self.tmp / "away"
        self.root.rename(away)
        self.assertEqual(marks(), {"alpha": True, "beta b": False})
        away.rename(self.root)
        self.assertEqual(marks(), {"alpha": False, "beta b": False})
        self.assertEqual(self.call("GET", "/p/alpha/api/specs")[0], 200)

    def test_warming_and_events_never_open_the_backend_of_a_missing_project(self):
        shutil.rmtree(self.root)
        opened = []
        real = portal_mod.open_backend

        def spy(root):
            opened.append(root)
            return real(root)
        self.central.warm_n = 2
        with mock.patch.object(portal_mod, "open_backend", spy), \
                mock.patch.object(self.central, "recent", return_value=[]):
            self.central.rebalance()
            signatures = self.central._signatures()
        self.assertEqual(set(opened), {self.central.portals["beta b"].root})
        self.assertIsNone(signatures["alpha"])


class Chat(CentralCase):
    def test_a_project_chat_runs_in_its_own_worktree_only(self):
        from test_specs_chat import install_fake
        claude, log = install_fake(self)
        chat = {"claude": claude, "budget": 0.5, "worktrees": None}
        central = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, self.projects,
                                    TOKEN, host="127.0.0.1", port=PORT, chat=chat)
        alpha, beta = (p["path"] for p in self.projects)
        status, _, out = central.handle("POST", "/p/alpha/api/chat", JSON,
                                        json.dumps({"question": "q", "worktree": beta}).encode())
        self.assertEqual((400, "sp-portal-chat-worktree"), (status, json.loads(out)["code"]))
        status, _, out = central.handle("POST", "/p/alpha/api/chat", JSON,
                                        json.dumps({"question": "q", "worktree": alpha}).encode())
        self.assertEqual(202, status, out)
        job = central.portals["alpha"].jobs[json.loads(out)["job"]]
        job.thread.join(10)
        self.assertEqual("done", job.status)
        self.assertEqual(alpha, os.path.realpath(json.loads(pathlib.Path(log).read_text())["cwd"]))
        status, _, out = central.handle("GET", f"/p/beta%20b/api/chat/{job.id}", AUTH)
        self.assertEqual(404, status)


class LiveServer(CentralCase):
    def test_a_real_socket_routes_to_a_project(self):
        server = serve_mod.make_central_server(self.central)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(f"http://127.0.0.1:{port}/p/alpha/api/specs",
                                     headers={portal_mod.TOKEN_HEADER: TOKEN})
        with opener.open(req) as resp:
            self.assertEqual(json.loads(resp.read())["count"], 2)


def busy_port(case):
    """A loopback port another socket holds, exclusively on Windows, where reuse would share it."""
    sock = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    case.addCleanup(sock.close)
    return sock.getsockname()[1]


class Command(unittest.TestCase):
    def setUp(self):
        home = tempfile.mkdtemp(prefix="quenching-home-")
        self.addCleanup(shutil.rmtree, home, True)
        # `~` is HOME on POSIX and USERPROFILE on Windows: point both at the throwaway home, so
        # the registry read is this test's and never the user's own.
        patch = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})
        patch.start()
        self.addCleanup(patch.stop)
        lent = mock.patch.dict(lent_mod._LENT, clear=True)
        lent.start()
        self.addCleanup(lent.stop)

    def run_json(self, *argv):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = portal_main(["serve", *argv, "--json"])
        return rc, json.loads(out.getvalue())

    def test_nothing_lent_is_refused(self):
        rc, body = self.run_json()
        self.assertEqual((rc, body["code"]), (2, "portal-serve-unavailable"))

    def test_an_empty_registry_is_refused_before_a_socket(self):
        lent_mod.lend(serve_mod.SPECS, "quenching.specs.portal")
        lent_mod.lend(serve_mod.WORKTREES, "quenching.session.worktrees")
        with mock.patch.object(serve_mod, "make_central_server") as server:
            rc, body = self.run_json()
        self.assertEqual((rc, body["code"]), (2, "portal-no-projects"))
        server.assert_not_called()

    def test_chat_with_a_bad_budget_is_refused_before_a_socket(self):
        lent_mod.lend(serve_mod.SPECS, "quenching.specs.portal")
        lent_mod.lend(serve_mod.WORKTREES, "quenching.session.worktrees")
        with mock.patch.object(serve_mod.registry, "list_projects",
                               return_value=[{"name": "a", "path": "/tmp"}]), \
                mock.patch.object(serve_mod, "make_central_server") as server:
            rc, body = self.run_json("--chat", "--chat-budget-usd", "0")
        self.assertEqual((rc, body["code"]), (2, "sp-portal-chat-budget"))
        server.assert_not_called()

    def test_a_non_loopback_host_is_refused(self):
        lent_mod.lend(serve_mod.SPECS, "quenching.specs.portal")
        lent_mod.lend(serve_mod.WORKTREES, "quenching.session.worktrees")
        rc, body = self.run_json("--host", "0.0.0.0")
        self.assertEqual((rc, body["code"]), (2, "sp-serve-host"))

    def test_a_bind_that_fails_is_a_refusal_and_leaves_no_discovery_file(self):
        lent_mod.lend(serve_mod.SPECS, "quenching.specs.portal")
        lent_mod.lend(serve_mod.WORKTREES, "quenching.session.worktrees")
        for port in (busy_port(self), 70000):
            with self.subTest(port=port), mock.patch.object(
                    serve_mod.registry, "list_projects",
                    return_value=[{"name": "a", "path": os.environ["HOME"]}]):
                rc, body = self.run_json("--port", str(port))
                self.assertEqual((rc, body["ok"], body["code"], body["port"]),
                                 (2, False, "sp-serve-bind", port))
                self.assertIn(str(port), body["message"])
                self.assertIn("--port", body["message"])
                self.assertFalse(serve_mod.registry.discovery_path().exists())

    def test_cmd_serve_passes_the_default_n_and_the_flag(self):
        self.assertEqual(serve_mod.DEFAULT_WARM, 2)
        lent_mod.lend(serve_mod.SPECS, "quenching.specs.portal")
        lent_mod.lend(serve_mod.WORKTREES, "quenching.session.worktrees")
        seen = {}

        class Stop(Exception):
            pass

        def fake_make(central, host, port):
            seen["warm"] = central.warm_n
            raise Stop

        for flag, want in ((["serve"], serve_mod.DEFAULT_WARM), (["serve", "--warm", "0"], 0),
                           (["serve", "--warm", "5"], 5)):
            with self.subTest(flag=flag), mock.patch.object(
                    serve_mod.registry, "list_projects",
                    return_value=[{"name": "a", "path": "/tmp"}]), \
                    mock.patch.object(serve_mod, "make_central_server", fake_make):
                with self.assertRaises(Stop):
                    portal_main(flag + ["--json"])
                self.assertEqual(seen["warm"], want)


if __name__ == "__main__":
    unittest.main()


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


class Grouping(CentralCase):
    def test_a_registered_worktree_collapses_into_its_repository_with_slot_and_locked(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty",
             "-m", "i")
        slot = self.tmp / "repo-slot-3"
        _git(repo, "worktree", "add", "-q", "-b", "feat", str(slot))
        _git(repo, "worktree", "lock", str(slot))
        projects = [{"name": "repo", "path": str(repo)}, {"name": "slot", "path": str(slot)}]
        central = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, projects, TOKEN,
                                    host="127.0.0.1", port=PORT)
        _, _, out = central.handle("GET", "/api/projects", AUTH)
        rows = json.loads(out)["projects"]
        self.assertEqual([r["name"] for r in rows], ["repo"])
        trees = {os.path.realpath(w["path"]): w for w in rows[0]["worktrees"]}
        self.assertEqual(len(trees), 2)
        linked = trees[os.path.realpath(slot)]
        self.assertEqual((linked["slot"], linked["locked"], linked["main"]), (True, True, False))
        self.assertEqual((trees[os.path.realpath(repo)]["slot"],
                          trees[os.path.realpath(repo)]["locked"]), (False, False))


class Recents(CentralCase):
    """Recent use, adding a folder, and the warm set — under a temp HOME holding the registry."""

    def setUp(self):
        super().setUp()
        home = self.tmp / "home"
        home.mkdir()
        patch = mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)})
        patch.start()
        self.addCleanup(patch.stop)
        serve_mod.registry.save({"schemaVersion": 1, "projects": self.projects})
        # A warming thread that outlives the cleanup must never fall through to the real `gh`:
        # the table is this test's own and `_BACKEND_CACHE.clear()` does not empty it.
        held = dict(backends_mod._BACKEND_CACHE)
        patch = mock.patch.object(portal_mod, "open_backend",
                                  lambda root: (held.get(root), {}))
        patch.start()
        self.addCleanup(patch.stop)

    def central_of(self, warm=0):
        self.central = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, self.projects,
                                         TOKEN, host="127.0.0.1", port=PORT, warm=warm,
                                         spawn=lambda fn: fn())
        return self.central

    def touch(self, name, headers=JSON):
        return self.call("POST", "/api/recent", headers, {"project": name})

    def test_projects_carry_the_recent_order_newest_first(self):
        self.central_of()
        self.assertEqual(self.call("GET", "/api/projects")[1]["recent"], [])
        self.assertEqual(self.touch("alpha")[1]["recent"], ["alpha"])
        self.touch("beta b")
        self.assertEqual(self.call("GET", "/api/projects")[1]["recent"], ["beta b", "alpha"])

    def test_touch_needs_origin_token_a_known_project_and_a_writable_server(self):
        self.central_of()
        self.assertEqual(self.touch("alpha", AUTH)[0], 403)  # no Origin on a POST
        self.assertEqual(self.touch("alpha", {**JSON, "X-Quenching-Token": "bad"})[0], 401)
        status, body = self.touch("nobody")
        self.assertEqual((status, body["code"]), (404, "portal-unknown-project"))
        self.assertEqual(self.call("POST", "/api/recent", {**JSON, "Content-Type": "text/plain"},
                                   {"project": "alpha"})[0], 415)
        ro = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, self.projects, TOKEN,
                               read_only=True, host="127.0.0.1", port=PORT)
        status, _, out = ro.handle("POST", "/api/recent", JSON, b'{"project": "alpha"}')
        self.assertEqual((status, json.loads(out)["code"]), (403, "sp-read-only"))
        self.assertEqual(serve_mod.registry.recents(), [])

    def test_adding_a_folder_registers_the_repository_and_serves_it_without_a_restart(self):
        self.central_of()
        repo = self.tmp / "gamma"
        repo.mkdir()
        _git(repo, "init", "-q")
        status, body = self.call("POST", "/api/projects", JSON, {"path": str(repo)})
        self.assertEqual(status, 200, body)
        self.assertEqual((body["added"], body["project"]["name"]), (True, "gamma"))
        self.assertEqual(body["project"]["prefix"], "/p/gamma")
        self.assertIn("gamma", [p["name"] for p in self.call("GET", "/api/projects")[1]["projects"]])
        self.assertIn("gamma", self.central.portals)
        self.assertIn("gamma", [p["name"] for p in serve_mod.registry.list_projects()])
        again = self.call("POST", "/api/projects", JSON, {"path": str(repo)})[1]
        self.assertFalse(again["added"])
        self.assertEqual(self.touch("gamma")[1]["recent"], ["gamma"])

    def test_adding_refuses_a_non_repository_a_missing_path_and_a_read_only_server(self):
        self.central_of()
        plain = self.tmp / "plain"
        plain.mkdir()
        status, body = self.call("POST", "/api/projects", JSON, {"path": str(plain)})
        self.assertEqual((status, body["code"]), (400, "portal-not-a-repo"))
        self.assertEqual(self.call("POST", "/api/projects", JSON, {})[1]["code"], "portal-bad-path")
        self.assertEqual(self.call("POST", "/api/projects", AUTH, {"path": "x"})[0], 403)
        ro = serve_mod.Central(portal_mod, worktrees_mod.list_worktrees, self.projects, TOKEN,
                               read_only=True, host="127.0.0.1", port=PORT)
        self.assertEqual(ro.handle("POST", "/api/projects", JSON, b'{"path": "x"}')[0], 403)

    def test_the_warm_set_is_the_n_most_recent_and_the_others_are_released(self):
        central = self.central_of(warm=1)
        for name in TITLES:  # every index read once
            self.call("GET", self.prefix(name) + "/api/specs")
        self.assertTrue(all(p._cache for p in central.portals.values()))
        self.touch("beta b")
        self.assertIsNone(central.portals["alpha"]._cache)
        self.assertIsNotNone(central.portals["beta b"]._cache)
        self.touch("alpha")
        self.assertIsNotNone(central.portals["alpha"]._cache)
        self.assertIsNone(central.portals["beta b"]._cache)

    def test_warm_zero_keeps_no_policy_and_n_two_keeps_both(self):
        central = self.central_of(warm=0)
        self.call("GET", self.prefix("alpha") + "/api/specs")
        self.touch("beta b")
        self.assertIsNotNone(central.portals["alpha"]._cache)
        self.assertIsNone(central.portals["beta b"]._cache)
        self.assertIsNone(central.start_warming())
        central = self.central_of(warm=2)
        self.touch("beta b")
        self.assertTrue(all(p._cache for p in central.portals.values()))

    def test_warming_opens_the_first_registered_projects_when_nothing_is_recent(self):
        central = self.central_of(warm=1)
        stop = central.start_warming(refresh=0.01)
        try:
            deadline = time.monotonic() + 10
            while not central.portals["alpha"]._cache and time.monotonic() < deadline:
                threading.Event().wait(0.01)
        finally:
            stop.set()
            for thread in threading.enumerate():
                if thread.name == "portal-warm":
                    thread.join(5)
        self.assertIsNotNone(central.portals["alpha"]._cache)
        self.assertIsNone(central.portals["beta b"]._cache)


class Events(CentralCase):
    def drive(self, sigs):
        """Run the stream with `change_token` returning each round of `sigs` in turn."""
        rounds = iter(sigs)
        state = {}

        def tick():
            state.update(next(rounds))
        tick()
        for name, portal in self.central.portals.items():
            portal.change_token = (lambda n=name: state.get(n))
        out = []
        gen = self.central.events(wait=1, keepalive=2, limit=len(sigs) - 1, sleep=lambda _: tick())
        out.extend(gen)
        return b"".join(out).decode()

    def test_the_stream_requires_the_token(self):
        self.assertTrue(self.central.is_events("GET", "/api/events"))
        status, _, _ = self.central.events_gate("GET", "/api/events", HOST)
        self.assertEqual(status, 401)
        self.assertIsNone(self.central.events_gate("GET", "/api/events", AUTH))
        forged = {**AUTH, "Host": "evil.example"}
        self.assertEqual(self.central.events_gate("GET", "/api/events", forged)[0], 403)

    def test_hello_then_change_only_when_a_signature_moves_then_keepalive(self):
        text = self.drive([{"alpha": "a1", "beta b": "b1"},
                           {"alpha": "a1", "beta b": "b1"},
                           {"alpha": "a2", "beta b": "b1"},
                           {"alpha": "a2", "beta b": "b1"},
                           {"alpha": "a2", "beta b": "b1"}])
        self.assertTrue(text.startswith("retry: 3000\n\nevent: hello\n"))
        self.assertEqual(text.count("event: change"), 1)
        self.assertIn('"project": "alpha", "signature": "a2"', text)
        self.assertIn(": keepalive", text)

    def test_a_backend_without_signature_never_emits_change(self):
        text = self.drive([{}, {}, {}])
        self.assertNotIn("event: change", text)

    def test_the_read_after_a_change_event_is_not_the_held_index(self):
        backend, portal = self.backends["alpha"], self.central.portals["alpha"]
        backend.index_signature = lambda: (len(backend.docs), None)
        before = self.call("GET", "/p/alpha/api/specs")[1]
        self.assertEqual([2, None], before["signature"])
        stream = self.central.events(wait=1, sleep=lambda _: backend.create_spec(
            "plans", DOC.format(title="A3")))
        self.assertIn(b'"alpha": [2, null]', next(stream))
        self.assertIn(b'"project": "alpha", "signature": [3, null]', next(stream))
        stream.close()
        after = self.call("GET", "/p/alpha/api/specs")[1]
        self.assertEqual((3, [3, None]), (after["count"], after["signature"]))
        with mock.patch.object(backend, "list_specs") as listed:  # an unmoved index is still held
            portal.change_token()
            self.assertEqual(3, self.call("GET", "/p/alpha/api/specs")[1]["count"])
        listed.assert_not_called()

    def test_the_contract_read_carries_no_signature(self):
        status, body = self.call("GET", "/p/alpha/api/specs?contract=management/v1")
        self.assertEqual((200, False), (status, "signature" in body))

    def test_a_real_socket_streams_events_with_the_token(self):
        for portal in self.central.portals.values():
            portal.change_token = lambda: "sig"
        server = serve_mod.make_central_server(self.central)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                         f"{portal_mod.TOKEN_HEADER}: {TOKEN}\r\n\r\n".encode())
            data = b""
            while b"event: hello" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
        self.assertIn(b"text/event-stream", data)
        self.assertIn(b"event: hello", data)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            self.assertIn(b" 401 ", conn.recv(4096))

    def test_a_page_that_left_before_the_answer_is_not_an_error(self):
        for where in ("end_headers", "wfile.write"):
            with self.subTest(where):
                request = mock.MagicMock(headers={}, path="/api/events", close_connection=False)
                request.configure_mock(**{f"{where}.side_effect": BrokenPipeError})
                portal_mod.respond(request, "GET", lambda *_: (404, {}, b"{}"), "cq")
                self.assertTrue(request.close_connection)

    def test_a_closed_stream_gives_its_thread_back_before_the_next_keepalive(self):
        for portal in self.central.portals.values():
            portal.change_token = lambda: "sig"
        server = serve_mod.make_central_server(self.central)
        ended, finish = [], server.shutdown_request
        server.shutdown_request = lambda request: (finish(request), ended.append(request))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        ask = (f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
               f"{portal_mod.TOKEN_HEADER}: {TOKEN}\r\n\r\n").encode()
        conns = [socket.create_connection(("127.0.0.1", port), timeout=5) for _ in range(10)]
        for conn in conns:
            self.addCleanup(conn.close)
            conn.sendall(ask)
            data = b""
            while b"event: hello" not in data:
                data += conn.recv(4096)
        for conn in conns[1:]:
            conn.close()
        deadline = time.monotonic() + 5
        while len(ended) < 9 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(9, len(ended), "the open stream stays, the closed ones end")


class Discovery(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="quenching-disc-")
        self.addCleanup(shutil.rmtree, self.home, True)
        patch = mock.patch.dict(os.environ, {"HOME": self.home, "USERPROFILE": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        from quenching.portal import registry
        self.registry = registry

    def listening(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        self.addCleanup(sock.close)
        return sock.getsockname()[1]

    def test_written_0600_read_only_with_a_live_port_and_removed_by_its_owner(self):
        reg = self.registry
        port = self.listening()
        reg.write_discovery({"pid": os.getpid(), "host": "127.0.0.1", "port": port,
                             "token": "tok", "url": f"http://127.0.0.1:{port}/"})
        path = reg.discovery_path()
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        found = reg.read_discovery()
        self.assertEqual((found["port"], found["token"]), (port, "tok"))
        self.assertFalse(reg.remove_discovery(os.getpid() + 1))
        self.assertTrue(path.exists())
        self.assertTrue(reg.remove_discovery(os.getpid()))
        self.assertIsNone(reg.read_discovery())

    def test_a_dead_port_or_a_missing_file_reads_as_none(self):
        reg = self.registry
        self.assertIsNone(reg.read_discovery())
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        dead = probe.getsockname()[1]
        probe.close()
        reg.write_discovery({"pid": 1, "host": "127.0.0.1", "port": dead, "token": "t",
                             "url": "u"})
        self.assertIsNone(reg.read_discovery())

    def test_cq_portal_info_prints_the_file_or_refuses(self):
        reg = self.registry
        out = io_capture(lambda: portal_main(["info", "--json"]))
        self.assertEqual(out[0], 2)
        port = self.listening()
        reg.write_discovery({"pid": os.getpid(), "host": "127.0.0.1", "port": port,
                             "token": "tok", "url": f"http://127.0.0.1:{port}/"})
        code, text = io_capture(lambda: portal_main(["info", "--json"]))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text)["port"], port)


def io_capture(fn):
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn()
    return code, buf.getvalue()
