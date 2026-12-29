"""`cq toolchain outdated` (spec 3063): what it asks, what it proposes and what it never claims."""
from __future__ import annotations

import contextlib
import http.server
import io
import itertools
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from datetime import datetime, timezone
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.config.schema import REGISTRY
from quenching.specs.selective import SEVERITIES
from quenching.toolchain import sources
from quenching.toolchain.cli import main
from quenching.toolchain.outdated import POLICY_KEY, check, human

ASK_OSV = sources.request   # the tests replace it, except the ones about the request itself
REAL_RUN = sources.run   # likewise, except the one that needs the real npm
NOW = datetime(2026, 1, 20, tzinfo=timezone.utc)   # the wait ends at 2026-01-13
OLD, FRESH = "2026-01-01T00:00:00Z", "2026-01-19T00:00:00Z"
PIN, NEXT, TAG = "a" * 40, "b" * 40, "c" * 40
LOCK = '''requires-python = ">=3.11"
[[package]]
name = "private-app"
version = "9.9.9"
source = { virtual = "." }
dependencies = [{ name = "web" }]
[package.dev-dependencies]
dev = [{ name = "lint" }]
[[package]]
name = "web"
version = "1.2.0"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "lint"
version = "3.0"
source = { registry = "https://pypi.org/simple" }
[[package]]
name = "deep"
version = "0.1"
source = { registry = "https://pypi.org/simple" }
'''
NPM_LOCK = {"name": "private-site", "lockfileVersion": 3, "packages": {
    "": {"name": "private-site", "version": "9.9.9", "dependencies": {"ui": "^1.0.0"}},
    "packages/private-lib": {"name": "private-lib", "version": "9.9.9",
                             "devDependencies": {"ui": "2.0.0"}},
    "node_modules/private-lib": {"resolved": "packages/private-lib", "link": True},
    "node_modules/ui": {"version": "1.0.0", "resolved": "https://r.example/ui/-/ui-1.0.0.tgz"},
    "packages/private-lib/node_modules/ui": {"version": "2.0.0"},
    "node_modules/forked": {"version": "1.0.0", "resolved": "git+ssh://git@h.example/x.git#1"}}}
WORKFLOW = f"steps:\n  - uses: Own/act@{PIN} # v1.0.0\n"


def advisory(name: str, ecosystem: str, *events: dict, severity: str | None = "HIGH",
             code: str = "GHSA-1", aliases: tuple = ()) -> dict:
    record = {"id": code, "aliases": list(aliases), "affected": [
        {"package": {"name": name, "ecosystem": ecosystem},
         "ranges": [{"type": "ECOSYSTEM", "events": list(events)}]}]}
    return record | ({"database_specific": {"severity": severity}} if severity else {})


class World:
    """The tools and OSV, answering from tables and remembering what they were told."""

    def __init__(self) -> None:
        self.missing: set[str] = set()
        self.records: dict[str, list[dict]] = {}
        self.uv = {"web": "1.4.0", "lint": "4.1", "lint<4": "3.2"}
        self.registry = "https://r.example/"   # npm's default, before what `.npmrc` says
        self.audit: dict = {"vulnerabilities": {}}
        self.views = {"ui": {"versions": ["1.0.0", "1.1.0", "1.2.0", "2.0.0", "3.0.0-rc.1", "9.0.0"],
                             "dist-tags": {"latest": "2.0.0"},
                             "time": {"1.0.0": OLD, "1.1.0": OLD, "1.2.0": FRESH, "2.0.0": OLD,
                                      "3.0.0-rc.1": OLD, "9.0.0": OLD}}}
        self.tags = {"v1.0.0": PIN, "v1": PIN, "v1.1.0": NEXT, "v2.0.0": TAG}
        self.releases = [{"tag_name": "v2.0.0", "published_at": FRESH},
                         {"tag_name": "v1.1.0", "published_at": OLD}]
        self.repository = {"full_name": "own/act", "private": False}
        self.osv_down = False
        self.told: list[str] = []
        self.public: set[str] = set()   # each name that reached a public registry or OSV

    def run(self, argv, cwd, *, stdin="", env=None):
        self.told.append(" ".join(argv) + "\n" + stdin)
        if argv[0] in self.missing:
            raise sources.Unanswered(f"`{argv[0]}` is not installed")
        if argv[0] == "uv":
            wanted = stdin.split()
            self.public |= {name.split("<")[0] for name in wanted}
            if any(name not in self.uv for name in wanted):
                return 1, "", "not found in the package registry"
            return 0, "".join(f"{n.split('<')[0]}=={self.uv[n]}\n" for n in wanted), ""
        if argv[:2] == ["npm", "config"]:
            settings = pathlib.Path(cwd, ".npmrc")
            lines = settings.read_text(encoding="utf-8").split() if settings.is_file() else []
            return 0, json.dumps({"registry": self.registry,
                                  **dict(line.split("=", 1) for line in lines if "=" in line)}), ""
        if argv[:2] == ["npm", "audit"]:
            asked = json.loads(pathlib.Path(cwd, "package-lock.json").read_text(encoding="utf-8"))
            self.public |= {place.rpartition("node_modules/")[2] for place, item
                            in asked["packages"].items() if "version" in item}
            self.told += [path.read_text(encoding="utf-8")
                          for path in sorted(pathlib.Path(cwd).glob("package*.json"))]
            return 1, json.dumps(self.audit), ""
        if argv[:2] == ["npm", "view"]:
            self.public.add(argv[2])
            return 0, json.dumps(self.views.get(argv[2], {"time": {}})), ""
        if argv[0] == "git":
            return 0, "".join(f"{sha}\trefs/tags/{tag}\n" for tag, sha in self.tags.items()), ""
        if not argv[-1].endswith("/releases?per_page=100"):
            return (0, json.dumps(self.repository), "") if self.repository else (1, "", "Not Found")
        return 0, json.dumps([{"html_url": "https://github.com/own/act/releases/tag/x", **item}
                              for item in self.releases]), ""

    def request(self, path, body=None, **_deadline):
        if self.osv_down:
            raise sources.Unanswered("OSV did not answer: refused")
        if body is None:
            code = path.rpartition("/")[2]
            return next(r for found in self.records.values() for r in found if r["id"] == code)
        self.told.append(json.dumps(body))
        self.public |= {query["package"]["name"] for query in body["queries"]}
        return {"results": [{"vulns": [{"id": r["id"]} for r in
                                       self.records.get(query["package"]["name"], [])]}
                            for query in body["queries"]]}


