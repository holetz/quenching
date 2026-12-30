"""The `revisao` panel (spec 2795): the reads are the verbs' own answers, and each write is one verb.

A git store over a temporary bare remote, the only one that keeps notes; every request goes through `Portal.handle`."""
import json
import os
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as tarefas_tests
from test_specs_git_backend import _sh
import test_specs_backends as canonical
from test_specs_notes import Store
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal.panels import all_panels, revisao, solicitacoes, tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import requests as requests_commands

TOKEN, PORT = "t0ken", 4321
HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN, "Origin": f"http://127.0.0.1:{PORT}",
           "Content-Type": "application/json"}


class Portal(Store):
    def setUp(self):
        super().setUp()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        self.panel = revisao.Revisao(loan=store_loan)
        self.portal = srv.Portal(self.a, TOKEN, lender=store_loan, port=PORT, panels=[self.panel])

    def call(self, method, route, body=None, actor="ana", agent=False):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": actor, "QUENCHING_AGENT": "1" if agent else "0"}):
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
            status, _, raw = self.portal.handle(method, route, HEADERS,
                                                b"" if body is None else json.dumps(body).encode())
        return status, json.loads(raw)

    def get(self, read, **kw):
        status, data = self.call("GET", f"/api/panels/revisao/{read}", **kw)
        self.assertEqual(200, status, data)
        return data

    def post(self, write, body, **kw):
        return self.call("POST", f"/api/panels/revisao/{write}", body, **kw)

    def waiting(self, **kw):
        status, data = self.call("GET", "/api/shell", **kw)
        self.assertEqual(200, status, data)
        return data["panels"][0]["summary"]["waiting"]


class Contract(unittest.TestCase):
    def test_the_panel_keeps_the_contract_and_follows_the_requests(self):
        panel = revisao.Revisao(loan=store_loan)
        self.assertIsNone(pm.check(panel))
        ids = [p.id for p in all_panels()]
        self.assertEqual(("revisao", "Triagem"), (panel.id, panel.title))     # the old address keeps opening it
        self.assertGreater(panel.order, solicitacoes.PANEL.order)
        self.assertEqual({"items", "notes", "cited", "options"}, set(panel.reads()))
        self.assertEqual({"message": "capture", "triage": "triage"},
                         {k: a.action for k, a in panel.writes().items()})


