"""Every write of the portal with a remote that does not answer: its address is in no response, and what git said is
printed on the portal's terminal.

The writes come from the server's own table, so a new one fails here until it is sent too, each with the code of the
refusal it must reach. The address is a name no
resolver knows (`.invalid`): nothing leaves the machine."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.common import lent
from quenching.portal import server as srv
from quenching.specs import roles, store_loan
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.commands import cli
from quenching.portal.panel import Refused

MARKER = "marker3150"
ADDRESS = f"https://{MARKER}.invalid/acme/{MARKER}.git"
TAILS = ("o detalhe está no terminal do portal",)
#: `write -> (body, the code its own run refuses it with)` over a clone that holds its copy of the store: the role
#: policy is read from the copy, so each write passes the guard and stops at its own refusal. `{a}` and `{b}` are specs.
WRITES = {
    "configuracao/set": ({"layer": "project", "key": "shared.language", "value": "en", "apply": True,
                          "expected": None}, "cq-config-key-unknown"),
    "configuracao/apply": ({"changes": [{"key": "specs.tagCatalog", "layer": "branch", "action": "set",
                                         "value": {"a": "what a means"}}],
                            "confirm": True, "versions": {"branch": hashlib.sha256(b"").hexdigest()}},
                           "sp-git-fetch-failed"),
    "deploy/apply": ({"modules": ["specs"], "planId": "x"}, "sp-deploy-bad-modules"),
    "okrs/objective": ({"create": True, "name": "Objective", "version": ""}, "sp-git-fetch-failed"),
    "okrs/result": ({"create": True, "objective": "o", "name": "Result", "kind": "participation", "version": ""},
                    "sp-git-fetch-failed"),
    "okrs/contribution": ({"spec": "{a}", "objective": "o", "result": "k", "motive": "m", "remove": True,
                           "version": ""}, "sp-git-fetch-failed"),
    "tarefas/rank": ({"spec": "{a}", "before": "{b}", "version": ""}, "sp-portal-board-changed"),
    "tarefas/capture": ({"title": "By portal", "problem": "x\n## Design"}, "sp-write-nested-heading"),
    "tarefas/note": ({"spec": "999", "text": "a risk"}, "sp-unknown-id"),
    "tarefas/approve": ({"spec": "{a}", "version": {"spec": "{a}", "title": "", "sections": {}}}, "sp-git-fetch-failed"),
    "tarefas/child-new": ({"parent": "999", "title": "Story", "problem": "x"}, "sp-unknown-id"),
    "tarefas/milestone-link": ({"spec": "{a}", "milestone": "m1"}, "sp-unknown-milestone"),
    "tarefas/milestone-unlink": ({"spec": "{a}", "milestone": "m1"}, "sp-git-fetch-failed"),
    "tarefas/owner": ({"spec": "{a}", "owner": "", "was": ""}, "sp-git-fetch-failed"),
    "tarefas/due": ({"spec": "{a}", "due": "2027-01-01", "was": ""}, "sp-git-fetch-failed"),
    "tarefas/effort": ({"spec": "{a}", "decide": 5, "review": 5, "act": 5, "why": "because", "version": ""},
                       "sp-git-fetch-failed"),
    "revisao/message": ({"kind": "spec", "id": "999", "subject": "risk", "text": "a message"}, "sp-unknown-id"),
    "revisao/read": ({"ids": ["n1"]}, "sp-note-unknown"),
    "revisao/place": ({"specs": ["{a}"], "milestone": "m1"}, "sp-git-fetch-failed"),
    "portfolio/milestone-new": ({"name": "Milestone", "due": "2027-01-01"}, "sp-git-fetch-failed"),
    "portfolio/milestone-date": ({"milestone": "m1", "due": "2027-01-01", "why": "x", "was": ""},
                                 "sp-unknown-milestone"),
    "portfolio/milestone-order": ({"order": ["m1"], "version": "x"}, "sp-portal-order-changed"),
    "portfolio/milestone-link": ({"spec": "{a}", "milestone": "m1"}, "sp-unknown-milestone"),
    "portfolio/epic-link": ({"epic": "999", "spec": "{a}"}, "sp-unknown-id"),
    "portfolio/epic-new": ({"title": "Epic", "problem": "x\n## Design"}, "sp-write-nested-heading"),
    "portfolio/epic-team": ({"specs": ["{a}"], "team": "t", "shown": {"{a}": ""}}, "sp-portal-bad-input"),
    "portfolio/rank": ({"spec": "{a}", "before": "{b}", "version": ""}, "sp-portal-board-changed"),
    "tarefas/project-link": ({"project": "p", "add": ["{a}"]}, "sp-project-removed"),
    "portfolio/project-new": ({"name": "Project"}, "sp-git-fetch-failed"),
    "portfolio/project-edit": ({"project": "p", "name": "Project", "state": "active", "was": {}},
                               "sp-project-removed"),
    "portfolio/project-link": ({"project": "p", "add": ["{a}"]}, "sp-project-removed"),
    "portfolio/project-remove": ({"project": "p"}, "sp-project-removed"),
}
#: With no copy of the store every write of the role policy stops at the guard, which reads the remote; the ones the
#: policy does not cover stop at their own refusal.
NO_COPY = {"configuracao/set": "cq-config-key-unknown", "configuracao/apply": "cq-config-branch-unread",
           "deploy/apply": "sp-deploy-bad-modules",
           "revisao/read": "sp-note-unknown"}
READS = ("/api/send", "/api/shell", "/api/search", "/api/panels/tarefas/board", "/api/panels/portfolio/portfolio")


class UnreachableRemote(GitStoreFixture):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0", "HOME": self.tmp, "USERPROFILE": self.tmp,
                                           "no_proxy": "*", "NO_PROXY": "*"})
        env.start()
        self.addCleanup(env.stop)
        lent_store = mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"})
        lent_store.start()
        self.addCleanup(lent_store.stop)
        delay = mock.patch.object(store_loan, "SEND_DELAY", 0.05)
        delay.start()
        self.addCleanup(delay.stop)
        store_loan._SENDERS.clear()
        self.addCleanup(store_loan._SENDERS.clear)
        self.addCleanup(self.settle)

    def settle(self):
        limit = time.monotonic() + 30
        while any(s.busy for s in store_loan._SENDERS.values()):
            self.assertLess(time.monotonic(), limit, "the send never ended")
            time.sleep(0.02)

    def project(self, name, copy):
        """A clone whose store has two specs, then a remote that does not answer; `copy` keeps the local store."""
        path = self.clone(name)
        for title in ("First", "Second"):
            with mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                cli.main(["--root", path, "new", title.lower(), "--title", title, "--json"])
        with contextlib.redirect_stdout(io.StringIO()) as listed, contextlib.redirect_stderr(io.StringIO()):
            cli.main(["--root", path, "list", "--json"])
        self.specs = sorted(str(spec["id"]) for spec in json.loads(listed.getvalue())["specs"])
        _sh(path, "config", "remote.origin.url", ADDRESS)
        if not copy:
            for ref in _sh(path, "for-each-ref", "--format=%(refname)", "refs/quenching", "refs/remotes",
                           "refs/heads/quenching").split():
                _sh(path, "update-ref", "-d", ref)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return path

    def drive(self, path):
        """`(answers, terminal)`: every write of the server's table, then what a page reads, over `path`."""
        backend, refusal = store_loan.open_store(path)
        self.assertFalse(refusal)
        portal = srv.Portal(path, "t0ken", store=backend, lender=store_loan, port=4321, nonce="n0nce")
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t0ken", "Origin": "http://127.0.0.1:4321",
                   "Content-Type": "application/json"}
        writes = [f"{panel.id}/{name}" for panel in portal.panels for name in panel.writes()]
        self.assertEqual(sorted(WRITES), sorted(writes), "give each write of the portal a body and its refusal here")
        a, b = self.specs
        calls = [("POST", f"/api/panels/{write}",
                  json.loads(json.dumps(WRITES[write][0]).replace("{a}", a).replace("{b}", b))) for write in writes]
        calls += [("POST", "/api/refresh", {}), ("POST", "/api/send", {})]
        calls += [("GET", route, None) for route in READS]
        answers = {}
        terminal = io.StringIO()
        with contextlib.redirect_stderr(terminal), mock.patch.object(sys, "__stderr__", terminal):
            for method, target, body in calls:
                raw = b"" if body is None else json.dumps(body).encode()
                answers[f"{method} {target}"] = portal.handle(method, target, headers, raw)
                self.settle()
        return answers, terminal.getvalue()

    def check(self, copy, expected):
        answers, terminal = self.drive(self.project("a" if copy else "b", copy))
        leaked = [call for call, (_, head, body) in answers.items()
                  if MARKER in (json.dumps(head) + body.decode("utf-8")).lower()]
        self.assertEqual([], leaked, {call: answers[call][2].decode("utf-8") for call in leaked})
        said = {write: json.loads(answers[f"POST /api/panels/{write}"][2]) for write in WRITES}
        self.assertEqual(expected, {write: answer.get("code") for write, answer in said.items()})
        for write, answer in said.items():
            self.assertGreaterEqual(answers[f"POST /api/panels/{write}"][0], 400, (write, answer))
            self.assertEqual(answer["message"], answer["error"], write)
        for route in READS:
            self.assertEqual(200, answers[f"GET {route}"][0], route)
        self.assertIn(MARKER, terminal)
        return said

    def test_a_clone_with_no_copy_of_the_store_refuses_every_write_without_the_address(self):
        said = self.check(False, {write: NO_COPY.get(write, "sp-role-policy-unread") for write in WRITES})
        self.assertIn(TAILS[0], said["tarefas/capture"]["message"])

    def test_a_clone_with_its_copy_stops_each_write_at_its_own_refusal_without_the_address(self):
        said = self.check(True, {write: code for write, (_, code) in WRITES.items()})
        self.assertIn(TAILS[0], said["okrs/objective"]["message"])

    def test_the_writes_the_refusals_stop_early_reach_the_remote_without_the_address(self):
        path = self.project("c", True)
        config = pathlib.Path(path, ".agents", "quenching.json")
        held = json.loads(config.read_text("utf-8")) if config.exists() else {"backend": "git"}
        held.setdefault("specs", {})["teams"] = [{"id": "t1", "name": "Team"}]
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps(held), "utf-8")
        backend, refusal = store_loan.open_store(path)
        self.assertFalse(refusal)
        portal = srv.Portal(path, "t0ken", store=backend, lender=store_loan, port=4321, nonce="n0nce")
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t0ken", "Origin": "http://127.0.0.1:4321",
                   "Content-Type": "application/json"}
        said, terminal = [], io.StringIO()

        def call(method, target, body=None, status=200):
            raw = b"" if body is None else json.dumps(body).encode()
            code, head, answer = portal.handle(method, target, headers, raw)
            self.settle()
            said.append(json.dumps(head) + answer.decode("utf-8"))
            self.assertEqual(status, code, (target, answer))
            return json.loads(answer)

        def version(panel, read):
            return call("GET", f"/api/panels/{panel}/{read}")["version"]

        a, b = self.specs
        with contextlib.redirect_stderr(terminal), mock.patch.object(sys, "__stderr__", terminal):
            call("POST", "/api/panels/tarefas/capture", {"title": "By portal", "problem": "x"})
            call("POST", "/api/panels/tarefas/note", {"spec": a, "text": "a risk"})
            call("POST", "/api/panels/tarefas/rank",
                 {"spec": b, "before": a, "version": version("tarefas", "board")})
            call("POST", "/api/panels/portfolio/rank",
                 {"spec": a, "before": b, "version": version("portfolio", "portfolio")})
            epic = call("POST", "/api/panels/portfolio/epic-new", {"title": "Epic", "problem": "x"})["spec"]
            team = call("POST", "/api/panels/portfolio/epic-team",
                        {"specs": [epic], "team": "t1", "shown": {epic: ""}}, status=409)
            unsent = call("GET", "/api/send")["unsent"]
        self.assertEqual("sp-git-fetch-failed", team["code"])
        self.assertEqual("sp-git-fetch-failed", unsent["code"])
        self.assertEqual([], [answer for answer in said if MARKER in answer.lower()])
        self.assertIn(MARKER, terminal.getvalue())


