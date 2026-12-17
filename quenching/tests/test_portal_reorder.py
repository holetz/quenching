"""Saving the order never undoes a priority another person wrote (spec 2573).

Every case runs over a disposable git store whose origin is a local directory, with its own HOME;
the two servers are the real `cq specs serve` and `cq portal serve`, on a loopback port.
"""

import io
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
import test_specs_backends as remotes
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod
from quenching.specs.backends.azure import AzureBoardsBackend
from quenching.specs.backends.github import GitHubBackend
from quenching.specs.backends.hybrid import hybrid_wrap
from quenching.specs.parse.fields import set_frontmatter_record
from quenching.specs.sync import SyncCache, SyncedBackend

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


DOC = "---\ndate: 2026-01-01\n---\n\n# Spec\n\n## Problem\n\nWrong.\n"


class Remote:
    """What another person does on the provider, over either fixture. `between` runs once, right
    before the write number `at`: after the server checked, and before that level is stored."""

    def __init__(self):
        super().__init__()
        self.between, self.at, self.writes, self.clock = None, 0, 0, 0

    def about_to_write(self):
        self.writes += 1
        if self.between and self.writes == self.at:
            act, self.between = self.between, None
            act()

    def edit(self, spec, level=None, text=None):
        doc = self.document(spec)
        if level is not None:
            doc = set_frontmatter_record(doc, "priority", {"level": level})
        self.put(spec, doc.replace("Wrong.", text) if text else doc)


class Gh(Remote, remotes.GithubRemoteFixture):
    def seed(self, spec):
        self.issues[spec] = {"number": spec, "state": "open", "title": f"Spec {spec}",
                             "labels": [], "assignees": []}
        self.put(spec, DOC)

    def document(self, spec):
        return self.issues[spec]["body"].split("\n", 1)[1]

    def put(self, spec, doc):
        self.clock += 1
        self.issues[spec].update(body=hybrid_wrap(doc), updated_at=f"t{self.clock}")

    def listings(self):
        return sum("issues?state=all" in c.get("path", "") for c in self.calls)

    def __call__(self, cwd, *argv, stdin=None):
        path = next((a for a in argv if a.startswith("repos/")), "")
        if "/labels" in path:  # the colors of the rendered labels: nothing this suite reads
            return 0, "[[]]" if "PATCH" not in argv else "{}", ""
        writing = "PATCH" in argv and "/issues/" in path
        if argv[:1] == ("api",) and "/issues/" in path and not writing:
            self.about_to_write()  # the revision check that opens each write
        answer = super().__call__(cwd, *argv, stdin=stdin)
        if writing:
            self.clock += 1
            self.issues[int(path.rsplit("/", 1)[1])]["updated_at"] = f"t{self.clock}"
        return answer


class Az(Remote, remotes.AzureRemoteFixture):
    def seed(self, spec):
        self.items[spec] = {"id": spec, "rev": 0, "fields": {
            "System.Id": spec, "System.Title": f"Spec {spec}", "System.State": "Active",
            "System.Tags": "quenching-spec"}}
        self.put(spec, DOC)

    def document(self, spec):
        return self.items[spec]["fields"]["System.Description"].split("\n", 1)[1]

    def put(self, spec, doc):
        self.items[spec]["rev"] += 1
        self.items[spec]["fields"]["System.Description"] = hybrid_wrap(doc, fmt="div")

    def listings(self):
        return sum(c["kind"] == "query" for c in self.calls)

    def __call__(self, cwd, *argv, stdin=None):
        if argv[:1] != ("rest",):
            if argv[:2] == ("devops", "invoke"):
                return self.batch(argv)
            return super().__call__(cwd, *argv, stdin=stdin)
        self.about_to_write()
        spec = int(argv[argv.index("--uri") + 1].rsplit("/", 1)[1].split("?")[0])
        body = argv[argv.index("--body") + 1][1:]
        ops = json.loads(pathlib.Path(body).read_text(encoding="utf-8"))
        test = ops.pop(0)
        if test != {"op": "test", "path": "/rev", "value": self.items[spec]["rev"]}:
            return 1, "", "TF26071: test operation failed on /rev"
        pathlib.Path(body).write_text(json.dumps(ops), encoding="utf-8")
        answer = super().__call__(cwd, *argv, stdin=stdin)
        self.items[spec]["rev"] += 1
        return answer

    def batch(self, argv):
        wanted = json.loads(pathlib.Path(argv[argv.index("--in-file") + 1]).read_text(
            encoding="utf-8"))["ids"]
        self.calls.append({"kind": "batch"})
        return 0, json.dumps({"value": [self._copy(self.items[i]) for i in wanted]}), ""