class Reading(Portal):
    def test_opening_and_reading_leaves_the_store_at_the_same_commit(self):
        first = self.note(self.a, "1", "first", actor="bruno")
        second = self.note(self.a, "2", "second", actor="bruno")
        self.assertEqual(0, self.waiting())    # a risk asks nothing: it is no item to triage
        before = _sh(self.remote, "rev-parse", "quenching")
        data = self.get("notes")
        self.get("items")
        self.get("cited?kind=spec&id=1")
        self.assertEqual(before, _sh(self.remote, "rev-parse", "quenching"))
        self.assertEqual(["second", "first"], [n["text"] for n in data["notes"]])
        code, got = self.run_cli(self.a, "note-read", first["id"], "--json", actor="ana")
        self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()
        for write in ("read", "place"):
            self.assertEqual(404, self.post(write, {"ids": [second["id"]]})[0], write)
        self.assertEqual([(second["id"], True), (first["id"], False)],
                         [(n["id"], n["unread"]) for n in self.get("notes")["notes"]])

    def test_the_reader_is_never_answered_from_another_persons_cache(self):
        self.note(self.a, "1", "from ana", actor="ana")
        unread = lambda who: [n["unread"] for n in self.get("notes", actor=who)["notes"]]
        self.assertEqual([False], unread("ana"))
        self.assertEqual([True], unread("bruno"))
        self.assertEqual([False], unread("ana"))
        self.assertEqual("Ana", self.get("notes", actor="ana")["reader"]["name"])
        self.assertEqual("Bruno", self.get("notes", actor="bruno")["reader"]["name"])

    def test_without_people_the_reading_is_shared(self):
        self.configure(self.a, [])
        self.assertEqual({"known": True, "single": True, "name": None}, self.get("notes")["reader"])

    def test_the_filters_are_the_verbs_and_the_inbox_is_one_item(self):
        self.note(self.a, "1", "a risk", actor="bruno")
        self.note(self.a, "milestone:m1", "a question", "question", actor="bruno")
        self.assertEqual(["a question"], [n["text"] for n in self.get("notes?milestone=m1")["notes"]])
        self.assertEqual(["a risk"], [n["text"] for n in self.get("notes?subject=risk&spec=1")["notes"]])
        _, shell = self.call("GET", "/api/shell")
        # the question is Decidir's to list; the risk asks nothing of anybody
        self.assertEqual([], shell["inbox"])
        for query in ("since=--all", "subject=nope", "milestone=--open"):
            self.assertIn(self.call("GET", f"/api/panels/revisao/notes?{query}")[0], (404, 422), query)

    def test_the_count_of_many_notes_is_not_parsed_again(self):
        note = self.note(self.a, "1", "seed", "question", actor="bruno")
        backend = GitBackend(self.a)
        backend.append_log("notes", note["at"], lambda writer: [
            {**note, "id": f"{note['id']}-{n:04d}", "target": {"kind": "spec", "id": 1}} for n in range(199)])
        self.assertEqual(200, self.waiting())
        with mock.patch("quenching.specs.commands.notes.model.parse_notes") as parse:
            self.assertEqual(200, self.waiting())
        parse.assert_not_called()   # the kept answer serves the poll while the store stands
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana", "QUENCHING_AGENT": "0"}):
            for _ in range(3):      # one pass; another only when the machine, not the code, may be the cause
                store_loan._ANSWERS.clear()
                cold = self.timed_unread()
                with mock.patch.object(GitBackend, "read_log", autospec=True) as read:
                    kept = self.timed_unread()
                read.assert_not_called()
                if kept < min(cold, 3.0):
                    break
        # Both sides run on this machine now, so a slow one stretches the two alike; the 3 s ceiling
        # holds where an uncached read is itself slower than a delay on the kept path.
        self.assertLess(kept, min(cold, 3.0))

    def timed_unread(self) -> float:
        started = time.perf_counter()
        self.assertEqual(0, store_loan.verb(self.a, ["notes", "--unread"])[0])
        return time.perf_counter() - started


