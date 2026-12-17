"""Saving the order never undoes a priority another person wrote (spec 2573).

Every case runs over a disposable git store whose origin is a local directory, with its own HOME;
the two servers are the real `cq specs serve` and `cq portal serve`, on a loopback port.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod

CQ = pathlib.Path(portal_mod.__file__).resolve().parents[2] / "cq"
PORT = 4321
HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": "t0ken",
           "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}


class OrderCase(unittest.TestCase):
    """Four specs at levels 1 to 4, `self.ids` in that order."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        origin, self.repo, home = (os.path.join(tmp.name, n) for n in ("origin.git", "repo", "home"))
        os.makedirs(home)
        self.env = {**os.environ, "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(home, ".cache")}
        for argv in (("init", "-q", "--bare", origin), ("init", "-q", "-b", "main", self.repo),
                     ("-C", self.repo, "config", "user.email", "test@example.com"),
                     ("-C", self.repo, "config", "user.name", "Test"),
                     ("-C", self.repo, "remote", "add", "origin", origin)):
            subprocess.run(["git", *argv], check=True, env=self.env)
        pathlib.Path(self.repo, ".claude").mkdir()
        pathlib.Path(self.repo, ".claude", "quenching.json").write_text('{"backend": "git"}',
                                                                        encoding="utf-8")
        self.ids = [self.new(f"Spec {n}") for n in range(1, 5)]
        for level, spec in enumerate(self.ids, 1):
            self.level(spec, level)

    def cq(self, *argv, stdin=""):
        done = subprocess.run([sys.executable, str(CQ), *argv], cwd=self.repo, env=self.env,
                              input=stdin, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return done.stdout

    def new(self, title):
        return str(json.loads(self.cq("specs", "new", title, "--json",
                                      stdin="## Problem\n\nWrong.\n"))["id"])

    def level(self, spec, level):
        self.cq("specs", "record", spec, "priority", "--set", f"level={level}")

    def refs(self):
        """Every ref of the clone: the same text means no write at all, not even a local one."""
        return subprocess.run(["git", "-C", self.repo, "for-each-ref"], env=self.env, check=True,
                              capture_output=True, text=True).stdout


class OverTheServers(OrderCase):
    def serve(self, *argv):
        server = subprocess.Popen([sys.executable, str(CQ), *argv, "--port", "0", "--json"],
                                  cwd=self.repo, env={**self.env, "PYTHONUNBUFFERED": "1"},
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait, 30)
        self.addCleanup(server.terminate)
        text = ""
        while True:
            line = server.stdout.readline()
            self.assertTrue(line, f"the server stopped: {text}")
            text += line
            try:
                url = json.loads(text)["url"]
                break
            except ValueError:
                continue
        self.origin = url.split("/?")[0]
        with urllib.request.urlopen(url, timeout=30) as page:
            self.cookie = page.headers["Set-Cookie"].split(";")[0]

    def call(self, route, data=None):
        request = urllib.request.Request(
            f"{self.origin}{self.prefix}/api/{route}",
            data=None if data is None else json.dumps(data).encode(),
            headers={"Cookie": self.cookie, "Origin": self.origin,
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def check(self):
        one, two, three, four = self.ids
        rows = self.call("specs")[1]["specs"]
        read = {str(r["id"]): str((r["priority"] or {}).get("level", "")) for r in rows}
        self.assertEqual({one: "1", two: "2", three: "3", four: "4"}, read)
        self.level(four, 1)
        self.level(one, 4)
        before, mine = self.refs(), [two, one, three, four]
        status, body = self.call("reorder", {"order": mine, "levels": read})
        self.assertEqual((409, "sp-reorder-changed"), (status, body["code"]), body)
        self.assertEqual([(one, "1", "4"), (four, "4", "1")],
                         [(c["id"], c["read"], c["current"]) for c in body["changed"]])
        self.assertEqual([four, two, three, one], [s["id"] for s in body["current"]])
        self.assertEqual(before, self.refs())

        status, body = self.call("reorder", {"order": mine})
        self.assertEqual((409, "sp-reorder-levels-missing"), (status, body["code"]), body)
        self.assertIn("recarregue a página", body["remedy"])
        self.assertEqual(before, self.refs())

        shown = {one: "4", two: "2", three: "3", four: "1"}
        status, body = self.call("reorder", {"order": mine, "levels": shown})
        self.assertEqual((200, {two: "1", one: "2", three: "3", four: "4"}),
                         (status, body.get("levels")), body)
        rows = self.call("specs")[1]["specs"]
        self.assertEqual(mine, [str(r["id"]) for r in sorted(rows, key=lambda r: r["rank"])])

    def test_cq_specs_serve(self):
        self.prefix = ""
        self.serve("specs", "serve")
        self.check()

    def test_cq_portal_serve(self):
        self.cq("portal", "add", self.repo)
        self.prefix = "/p/repo"
        self.serve("portal", "serve")
        self.check()


class UnderTheLock(OrderCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        # Without the endless fetch thread, which would outlive the test in this process.
        still = mock.patch.object(portal_mod.Portal, "_start_refresher",
                                  lambda _, backend: setattr(backend, "fetch_on_read", False))
        still.start()
        self.addCleanup(still.stop)
        self.portal = portal_mod.Portal(self.repo, "t0ken", False, "127.0.0.1", PORT)
        self.read = dict(zip(self.ids, "1234"))

    def call(self, route, data=None):
        status, _, out = self.portal.handle("GET" if data is None else "POST", "/api/" + route,
                                            HEADERS, json.dumps(data or {}).encode())
        return status, json.loads(out)

    def save(self, order, levels=None):
        return self.call("reorder", {"order": order, "levels": levels or self.read})

    def stored(self):
        return [str(r["id"]) for r in sorted(
            (r for r in self.call("specs?refresh=1")[1]["specs"] if r["rank"]),
            key=lambda r: r["rank"])]

    def test_of_two_orders_saved_together_one_is_kept_whole(self):
        orders, answers = (self.ids[::-1], self.ids[1:] + self.ids[:1]), []
        people = [threading.Thread(target=lambda o=o: answers.append((self.save(o), o)))
                  for o in orders]
        for person in people:
            person.start()
        for person in people:
            person.join()
        (kept, order), (refused, _) = sorted(answers, key=lambda a: a[0][0])
        self.assertEqual((200, 409, "sp-reorder-changed"),
                         (kept[0], refused[0], refused[1].get("code")))
        self.assertEqual(order, self.stored())

    def test_what_is_not_a_priority_of_the_list_never_refuses(self):
        self.cq("specs", "discover", self.ids[0], "found")
        other = self.new("Outside the list")
        self.level(other, 2)
        self.assertEqual(200, self.save(self.ids[::-1])[0])
        self.assertIn("level: 2", self.cq("specs", "show", other, "--full"))

    def test_an_archived_spec_of_the_list_refuses(self):
        self.cq("specs", "section", self.ids[3], "Outcome", "--write", stdin="Dropped.\n")
        self.cq("specs", "promote", self.ids[3], "--to", "archive", "--outcome", "abandoned")
        before = self.refs()
        status, body = self.save(self.ids[::-1])
        self.assertEqual((409, [(self.ids[3], True)]),
                         (status, [(c["id"], c["archived"]) for c in body["changed"]]), body)
        self.assertNotIn(self.ids[3], [s["id"] for s in body["current"]])
        self.assertEqual(before, self.refs())

    def test_repeating_a_save_whose_answer_was_lost_passes(self):
        order = self.ids[::-1]
        self.assertEqual([4, 0], [self.save(order)[1]["written"] for _ in range(2)])

    def between(self, act):
        """`act` runs in another process after the server read and before it writes."""
        backend = backends_mod.open_backend(self.repo)[0]
        write, acts = backend.write_specs, [act]

        def late(items):
            if acts:
                acts.pop()()
            return write(items)
        return mock.patch.object(backend, "write_specs", late)

    def test_a_write_of_another_process_in_the_middle_is_judged_by_what_it_changed(self):
        with self.between(lambda: self.cq("specs", "discover", self.ids[0], "found")):
            self.assertEqual(200, self.save(self.ids[::-1])[0])
        self.assertIn("- found", self.cq("specs", "show", self.ids[0], "--full"))
        read = dict(zip(self.ids[::-1], "1234"))
        with self.between(lambda: self.level(self.ids[0], 1)):
            status, body = self.save(self.ids, read)
        self.assertEqual((409, "sp-reorder-changed"), (status, body.get("code")), body)
        self.assertEqual({self.ids[0]: "1", self.ids[3]: "1", self.ids[2]: "2", self.ids[1]: "3"},
                         {s["id"]: s["level"] for s in body["current"]})

    def test_levels_that_do_not_cover_the_order_are_a_bad_request(self):
        before = self.refs()
        for levels in ({self.ids[0]: "1"}, {i: 1 for i in self.ids}, ["1"]):
            with self.subTest(levels=levels):
                status, body = self.save(self.ids[::-1], levels)
                self.assertEqual((400, "sp-portal-bad-input"), (status, body["code"]))
        self.assertEqual(before, self.refs())


if __name__ == "__main__":
    unittest.main()
