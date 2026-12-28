"""A person ranks through a host (spec 3080): the real portal over the real loan and a temporary bare remote. What the
host grants, what the person's role admits, what the store keeps and what the server logs."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import _sh
from test_specs_notes import PEOPLE
from test_specs_store_loan_write import SHARED, Hosted
from quenching.common import lent
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.specs import store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend

ORIGIN = "https://portal.example.com"
#: Every write of the core the two ranking panels serve beside the rank, and the retry of the sends.
OTHER_WRITES = ("tarefas/approve", "tarefas/capture", "tarefas/note", "tarefas/effort", "tarefas/milestone-link",
                "tarefas/milestone-unlink", "tarefas/owner", "tarefas/due",
                "tarefas/child-new", "portfolio/epic-new", "portfolio/epic-link", "portfolio/epic-team",
                "portfolio/milestone-new", "portfolio/milestone-date", "portfolio/milestone-link",
                "portfolio/milestone-order", "okrs/objective", "revisao/message", "revisao/place")


class Portal(Hosted):
    def setUp(self):
        super().setUp()
        loaned = mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"})
        loaned.start()
        self.addCleanup(loaned.stop)
        self.said = io.StringIO()
        capture = contextlib.redirect_stderr(self.said)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        self.people = {"bruno": pm.Caller("b@example.com", person="bruno", writes={"rank"}),
                       "nogrant": pm.Caller("n@example.com", person="bruno"),
                       "stranger": pm.Caller("s@example.com", person="zed", writes={"rank"}),
                       "unnamed": pm.Caller("u@example.com", writes={"rank"})}
        self.portal = self.open()

    def open(self, **over):
        backend, refusal = store_loan.open_store(self.root)
        self.assertEqual({}, refusal)
        given = {"store": backend, "lender": store_loan, "writes": ("rank",), "origin": ORIGIN, "name": "Portal",
                 "caller": lambda request: self.people.get(request.headers.get("x-who"))}
        return srv.Portal(self.root, **{**given, **over})

    def get(self, target, who="bruno", portal=None):
        status, _, raw = (portal or self.portal).handle("GET", target, {"X-Who": who})
        self.assertEqual(200, status, raw[:300])
        return json.loads(raw)

    def board(self, who="bruno"):
        return self.get("/api/panels/tarefas/board", who)

    def order(self, board=None):
        cards = [c for column in (board or self.board())["columns"] for c in column["cards"]]
        return [c["id"] for c in sorted(cards, key=lambda c: c["rank"])]

    def post(self, panel="tarefas/rank", who="bruno", origin=ORIGIN, portal=None, **body):
        headers = {"X-Who": who, "Content-Type": "application/json", **({"Origin": origin} if origin else {})}
        status, _, raw = (portal or self.portal).handle("POST", f"/api/panels/{panel}", headers,
                                                        json.dumps(body).encode())
        return status, json.loads(raw)

    def move(self, spec="2", before="1", version=None, **given):
        portal = given.get("portal")
        shown = version or self.get("/api/panels/tarefas/board", portal=portal)["version"]
        return self.post(spec=spec, before=before, version=shown, **given)

    def lines(self):
        return [line for line in self.said.getvalue().splitlines() if line.startswith("cq portal: host write:")]

    def untouched(self):
        self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))


class Ranked(Portal):
    def test_a_move_is_saved_as_the_person_through_the_host_and_never_as_the_process(self):
        self.assertEqual(["1", "2"], self.order())
        status, body = self.move()
        self.assertEqual((200, "saved", ["2", "1"]), (status, body["result"], body["order"]), body)
        self.assertEqual(["2", "1"], self.order())
        self.assertNotEqual(self.before, self.tip())
        self.assertEqual(([], ""), (self.host_refs(), self.held(SHARED)))
        with self.request():
            events = GitBackend(self.root).list_events()[0]
        written = [e for e in events if e["kind"] == "record"]
        self.assertEqual({("bruno", "host", "Portal")}, {(e["actor"], e["via"], e["host"]) for e in written})
        self.assertEqual(sorted(int(i) for i in body["changed"]), sorted(e["spec"] for e in written))

    def test_the_portfolio_ranks_through_the_same_write(self):
        status, body = self.post("portfolio/rank", spec="2", before="1", version=self.board()["version"])
        self.assertEqual((200, "saved"), (status, body["result"]), body)
        self.assertEqual(["2", "1"], self.order())

    def test_a_move_that_changes_no_level_writes_nothing_and_logs_one_line(self):
        self.assertEqual(200, self.move()[0])
        refs = _sh(self.a, "for-each-ref", "refs/quenching")
        tip, logged = self.tip(), len(self.lines())
        status, body = self.move()
        self.assertEqual((200, "unchanged", []), (status, body["result"], body["changed"]), body)
        self.assertEqual((tip, refs), (self.tip(), _sh(self.a, "for-each-ref", "refs/quenching")))
        self.assertEqual(["cq portal: host write: person=bruno action=rank spec=2 result=unchanged"],
                         self.lines()[logged:])

    def test_each_write_is_one_line_with_no_email_and_no_text_of_a_spec(self):
        status, body = self.move()
        self.assertEqual(200, status, body)
        self.assertEqual([f"cq portal: host write: person=bruno action=rank spec=2 result=saved "
                          f"changed={','.join(body['changed'])}"], self.lines())
        self.assertNotIn("@", self.said.getvalue())
        for title in ("One", "Two"):
            self.assertNotIn(title, self.said.getvalue())

    def test_a_person_the_host_names_with_an_email_is_not_written_to_the_log(self):
        self.people["mail"] = pm.Caller("m", person="eve@example.com", writes={"rank"})
        status, body = self.move(who="mail")
        self.assertEqual("sp-host-unknown-person", body["code"], body)
        self.assertNotIn("example.com", self.said.getvalue())

    def test_the_rank_is_offered_and_no_other_write_of_the_core(self):
        board = self.board()
        self.assertTrue(board["writable"])
        self.assertTrue(board["hosted"])
        self.assertNotIn("tarefas/rank", board["denied"])
        for write in ("tarefas/approve", "tarefas/capture", "tarefas/note", "tarefas/effort"):
            self.assertIn(write, board["denied"])
        self.assertFalse(self.board("nogrant")["writable"])
        self.assertIn("tarefas/rank", self.board("nogrant")["denied"])
        self.assertNotIn("unsent", self.get("/api/shell"))

    def test_the_screens_do_not_show_what_another_session_has_not_sent(self):
        self.another_session(2, 1)
        self.assertEqual(["1", "2"], self.order())


class Refused(Portal):
    def refuses(self, code, status=403, **given):
        answer = self.move(version=given.pop("version", None), **given)
        self.assertEqual((status, code), (answer[0], answer[1].get("code")), answer[1])
        self.untouched()
        return answer[1]

    def test_no_grant_to_the_portal_or_to_the_caller(self):
        closed = self.open(writes=(), origin="", name="")
        self.refuses("sp-read-only", portal=closed)
        self.refuses("sp-portal-not-allowed", who="nogrant")
        self.refuses("sp-read-only", portal=self.open(read_only=True))

    def test_no_repository_key_no_person_and_a_person_the_directory_does_not_hold_once(self):
        version = self.board()["version"]
        self.refuses("sp-host-no-person", who="unnamed", version=version)
        self.refuses("sp-host-unknown-person", who="stranger", version=version)
        people = [PEOPLE[0], {**PEOPLE[1], "roles": ["po"]}]
        for code, specs in (("sp-host-writes-off", {"hostWrites": []}),
                            ("sp-host-person-ambiguous", {"people": [*people, people[1]]}),
                            ("sp-host-no-directory", {"people": []})):
            with self.subTest(code):
                self.declare(**{"people": people, **specs})
                if code == "sp-host-no-directory":
                    with open(os.path.join(self.a, ".agents", "quenching.json"), "w") as handle:
                        json.dump({"backend": "git", "specs": {"people": [], "hostWrites": ["rank"]}}, handle)
                self.refuses(code, version=version)

    def test_a_role_out_of_policy_whatever_the_mode(self):
        version = self.board()["version"]
        for mode in ("enforce", "warn", "off"):
            with self.subTest(mode):
                self.declare(people=PEOPLE, rolePolicy={"mode": mode})
                self.refuses("sp-role-forbidden", version=version)
        self.assertIn("result=sp-role-forbidden", self.lines()[-1])

    def test_an_agent_variable_on_the_server(self):
        version = self.board()["version"]
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "1"}):
            self.refuses("sp-host-agent-run", version=version)

    def test_a_configuration_that_cannot_be_read(self):
        version = self.board()["version"]
        with open(os.path.join(self.a, ".agents", "quenching.json"), "w") as handle:
            handle.write("{ruim")
        answer = self.move(version=version)
        self.assertEqual(403, answer[0], answer[1])
        self.assertIn(answer[1]["code"], ("sp-host-writes-off", "sp-role-policy-unread"))
        self.untouched()

    def test_a_fetch_that_fails(self):
        version = self.board()["version"]
        _sh(self.a, "config", "remote.origin.url", os.path.join(self.tmp, "gone.git"))
        body = self.refuses("sp-git-fetch-failed", status=409, version=version)
        self.assertNotIn("gone.git", json.dumps(body))

    def test_a_request_of_another_origin_or_of_none(self):
        version = self.board()["version"]
        for origin in ("", "null", "https://evil.example", "http://portal.example.com"):
            with self.subTest(origin=origin):
                self.refuses("sp-portal-bad-origin", origin=origin, version=version)

    def test_a_write_another_session_has_not_sent_on_a_spec_the_move_would_change(self):
        version = self.board()["version"]
        mine = self.another_session(2, 30)
        status, body = self.move(version=version)
        self.assertEqual((409, "sp-host-pending-foreign"), (status, body["code"]), body)
        self.assertRegex(body["message"], "#[12]")
        self.assertEqual((self.before, mine, []), (self.tip(), self.held(SHARED), self.host_refs()))

    def test_a_board_that_moved_since_it_was_shown_so_a_replayed_request_writes_nothing(self):
        version = self.board()["version"]
        self.assertEqual(200, self.move(version=version)[0])
        tip = self.tip()
        status, body = self.move(version=version)
        self.assertEqual((409, "sp-portal-board-changed"), (status, body["code"]), body)
        self.assertEqual((tip, []), (self.tip(), self.host_refs()))

    def test_every_other_write_of_the_core_stays_refused_under_a_host_granted_rank(self):
        for write in OTHER_WRITES:
            with self.subTest(write):
                status, body = self.post(write, spec="1", title="x", problem="x", text="x")
                self.assertEqual((403, "sp-read-only"), (status, body["code"]), body)
        status, _, raw = self.portal.handle("POST", "/api/send", {"X-Who": "bruno", "Origin": ORIGIN,
                                                                  "Content-Type": "application/json"}, b"{}")
        self.assertEqual((403, "sp-read-only"), (status, json.loads(raw)["code"]))
        self.untouched()

    def test_a_request_with_no_caller_reaches_nothing(self):
        status, body = self.post(who="", spec="2", before="1", version="x")
        self.assertEqual((401, "sp-portal-no-caller"), (status, body["code"]), body)
        self.untouched()


class Unknown(Portal):
    def test_a_push_with_no_known_result_is_told_as_not_known(self):
        version = self.board()["version"]

        def silent(backend, lease, commit, timeout=None):
            return git_mod.GIT_NO_ANSWER, "no answer from https://token:secret@example.com/store.git"
        with mock.patch.object(GitBackend, "_push", silent):
            status, body = self.move(version=version)
        self.assertEqual((502, "sp-host-save-unknown"), (status, body["code"]), body)
        self.assertNotIn("secret", json.dumps(body) + self.said.getvalue())
        self.assertEqual(1, len(self.host_refs()))
        self.assertIn("result=sp-host-save-unknown", self.lines()[-1])
        self.assertEqual(["cq portal: sp-host-save-unknown: cause=sp-git-push-failed"], self.causes())

    def test_a_push_that_breaks_names_the_kind_of_the_failure_and_none_of_its_text(self):
        version = self.board()["version"]
        broken = OSError("https://token:secret@example.com/store.git")
        with mock.patch.object(GitBackend, "_push", side_effect=broken):
            status, body = self.move(version=version)
        self.assertEqual((502, "sp-host-save-unknown"), (status, body["code"]), body)
        self.assertEqual(["cq portal: sp-host-save-unknown: cause=OSError"], self.causes())
        self.assertNotIn("secret", json.dumps(body) + self.said.getvalue())

    def causes(self):
        return [line for line in self.said.getvalue().splitlines()
                if line.startswith("cq portal: sp-host-save-unknown:")]


class Slashes(Portal):
    """Every shape of a path that reaches the write is logged as the write it is."""

    TARGETS = ("/api//panels/tarefas/rank", "/api///panels/tarefas/rank", "/api/panels/tarefas/rank/",
               "/api/panels/tarefas/rank//", "/api//panels/tarefas/rank/")

    def at(self, target, raw=None, who="bruno", origin=ORIGIN, kind="application/json", **body):
        headers = {"X-Who": who, "Content-Type": kind, "Origin": origin}
        status, _, said = self.portal.handle("POST", target, headers, json.dumps(body).encode() if raw is None else raw)
        return status, json.loads(said)

    def one_line(self, result, target, **given):
        logged = len(self.lines())
        status, body = self.at(target, **given)
        self.assertEqual(logged + 1, len(self.lines()), (target, status, body, self.lines()[logged:]))
        self.assertIn(f"action=rank spec={'-' if 'raw' in given else given['spec']} result={result}", self.lines()[-1])

    def test_each_write_is_one_line(self):
        for number, target in enumerate(self.TARGETS):
            spec, before = ("2", "1") if number % 2 == 0 else ("1", "2")
            with self.subTest(target):
                self.one_line("saved", target, spec=spec, before=before, version=self.board()["version"])
                self.one_line("unchanged", target, spec=spec, before=before, version=self.board()["version"])

    def test_each_refusal_is_one_line(self):
        move = {"spec": "2", "before": "1", "version": self.board()["version"]}
        for target in self.TARGETS:
            for result, given in (("sp-portal-bad-origin", {"origin": "https://evil.example", **move}),
                                  ("sp-portal-not-allowed", {"who": "nogrant", **move}),
                                  ("sp-portal-content-type", {"kind": "text/plain", **move}),
                                  ("sp-portal-bad-json", {"raw": b"{"}),
                                  ("sp-portal-board-changed", {**move, "version": "x"})):
                with self.subTest(target=target, result=result):
                    self.one_line(result, target, **given)
        self.untouched()

    def test_a_path_that_reaches_no_write_writes_nothing_and_logs_none(self):
        move = {"spec": "2", "before": "1", "version": self.board()["version"]}
        for target in ("/api/panels//tarefas/rank", "/api/panels/tarefas//rank", "//api/panels/tarefas/rank",
                       "//panels/tarefas/rank", "/api/panels/tarefas/rank/x"):
            with self.subTest(target):
                status, body = self.at(target, **move)
                self.assertIn(status, (404, 405), body)
        self.assertEqual([], self.lines())
        self.untouched()


if __name__ == "__main__":
    unittest.main()