class Items(Portal):
    def lacking(self, ident):
        return next((c for c in self.get("items")["missing"] if c["id"] == ident), None)

    def test_questions_and_open_choices_are_listed_and_a_change_is_not(self):
        self.note(self.a, "1", "which date?", "question", actor="bruno")
        self.note(self.a, "milestone:m1", "which scope?", "decision", actor="bruno")
        self.note(self.a, "1", "a change nobody asks about", actor="bruno")
        backend = GitBackend(self.a)
        doc = canonical._case_doc("Choice") + "\n## Open Decisions\n\n- One file or two?\n- none — the rest\n"
        made = backend.create_spec("plans", doc).rsplit("/", 1)[1].split(".")[0]
        backend.push()
        git_mod._STORES.clear()
        store_loan._ANSWERS.clear()
        rows = self.get("items")["questions"]
        self.assertEqual({("question", "spec", "which date?"), ("decision", "milestone", "which scope?"),
                          ("open-decision", "spec", "One file or two?")},
                         {(q["subject"], q["kind"], q["text"]) for q in rows})
        choice = next(q for q in rows if q["subject"] == "open-decision")
        self.assertEqual((made, None), (choice["id"], choice["note"]))

    def test_a_person_answering_takes_the_question_off_the_list(self):
        note = self.note(self.a, "1", "which date?", "question", actor="bruno")
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "question", "text": "friday",
                                             "reply": note["id"]})
        self.assertEqual(200, status, data)
        self.assertEqual([], self.get("items")["questions"])

    def test_a_spec_of_several_milestones_and_projects_is_listed_once(self):
        for argv in (("milestone-set", "m2", "--name", "Two"), ("milestone", "1", "m1,m2"),
                     ("project-set", "p1", "--name", "One", "--add", "1")):
            code, got = self.run_cli(self.a, *argv, "--json", actor="ana")
            self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()
        self.assertEqual(1, [c["id"] for c in self.get("items")["missing"]].count("1"))
        row = self.lacking("1")
        self.assertEqual((2, ["One"]), (len(row["milestones"]), row["projects"]))
        self.assertNotIn("place", row["missing"])

    def epic_in_two_milestones(self):
        """Spec 1 under an epic of a dated milestone (m1) and an undated one (m2); no link of its own."""
        backend = GitBackend(self.a)
        epic = backend.create_spec("plans", canonical._case_doc("Epic").replace(
            "---\n", "---\nlevel: epic\n", 1)).rsplit("/", 1)[1].split(".")[0]
        backend.push()
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        for argv in (("milestone-set", "m1", "--name", "One", "--due", "2030-03-01"),
                     ("milestone-set", "m2", "--name", "Two"), ("link", "add", epic, "1"),
                     ("milestone", epic, "m1,m2")):
            code, got = self.run_cli(self.a, *argv, "--json", actor="ana")
            self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()

    def test_the_inherited_milestones_are_a_place_and_counted_once(self):
        self.epic_in_two_milestones()
        code, got = self.run_cli(self.a, "milestone", "1", "m1", "--json", actor="ana")
        self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()
        row = self.lacking("1")
        self.assertEqual(2, len(row["milestones"]))
        self.assertNotIn("place", row["missing"])
        self.assertIn("place", self.lacking("2")["missing"])

    def test_dates_place_or_owner_list_a_spec_and_an_effort_alone_does_not(self):
        self.assertEqual(["dates", "place", "effort", "owner"], self.lacking("2")["missing"])
        for argv in (("due", "2", "2030-01-10"), ("owner", "2", "ana")):
            code, got = self.run_cli(self.a, *argv, "--json", actor="ana")
            self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()
        row = self.lacking("2")
        self.assertTrue(row is None or {"place", "owner"}.isdisjoint(row["missing"]), row)


class Triage(Portal):
    """The one write of the page: each decision is the verb's, and a stale page acts on nothing."""

    def setUp(self):
        super().setUp()
        catalogue = mock.patch.object(requests_commands, "resolve_type_key", lambda cfg, key: (key, {}))
        catalogue.start()
        self.addCleanup(catalogue.stop)

    def ask_for(self, title="Export the monthly table"):
        code, got = self.run_cli(self.a, "request", title, "--today", "by hand", "--need", "one button", "--json",
                                 actor="bruno")
        self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()
        return str(got["id"])

    def waiting_requests(self):
        return {r["id"]: r for r in self.get("items")["requests"]}

    def test_each_decision_writes_through_its_verb(self):
        one, two, three = self.ask_for("one"), self.ask_for("two"), self.ask_for("three")
        row = self.waiting_requests()[one]
        self.assertEqual(("requested", "one button"), (row["situation"], row["need"]))
        self.assertEqual(3, self.waiting())
        for body in ({"spec": one, "decision": "accept", "type": "story", "owner": "ana"},
                     {"spec": two, "decision": "ask", "question": "which month?"},
                     {"spec": three, "decision": "abandon", "why": "the report already says it"}):
            status, data = self.post("triage", body)
            self.assertEqual(200, status, data)
        store_loan._ANSWERS.clear()
        left = self.waiting_requests()
        self.assertEqual({two: "waiting-information"}, {i: r["situation"] for i, r in left.items()})
        asked = self.get("items")["questions"]
        self.assertEqual([(two, "two", "which month?")], [(q["id"], q["title"], q["text"]) for q in asked])

    def test_a_page_somebody_else_decided_under_writes_nothing(self):
        ident = self.ask_for()
        code, got = self.run_cli(self.a, "triage", ident, "abandon", "--why", "twice asked", "--json", actor="ana")
        self.assertEqual(0, code, got)
        store_loan._ANSWERS.clear()
        before = _sh(self.remote, "rev-parse", "quenching")
        status, data = self.post("triage", {"spec": ident, "decision": "accept", "type": "story"})
        self.assertEqual((409, "sp-request-decided"), (status, data["code"]), data)
        self.assertEqual(before, _sh(self.remote, "rev-parse", "quenching"))

    def test_a_refusal_and_a_read_only_portal_write_nothing(self):
        ident = self.ask_for()
        before = _sh(self.remote, "rev-parse", "quenching")
        self.assertEqual(422, self.post("triage", {"spec": ident, "decision": "abandon"})[0])
        self.assertEqual(422, self.post("triage", {"spec": ident, "decision": "approve"})[0])
        self.assertEqual(400, self.post("triage", {"spec": ident, "decision": "ask", "question": 1})[0])
        self.portal.read_only = True
        self.assertEqual(403, self.post("triage", {"spec": ident, "decision": "abandon", "why": "x"})[0])
        self.assertEqual(before, _sh(self.remote, "rev-parse", "quenching"))