class WithoutABatchWrite:
    """GitHub and Azure Boards, whose backend holds its listing in memory: `gh` and `az` are
    simulated, and the portal and the backend are the real ones."""

    IDS = ["11", "12", "13", "14"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.remote, backend, module, runner = self.store()
        for level, spec in enumerate(self.IDS, 1):
            self.remote.seed(int(spec))
            self.remote.edit(int(spec), level=level)
        for patch in (mock.patch.object(module, runner, side_effect=self.remote),
                      mock.patch.dict(backends_mod._BACKEND_CACHE, {self.root: backend}, clear=True),
                      mock.patch("sys.stderr", io.StringIO())):
            patch.start()
            self.addCleanup(patch.stop)
        self.portal = portal_mod.Portal(self.root, "t0ken", False, "127.0.0.1", PORT)
        self.open_page()

    call, save = UnderTheLock.call, UnderTheLock.save

    def open_page(self):
        rows = self.call("specs?refresh=1")[1]["specs"]
        self.read = {str(r["id"]): str(r["priority"]["level"]) for r in rows}

    def levels(self):
        return [self.remote.document(int(i)).split("level: ")[1][0] for i in self.IDS]

    def test_a_priority_changed_outside_refuses_before_any_write(self):
        self.remote.edit(11, level=4)
        self.remote.edit(14, level=1)
        order, before = ["12", "11", "13", "14"], self.remote.listings()
        for _ in range(2):
            status, body = self.save(order)
            self.assertEqual((409, "sp-reorder-changed"), (status, body["code"]), body)
        self.assertEqual([("11", "4"), ("14", "1")],
                         [(c["id"], c["current"]) for c in body["changed"]])
        self.assertEqual(["14", "12", "13", "11"], [s["id"] for s in body["current"]])
        self.assertEqual((0, 2), (self.remote.writes, self.remote.listings() - before))
        status, body = self.save(order, {s["id"]: s["level"] for s in body["current"]})
        self.assertEqual((200, 3), (status, body.get("written")), body)  # 13 was at 3 already
        self.assertEqual(["2", "1", "3", "4"], self.levels())

    def test_a_text_changed_outside_is_kept_and_does_not_refuse(self):
        self.remote.edit(14, text="Theirs.")  # the first of the order
        before = self.remote.listings()
        status, body = self.save(self.IDS[::-1])
        self.assertEqual((200, 4), (status, body.get("written")), body)
        self.assertEqual(1, self.remote.listings() - before)
        self.assertIn("Theirs.", self.remote.document(14))
        self.assertEqual(["4", "3", "2", "1"], self.levels())

    def test_a_change_during_the_write_says_how_far_it_went_and_a_new_save_ends_it(self):
        self.remote.at, self.remote.between = 3, lambda: self.remote.edit(12, text="Theirs.")
        status, body = self.save(self.IDS[::-1])
        self.assertEqual((409, 2, 2, {"14": "1", "13": "2"}),
                         (status, body["written"], body["pending"], body["levels"]), body)
        status, body = self.save(self.IDS[::-1], {**self.read, **body["levels"]})
        self.assertEqual((200, 2), (status, body.get("written")), body)
        self.assertIn("Theirs.", self.remote.document(12))
        self.assertEqual(["4", "3", "2", "1"], self.levels())


class OnGitHub(WithoutABatchWrite, unittest.TestCase):
    def store(self):
        return Gh(), GitHubBackend("owner/repo", self.root, open_issues=4), remotes.gh_mod, "_gh_run"


class OnAzure(WithoutABatchWrite, unittest.TestCase):
    def store(self):
        return Az(), AzureBoardsBackend(
            "org", "proj", {"plans": "Active", "archive": "Closed"}, self.root,
            discovery_tag="quenching-spec"), remotes.az_mod, "_az_run"


class OnAzureWithTheLocalCache(OnAzure):
    def store(self):
        remote, backend, *runner = super().store()
        cache = SyncCache(os.path.join(self.root, "cache"))
        return remote, SyncedBackend(backend, cache, ttl=300), *runner


if __name__ == "__main__":
    unittest.main()