class Outdated(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.world = World()
        for name in ("run", "request"):
            patch = mock.patch.object(sources, name, getattr(self.world, name))
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, *names: str, policy: str | None = None) -> None:
        texts = {"uv.lock": LOCK, "package-lock.json": json.dumps(NPM_LOCK),
                 ".github/workflows/ci.yml": WORKFLOW}
        if policy:
            texts[".agents/quenching.json"] = json.dumps(
                {"specs": {"release": {"blockVulnerabilityFrom": policy}}})
            names = (*names, ".agents/quenching.json")
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(texts[name], encoding="utf-8")

    def check(self) -> dict:
        payload, refusal = check(str(self.root), NOW)
        self.assertEqual({}, refusal)
        assert payload is not None
        return payload

    def part(self) -> dict:
        (only,) = self.check()["ecosystems"]
        return only

    @staticmethod
    def moves(part: dict) -> list[tuple]:
        return [(r["name"], r["current"], r["target"], r["level"]) for r in part["updates"]]

    def test_uv_proposes_for_direct_dependencies_and_judges_every_package(self):
        self.write("uv.lock")
        self.world.records["deep"] = [advisory("deep", "PyPI", {"introduced": "0"}, {"fixed": "0.2"})]
        part = self.part()
        self.assertEqual("measured", part["state"])
        self.assertEqual([("lint", "3.0", "3.2", "minor"), ("lint", "3.0", "4.1", "major"),
                          ("web", "1.2.0", "1.4.0", "minor")], self.moves(part))
        self.assertEqual([("GHSA-1", "deep", "high", "0.2", "uv.lock")],
                         [(r["id"], r["name"], r["severity"], r["fixedIn"], r["path"])
                          for r in part["vulnerabilities"]])
        self.assertIn("--exclude-newer 2026-01-13T00:00:00Z", self.world.told[0])

    def test_npm_waits_and_stops_at_latest_and_reads_each_version_in_its_range(self):
        self.write("package-lock.json")
        self.world.audit = {"vulnerabilities": {"ui": {"via": [
            {"url": "https://github.com/advisories/GHSA-9999-9999-9999", "severity": "critical",
             "range": ">=2.0.0 <2.0.1"}, "reached-through-another"]}}}
        part = self.part()
        self.assertEqual([("ui", "1.0.0", "1.1.0", "minor"), ("ui", "1.0.0", "2.0.0", "major")],
                         self.moves(part))
        self.assertEqual([("GHSA-9999-9999-9999", "2.0.0", "critical", "2.0.1")],
                         [(r["id"], r["current"], r["severity"], r["fixedIn"])
                          for r in part["vulnerabilities"]])
        self.assertEqual(["package-lock.json: forked (no registry version)"], part["notCompared"])

    def test_a_vulnerable_pre_release_blocks(self):
        """Defect 2 of spec 3093: npm returned the advisory and the range dropped it."""
        lock = {"packages": {"": {"dependencies": {"next-auth": "beta"}}, "node_modules/next-auth": {
            "version": "5.0.0-beta.1", "resolved": "https://r.example/next-auth/-/n.tgz"}}}
        self.write("package-lock.json", policy="critical")
        (self.root / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
        self.world.audit = {"vulnerabilities": {"next-auth": {"via": [
            {"url": "https://github.com/advisories/GHSA-9999-9999-9999", "severity": "critical",
             "range": "<5.0.0-beta.30"}]}}}
        payload = self.check()
        self.assertEqual((False, ["next-auth 5.0.0-beta.1: GHSA-9999-9999-9999"]),
                         (payload["ok"], payload["blocking"]))

    def test_an_action_is_placed_by_its_commit_and_asked_by_its_own_name(self):
        self.write(".github/workflows/ci.yml")
        self.world.records["own/act"] = [
            advisory("own/act", "GitHub Actions", {"introduced": "0"}, {"fixed": "1.0.1"}),
            advisory("own/act", "GitHub Actions", {"introduced": "0"}, {"fixed": "1.0.0"},
                     code="GHSA-2")]
        part = self.part()
        self.assertEqual([("Own/act", "v1.0.0", "v1.1.0", "minor")], self.moves(part))
        self.assertEqual((PIN, NEXT), (part["updates"][0]["currentSha"],
                                       part["updates"][0]["targetSha"]))
        self.assertEqual(["GHSA-1"], [r["id"] for r in part["vulnerabilities"]])

    def test_a_request_carries_names_and_versions_only(self):
        self.write("uv.lock", "package-lock.json")
        self.check()
        said = "\n".join(self.world.told)
        self.assertIn("web", said)
        self.assertNotIn("private", said)
        self.assertNotIn("9.9.9", said)

    def test_what_was_not_answered_is_never_measured(self):
        everything = ("uv.lock", "package-lock.json", ".github/workflows/ci.yml")
        self.write(*everything)
        self.world.missing = {"uv", "npm", "git", "gh"}
        self.world.osv_down = True
        payload = self.check()
        self.assertEqual({"uv": "not-measured", "npm": "not-measured",
                          "github-actions": "not-measured"},
                         {p["ecosystem"]: p["state"] for p in payload["ecosystems"]})
        self.assertTrue(payload["ok"])
        self.assertIn("not measured: `npm` is not installed", human(payload))
        self.assertNotIn("BLOCKED", human(payload))

    def test_the_text_names_the_lock_only_where_there_are_two(self):
        self.write("package-lock.json")
        self.assertNotIn("[package-lock.json]", human(self.check()))
        (self.root / "site").mkdir()
        (self.root / "site" / "package-lock.json").write_text(json.dumps(NPM_LOCK), encoding="utf-8")
        text = human(self.check())
        self.assertIn("ui 1.0.0 -> 1.1.0 [package-lock.json]", text)
        self.assertIn("ui 1.0.0 -> 1.1.0 [site/package-lock.json]", text)

    def test_one_half_unanswered_keeps_the_other_and_says_so(self):
        self.write("uv.lock")
        self.world.osv_down = True
        part = self.part()
        self.assertEqual(("not-measured", 3), (part["state"], len(part["updates"])))
        self.assertEqual(["OSV did not answer: refused"], part["reasons"])

    def osv(self, answer) -> None:
        """A local OSV: `answer(path, body)` is the JSON it sends, the bytes it sends one by one,
        or the address it redirects to."""
        class Handler(http.server.BaseHTTPRequestHandler):
            def reply(self, body=None):
                said = answer(self.path, body)
                self.send_response(302 if isinstance(said, str) else 200)
                if isinstance(said, str):
                    self.send_header("Location", said)
                self.end_headers()
                with contextlib.suppress(OSError):   # the caller may be gone
                    if isinstance(said, bytes):
                        for byte in said:
                            self.wfile.write(bytes([byte]))
                            time.sleep(0.02)
                    else:
                        self.wfile.write(json.dumps(said).encode())

            def do_GET(self):
                self.reply()

            def do_POST(self):
                self.reply(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def log_message(self, *_args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for patch in (mock.patch.object(sources, "request", ASK_OSV),
                      mock.patch.object(sources, "OSV", f"http://127.0.0.1:{server.server_port}"),
                      mock.patch.dict("os.environ", {"no_proxy": "127.0.0.1"})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_an_osv_answer_outside_its_shape_is_never_clean(self):
        """Defect 5 of spec 3093: a traceback, an id dropped in silence, or pages without end."""
        self.write("uv.lock")
        good = advisory("web", "PyPI", {"introduced": "0"})
        batch: dict = {}
        record: object = good
        pages = iter(range(20))   # a reader that follows a repeated page ends clean, not never

        def answer(path, body):
            if body is None:
                return record
            if "next_page_token" in (batch.get("each") or {}) and next(pages, None) is None:
                return {"results": [{} for _ in body["queries"]]}
            return batch.get("said") or {"results": [
                batch.get("each", {"vulns": [{"id": "GHSA-1"}]}) for _ in body["queries"]]}
        self.osv(answer)
        self.assertEqual("measured", self.part()["state"])
        self.assertEqual(3, len(self.part()["vulnerabilities"]))

        def ranges(*events):
            return {**good, "affected": [{"ranges": [{"type": "ECOSYSTEM", "events": list(events)}]}]}
        for said in ([1], {"results": None}, {"results": []}):
            batch = {"said": said}
            with self.subTest(batch=said):
                self.assertEqual("not-measured", self.part()["state"])
        for each in (None, [], {"vulns": None}, {"vulns": ["GHSA-1"]}, {"vulns": [{}]},
                     {"vulns": [{"id": 1}]}, {"next_page_token": 1}):
            batch = {"each": each}
            with self.subTest(each=each):
                self.assertEqual("not-measured", self.part()["state"])
        batch = {"each": {"next_page_token": "same"}}
        with self.subTest("the same page again"):
            self.assertEqual("not-measured", self.part()["state"])
        batch = {}
        for record in ([], {}, {**good, "id": "GHSA-2"}, {**good, "affected": ["web"]},
                       {**good, "withdrawn": True}, {**good, "aliases": [1]}, ranges({}),
                       ranges({"introduced": 0}), ranges({"fixed": "1"}),
                       ranges({"introduced": "0", "fixed": "1"})):
            with self.subTest(record=record):
                part = self.part()
                self.assertEqual(("not-measured", []), (part["state"], part["vulnerabilities"]))

    def test_osv_is_asked_at_its_own_host_only(self):
        """Spec 3098: a redirect to another host was followed, and its clean answer trusted."""
        self.write("uv.lock")
        clean = {"results": [{}, {}, {}]}
        asked = []
        self.osv(lambda path, _body: asked.append(path) or clean)
        elsewhere = sources.OSV
        self.osv(lambda path, _body: f"{elsewhere}/taken" if path == "/querybatch" else clean)
        part = self.part()
        self.assertEqual("not-measured", part["state"])
        self.assertIn("redirects to another host", part["reasons"][0])
        self.assertEqual([], asked)
        self.osv(lambda path, _body: "/moved" if path == "/querybatch" else clean)
        self.assertEqual("measured", self.part()["state"])

    def test_an_osv_that_drips_its_answer_is_given_up(self):
        """Defect 5 of spec 3093: every byte started the wait again."""
        self.write("uv.lock")
        self.osv(lambda _path, _body: b'{"results": [{}, {}, {}]}')
        self.assertEqual("measured", self.part()["state"])
        with mock.patch.object(sources, "TIMEOUT_S", 0.2):
            part = self.part()
        self.assertEqual(("not-measured", ["OSV gave no complete answer in 0.2 s"]),
                         (part["state"], part["reasons"]))

    def test_one_package_uv_cannot_find_does_not_hide_the_others(self):
        self.write("uv.lock")
        del self.world.uv["web"]
        part = self.part()
        self.assertEqual(["lint", "lint"], [r["name"] for r in part["updates"]])
        self.assertEqual("not-measured", part["state"])

    def test_a_failed_uv_call_quotes_none_of_uv(self):
        """An index can answer with the credential it was sent, and uv prints it (spec 3338)."""
        self.write("uv.lock")
        secret = "plain-" + "Zq9" * 6
        said = f"error: Failed to fetch\n  Caused by: Server message: you sent user:{secret}\n"
        with mock.patch.object(sources, "run", lambda *_args, **_kwargs: (2, "", said)):
            part = self.part()
        self.assertEqual("not-measured", part["state"])
        self.assertEqual(["`uv pip compile` failed; run it beside the lock to see why"],
                         part["reasons"])
        self.assertNotIn(secret, json.dumps(part))

    def test_a_private_python_package_reaches_no_public_registry(self):
        """Defect 1 of spec 3093: `web` is private, and PyPI has a 99.0.0 of the same name."""
        self.write("uv.lock")
        (self.root / "uv.lock").write_text(LOCK.replace(
            '"1.2.0"\nsource = { registry = "https://pypi.org/simple" }',
            '"1.2.0"\nsource = { registry = "https://r.example/simple" }'), encoding="utf-8")
        self.world.uv["web"] = "99.0.0"
        part = self.part()
        self.assertEqual({"lint", "deep"}, self.world.public)
        self.assertEqual({"lint"}, {row["name"] for row in part["updates"]})
        self.assertEqual("not-measured", part["state"])
        self.assertEqual(["uv.lock: web (from a registry other than PyPI)"], part["notCompared"])

    def test_a_private_npm_package_reaches_no_public_registry(self):
        """Defect 6 of spec 3093: the advisory endpoint got the name of every locked package."""
        npmjs, corp = "https://registry.npmjs.org", "https://npm.corp.example"
        def locked(place, url=None, **more):
            return {f"node_modules/{place}": {"version": "1.0.0", **({"resolved": url} if url else {}),
                                              **more}}
        packages = {
            **locked("ui", f"{npmjs}/ui/-/ui-1.0.0.tgz"), **locked("by-lock", f"{corp}/by-lock.tgz"),
            **locked("@corp/by-scope", f"{npmjs}/@corp/by-scope.tgz"), **locked("unplaced"),
            **locked("look-alike", f"{npmjs}.evil.example/x.tgz"),
            **locked("ui/node_modules/public-bundle", inBundle=True),
            **locked("by-lock/node_modules/corp-bundle", inBundle=True)}
        packages[""] = {"dependencies": dict.fromkeys(
            ("ui", "by-lock", "@corp/by-scope", "unplaced", "look-alike"), "1")}
        self.write("package-lock.json")
        (self.root / "package-lock.json").write_text(json.dumps({"packages": packages}),
                                                     encoding="utf-8")
        (self.root / ".npmrc").write_text(f"@corp:registry={corp}/\n", encoding="utf-8")
        self.world.registry = f"{npmjs}/"
        part = self.part()
        self.assertEqual({"ui", "public-bundle"}, self.world.public)
        self.assertEqual("not-measured", part["state"])
        tied = "tied to a registry other than registry.npmjs.org"
        self.assertEqual(
            {f"package-lock.json: {name} ({why})" for name, why in (
                ("by-lock", tied), ("@corp/by-scope", tied), ("look-alike", tied),
                ("corp-bundle", tied), ("unplaced", "the lock omits `resolved` "
                                          "(npm's `omit-lockfile-registry-resolved`)"))},
            set(part["notCompared"]))

    def npmrc_seen(self) -> list[pathlib.Path]:
        """Run the check over an `.npmrc` with a fake token; the file npm found in its folder."""
        self.write("package-lock.json")
        settings = self.root / ".npmrc"
        settings.write_text("//r.example/:_authToken=not-a-token\n", encoding="utf-8")
        settings.chmod(0o600)
        seen: list[pathlib.Path] = []
        run = self.world.run

        def spy(argv, cwd, **more):
            if argv[0] == "npm":
                lent = pathlib.Path(cwd, ".npmrc")
                seen.append(lent)
                self.assertEqual(settings.read_bytes(), lent.read_bytes())
                self.look(lent)
            return run(argv, cwd, **more)
        with mock.patch.object(sources, "run", spy):
            self.assertEqual("measured", self.part()["state"])
        self.assertTrue(seen)
        self.assertFalse(seen[0].parent.exists())
        self.assertTrue(settings.is_file(), "the original stays")
        return seen

    @unittest.skipIf(os.name == "nt", "a symbolic link needs a privilege on Windows")
    def test_npm_reads_the_token_in_place(self):
        """Spec 3098: a killed check left a copy of the token in the temporary folder."""
        self.look = lambda lent: self.assertTrue(lent.is_symlink())
        self.npmrc_seen()

    def test_a_copy_has_the_mode_of_the_source(self):
        """Spec 3098: `600` became `664`."""
        def look(lent):
            self.assertFalse(lent.is_symlink())
            self.assertEqual((self.root / ".npmrc").stat().st_mode, lent.stat().st_mode)
        self.look = look
        with mock.patch.object(pathlib.Path, "symlink_to", side_effect=OSError("no privilege")):
            self.npmrc_seen()

    @unittest.skipIf(os.name == "nt", "Windows ends a process with no signal to catch")
    def test_a_terminated_check_leaves_no_folder_behind(self):
        """Spec 3098: SIGTERM skipped the cleanup, and the copy of the token stayed."""
        self.write("package-lock.json")
        (self.root / ".npmrc").write_text("//r.example/:_authToken=not-a-token\n", encoding="utf-8")
        place = self.root / "tmp"
        place.mkdir()
        script = (
            "import pathlib, sys, tempfile, time\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from quenching.toolchain import sources\n"
            "tempfile.tempdir = sys.argv[3]\n"
            "def no_link(*_): raise OSError('no privilege')\n"
            "pathlib.Path.symlink_to = no_link\n"
            "def run(argv, cwd, **_):\n"
            "    print('asked', flush=True)\n"
            "    time.sleep(60)\n"
            "sources.run = run\n"
            "sources.npm_answer(pathlib.Path(sys.argv[2]), 'package-lock.json', '2026')\n")
        source = str(pathlib.Path(sources.__file__).resolve().parents[2])
        with subprocess.Popen([sys.executable, "-c", script, source, str(self.root), str(place)],
                              stdout=subprocess.PIPE, text=True) as process:
            try:
                assert process.stdout is not None
                self.assertEqual("asked", process.stdout.readline().strip())
                self.assertEqual(1, len(list(place.rglob(".npmrc"))))
                process.terminate()
                self.assertEqual(-signal.SIGTERM, process.wait(30))
            finally:
                process.kill()
        self.assertEqual([], list(place.iterdir()))

    def test_a_lock_whose_root_is_marked_as_bundled_is_read_to_its_end(self):
        """Spec 3093: above the root there is only the root, so the walk never ended."""
        class Lock(dict):
            reads = 0

            def get(self, *args):
                self.reads += 1
                assert self.reads < 100, "the walk does not end"
                return super().get(*args)
        inside = {"inBundle": True, "version": "1.0.0"}
        packages = {"": {"inBundle": True}, "node_modules/ui": inside,
                    "node_modules/ui/node_modules/deep": inside}
        for place in packages:   # no subTest: past a failure here, the check below never returns
            self.assertEqual("", sources._npm_source(Lock(packages), place))
        self.write("package-lock.json")
        (self.root / "package-lock.json").write_text(json.dumps({"packages": packages}),
                                                     encoding="utf-8")
        self.assertEqual(("not-measured", set()), (self.part()["state"], self.world.public))

    def test_the_reason_names_the_npm_option_that_drops_resolved(self):
        """Spec 3093: the reason has to say what to change."""
        self.write("package-lock.json")
        lock = json.dumps(NPM_LOCK).replace("https://r.example/ui/-/ui-1.0.0.tgz", "")
        (self.root / "package-lock.json").write_text(lock, encoding="utf-8")
        (reason,) = self.part()["reasons"]
        for said in ("the lock omits `resolved`", "omit-lockfile-registry-resolved", ": ui"):
            self.assertIn(said, reason)

    def test_a_mirror_is_asked_about_what_the_lock_takes_from_it_or_from_npm(self):
        self.write("package-lock.json")
        lock = json.loads(json.dumps(NPM_LOCK).replace("https://r.example/ui/",
                                                       "https://registry.npmjs.org/ui/"))
        (self.root / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
        for registry in ("https://person:word@r.example/npm", "https://registry.npmjs.org"):
            self.world.registry = registry
            self.assertEqual("measured", self.part()["state"])

    def test_npm_is_asked_nothing_when_it_does_not_tell_its_registry(self):
        self.write("package-lock.json")
        self.world.registry = None
        part = self.part()
        self.assertEqual((set(), "not-measured"), (self.world.public, part["state"]))
        self.assertIn("`npm config list` failed", part["reasons"][0])

    def test_a_private_registry_is_not_sent_to_osv(self):
        self.write("uv.lock")
        lock = self.root / "uv.lock"
        lock.write_text(LOCK.replace('"0.1"\nsource = { registry = "https://pypi.org/simple" }',
                                     '"0.1"\nsource = { registry = "https://r.example/simple" }'),
                        encoding="utf-8")
        part = self.part()
        self.assertEqual("not-measured", part["state"])
        self.assertIn("deep", part["reasons"][0])
        self.assertNotIn("deep", self.world.told[-1])

    def test_a_private_action_is_not_named_to_osv(self):
        """Defect 6 of spec 3093: OSV got the name of every action."""
        self.write(".github/workflows/ci.yml")
        for repository, why in (({"full_name": "own/act", "private": True}, "is private"),
                                ({"full_name": "own/act"}, "does not say"), (None, "Not Found")):
            with self.subTest(repository=repository):
                self.world.repository = repository
                part = self.part()
                self.assertEqual(set(), self.world.public)
                self.assertEqual("not-measured", part["state"])
                self.assertIn(why, part["reasons"][0])
                self.assertIn("Own/act not asked about in OSV", part["notCompared"][0])
                self.assertEqual(1, len(part["updates"]))

    def test_a_newer_tag_without_a_date_is_named(self):
        """Defect 4 of spec 3093: one dated release hid every tag without a date."""
        self.write(".github/workflows/ci.yml")
        self.assertEqual("measured", self.part()["state"])
        self.world.tags["v1.1"] = NEXT   # moves with v1.1.0, so it has its date
        self.assertEqual("measured", self.part()["state"])
        self.world.tags |= {"v1.9.0": "d" * 40, "v1.10.0": "e" * 40}
        self.world.releases.append({"tag_name": "v1.9.0", "published_at": None})
        part = self.part()
        self.assertEqual("not-measured", part["state"])
        self.assertIn("2 tag(s) after v1.0.0 with no dated release: v1.9.0, v1.10.0", part["reasons"][0])

    def test_an_error_in_the_place_of_an_answer_is_a_reason(self):
        """Spec 3093: an OSV error item read as clean, and a list for a tag name was a traceback."""
        self.write("uv.lock")
        with mock.patch.object(sources, "request", lambda _path, body=None, **_deadline: {
                "results": [{"code": 13, "message": "x"} for _ in body["queries"]]}):
            part = self.part()
        self.assertEqual(("not-measured", ["OSV answered a package outside its documented shape"]),
                         (part["state"], part["reasons"]))

    def test_a_release_without_a_tag_name_is_a_reason(self):
        self.write(".github/workflows/ci.yml")
        self.world.releases = [{"tag_name": ["v1.1.0"], "published_at": OLD}]
        part = self.part()
        self.assertEqual("not-measured", part["state"])
        self.assertIn("without its tag name", part["reasons"][0])

    def test_an_undated_major_tag_is_named(self):
        """Spec 3093: a tag without a dot was skipped, so `v5` read as up to date."""
        self.write(".github/workflows/ci.yml")
        dated = {"tag_name": "v4.1.0", "published_at": OLD}
        for tags, releases in (({"v4": PIN, "v5": NEXT}, []),
                               ({"v4.0.0": PIN, "v4": TAG, "v4.1.0": TAG, "v5": NEXT}, [dated])):
            with self.subTest(tags=tags):
                self.world.tags, self.world.releases = tags, releases
                part = self.part()
                self.assertEqual("not-measured", part["state"])
                self.assertTrue(part["reasons"][0].endswith("with no dated release: v5"))

    def test_a_date_or_a_build_number_is_no_newer_version(self):
        """Spec 3098: `20240101` read as a version after `v1.0.0`, and the action as not measured."""
        self.write(".github/workflows/ci.yml")
        tags = dict(self.world.tags)
        for pinned, odd in (("v1.0.0", ("20240101", "v20240101", "4711")), ("1.0.0", ("20240101",))):
            for tag in odd:
                with self.subTest(pinned=pinned, tag=tag):
                    self.world.tags = {pinned: PIN, "v1.1.0": NEXT, "v2.0.0": TAG, tag: "d" * 40}
                    self.assertEqual("measured", self.part()["state"])
        self.world.tags = {"2024.1.0": PIN, "20250101": "d" * 40}
        self.world.releases = [{"tag_name": "2024.1.0", "published_at": OLD}]
        with self.subTest("an action whose versions are dates"):
            self.assertIn("20250101", self.part()["reasons"][0])
        self.world.tags = {**tags, "v3": "d" * 40}
        with self.subTest("a version of the action"):
            self.assertIn("v3", self.part()["reasons"][0])

    def test_a_tag_that_drops_or_adopts_the_v_is_still_a_newer_version(self):
        """Spec 3098: an undated `5.0.0` after `v4.1.0` gave no reason."""
        self.write(".github/workflows/ci.yml")
        for pinned, newer, state in (("v4.1.0", "5.0.0", "not-measured"),
                                     ("4.1.0", "v5.0.0", "not-measured"),
                                     ("v4.1.0", "v2024.1.0", "measured")):
            with self.subTest(pinned=pinned, newer=newer):
                self.world.tags = {pinned: PIN, newer: "d" * 40}
                self.world.releases = [{"tag_name": pinned, "published_at": OLD}]
                part = self.part()
                self.assertEqual(state, part["state"])
                self.assertEqual(state != "measured", any(newer in said for said in part["reasons"]))

    def test_a_pinned_commit_is_read_by_its_version_not_by_its_date(self):
        """Spec 3098: a commit tagged `v5` and `20240101` was asked about as `20240101`, past any fix."""
        self.write(".github/workflows/ci.yml")
        self.world.tags = {"v5": PIN, "20240101": PIN}
        self.world.releases = [{"tag_name": "v5", "published_at": OLD}]
        self.world.records["own/act"] = [
            advisory("own/act", "GitHub Actions", {"introduced": "0"}, {"fixed": "5.1"})]
        self.assertEqual(["v5"], [row["current"] for row in self.part()["vulnerabilities"]])

    def test_an_action_commit_without_a_tag_or_a_dated_release_is_not_measured(self):
        self.write(".github/workflows/ci.yml")
        self.world.releases = []
        self.assertIn("no dated release", self.part()["reasons"][0])
        self.world.tags = {"v2.0.0": TAG}
        self.assertIn("carries no version tag", self.part()["reasons"][0])

    def test_an_ecosystem_no_reader_covers_is_named(self):
        (self.root / "Cargo.toml").write_text("", encoding="utf-8")
        (self.root / "package.json").write_text('{"dependencies": {"ui": "1"}}', encoding="utf-8")
        self.assertEqual({"cargo": "not-measured", "npm": "not-measured"},
                         {p["ecosystem"]: p["state"] for p in self.check()["ecosystems"]})

    def unchecked(self) -> dict[str, list[str]]:
        """Each dependency that was not checked, with the reasons."""
        found: dict[str, list[str]] = {}
        for entry in self.check()["unchecked"]:
            for name in entry["dependencies"]:
                found.setdefault(name, []).append(entry["reason"])
        return found

    def test_a_source_that_does_not_answer_leaves_every_name_unchecked(self):
        self.write("uv.lock", "package-lock.json", ".github/workflows/ci.yml")
        self.world.records = {}
        self.assertEqual({"forked": ["no registry version"]}, self.unchecked())
        self.world.osv_down = True
        self.assertEqual({"web", "lint", "deep", "Own/act", "forked"}, set(self.unchecked()))
        self.world.osv_down = False
        for tool, names in (("npm", {"ui", "forked"}), ("git", {"Own/act", "forked"}),
                            ("gh", {"Own/act", "forked"})):
            self.world.missing = {tool}
            with self.subTest(tool=tool):
                self.assertEqual(names, set(self.unchecked()))

    def test_a_failed_version_lookup_leaves_nothing_unchecked(self):
        self.write("uv.lock", ".github/workflows/ci.yml")
        self.world.missing = {"uv"}
        self.world.releases = []
        payload = self.check()
        self.assertEqual({"not-measured"}, {part["state"] for part in payload["ecosystems"]})
        self.assertEqual([], payload["unchecked"])

    def test_what_the_check_cannot_read_is_named_by_dependency_or_by_file(self):
        (self.root / "Cargo.toml").write_text("", encoding="utf-8")
        (self.root / "package.json").write_text('{"dependencies": {"ui": "1"}}', encoding="utf-8")
        (self.root / "uv.lock").write_text("", encoding="utf-8")
        (self.root / "site").mkdir()
        (self.root / "site" / "package-lock.json").write_text("{}", encoding="utf-8")
        self.write(".github/workflows/ci.yml")
        (self.root / ".github/workflows/ci.yml").write_text(
            "steps:\n  - uses: own/tagged@v1\n", encoding="utf-8")
        self.assertEqual({"Cargo.toml", "package.json", "uv.lock", "site/package-lock.json",
                          "own/tagged"}, set(self.unchecked()))

    def test_an_action_commit_without_a_version_tag_is_unchecked(self):
        self.write(".github/workflows/ci.yml")
        self.world.tags = {"v2.0.0": TAG}
        self.assertIn("carries no version tag", self.unchecked()["Own/act"][0])

    def test_only_the_projects_own_path_packages_are_not_unchecked(self):
        (self.root / "libs" / "mine").mkdir(parents=True)
        package = '[[package]]\nname = "{}"\nversion = "1"\nsource = {}\n'
        sources_of = {"mine": '{ directory = "libs/mine" }', "edited": '{ editable = "libs/mine" }',
                      "outside": '{ editable = "../elsewhere" }', "copied": '{ directory = "../x" }',
                      "fromgit": '{ git = "https://h.example/x" }', "wheel": '{ path = "a.whl" }'}
        (self.root / "uv.lock").write_text("".join(package.format(*item) for item in
                                                   sources_of.items()), encoding="utf-8")
        self.assertEqual({"outside", "copied", "fromgit", "wheel"}, set(self.unchecked()))
        (self.root / "package-lock.json").write_text(json.dumps({"packages": {
            "": {}, "node_modules/inner": {"link": True, "resolved": "libs/mine"},
            "node_modules/outer": {"link": True, "resolved": "../elsewhere"}}}), encoding="utf-8")
        self.assertEqual({"outside", "copied", "fromgit", "wheel", "outer"}, set(self.unchecked()))

    def test_with_the_policy_an_unchecked_dependency_stops_and_is_named(self):
        self.write("package-lock.json", policy="critical")
        self.world.missing = {"npm"}
        payload = self.check()
        self.assertEqual((False, []), (payload["ok"], payload["blocking"]))
        text = human(payload)
        self.assertIn("BLOCKED by specs.release.blockVulnerabilityFrom", text)
        self.assertIn("npm ui [package-lock.json]: `npm` is not installed", text)
        self.assertIn("run `cq toolchain outdated` again", text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(1, main(["--root", str(self.root), "outdated"]))

    def test_every_unchecked_case_stops_only_with_the_policy(self):
        def cargo():
            (self.root / "Cargo.toml").write_text("", encoding="utf-8")
        def loose():
            (self.root / "package.json").write_text('{"dependencies": {"ui": "1"}}', encoding="utf-8")
        def tagged():
            self.write(".github/workflows/ci.yml")
            (self.root / ".github/workflows/ci.yml").write_text(
                "steps:\n  - uses: own/tagged@v1\n", encoding="utf-8")
        def offline():
            self.write("uv.lock")
            self.world.osv_down = True
        def private():
            self.write(".github/workflows/ci.yml")
            self.world.repository = {"full_name": "own/act", "private": True}
        for case in (cargo, loose, tagged, offline, private):
            for policy, ok in ((None, True), ("critical", False)):
                with self.subTest(case=case.__name__, policy=policy):
                    self.setUp()
                    case()
                    if policy:
                        self.write(policy=policy)
                    self.assertEqual(ok, self.check()["ok"])

    def test_with_the_policy_a_clean_check_or_a_failed_version_lookup_goes_on(self):
        self.write("uv.lock", ".github/workflows/ci.yml", policy="low")
        self.assertTrue(self.check()["ok"])
        self.world.missing = {"uv"}
        self.assertTrue(self.check()["ok"])

    def declare(self, exceptions, *, policy: str | None = "low",
                name: str = ".agents/quenching.json") -> None:
        release = ({"blockVulnerabilityFrom": policy} if policy else {}) | (
            {} if exceptions is None else {"uncheckedExceptions": exceptions})
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"specs": {"release": release}}), encoding="utf-8")

    def test_an_exception_lets_an_unchecked_dependency_through_and_is_named(self):
        self.write("uv.lock")
        self.world.osv_down = True
        self.declare([{"dependency": name, "reason": f"why {name}"} for name in ("web", "lint")])
        payload = self.check()
        self.assertEqual((False, ["deep"]),
                         (payload["ok"], [n for e in payload["unchecked"] for n in e["dependencies"]]))
        self.declare([{"dependency": name, "reason": f"why {name}"}
                      for name in ("web", "lint", "deep", "gone")])
        payload = self.check()
        self.assertEqual((True, []), (payload["ok"], payload["unchecked"]))
        self.assertEqual({"web", "lint", "deep"},
                         {row["dependency"] for row in payload["exceptions"]["used"]})
        text = human(payload)
        self.assertIn("exception used: web [uv.lock], not checked: OSV did not answer: refused — "
                      "why web", text)
        self.assertIn("exception that matches nothing: gone — why gone", text)
        (self.root / "uv.lock").unlink()
        self.assertIn("exception that matches nothing: gone", human(self.check()))

    def test_an_exception_never_covers_a_vulnerability_that_was_found(self):
        self.write("uv.lock")
        self.world.records["web"] = [advisory("web", "PyPI", {"introduced": "0"})]
        self.declare([{"dependency": "web", "reason": "accepted"}])
        payload = self.check()
        self.assertEqual((False, ["web 1.2.0: GHSA-1"]), (payload["ok"], payload["blocking"]))
        self.assertEqual(["web"], [row["dependency"] for row in payload["exceptions"]["unused"]])

    def test_an_exception_without_a_reason_is_refused(self):
        for bad in ([{"dependency": "web"}], [{"dependency": "web", "reason": "  "}],
                    [{"reason": "x"}], [{"dependency": "web", "reason": "x", "until": "2027"}],
                    ["web"], {"web": "x"}):
            with self.subTest(bad=bad):
                self.declare(bad)
                payload, refusal = check(str(self.root), NOW)
                self.assertIsNone(payload)
                self.assertEqual("sp-selective-config-invalid", refusal["code"])
                self.assertIn("uncheckedExceptions", refusal["message"])
        self.declare([{"dependency": "web"}], policy=None)
        self.assertTrue(self.check()["ok"], "without the policy nothing changes")

    def test_an_exception_of_the_local_or_user_file_is_not_read(self):
        self.write("uv.lock")
        self.world.osv_down = True
        everything = [{"dependency": name, "reason": "x"} for name in ("web", "lint", "deep")]
        self.declare(None)
        self.declare(everything, name=".agents/quenching.local.json")
        self.declare(everything, name="user.json")
        with mock.patch.dict("os.environ",
                             {"QUENCHING_USER_CONFIG": str(self.root / "user.json")}):
            payload = self.check()
        self.assertFalse(payload["ok"])
        self.assertEqual({"used": [], "unused": []}, payload["exceptions"])

    def test_only_a_declared_policy_blocks(self):
        self.world.records["web"] = [advisory("web", "PyPI", {"introduced": "0"}, severity="MODERATE")]
        self.write("uv.lock")
        self.assertTrue(self.check()["ok"])
        for policy, ok in (("high", True), ("moderate", False), ("low", False)):
            with self.subTest(policy=policy):
                self.write(policy=policy)
                payload = self.check()
                self.assertEqual((ok, [] if ok else ["web 1.2.0: GHSA-1"]),
                                 (payload["ok"], payload["blocking"]))
        self.world.records["web"] = [advisory("web", "PyPI", {"introduced": "0"}, severity=None)]
        self.write(policy="critical")
        self.assertFalse(self.check()["ok"], "an unknown severity is not below the declared one")

    def test_the_exit_code_and_a_refused_policy(self):
        self.write("uv.lock", policy="low")
        self.world.records["web"] = [advisory("web", "PyPI", {"introduced": "0"})]
        for policy, code in (("low", 1), ("severe", 2)):
            self.write(policy=policy)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(code, main(["--root", str(self.root), "outdated", "--json"]))

    def test_the_repository_is_left_as_it_was(self):
        self.write("uv.lock", "package-lock.json", ".github/workflows/ci.yml")

        def seen():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        before = seen()
        self.check()
        self.assertEqual(before, seen())

    def test_the_policy_key_is_registered_with_the_severities_the_verb_knows(self):
        self.assertEqual((list(SEVERITIES), None, "project"),
                         tuple(REGISTRY[POLICY_KEY][k] for k in ("choices", "default", "scope")))


class Revision(unittest.TestCase):
    """Spec 3189: the check of a release reads the commit being released, not the checkout."""

    VULNERABLE = LOCK
    CLEAN = LOCK.partition('[[package]]\nname = "deep"')[0]   # without the vulnerable package

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name, "repo")
        self.root.mkdir()
        self.world = World()
        for name in ("run", "request"):
            patch = mock.patch.object(sources, name, getattr(self.world, name))
            patch.start()
            self.addCleanup(patch.stop)
        self.world.records["deep"] = [advisory("deep", "PyPI", {"introduced": "0"})]
        self.git("init", "-q", "-b", "main")
        for key, value in (("user.email", "t@example.com"), ("user.name", "T"),
                           ("commit.gpgsign", "false"), ("core.hooksPath", str(self.root / "none"))):
            self.git("config", key, value)
        self.put("uv.lock", self.CLEAN)
        self.policy("low")
        self.commit("clean")

    def git(self, *argv: str, cwd: pathlib.Path | None = None) -> str:
        return subprocess.run(["git", *argv], cwd=cwd or self.root, check=True, capture_output=True,
                              text=True).stdout.strip()

    def put(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def policy(self, severity: str | None = "low", **more) -> None:
        release = ({"blockVulnerabilityFrom": severity} if severity else {}) | more
        self.put(".agents/quenching.json", json.dumps({"specs": {"release": release}}))

    def commit(self, subject: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def drop(self, blob: str) -> None:
        stored = self.root / ".git" / "objects" / blob[:2] / blob[2:]
        stored.chmod(0o600)   # git keeps it read-only, which Windows does not let go
        stored.unlink()

    def branch(self, name: str) -> str:
        """Commit what was put on a branch of its own, and go back to `main`."""
        self.git("checkout", "-q", "-b", name)
        sha = self.commit(name)
        self.git("checkout", "-q", "main")
        return sha

    def cli(self, *argv: str, root: pathlib.Path | None = None) -> tuple[int, dict]:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            code = main(["--root", str(root or self.root), "outdated", "--json", *argv])
        return code, json.loads(out.getvalue())

    def test_the_commit_is_judged_whatever_the_checkout_holds(self):
        self.put("uv.lock", self.VULNERABLE)
        sha = self.branch("released")
        self.assertEqual(0, self.cli()[0])
        before = self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")
        place = self.root.parent / "tmp"
        place.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(place)):
            code, payload = self.cli("--rev", "released")
        self.assertEqual((1, sha, str(self.root)), (code, payload["commit"], payload["root"]))
        self.assertEqual(["deep 0.1: GHSA-1"], payload["blocking"])
        self.assertIn(f"at commit {sha}", human(payload))
        self.assertEqual(before, (self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")))
        self.assertEqual([], list(place.iterdir()))
        self.put("uv.lock", self.VULNERABLE)   # uncommitted
        self.assertEqual(1, self.cli()[0])
        self.assertEqual(0, self.cli("--rev", "HEAD")[0])
        self.assertIsNone(self.cli()[1]["commit"])

    def test_the_block_and_the_exceptions_are_the_commit_s(self):
        self.put("uv.lock", self.VULNERABLE)
        self.commit("vulnerable")
        self.policy(None)
        code, payload = self.cli("--rev", "HEAD")
        self.assertEqual((1, "low"), (code, payload["policy"]["from"]))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "no block")
        self.policy("low")
        self.assertEqual(0, self.cli("--rev", "HEAD")[0])
        self.world.osv_down = True
        self.commit("block again")
        self.policy("low", uncheckedExceptions=[{"dependency": name, "reason": "x"}
                                                for name in ("web", "lint", "deep")])
        self.assertEqual(0, self.cli()[0])
        code, payload = self.cli("--rev", "HEAD")
        self.assertEqual((1, []), (code, payload["exceptions"]["used"]))

    def test_a_commit_takes_no_declaration_from_above_the_temporary_folder(self):
        self.git("rm", "-q", "-r", ".agents")
        self.commit("no configuration")
        above = self.root.parent / "above"
        (above / ".agents").mkdir(parents=True)
        (above / ".agents" / "quenching.json").write_text(
            json.dumps({"specs": {"release": {"blockVulnerabilityFrom": "low"}}}), encoding="utf-8")
        with mock.patch.object(tempfile, "tempdir", str(above)):
            code, payload = self.cli("--rev", "HEAD")
        self.assertEqual((0, None), (code, payload["policy"]["from"]))

    def test_a_folder_of_the_repository_reads_its_own_part_under_the_top_s_block(self):
        self.put("site/uv.lock", self.VULNERABLE)
        self.put("site/.github/workflows/ci.yml", WORKFLOW)
        self.commit("site")
        code, payload = self.cli("--rev", "HEAD", root=self.root / "site")
        self.assertEqual((1, {"github-actions": [".github/workflows/ci.yml"], "uv": ["uv.lock"]}),
                         (code, {part["ecosystem"]: part["sources"] for part in payload["ecosystems"]}))

    def test_a_configuration_file_that_cannot_be_read_refuses(self):
        blob = self.git("rev-parse", "HEAD:.agents/quenching.json")
        self.drop(blob)
        code, payload = self.cli("--rev", "HEAD")
        self.assertEqual((2, "tc-revision-unreadable"), (code, payload["code"]))
        self.assertIn(".agents/quenching.json", payload["message"])

    def test_an_invalid_policy_of_the_commit_refuses_and_names_the_commit(self):
        self.policy("severe")
        sha = self.commit("severe")
        self.policy("low")
        code, payload = self.cli("--rev", "HEAD")
        self.assertEqual((2, "sp-selective-config-invalid"), (code, payload["code"]))
        self.assertNotIn(tempfile.gettempdir() + os.sep + "cq-outdated", payload["message"])
        self.assertNotIn(sha[:12] + "/", payload["message"])

    def test_what_the_commit_lists_and_cannot_be_read_is_unchecked(self):
        self.put("web/package.json", json.dumps({"dependencies": {"ui": "1"}}))
        self.put(".github/workflows/ci.yml", WORKFLOW)
        self.commit("more")
        blob = self.git("rev-parse", "HEAD:web/package.json")
        self.drop(blob)
        # a symbolic link written into the tree, so the case needs no privilege to make one
        link = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.root, check=True,
                              input="elsewhere", capture_output=True, text=True).stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"120000,{link},linked/uv.lock")
        self.git("commit", "-q", "-m", "link")
        code, payload = self.cli("--rev", "HEAD")
        self.assertEqual(1, code)
        self.assertEqual({"web/package.json", "linked/uv.lock"},
                         {entry["source"] for entry in payload["unchecked"]
                          if entry["source"] == entry["dependencies"][0]})
        self.assertIn("linked/uv.lock", human(payload))

    def test_an_unreadable_file_stops_even_where_nothing_else_is_declared(self):
        self.git("rm", "-q", "uv.lock")
        self.git("commit", "-q", "-m", "no lock")
        link = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.root, check=True,
                              input="elsewhere", capture_output=True, text=True).stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"120000,{link},uv.lock")
        self.git("commit", "-q", "-m", "link")
        code, payload = self.cli("--rev", "HEAD")
        self.assertEqual((1, []), (code, payload["ecosystems"]))
        self.assertIn("not checked for vulnerabilities", human(payload))

    def test_a_revision_that_names_no_commit_refuses(self):
        for rev in ("nope", "-x", "HEAD:uv.lock"):
            with self.subTest(rev=rev):
                code, payload = self.cli(f"--rev={rev}")
                self.assertEqual((2, "tc-revision-unknown"), (code, payload["code"]))