class Writing(Portal):
    def question(self):
        return self.note(self.a, "1", "which date?", "question", actor="bruno")

    def answer(self, note, **kw):
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "question",
                                             "text": "friday", "reply": note["id"]}, **kw)
        self.assertEqual(200, status, data)
        rows = {n["id"]: n for n in self.get("notes")["notes"]}
        return rows[data["note"]], rows[note["id"]]

    def test_every_wrong_type_of_a_message_is_400(self):
        good = {"kind": "spec", "id": "1", "subject": "question", "text": "t"}
        for name in ("kind", "id", "subject", "text", "reply"):
            for wrong in (True, 1.5, [], ["spec"], {}, {"a": 1}, *([] if name == "id" else [7])):
                with self.subTest(field=name, value=wrong):
                    status, data = self.post("message", {**good, name: wrong})
                    self.assertEqual((400, "sp-portal-bad-type"), (status, data["code"]), data)
        status, data = self.post("message", {**good, "tags": {"a": 1}})       # no write reads `tags`
        self.assertEqual(200, status, data)

    def test_a_person_answering_in_the_portal_closes_the_question(self):
        reply, question = self.answer(self.question())
        self.assertFalse(reply["agent"])
        self.assertFalse(question["open"])
        self.assertEqual("which date?", reply["parent"])
        self.assertFalse(reply["unread"])   # one's own note is no news

    def test_a_server_running_inside_an_agent_closes_nothing_and_says_so(self):
        reply, question = self.answer(self.question(), agent=True)
        self.assertTrue(reply["agent"])
        self.assertTrue(question["open"])
        self.assertTrue(self.get("notes", agent=True)["agent"])
        self.assertFalse(self.get("notes")["agent"])

    def test_the_browser_cannot_declare_how_a_reply_was_given(self):
        note = self.question()
        status, data = self.post("message", {"kind": "spec", "id": "1", "subject": "question", "text": "x",
                                             "reply": note["id"], "by": "human-in-context"}, agent=True)
        self.assertEqual(200, status, data)
        self.assertTrue([n for n in self.get("notes")["notes"] if n["id"] == note["id"]][0]["open"])

    def test_a_text_with_an_email_or_starting_with_a_dash(self):
        body = {"kind": "spec", "id": "1", "subject": "risk", "text": "ask someone@example.com"}
        status, data = self.post("message", body)
        self.assertEqual((422, "sp-email-in-text"), (status, data["code"]))
        status, data = self.post("message", {**body, "text": "--by=human-in-context"})
        self.assertEqual(200, status, data)
        self.assertEqual(["--by=human-in-context"], [n["text"] for n in self.get("notes")["notes"]])

    def test_a_read_only_portal_writes_nothing(self):
        self.portal.read_only = True
        self.assertEqual(403, self.post("message", {})[0])