class OnlyQuenchingSpeaks(unittest.TestCase):
    def test_no_panel_payload_carries_its_own_store_read(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        portal = srv.Portal(root.name, "t0ken", port=4321)
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t0ken", "Origin": "http://127.0.0.1:4321",
                   "Content-Type": "application/json"}
        raw = {"storeRead": {"code": "sp-git-fetch-failed", "message": ADDRESS}, "rows": []}
        reads = [(panel, name) for panel in portal.panels for name in panel.reads()]
        self.assertTrue(reads)
        for panel, name in reads:
            with self.subTest(f"{panel.id}/{name}"), \
                    mock.patch.object(panel, "reads", lambda name=name: {name: lambda ctx, query: dict(raw)}):
                status, _, body = portal.handle("GET", f"/api/panels/{panel.id}/{name}", headers)
                self.assertEqual(200, status, body)
                self.assertEqual([], [k for k in ("storeRead", MARKER) if k in body.decode("utf-8")])

    def test_a_known_code_keeps_the_roles_and_the_remedy_and_hides_the_words_of_git(self):
        extra = {"allowed": ["pm", "lead"], "remedy": "run `cq specs roles`", "override": ADDRESS}
        with contextlib.redirect_stderr(io.StringIO()):
            known = Refused(403, "sp-role-forbidden", ADDRESS, extra)
            unknown = Refused(422, "sp-nobody-knows", ADDRESS, extra)
        self.assertIn("pm ou lead", known.message)
        self.assertEqual({"allowed": ["pm", "lead"], "remedy": "run `cq specs roles`"}, known.extra)
        self.assertNotIn("remedy", unknown.extra)
        self.assertNotIn(MARKER, known.message + unknown.message)


if __name__ == "__main__":
    unittest.main()