TOKEN = "fake-token-0123456789"
AUDIT_LOCK = json.dumps({"name": "private-site", "lockfileVersion": 3, "packages": {
    "": {"name": "private-site", "dependencies": {"ui": "^1.0.0", "echo": "^1.0.0"}},
    **{f"node_modules/{name}": {"version": "1.0.0",
                                "resolved": f"https://registry.npmjs.org/{name}/-/{name}-1.0.0.tgz"}
       for name in ("ui", "echo")}}})


class ReleasedNpmrc(unittest.TestCase):
    """Spec 3189: how a commit's registry is reached, and where its token may go."""

    setUp = Revision.setUp
    git, put, policy, commit, cli = (Revision.git, Revision.put, Revision.policy, Revision.commit,
                                     Revision.cli)
    VULNERABLE, CLEAN = Revision.VULNERABLE, Revision.CLEAN
    MINE = f"//r.example/:_authToken={TOKEN}\n"

    def release(self) -> None:
        self.git("rm", "-q", "uv.lock")
        self.put("package-lock.json", json.dumps(NPM_LOCK))
        self.commit("npm")

    def seen(self) -> tuple[list[tuple[str, bool, bool]], dict, str]:
        """What npm found as `.npmrc` at each call: `(text, is a link, a copy lies beside)`."""
        found: list[tuple[str, bool, bool]] = []
        place = self.root.parent / "tmp"
        place.mkdir(exist_ok=True)
        run = self.world.run

        def spy(argv, cwd, **more):
            if argv[:2] == ["npm", "config"]:
                lent = pathlib.Path(cwd, ".npmrc")
                copies = [path for path in place.rglob("*")
                          if path.is_file() and not path.is_symlink()
                          and TOKEN.encode() in path.read_bytes()]
                found.append((lent.read_text(encoding="utf-8") if lent.is_file() else "",
                              lent.is_symlink(), bool(copies)))
            return run(argv, cwd, **more)
        with mock.patch.object(sources, "run", spy), \
                mock.patch.object(tempfile, "tempdir", str(place)):
            _code, payload = self.cli("--rev", "HEAD")
        return found, payload, json.dumps(payload) + human(payload)

    @unittest.skipIf(os.name == "nt", "a symbolic link needs a privilege on Windows")
    def test_the_checkout_s_untracked_file_is_used_in_place_when_the_commit_has_none(self):
        self.release()
        self.put(".npmrc", self.MINE)
        found, _payload, text = self.seen()
        self.assertEqual([(self.MINE, True, False)], found)
        self.assertNotIn(TOKEN, text)

    @unittest.skipIf(os.name == "nt", "a symbolic link needs a privilege on Windows")
    def test_the_commit_s_file_wins_and_a_tracked_one_of_the_checkout_is_not_used(self):
        self.release()
        self.put(".npmrc", "registry=https://r.example/\n")
        self.commit("settings")
        self.put(".npmrc", self.MINE)
        self.assertEqual(["registry=https://r.example/\n"], [text for text, *_ in self.seen()[0]])
        self.git("checkout", "-q", "--", ".npmrc")
        self.git("rm", "-q", ".npmrc")
        self.git("commit", "-q", "-m", "gone")
        self.put(".npmrc", self.MINE)
        self.git("add", ".npmrc")   # tracked by the checkout, absent from the commit
        self.assertEqual([""], [text for text, *_ in self.seen()[0]])

    def test_where_no_link_can_be_made_the_untracked_file_is_not_copied_and_it_says_why(self):
        self.release()
        self.put(".npmrc", self.MINE)
        with mock.patch.object(pathlib.Path, "symlink_to", side_effect=OSError("no privilege")):
            found, payload, text = self.seen()
        self.assertEqual([("", False, False)], found)
        self.assertIn("no symbolic link can be made", payload["ecosystems"][0]["reasons"][0])
        self.assertTrue(all("no symbolic link" in entry["reason"] for entry in payload["unchecked"]))
        self.assertNotIn(TOKEN, text)

    def test_a_credential_tied_to_no_host_leaves_the_file_unused(self):
        self.release()
        self.put(".npmrc", f"_authToken={TOKEN}\n")
        found, payload, text = self.seen()
        self.assertEqual("", found[0][0])
        self.assertIn("tied to no registry host", payload["ecosystems"][0]["reasons"][0])
        self.assertNotIn(TOKEN, text)

    def test_the_commit_s_file_that_cannot_be_read_is_not_replaced_by_the_checkout_s(self):
        self.release()
        link = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.root, check=True,
                              input="elsewhere", capture_output=True, text=True).stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"120000,{link},.npmrc")
        self.git("commit", "-q", "-m", "link")
        self.put(".npmrc", self.MINE)
        found, payload, _text = self.seen()
        self.assertEqual("", found[0][0])
        self.assertIn(".npmrc", [entry["source"] for entry in payload["unchecked"]])

    @unittest.skipIf(os.name == "nt", "a symbolic link needs a privilege on Windows")
    def test_with_the_real_npm_the_token_reaches_its_host_alone_and_no_output(self):
        npm = shutil.which("npm")
        if npm is None:
            if os.environ.get("CI"):
                self.fail("the token test needs npm and may not be skipped in CI")
            self.skipTest("npm is not installed")
        received: dict[str, list[str]] = {"own": [], "other": []}
        other = ""

        def server(who: str, host: str) -> http.server.ThreadingHTTPServer:
            class Fake(http.server.BaseHTTPRequestHandler):
                def answer(self, code: int, body: dict, **headers):
                    text = json.dumps(body).encode()
                    self.send_response(code)
                    for name, value in headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(text)))
                    self.end_headers()
                    self.wfile.write(text)

                def do_GET(self):
                    sent = self.headers.get("Authorization") or ""
                    received[who].append(f"{self.path} {sent}")
                    if who == "own" and self.path == "/ui":
                        self.answer(302, {}, Location=f"{other}ui")
                    else:   # a registry that echoes what it was sent
                        self.answer(403, {"error": f"refused: {sent}"})

                def do_POST(self):
                    self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    received[who].append(f"{self.path} {self.headers.get('Authorization') or ''}")
                    self.answer(200, {})

                def log_message(self, *_args):
                    pass

            made = http.server.ThreadingHTTPServer((host, 0), Fake)
            threading.Thread(target=made.serve_forever, daemon=True).start()
            self.addCleanup(made.server_close)
            self.addCleanup(made.shutdown)
            return made
        own = server("own", "127.0.0.1").server_port
        other = f"http://localhost:{server('other', 'localhost').server_port}/"

        self.git("rm", "-q", "uv.lock")
        self.put("package-lock.json", AUDIT_LOCK)
        self.commit("npm")
        self.put(".npmrc", f"registry=http://127.0.0.1:{own}/\n"
                           f"//127.0.0.1:{own}/:_authToken={TOKEN} # ci token\n")
        home = self.root.parent / "home"
        home.mkdir()
        env = {name: value for name, value in os.environ.items()
               if not name.lower().startswith("npm_config_") and not name.lower().endswith("_proxy")}
        env |= {"HOME": str(home), "npm_config_userconfig": str(home / "none"),
                "npm_config_globalconfig": str(home / "none-either"),
                "npm_config_cache": str(home / "cache"), "npm_config_fetch_retries": "0"}
        with mock.patch.object(sources, "run", REAL_RUN), mock.patch.dict(os.environ, env, clear=True):
            code, payload = self.cli("--rev", "HEAD")
            version = subprocess.run([npm, "--version"], capture_output=True, text=True).stdout.strip()
        text = json.dumps(payload) + human(payload)
        self.assertIn(f"/ui Bearer {TOKEN}", received["own"], payload)
        self.assertIn(f"/echo Bearer {TOKEN}", received["own"], payload)
        self.assertTrue(received["other"], "the redirect never reached the second host")
        self.assertNotIn(TOKEN, "".join(received["other"]))
        self.assertEqual(0, code, payload)
        self.assertNotIn("refused", text)   # not a word of the registry's answer
        self.assertIn("failed with E403", text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("127.0.0.1", text)
        warnings.warn(f"token test ran against npm {version}: the fake registry received the token "
                      "and the second host did not", stacklevel=1)

    def test_nothing_a_registry_says_reaches_the_output(self):
        """Spec 3189: a registry that repeats the token in every field npm can hand on."""
        self.release()
        upper = "EFAKETOKEN0123456789"   # a token that looks like an error code
        self.put(".npmrc", f"//r.example/:_authToken={TOKEN} ;ci\n")
        said = {"name": TOKEN, "title": TOKEN, "severity": TOKEN, "source": TOKEN,
                "url": f"https://github.com/advisories/{TOKEN}", "range": f"<99.0.0-{TOKEN}"}
        audit = {"vulnerabilities": {name: {"name": TOKEN, "via": [said, TOKEN]}
                                     for name in ("ui", TOKEN)}}
        views = {"ui": {"versions": [f"9.0.0+{TOKEN}", f"1.5.0.{TOKEN}", TOKEN],
                        "dist-tags": {"latest": "9.9.9", TOKEN: TOKEN},
                        "time": {f"9.0.0+{TOKEN}": OLD, f"1.5.0.{TOKEN}": OLD, TOKEN: TOKEN}}}
        refusal = {"message": TOKEN, "code": upper, "statusCode": TOKEN, "body": TOKEN,
                   "error": {"code": upper, "summary": TOKEN, "detail": TOKEN}}
        hostile = {"advisories": {}, "a refused audit": {"audit": refusal},
                   "a refused view": {"view": refusal}, "a refused config": {"config": refusal}}
        run = self.world.run
        for label, refused in hostile.items():
            def spy(argv, cwd, **more):
                for step, body in refused.items():
                    if argv[:2] == ["npm", step]:
                        return 1, json.dumps(body), f"npm error code {upper}\nnpm error {TOKEN}\n"
                return run(argv, cwd, **more)
            for arguments in (("--rev", "HEAD"), ()):
                with self.subTest(label, arguments=arguments):
                    self.world.audit, self.world.views = audit, views
                    with mock.patch.object(sources, "run", spy):
                        code, payload = self.cli(*arguments)
                    text = json.dumps(payload) + human(payload)
                    self.assertNotIn(TOKEN, text)
                    self.assertNotIn(upper, text)
                    self.assertEqual(1, code, payload)   # found or unchecked, never a pass
                    if not refused:
                        self.assertEqual(
                            [("unknown", "ui", "unknown", "unknown", "")] * 2,
                            [(row["id"], row["name"], row["severity"], row["fixedIn"], row["url"])
                             for row in payload["ecosystems"][0]["vulnerabilities"]])

    def test_two_advisories_with_unreadable_ids_are_two_rows(self):
        self.release()
        via = [{"url": "x/first", "severity": "low", "range": "<3.0.0"},
               {"url": "x/second", "severity": "critical", "range": "<3.0.0"}]
        self.world.audit = {"vulnerabilities": {"ui": {"via": via}}}
        _code, payload = self.cli("--rev", "HEAD")
        self.assertEqual({"low", "critical"}, {row["severity"] for row
                                               in payload["ecosystems"][0]["vulnerabilities"]})


class Versions(unittest.TestCase):
    def test_order(self):
        ordered = ["1.0.dev1", "1.0", "1.0.post1", "1.0.1", "v1.2", "1.10", "2.0.0-rc.1", "2.0.0"]
        keys = [sources.version_key(text) for text in ordered]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(sources.version_key("1.0"), sources.version_key("v1.0.0"))
        for text in ("main", "", "1!2.0"):
            self.assertIsNone(sources.version_key(text))

    def test_level(self):
        for current, target, expected in (("1.0", "1.0.1", "patch"), ("1", "1.1", "minor"),
                                          ("0.9", "1.0", "major"), ("0.1", "0.2", "minor")):
            self.assertEqual(expected, sources.level(sources.version_key(current),
                                                     sources.version_key(target)))

    def test_npm_ranges(self):
        for version, spec, expected in (
                ("1.2.0", ">=1.0.0 <1.2.3", (True, "1.2.3")), ("1.2.3", ">=1.0.0 <1.2.3", (False, None)),
                ("0.1.0", ">=1.0.0 <1.2.3 || <0.2.1", (True, "0.2.1")), ("1.0.0", "<=1.0.0", (True, None)),
                ("1.0.0", "*", (True, None)), ("1.0.0", "^2.0.0", (True, None)),
                ("1.0.0", "2.0.0", (False, None))):
            with self.subTest(version=version, spec=spec):
                self.assertEqual(expected, sources.npm_range(version, spec))

    def test_a_pre_release_is_ordered_as_semver_or_the_advisory_counts(self):
        for version, spec, expected in (
                ("5.0.0-beta.1", "<5.0.0-beta.30", (True, "5.0.0-beta.30")),
                ("5.0.0-beta.30", "<5.0.0-beta.30", (False, None)),
                ("5.0.0-beta.31", "<5.0.0-beta.30", (False, None)),
                ("5.0.0-rc.1", "<5.0.0-beta.30", (False, None)),
                ("5.0.0-beta", "<=5.0.0-beta.0", (True, None)),
                ("5.0.0-1", "<5.0.0-alpha", (True, "5.0.0-alpha")),
                ("5.0.0", "<5.0.0-beta.30", (False, None)),
                ("5.0.0b1", "<5.0.0-beta.30", (True, "5.0.0-beta.30")),
                ("1.5.0", "1.x", (True, None)), ("1.2.5", "<=1.2", (True, None)),
                ("1.3.0", "<=1.2", (False, None)), ("1.2.5", "<v1.2", (False, None))):
            with self.subTest(version=version, spec=spec):
                self.assertEqual(expected, sources.npm_range(version, spec))

    def test_a_record_clears_a_version_only_where_its_ranges_are_read(self):
        def reach(version, *events, **entry):
            record = advisory("own/act", "GitHub Actions", *events)
            record["affected"][0].update(entry)
            return sources._reach(record, "GitHub Actions", "own/act", version)
        two = ({"introduced": "0"}, {"introduced": "5"}, {"fixed": "2"}, {"fixed": "6"})
        for version, expected in (("1", (True, "2")), ("2", (False, None)), ("5.1", (True, "6")),
                                  ("6", (False, None))):
            with self.subTest(version=version):
                self.assertEqual(expected, reach(version, *two))
        self.assertEqual((True, "1.0.0-rc.2"),
                         reach("1.0.0-rc.1", {"introduced": "1.0.0-alpha"}, {"fixed": "1.0.0-rc.2"}))
        self.assertEqual((True, None), reach("3", {"introduced": "0"}, {"last_affected": "3"}))
        self.assertEqual((True, None), reach("3", {"introduced": "0"}, {"fixed": "main"}))
        self.assertEqual((True, None), reach("3", ranges=[{"type": "GIT", "events": []}]))
        self.assertEqual((True, None), reach("3", package={"name": "other/act"}))

    def test_a_range_that_closes_and_reopens_at_one_version_holds_what_follows(self):
        """Spec 3093: the end of the first interval also closed the second one."""
        def reach(version, *events):
            record = advisory("own/act", "GitHub Actions", *events)
            return sources._reach(record, "GitHub Actions", "own/act", version)
        for end in ("fixed", "last_affected"):
            events = [{"introduced": "0"}, {end: "5"}, {"introduced": "5"}, {"fixed": "6"}]
            for listed in (events, events[::-1], events[2:] + events[:2]):
                with self.subTest(listed=listed):
                    self.assertEqual((True, "6"), reach("v5.1", *listed))
                    self.assertTrue(reach("v5", *listed)[0])
                    self.assertEqual((False, None), reach("v6", *listed))
        self.assertTrue(reach("v1", {"introduced": "0"}, {"last_affected": "0"},
                              {"introduced": "0"}, {"fixed": "4"})[0])
        one = ({"introduced": "0"}, {"fixed": "3"}, {"introduced": "5"}, {"last_affected": "5"})
        for version, expected in (("v2", True), ("v4", False), ("v5", True), ("v5.1", False)):
            with self.subTest(version=version):
                self.assertEqual(expected, reach(version, *one)[0])

    def test_two_ends_of_one_version_do_not_close_what_starts_there(self):
        """Spec 3093: the second end was counted against the interval that starts at 5."""
        for ends in (({"fixed": "5"}, {"fixed": "5"}), ({"fixed": "5"}, {"last_affected": "5"}),
                     ({"fixed": "5"}, {"fixed": "5.0.0"})):
            record = advisory("own/act", "GitHub Actions", {"introduced": "0"}, *ends,
                              {"introduced": "5"}, {"fixed": "6"})
            with self.subTest(ends=ends):
                self.assertEqual((True, "6"),
                                 sources._reach(record, "GitHub Actions", "own/act", "v5.1.0"))

    def test_a_range_that_contradicts_itself_holds_what_the_contradiction_is_about(self):
        """Spec 3098: an end met with nothing open closed the interval that starts at its version."""
        def held(events, *versions):
            record = advisory("own/act", "GitHub Actions", *events)
            return [sources._reach(record, "GitHub Actions", "own/act", version)[0]
                    for version in versions]
        zero, end = {"introduced": "0"}, "last_affected"
        for name, events, expected in (
                ("a second fix where the next interval starts",
                 (zero, {"fixed": "3"}, {"fixed": "5"}, {"introduced": "5"}, {"fixed": "6"}),
                 {"v2": True, "v4": True, "v5": True, "v5.1": True, "v6": False}),
                ("fixed and last affected at one version", (zero, {"fixed": "5"}, {end: "5"}),
                 {"v4": True, "v5": True, "v5.1": False}),
                ("a valid interval of one version",
                 (zero, {"fixed": "5"}, {"introduced": "5"}, {end: "5"}),
                 {"v4": True, "v5": True, "v5.1": False, "v6": False}),
                ("several last affected, as PYSEC-2021-892 lists them",
                 (zero, {end: "0.8.0"}, {end: "0.8.1"}), {"v0.8.0": True, "v0.8.1": True, "v0.9": False}),
                ("a fix with no start at all", (zero, {"fixed": "1"}, {"fixed": "2"}),
                 {"v1.5": True, "v2": False})):
            for listed in itertools.permutations(events):
                with self.subTest(name, listed=listed):
                    self.assertEqual(list(expected.values()), held(listed, *expected))

    def test_one_vulnerability_named_by_two_databases_is_one_row(self):
        records = [advisory("web", "PyPI", {"introduced": "0"}, {"fixed": "2"}, severity=None,
                            code="PYSEC-1", aliases=("CVE-1",)),
                   advisory("web", "PyPI", {"introduced": "0"}, {"last_affected": "3"},
                            aliases=("CVE-1",))]
        (row,) = sources._osv_rows("web", "1.0", records, "PyPI")
        self.assertEqual(("GHSA-1", ["CVE-1", "PYSEC-1"], "high", "2"),
                         (row["id"], row["aliases"], row["severity"], row["fixedIn"]))

    def test_osv_pages_are_followed_and_a_withdrawn_record_is_dropped(self):
        pages = [{"results": [{"vulns": [{"id": "A"}], "next_page_token": "t"}]},
                 {"results": [{"vulns": [{"id": "B"}]}]}]

        def request(path, body=None, **_deadline):
            if body is None:
                code = path.rpartition("/")[2]
                return {"id": code} | ({"withdrawn": "x"} if code == "A" else {})
            return pages.pop(0)
        with mock.patch.object(sources, "request", request):
            self.assertEqual([[{"id": "B"}]], sources.osv_records([{"package": {"name": "x"}}]))


if __name__ == "__main__":
    unittest.main()
