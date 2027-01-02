"""The write of a hosted portal over Postgres (spec 3380): every write of every core panel, made for real by the person
the host names, read back from the store; the event says who, never the server; a verb the route did not declare is
stopped by the store itself."""
import json
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _environment import environment
import _ready
from test_portal_host_open_writes import NAMES, OPENABLE
from test_portal_host_postgres import ORIGIN, HostedPg
from quenching.common.output import say
from quenching.portal import panel as pm
from quenching.specs import backends, directory, store_loan
from quenching.specs.backends.base import READING_ONLY


class Writes(HostedPg):
    people = {name: pm.Caller(f"{name}@login", person=name, writes=NAMES) for name in ("ana", "bruno", "sem", "zoe")}

    def setUp(self):
        super().setUp()
        self.root = str(self.app)
        self.wrote = set()

    def open(self, *writes, **over):
        return self.embed(writes=writes or NAMES, origin=ORIGIN, **over)

    def write(self, portal, route, body, who="ana"):
        self.wrote.add(route)
        return self.good(portal, f"/api/panels/{route}", who, body)

    def spec(self, portal, ident=None):
        return self.good(portal, f"/api/panels/tarefas/spec?id={ident or self.story}")

    def events(self, **flags):
        return self.ok_as_clone("specs", "activity", "--since", "1d", *(f"--{k}={v}" for k, v in flags.items()))["events"]


class EveryWrite(Writes):
    def test_each_write_lands_and_its_event_names_the_person_and_the_host(self):
        portal = self.open()
        w = lambda route, body, who="ana": self.write(portal, route, body, who)     # noqa: E731
        epic = str(self.ok_as_clone("specs", "new", "An epic", "--level", "epic")["id"])
        asked = str(self.ok_as_clone("specs", "request", "--today", "By hand.", "--need", "One button.", "Export")["id"])

        sent = w("solicitacoes/send", {"title": "Asked in the portal", "today": "By hand.", "need": "A button."}, "bruno")
        w("portfolio/project-new", {"name": "Alpha", "goal": "Go", "owner": "", "specs": [self.story]})
        made = w("tarefas/capture", {"title": "From the portal", "problem": "It hurts.", "project": "alpha"})["spec"]
        child = w("tarefas/child-new", {"parent": epic, "kind": "story", "title": "A child", "problem": "It hurts."})["spec"]
        feature = w("tarefas/child-new", {"parent": epic, "kind": "feature", "title": "A feature", "story": "Its first",
                                          "problem": "It hurts."})["spec"]
        w("portfolio/milestone-new", {"name": "M one", "due": "2027-03-01"})
        w("portfolio/milestone-date", {"milestone": "m-one", "due": "2027-04-01", "why": "later", "was": "2027-03-01"})
        w("portfolio/milestone-owner", {"milestone": "m-one", "owner": "ana", "was": ""})
        w("portfolio/milestone-link", {"milestone": "m-one", "spec": self.story})
        w("tarefas/milestone-unlink", {"milestone": "m-one", "spec": self.story})
        w("tarefas/milestone-link", {"milestone": "m-one", "spec": self.story})
        w("portfolio/place", {"specs": [made], "milestones": ["m-one"], "projects": []})
        w("portfolio/milestone-new", {"name": "M two", "due": "2027-03-01", "project": "alpha"})
        w("portfolio/epic-team", {"specs": [epic], "team": "core", "shown": {epic: ""}})
        w("portfolio/owner", {"specs": [epic], "owner": "bruno", "shown": {epic: ""}})
        w("tarefas/owner", {"spec": self.story, "owner": "bruno", "was": ""})
        w("tarefas/due", {"spec": self.story, "due": "2027-05-01", "was": ""})
        w("tarefas/project-link", {"project": "alpha", "remove": [self.story]})
        w("portfolio/project-link", {"project": "alpha", "remove": [made], "remove_milestones": ["m-two"]})
        was = {"name": "Alpha", "goal": "Go", "owner": None, "state": "active"}
        w("portfolio/project-edit", {"project": "alpha", "name": "Beta", "goal": "Go", "owner": "", "state": "active", "was": was})
        w("portfolio/project-remove", {"project": "alpha", "was": {**was, "name": "Beta"}})
        version = self.good(portal, f"/api/panels/tarefas/effort?id={self.story}")["version"]
        w("tarefas/effort", {"spec": self.story, "agent": "30", "why": "measured", "version": version}, "bruno")
        w("tarefas/note", {"spec": self.story, "text": "a risk", "subject": "risk"}, "bruno")
        w("tarefas/note", {"spec": self.story, "text": "decision: this way"}, "bruno")
        note = w("revisao/message", {"kind": "spec", "id": self.story, "subject": "question", "text": "which one?"}, "bruno")
        w("revisao/message", {"kind": "spec", "id": self.story, "subject": "question", "text": "that one",
                              "reply": note["note"]})
        w("revisao/triage", {"spec": asked, "decision": "accept", "type": "story", "team": "core", "milestone": "m-one"})

        def okr():
            return self.good(portal, "/api/panels/okrs/okrs")["objectives"][0]
        w("okrs/objective", {"create": True, "name": "Grow", "start": "2027-01-01", "end": "2027-06-30", "state": "active"})
        w("okrs/result", {"create": True, "objective": "grow", "name": "More", "kind": "participation",
                            "when": "delivered", "version": okr()["version"]})
        result = okr()["keyResults"][0]["id"]
        self.ok_as_clone("specs", "okr-link", self.story, "grow", result, "--status=planned", "--why=it helps")
        row = next(r for r in self.ok_as_clone("specs", "okrs")["okrs"][0]["keyResults"] if r["id"] == result)["contributions"][0]
        w("okrs/contribution", {"spec": self.story, "objective": "grow", "result": result, "version": row["version"],
                                "motive": "no more", "remove": True})
        self.ok_as_clone("specs", "section", self.story, ",".join(_ready.headings()), "--write", stdin=_ready.markdown())
        w("tarefas/approve", {"spec": self.story, "version": self.spec(portal)["version"]})
        self.assertEqual(set(OPENABLE), self.wrote, "a write of a panel is not tried here")

        found = self.ok_as_clone("specs", "status", self.story)
        self.assertEqual(("bruno", "human"), (found["owner"], found["records"]["approved"]["by"]))
        self.assertEqual("2027-05-01", str(found["service"]["due"]))
        milestone = self.ok_as_clone("specs", "milestones", "m-one")["milestone"]
        self.assertEqual(("2027-04-01", "ana"), (str(milestone["due"]), milestone["owner"]))
        for served in (self.story, made, asked):
            self.assertEqual(["m-one"], self.ok_as_clone("specs", "status", served)["milestones"], served)
        listed = {str(s["id"]): s for s in self.ok_as_clone("specs", "list", "--full")["specs"]}
        self.assertLessEqual({made, child, feature, asked}, set(listed))
        self.assertEqual("bruno", self.ok_as_clone("specs", "status", sent["spec"])["request"]["by"])
        hosted = [e for e in self.events() if e["via"] == "host"]
        self.assertGreater(len(hosted), 12)
        self.assertEqual({"ana", "bruno"}, {e["actor"] for e in hosted})
        mine = [e for e in self.events(spec=self.story) if "approved" in json.dumps(e["fields"]) or e["kind"] == "approve"]
        self.assertEqual([("ana", "host")], [(e["actor"], e["via"]) for e in mine])
        changed = self.ok_as_clone("specs", "okrs", "grow")
        changed = (changed.get("okr") or changed["okrs"][0])["history"]
        self.assertEqual({"ana"}, {h["actor"] for h in changed}, "what is no spec says who in its own history")
        raw = self.server.ask("select string_agg(l.text, ' ') from quenching.store_log l where l.repository = "
                              f"'{self.repository}' and l.text like '%\"host\"%'")
        self.assertNotIn(self.server.user, raw.split())
        people = {n["author"] for n in self.ok_as_clone("specs", "notes")["notes"]}
        self.assertEqual({"ana", "bruno"}, people)