class Deciding(Portal):
    """A question is one thing: answered from Decidir it leaves both screens, and the sums count it once."""

    def setUp(self):
        super().setUp()
        self.portal = srv.Portal(self.a, TOKEN, lender=store_loan, port=PORT,
                                 panels=[self.panel, tarefas.Tarefas(loan=store_loan)])

    def decide(self, **kw):
        status, data = self.call("GET", "/api/panels/tarefas/decide", **kw)
        self.assertEqual(200, status, data)
        return [i for i in data["items"] if i.get("note")]

    def shell(self):
        status, data = self.call("GET", "/api/shell")
        self.assertEqual(200, status, data)
        return data

    def test_the_answer_of_a_question_item_takes_it_off_both_screens(self):
        self.note(self.a, "1", "which date?", "question", actor="bruno")
        self.note(self.a, "milestone:m1", "which scope?", "decision", actor="bruno")
        items = {i["subject"]: i for i in self.decide()}
        self.assertEqual({"question", "decision"}, set(items))
        for item in items.values():
            self.assertEqual(["note"], item["actions"])
            kind = next(k for k in ("spec", "milestone", "project") if item.get(k))
            status, data = self.post("message", {"kind": kind, "id": item[kind], "subject": item["subject"],
                                                 "text": "friday", "reply": item["note"]})
            self.assertEqual(200, status, data)
        self.assertEqual([], self.decide())
        self.assertEqual([], [n for n in self.get("notes")["notes"] if n["unread"] or n["open"]])

    def test_an_agents_answer_leaves_the_question_unread(self):
        note = self.note(self.a, "1", "which date?", "question", actor="bruno")
        self.post("message", {"kind": "spec", "id": "1", "subject": "question", "text": "x",
                              "reply": note["id"]}, agent=True)
        rows = {n["id"]: n for n in self.get("notes")["notes"]}
        self.assertTrue(rows[note["id"]]["unread"])

    def test_each_open_question_counts_once_in_the_sums(self):
        for spec, text in (("1", "a?"), ("1", "b?"), ("2", "c?")):
            self.note(self.a, spec, text, "question", actor="bruno")
        self.note(self.a, "2", "a risk", actor="bruno")
        shell = self.shell()
        panels = {p["id"]: p["summary"] for p in shell["panels"]}
        self.assertEqual((3, 3), (panels["revisao"]["waiting"], panels["revisao"]["overlap"]))
        self.assertEqual(3, len(self.decide()))
        self.assertEqual(3, sum(p["waiting"] - p["overlap"] for p in panels.values()))
        self.assertEqual([], [i for i in shell["inbox"] if i["panel"] == "revisao"])     # Decidir lists them all
        self.assertEqual(3, len(shell["inbox"]))
        self.assertEqual(4, len(self.get("notes")["notes"]))


class WithoutNotes(tarefas_tests.StoreCase):
    """A store that keeps no notes: the card of a spec, milestone or project asks and gets nothing, not a refusal."""

    def test_the_notes_read_answers_empty(self):
        portal = srv.Portal(self.root, TOKEN, lender=store_loan, port=PORT, panels=[revisao.Revisao(loan=store_loan)])
        for query in ("spec=1", "milestone=m1", "project=p1"):
            status, _, raw = portal.handle("GET", f"/api/panels/revisao/notes?{query}", HEADERS)
            data = json.loads(raw)
            self.assertEqual((200, []), (status, data.get("notes")), data)

    def test_the_screen_still_lists_what_the_open_specs_lack(self):
        portal = srv.Portal(self.root, TOKEN, lender=store_loan, port=PORT, panels=[revisao.Revisao(loan=store_loan)])
        _, _, raw = portal.handle("GET", "/api/shell", HEADERS)
        waiting = json.loads(raw)["panels"][0]["summary"]["waiting"]
        status, _, raw = portal.handle("GET", "/api/panels/revisao/items", HEADERS)
        data = json.loads(raw)
        # no notes to ask anything: what is left to answer comes from the specs' own documents
        self.assertEqual((200, False), (status, data["kept"]), data)
        self.assertEqual({"open-decision"}, {q["subject"] for q in data["questions"]})
        self.assertEqual(waiting, len(data["questions"]))
        self.assertTrue(data["missing"])
        self.assertEqual({("dates", "place")}, {tuple(c["missing"][:2]) for c in data["missing"]})


if __name__ == "__main__":
    unittest.main()
