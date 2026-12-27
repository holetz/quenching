"""Every write of the portal with a remote that does not answer: its address is in no response, and what git said is
printed on the portal's terminal.

The writes come from the server's own table, so a new one fails here until it is sent too. The address is a name no
resolver knows (`.invalid`): nothing leaves the machine."""
import contextlib
import io
import json
import os
import pathlib
import sys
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

MARKER = "marker3150"
ADDRESS = f"https://{MARKER}.invalid/acme/{MARKER}.git"
TAILS = ("o detalhe está no terminal do portal",)
BODIES = {
    "configuracao/set": {"layer": "project", "key": "shared.language", "value": "en", "apply": True, "expected": None},
    "deploy/apply": {"modules": ["specs"], "planId": "x"},
    "okrs/objective": {"create": True, "name": "Objective", "version": ""},
    "okrs/result": {"objective": "o", "name": "Result", "version": ""},
    "okrs/contribution": {"spec": "1", "okr": "o", "kr": "k", "version": ""},
    "tarefas/rank": {"spec": "1", "before": "2", "version": ""},
    "tarefas/capture": {"title": "By portal", "problem": "x"},
    "tarefas/note": {"spec": "1", "text": "a risk"},
    "tarefas/approve": {"spec": "1", "version": {"title": "", "sections": {}}},
    "tarefas/child-new": {"parent": "1", "title": "Story", "problem": "x"},
    "tarefas/milestone-link": {"spec": "1", "milestone": "m1"},
    "tarefas/effort": {"spec": "1", "decide": 5, "review": 5, "act": 5, "why": "because", "version": ""},
    "revisao/message": {"target": "spec", "id": "1", "subject": "risk", "text": "a message"},
    "revisao/read": {"ids": ["n1"]},
    "revisao/place": {"specs": ["1"], "milestone": "m1"},
    "portfolio/milestone-new": {"name": "Milestone"},
    "portfolio/milestone-date": {"milestone": "m1", "due": "2027-01-01", "was": ""},
    "portfolio/milestone-order": {"ids": ["m1"], "was": []},
    "portfolio/milestone-link": {"spec": "1", "milestone": "m1"},
    "portfolio/epic-link": {"epic": "1", "specs": ["2"]},
    "portfolio/epic-new": {"title": "Epic", "problem": "x"},
    "portfolio/epic-team": {"specs": ["1"], "team": "t", "shown": {"1": ""}},
    "portfolio/rank": {"spec": "1", "before": "2", "version": ""},
}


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
        self.assertEqual(sorted(BODIES), sorted(writes), "give each write of the portal a body here")
        calls = [("POST", f"/api/panels/{write}", BODIES[write]) for write in writes]
        calls += [("POST", "/api/refresh", {}), ("POST", "/api/send", {})]
        calls += [("GET", route, None) for route in ("/api/send", "/api/shell", "/api/search",
                                                     "/api/panels/tarefas/board", "/api/panels/portfolio/epics")]
        answers = {}
        terminal = io.StringIO()
        with contextlib.redirect_stderr(terminal), mock.patch.object(sys, "__stderr__", terminal):
            for method, target, body in calls:
                raw = b"" if body is None else json.dumps(body).encode()
                answers[f"{method} {target}"] = portal.handle(method, target, headers, raw)
                self.settle()
        return answers, terminal.getvalue()

    def check(self, copy):
        answers, terminal = self.drive(self.project("a" if copy else "b", copy))
        leaked = [call for call, (_, head, body) in answers.items()
                  if MARKER in (json.dumps(head) + body.decode("utf-8")).lower()]
        self.assertEqual([], leaked, {call: answers[call][2].decode("utf-8") for call in leaked})
        return answers, terminal

    def test_a_clone_with_no_copy_of_the_store_refuses_every_write_without_the_address(self):
        answers, terminal = self.check(copy=False)
        said = {call: json.loads(body) for call, (_, _, body) in answers.items() if call.startswith("POST /api/panels/")}
        for write in ("tarefas/capture", "tarefas/approve", "tarefas/child-new", "tarefas/rank", "revisao/message"):
            with self.subTest(write):
                status = answers[f"POST /api/panels/{write}"][0]
                answer = said[f"POST /api/panels/{write}"]
                self.assertGreaterEqual(status, 400, answer)
                self.assertIn(TAILS[0], answer["message"])
                self.assertEqual(answer["message"], answer["error"])
        self.assertIn(MARKER, terminal)

    def test_a_clone_with_its_copy_keeps_the_address_out_of_what_it_says_of_the_send(self):
        _, terminal = self.check(copy=True)
        self.assertIn(MARKER, terminal)


if __name__ == "__main__":
    unittest.main()
