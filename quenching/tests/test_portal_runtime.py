"""A `cq deploy` made while a portal is open never drops a connection nor leaves half a write (spec 2576).

Each server runs as a process from a disposable copy of the plugin, over a disposable repository whose
origin is a local directory, with a disposable HOME. No request leaves the machine.
"""
import contextlib
import http.client
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import cli as deploy_cli
from quenching.portal import serve as portal_serve
from quenching.specs import portal as portal_mod
from quenching.specs import portal_modules, portal_runtime

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
COMMANDS = {"specs": "cq specs serve", "portal": "cq portal serve"}


class Disposable:
    """One server of `plugin` over one repository; `call` is one request on its own connection."""

    def __init__(self, case, server: str, plugin: pathlib.Path):
        self.server, self.cq = server, plugin / "assets" / "bin" / "cq"
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="quenching-runtime-")).resolve()
        case.addCleanup(shutil.rmtree, tmp, True)
        self.repo, origin = tmp / "repo", tmp / "origin.git"
        home = tmp / "home"
        home.mkdir()
        self.env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home),
                    "PYTHONDONTWRITEBYTECODE": "1"}
        for argv in (("init", "-q", "--bare", origin), ("init", "-q", "-b", "main", self.repo),
                     ("-C", self.repo, "config", "user.name", "t"),
                     ("-C", self.repo, "config", "user.email", "t@example.test"),
                     ("-C", self.repo, "remote", "add", "origin", origin)):
            subprocess.run(["git", *map(str, argv)], check=True, env=self.env)
        (self.repo / ".agents").mkdir()
        (self.repo / ".agents" / "quenching.json").write_text('{"backend": "git"}', encoding="utf-8")
        for argv in (("add", "-A"), ("commit", "-qm", "start"), ("push", "-q", "origin", "main")):
            subprocess.run(["git", "-C", str(self.repo), *argv], check=True, env=self.env)
        self.cli("specs", "--root", str(self.repo), "new", "alpha", "--title", "Alpha",
                 stdin="## Problem\n\nWrong.\n")
        self.start(case, tmp)

    def start(self, case, tmp):
        server, self.prefix = self.server, ""
        if server == "portal":
            self.cli("portal", "add", str(self.repo), "--name", "demo")
            self.prefix = "/p/demo"
        argv = [server, *(["--root", str(self.repo)] if server == "specs" else []), "serve", "--json"]
        self.errors = open(tmp / "stderr", "w+", encoding="utf-8")
        case.addCleanup(self.errors.close)
        self.process = subprocess.Popen([sys.executable, str(self.cq), *argv], env=self.env,
                                        cwd=self.repo, stdout=subprocess.PIPE, stderr=self.errors,
                                        text=True, encoding="utf-8")
        case.addCleanup(self.stop)
        text = ""
        while not text.rstrip().endswith("\n}"):
            line = self.process.stdout.readline()
            if not line:
                self.errors.seek(0)
                raise AssertionError(f"the server did not start: {text}{self.errors.read()}")
            text += line
        info = json.loads(text)
        self.port = info["port"]
        status, headers, _ = self.raw("GET", "/?" + info["url"].partition("?")[2])
        self.cookie = headers["Set-Cookie"].partition(";")[0]

    def stop(self):
        self.process.kill()
        self.process.wait(30)
        self.process.stdout.close()

    def cli(self, *argv, stdin=None):
        done = subprocess.run([sys.executable, str(self.cq), *argv], cwd=self.repo, env=self.env,
                              input=stdin, capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            raise AssertionError(done.stdout + done.stderr)
        return done.stdout

    def raw(self, method, target, body=None, headers=None):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)) as link:
            link.request(method, target, body, headers or {})
            answer = link.getresponse()
            return answer.status, dict(answer.getheaders()), answer.read()

    def call(self, method, route, data=None, **extra):
        headers = {"Cookie": self.cookie, **extra}
        if method == "POST":
            headers |= {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        status, got, body = self.raw(method, f"{self.prefix}/api/{route}",
                                     None if data is None else json.dumps(data), headers)
        return status, got, json.loads(body)


def newer(plugin: pathlib.Path) -> None:
    """What a deploy of a newer version does to the code: modules loaded late ask an already loaded
    one for a name it did not have."""
    package = plugin / "assets" / "bin" / "quenching"
    with open(package / "common" / "output.py", "a", encoding="utf-8") as stream:
        stream.write("\n\nNEWER = True\n")
    for late in ("deploy/tree.py", "deploy/cli.py", "specs/activity.py", "config/__init__.py",
                 "specs/parse/records.py", "git/base.py"):
        path = package / late
        path.write_text(path.read_text(encoding="utf-8").replace(
            "from __future__ import annotations\n",
            "from __future__ import annotations\nfrom quenching.common.output import NEWER\n", 1),
            encoding="utf-8")


class DeployUnderAnOpenPortal(unittest.TestCase):
    def setUp(self):
        self.plugin = pathlib.Path(tempfile.mkdtemp(prefix="quenching-plugin-")).resolve() / "quenching"
        self.addCleanup(shutil.rmtree, self.plugin.parent, True)
        shutil.copytree(PLUGIN, self.plugin, ignore=shutil.ignore_patterns("tests", "__pycache__"))

    def test_every_route_answers_and_the_deploy_is_refused_whole(self):
        for server, command in COMMANDS.items():
            with self.subTest(server=server):
                plugin = self.plugin.parent / server
                shutil.copytree(self.plugin, plugin)
                at = Disposable(self, server, plugin)
                status, headers, specs = at.call("GET", "specs")
                self.assertEqual(200, status, specs)
                self.assertNotIn(portal_runtime.HEADER, headers)
                spec = str(specs["specs"][0]["id"])
                newer(plugin)
                before = sorted(p for p in at.repo.rglob("*") if ".git" not in p.parts)
                for method, route, data in (
                        ("GET", "modules", None), ("GET", "deploy-plan?modules=core", None),
                        ("POST", "deploy", {"modules": ["quenching-specs"], "planId": "x"})):
                    status, headers, body = at.call(method, route, data)
                    self.assertEqual((409, "sp-portal-restart"), (status, body.get("code")), route)
                    self.assertIn(f"`{command}`", body["message"])
                    self.assertEqual(command, headers[portal_runtime.HEADER])
                self.assertEqual(before, sorted(p for p in at.repo.rglob("*") if ".git" not in p.parts))
                for route in ("config", "specs?refresh=1", f"specs/{spec}", "search?q=a", "epics",
                              "human", "schedule", "settings", "docs", "activity"):
                    status, headers, body = at.call("GET", route)
                    self.assertEqual((200, True), (status, body["ok"]), (route, body))
                    self.assertEqual(command, headers[portal_runtime.HEADER])
                for route, data in (
                        ("section", {"spec": spec, "heading": "Design", "body": "kept"}),
                        ("discovery", {"spec": spec, "text": "found"}),
                        ("reorder", {"order": [spec], "levels": {spec: ""}}),
                        ("capture", {"title": "Beta", "problem": "Other."}),
                        ("settings", {"key": "specs.chat.model", "value": "sonnet", "layer": "project"}),
                        ("push", {})):
                    status, _, body = at.call("POST", route, data)
                    self.assertEqual((200, True), (status, body["ok"]), (route, body))
                page = at.call("GET", f"specs/{spec}?refresh=1")[2]
                status, _, body = at.call("POST", "approve", {
                    "spec": spec, "title": page["spec"]["title"],
                    "versions": {s["heading"]: s["version"] for s in page["sections"]}})
                self.assertEqual((422, "sp-portal-not-ready"), (status, body["code"]))
                status, _, body = at.call("GET", f"specs/{spec}")
                self.assertEqual("kept", next(s["body"] for s in body["sections"]
                                              if s["heading"] == "Design").strip())
                at.errors.seek(0)
                self.assertEqual("", at.errors.read())

    def test_a_bad_length_is_an_answer(self):
        at = Disposable(self, "specs", self.plugin)
        for length in ("abc", "-1"):
            status, _, body = at.raw("POST", "/api/push", None, {"Content-Length": length})
            self.assertEqual((400, "sp-portal-bad-length"), (status, json.loads(body)["code"]))


class TheRuntime(unittest.TestCase):
    def test_a_real_deploy_loads_nothing_that_pin_left_out(self):
        script = (
            "import pathlib, subprocess, sys, tempfile, threading\n"
            f"sys.path.insert(0, {str(PLUGIN / 'assets' / 'bin')!r})\n"
            "import quenching.specs.portal\n"
            "from quenching.specs import portal_docs, portal_modules, portal_runtime, portal_settings\n"
            "portal_runtime.pin()\n"
            "had = set(sys.modules)\n"
            "with tempfile.TemporaryDirectory() as tmp:\n"
            "    subprocess.run(['git', 'init', '-q', tmp], check=True)\n"
            "    _, plan = portal_modules.plan_payload(tmp, 'quenching-specs')\n"
            "    data = {'modules': plan['modules'], 'planId': plan['planId']}\n"
            "    status, body = portal_modules.deploy_payload(tmp, data, threading.RLock())\n"
            "    assert status == 200, body\n"
            "    portal_settings.settings_payload(tmp, {}), portal_docs.docs_payload(tmp)\n"
            "late = sorted(n for n in set(sys.modules) - had if n.startswith('quenching'))\n"
            "assert not late, late\n")
        with tempfile.TemporaryDirectory() as home:
            done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                                  env={**os.environ, "HOME": home, "USERPROFILE": home})
        self.assertEqual(0, done.returncode, done.stderr)

    def test_the_disk_is_looked_at_once_a_second_and_never_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.py")
            pathlib.Path(path).write_text("a = 1\n", encoding="utf-8")
            with mock.patch.dict(portal_runtime._PINNED, {path: portal_runtime._stamp(path)}, clear=True), \
                    mock.patch.dict(portal_runtime._STATE, {"at": 0.0, "changed": False}), \
                    mock.patch.object(portal_runtime.time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.object(portal_runtime, "_stamp", wraps=portal_runtime._stamp) as looks, \
                    mock.patch("builtins.open", side_effect=AssertionError("read a file")):
                clock = [10.0]
                for _ in range(50):
                    self.assertFalse(portal_runtime.changed())
                self.assertEqual(1, looks.call_count)
                os.unlink(path)
                self.assertFalse(portal_runtime.changed())
                self.assertTrue(portal_runtime.changed(now=True))
                clock[0] = 99.0
                self.assertTrue(portal_runtime.changed())
                self.assertEqual(2, looks.call_count)

    def test_a_deploy_that_lands_while_the_plan_is_built_writes_nothing(self):
        answers = [None, portal_runtime.refusal("cq portal serve")]
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            _, plan = portal_modules.plan_payload(tmp, "quenching-specs")
            with mock.patch.object(deploy_cli, "write") as write:
                status, body = portal_modules.deploy_payload(
                    tmp, {"modules": plan["modules"], "planId": plan["planId"]},
                    threading.RLock(), lambda: answers.pop(0))
            self.assertEqual((409, "sp-portal-restart"), (status, body["code"]))
            write.assert_not_called()
            self.assertEqual([".git"], os.listdir(tmp))

    def test_an_exception_is_named_in_the_answer(self):
        for exc, expected in ((ValueError("x"), (500, "sp-portal-failed")),
                              (ImportError("y"), (409, "sp-portal-restart"))):
            with self.subTest(exc=exc), contextlib.redirect_stderr(io.StringIO()) as printed:
                status, body = portal_runtime.failure(exc, "cq specs serve")
                self.assertEqual(expected, (status, body["code"]))
                self.assertIn(type(exc).__name__, printed.getvalue())

    def test_the_stream_says_it_once(self):
        central = portal_serve.Central(portal_mod, lambda root: [], [], "t")
        with mock.patch.object(portal_runtime, "changed", return_value=True):
            sent = b"".join(central.events(limit=3, sleep=lambda _s: None))
        self.assertEqual(1, sent.count(b"event: restart"))
        self.assertIn(b'{"command": "cq portal serve"}', sent)


if __name__ == "__main__":
    unittest.main()