class Triage(Writes):
    def test_who_has_triage_alone_accepts_into_a_team_and_changes_no_team_after(self):
        """`bruno` is a `dev`, who has `triage` by default and no `scope`."""
        portal = self.open()
        self.ok_as_clone("config", "set", "--layer", "branch", "specs.teams",
                         json.dumps([{"id": "core", "name": "Core"}, {"id": "web", "name": "Web"}]))
        asked = str(self.ok_as_clone("specs", "request", "--today", "By hand.", "--need", "One button.", "Export")["id"])
        accept = {"spec": asked, "decision": "accept", "type": "story", "team": "core"}
        for field, value in (("owner", "bruno"), ("milestone", "m-one")):
            self.assertEqual(403, self.ask(portal, "/api/panels/revisao/triage", "bruno", {**accept, field: value})[0], field)
        self.write(portal, "revisao/triage", accept, "bruno")
        status, said = self.ask(portal, "/api/panels/revisao/triage", "bruno", {**accept, "team": "web"})
        self.assertEqual((409, "sp-request-decided"), (status, said["code"]))
        status, _ = self.ask(portal, "/api/panels/portfolio/epic-team", "bruno",
                             {"specs": [asked], "team": "web", "shown": {asked: "core"}})
        self.assertEqual(403, status)
        self.assertEqual("core", self.ok_as_clone("specs", "status", asked)["team"])


class Guard(Writes):
    def moved(self):
        return self.server.ask(f"select revision, next_id from quenching.repository where name = '{self.repository}'")

    def test_a_verb_the_route_did_not_declare_is_stopped_by_the_store(self):
        self.open()
        before = self.moved()
        calls = {"new": (["new", "x", "--title=X"], "## Problem\n\nx\n"), "discover": (["discover", self.story, "--", "decision: x"], None),
                 "link add": (["link", "add", self.story, self.story], None),
                 "record approved": (["record", self.story, "priority", "--set=level=high"], None),
                 "note": (["note", "--subject=risk", "--", self.story, "x"], None)}
        for declared in ((), ("status",), ("record approved", "link remove", "owner")):
            for name, (argv, stdin) in calls.items():
                with self.subTest(declared=declared, call=name), store_loan.acting("a", "ana"), store_loan.writing(declared):
                    code, said = store_loan.verb(self.root, argv, stdin)
                    self.assertNotEqual(0, code)
                    if name != "link add":
                        self.assertEqual("sp-read-only", said["code"], said)
        self.assertEqual(before, self.moved(), "not one row, nor a number of a spec")

    def test_the_list_opens_nothing_outside_a_request_nor_after_it(self):
        self.open()
        with store_loan.acting("a", "ana"):
            with store_loan.writing(("owner",)):
                self.assertTrue(READING_ONLY.get())
                self.assertEqual(0, store_loan.verb(self.root, ["owner", self.story, "ana"])[0])
                self.assertTrue(READING_ONLY.get())
            self.assertEqual("sp-read-only", store_loan.verb(self.root, ["owner", self.story, "--clear"])[1]["code"])

    def test_a_route_that_declares_nothing_writes_nothing(self):
        portal = self.open()
        panel = portal.panel("tarefas")
        bare = {name: pm.Action(w.run, w.action) for name, w in panel.writes().items()}
        before = self.moved()
        with mock.patch.object(type(panel), "writes", lambda self: bare):
            status, said = self.ask(portal, "/api/panels/tarefas/capture", body={"title": "T", "problem": "P"})
        self.assertEqual((403, "sp-portal-not-opened", before), (status, said["code"], self.moved()))

    def test_who_is_nobody_or_has_no_right_leaves_the_store_as_it_was(self):
        portal = self.open("capture")
        before = self.moved()
        for who, body in (("sem", {"title": "T", "problem": "P"}), ("zoe", {"title": "T", "problem": "P"}),
                          ("ana", {"title": "T", "problem": "P", "project": "x"})):
            self.assertEqual(403, self.ask(portal, "/api/panels/tarefas/capture", who, body)[0])
        self.assertEqual(403, self.ask(portal, "/api/panels/tarefas/approve", "ana", {"spec": self.story})[0])
        self.assertEqual(403, self.ask(portal, "/api/panels/tarefas/capture", "ana", {"title": "T", "problem": "P"},
                                       origin="https://elsewhere.example")[0])
        self.assertEqual(before, self.moved())

    def test_nobody_says_who_the_author_is_but_the_host(self):
        portal = self.open()
        with environment({directory.ACTOR_ENV: "ana"}):
            made = self.write(portal, "tarefas/capture", {"title": "T", "problem": "P", "person": "ana", "author": "ana",
                                                          "by": "ana", "actor": "ana"}, "bruno")["spec"]
        event = self.events(spec=made)[0]
        self.assertEqual(("bruno", "host"), (event["actor"], event["via"]))


class Together(Writes):
    def test_two_people_who_change_different_fields_at_once_both_land(self):
        portal = self.open()
        said, both = {}, threading.Barrier(2)

        def go(who, route, body):
            both.wait()
            said[who] = self.ask(portal, f"/api/panels/{route}", who, body)
        threads = [threading.Thread(target=go, args=given) for given in (
            ("ana", "tarefas/owner", {"spec": self.story, "owner": "ana", "was": ""}),
            ("bruno", "tarefas/effort", {"spec": self.story, "agent": "9", "why": "w",
                                         "version": self.good(portal, f"/api/panels/tarefas/effort?id={self.story}")["version"]}))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual({"ana": 200, "bruno": 200}, {who: s for who, (s, _) in said.items()}, said)

    def test_a_race_lost_in_the_store_is_tried_once_more_and_no_further(self):
        self.open()
        calls = []

        def stale(argv):
            calls.append(argv)
            say(json.dumps({"ok": False, "code": "sp-pg-stale-write", "message": "m"}))
            return 2
        with mock.patch("quenching.specs.commands.cli.main", side_effect=stale), store_loan.acting("a", "ana"):
            with store_loan.writing(("owner",)):
                self.assertEqual("sp-pg-stale-write", store_loan.verb(self.root, ["owner", self.story, "ana"])[1]["code"])
                self.assertEqual(2, len(calls))
                store_loan.verb(self.root, ["due", self.story, "2027-01-01"])
            self.assertEqual(3, len(calls), "a verb that is not open is asked once")
        backends.reset_listing_cache()


if __name__ == "__main__":
    unittest.main()
