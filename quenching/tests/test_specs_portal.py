"""The local spec portal, offline: handlers over the memory fake, and the security gates."""

import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import subprocess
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
from quenching.common import lent as lent_mod
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends.memory import MemoryBackend

TOKEN = "t0ken"
PORT = 4321
HOST = {"Host": f"127.0.0.1:{PORT}"}
AUTH = {**HOST, "X-Quenching-Token": TOKEN}
ORIGIN = {"Origin": f"http://127.0.0.1:{PORT}"}
JSON = {**AUTH, **ORIGIN, "Content-Type": "application/json"}

READY = """---
title: {title}
date: 2026-01-01
tags: ["alpha"]
---

## Problem

Something is wrong.

## Tasks

- [x] 1. first
- [ ] 2. second
"""


class StaleMemory(MemoryBackend):
    """A memory store whose writes refuse like a CAS conflict."""
    def write_spec(self, info, text):
        raise BackendRefusal({"code": "sp-gh-stale-write", "exit": 2,
                              "message": "the issue changed after it was read"})


class PortalCase(unittest.TestCase):
    backend_cls = MemoryBackend
    read_only = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-portal-")
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.backend = self.backend_cls()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for title in ("Alpha", "Beta", "Gamma"):
            self.backend.create_spec("plans", READY.format(title=title))
        self.portal = portal_mod.Portal(self.tmp, TOKEN, self.read_only, "127.0.0.1", PORT)

    def get(self, target, headers=AUTH):
        status, _, body = self.portal.handle("GET", target, headers)
        return status, json.loads(body)

    def post(self, route, data, headers=JSON):
        status, _, body = self.portal.handle("POST", f"/api/{route}", headers,
                                             json.dumps(data).encode())
        return status, json.loads(body)


class ChangeToken(PortalCase):
    def raw(self, target, headers=AUTH):
        return self.portal.handle("GET", target, headers)

    def test_list_reads_carry_an_etag_and_a_match_is_a_bodyless_304(self):
        for route in ("specs", "epics", "human"):
            status, hdrs, _ = self.raw(f"/api/{route}")
            self.assertEqual(status, 200)
            etag = hdrs["ETag"]
            status, hdrs, body = self.raw(f"/api/{route}", {**AUTH, "If-None-Match": etag})
            self.assertEqual((status, body, hdrs["ETag"]), (304, b"", etag))
            self.assertEqual(self.raw(f"/api/{route}", {**AUTH, "If-None-Match": '"x"'})[0], 200)

    def test_the_token_survives_a_snapshot_rebuild_and_moves_with_content(self):
        etag = self.raw("/api/specs")[1]["ETag"]
        again = self.raw("/api/specs?refresh=1")
        self.assertEqual(again[1]["ETag"], etag)
        self.backend.create_spec("plans", READY.format(title="Delta"))
        self.assertNotEqual(self.raw("/api/specs?refresh=1")[1]["ETag"], etag)

    def test_a_304_still_needs_the_token_and_the_host(self):
        etag = self.raw("/api/specs")[1]["ETag"]
        self.assertEqual(self.raw("/api/specs", {**HOST, "If-None-Match": etag})[0], 401)
        self.assertEqual(self.raw("/api/specs", {"Host": "evil:1", "X-Quenching-Token": TOKEN,
                                                 "If-None-Match": etag})[0], 403)


class Handlers(PortalCase):
    def test_list_is_lean_with_derived_stage_progress_and_rank(self):
        status, body = self.get("/api/specs")
        self.assertEqual(status, 200)
        self.assertEqual(body["count"], 3)
        row = body["specs"][0]
        self.assertEqual(row["title"], "Alpha")
        self.assertEqual(row["progress"], {"checked": 1, "blocked": 0, "total": 2})
        self.assertEqual(row["tags"], ["alpha"])
        self.assertIn(row["stage"], body["stages"])
        self.assertEqual(sorted(r["rank"] for r in body["specs"]), [1, 2, 3])

    def test_list_and_detail_carry_the_runner_record_field_by_field(self):
        text = READY.format(title="Ran").replace(
            "tags:", "run: {state: done, verifier: pass, date: 2026-10-17, note: leak}\ntags:")
        self.backend.create_spec("plans", text)
        _, body = self.get("/api/specs")
        ran = next(r for r in body["specs"] if r["title"] == "Ran")
        self.assertEqual(ran["run"], {"state": "done", "verifier": "pass", "date": "2026-10-17"})
        plain = next(r for r in body["specs"] if r["title"] == "Alpha")
        self.assertIsNone(plain["run"])
        _, detail = self.get(f"/api/specs/{ran['id']}")
        self.assertIn("run", [t["record"] for t in detail["timeline"]])

    def test_a_blocked_task_moves_the_spec_to_the_blocked_stage(self):
        text = READY.format(title="Stuck").replace("- [ ] 2. second", "- [!] 2. second — waits")
        self.backend.create_spec("plans", text)
        _, body = self.get("/api/specs")
        stuck = next(r for r in body["specs"] if r["title"] == "Stuck")
        self.assertEqual(stuck["progress"]["blocked"], 1)
        self.assertEqual(stuck["stage"], "blocked")
        self.assertIn("blocked", body["stages"])
        self.assertNotIn("blocked", [r["stage"] for r in body["specs"] if r["title"] != "Stuck"])
        # On the three-column board a blocked spec stays in its column and asks for the human.
        self.assertEqual((stuck["column"], stuck["needsYou"]), ("andamento", True))

    def test_detail_carries_sections_tasks_and_records(self):
        status, body = self.get("/api/specs/1")
        self.assertEqual(status, 200)
        self.assertEqual(body["spec"]["title"], "Alpha")
        problem = next(s for s in body["sections"] if s["heading"] == "Problem")
        self.assertIn("Something is wrong", problem["body"])
        self.assertEqual(len(body["tasks"]), 2)
        self.assertEqual(body["executeCommand"], "/quenching-specs execute 1")
        self.assertEqual(self.get("/api/specs/99")[0], 404)

    def test_search_finds_text_in_any_section(self):
        status, body = self.get("/api/search?q=something+is+wrong")
        self.assertEqual((status, body["count"]), (200, 3))
        self.assertEqual(self.get("/api/search?q=zzzz")[1]["count"], 0)

    def _dated(self, title, deps="", start="", target="", end=""):
        extra = "".join(f"{k}: {v}\n" for k, v in
                        (("dependsOn", deps), ("start", start), ("target", target),
                         ("end", end)) if v)
        text = READY.format(title=title).replace("tags:", extra + "tags:")
        self.backend.create_spec("plans", text)
        return next(r["id"] for r in self.get("/api/specs?refresh=1")[1]["specs"] if r["title"] == title)

    def test_schedule_carries_nodes_dates_stage_and_critical_path(self):
        first = self._dated("First", start="2026-02-01", target="2026-02-11")
        second = self._dated("Second", deps=f"[{first}]", target="2026-02-15")
        status, body = self.get("/api/schedule")
        self.assertEqual(status, 200)
        self.assertIsNone(body["cycle"])
        nodes = {n["id"]: n for n in body["nodes"]}
        self.assertEqual(nodes[str(second)]["dependsOn"], [str(first)])
        self.assertEqual(nodes[str(second)]["earliestStart"], "2026-02-11")
        self.assertEqual(nodes[str(second)]["drivenBy"], str(first))
        self.assertIn(nodes[str(first)]["stage"], self.get("/api/specs")[1]["stages"])
        self.assertEqual(body["criticalPath"], [str(first), str(second)])

    def test_schedule_draws_a_declared_end_as_the_finish(self):
        first = self._dated("Ends late", start="2026-02-01", target="2026-02-11", end="2026-02-20")
        second = self._dated("Waits", deps=f"[{first}]", target="2026-02-25")
        nodes = {n["id"]: n for n in self.get("/api/schedule")[1]["nodes"]}
        self.assertEqual((nodes[str(first)]["end"], nodes[str(first)]["earliestFinish"],
                          nodes[str(second)]["earliestStart"]),
                         ("2026-02-20", "2026-02-20", "2026-02-20"))

    def test_schedule_keeps_an_undated_node_with_null_dates(self):
        first = self._dated("Bare")
        self._dated("After bare", deps=f"[{first}]")
        nodes = {n["id"]: n for n in self.get("/api/schedule")[1]["nodes"]}
        self.assertIsNone(nodes[str(first)]["start"])
        self.assertIsNone(nodes[str(first)]["earliestStart"])

    def test_schedule_reports_a_cycle_without_nodes(self):
        a = self._dated("Loop A")
        b = self._dated("Loop B", deps=f"[{a}]")
        info, _ = self.backend.read_spec(a)
        self.backend.write_spec(info, info["text"].replace("tags:", f"dependsOn: [{b}]\ntags:", 1))
        status, body = self.get("/api/schedule?refresh=1")
        self.assertEqual(status, 200)
        self.assertTrue(body["cycle"])
        self.assertEqual(body["nodes"], [])

    def test_schedule_needs_the_token_and_answers_a_matching_etag_with_304(self):
        self._dated("Only", start="2026-02-01", target="2026-02-02")
        raw = self.portal.handle
        self.assertEqual(raw("GET", "/api/schedule", HOST)[0], 401)
        etag = raw("GET", "/api/schedule", AUTH)[1]["ETag"]
        self.assertEqual(raw("GET", "/api/schedule", {**AUTH, "If-None-Match": etag})[0], 304)

    def test_epics_are_hidden_when_no_spec_is_an_epic(self):
        self.assertFalse(self.get("/api/epics")[1]["supported"])

    def test_epics_carry_waves_dependencies_and_critical_path(self):
        epic = """---
title: Program
date: 2026-01-01
workItemType: epic
---

## Tasks

### 1. First

- [ ] S1 One — spec: #1
- [ ] S2 Two — spec: #2 — after: S1

### 2. Second

- [ ] S3 Three — spec: #3 — after: S2
"""
        self.backend.create_spec("plans", epic)
        body = self.get("/api/epics")[1]
        self.assertTrue(body["supported"])
        row = body["epics"][0]
        self.assertEqual([i["label"] for i in row["items"]], ["S1", "S2", "S3"])
        self.assertEqual(row["items"][1]["after"], ["S1"])
        self.assertEqual(row["items"][1]["status"], "waiting")
        self.assertEqual([g["group"] for g in row["groups"]], [1, 2])
        self.assertEqual(row["criticalPath"], ["S1", "S2", "S3"])
        self.assertIsNone(row["cycle"])
        self.assertNotIn("member", row["items"][0])

    def test_epics_report_a_dependency_cycle(self):
        epic = """---
title: Loop
date: 2026-01-01
workItemType: epic
---

## Tasks

- [ ] S1 One — spec: #1 — after: S2
- [ ] S2 Two — spec: #2 — after: S1
"""
        self.backend.create_spec("plans", epic)
        row = self.get("/api/epics")[1]["epics"][0]
        self.assertTrue(row["cycle"])
        self.assertEqual(row["criticalPath"], [])

    def test_human_lists_epic_members_blocked_tasks_and_unapproved_ready(self):
        self.backend.create_spec("plans", READY.format(title="Member"))
        mid = self.get("/api/specs")[1]["specs"][-1]["id"]
        epic = f"""---
title: Autopilot - decidir com o humano
date: 2026-01-01
workItemType: epic
---

## Tasks

- [ ] S1 Decide it — spec: #{mid}
- [ ] S2 Loose item
"""
        self.backend.create_spec("plans", epic)
        other = """---
title: Program
date: 2026-01-01
---

## Tasks

- [ ] S1 Elsewhere — spec: #1
"""
        self.backend.create_spec("plans", other)
        blocked = READY.format(title="Stuck").replace(
            "- [ ] 2. second", "- [!] 2. second — blocked: needs a call")
        self.backend.create_spec("plans", blocked)
        status, body = self.get("/api/human?refresh=1")
        self.assertEqual(status, 200)
        # S2 is an ordinary task inside the composite, not a member: only a `— spec:`
        # item is a member.
        self.assertEqual([m["label"] for m in body["epicMembers"]], ["S1"])
        self.assertEqual(body["epicMembers"][0]["id"], str(mid))
        self.assertEqual(len(body["blocked"]), 1)
        self.assertIn("needs a call", body["blocked"][0]["reasons"][0]["reason"])
        self.assertEqual(body["count"], len({str(m["id"]) for m in body["epicMembers"] if m["id"]}
                                            | {str(b["id"]) for b in body["blocked"]}
                                            | {str(a["id"]) for a in body["awaitingApproval"]}
                                            | {str(a["id"]) for a in body["awaitingMerge"]}))
        needs = {r["id"] for r in self.get("/api/specs")[1]["specs"] if r["needsYou"]}
        self.assertIn(mid, needs)  # the open member of the epic, as the Decidir view lists it

    def test_human_ignores_plain_specs_and_archived_epics_titled_like_the_mark(self):
        plain = """---
title: Painel decidir com o humano
date: 2026-01-01
---

## Tasks

- [ ] 1.1 Implement it
"""
        self.backend.create_spec("plans", plain)
        status, body = self.get("/api/human?refresh=1")
        self.assertEqual(status, 200)
        self.assertEqual(body["epicMembers"], [])
        self.assertEqual(body["count"], 0)

    def _remote_epic(self, title="Program"):
        self.backend.create_spec("plans", f"""---
title: {title}
date: 2026-01-01
workItemType: epic
---

## Tasks

- [ ] S1 Here — spec: #1
- [ ] S2 There — spec: holetz/quenching#7 — after: S1
- [ ] S3 Gone — spec: holetz/forge#9
""")

    def _remote_read(self, backend, keys, root):
        self.assertEqual(["holetz/forge#9", "holetz/quenching#7"], keys)
        local = self.backend.read_specs(["2"])["2"]
        foreign = dict(local, id=7, phase="archive",
                       frontmatter={**local["frontmatter"], "outcome": "done"})
        return {"holetz/quenching#7": foreign, "holetz/forge#9": None}, {"holetz/forge#9"}

    def test_epics_resolve_cross_repository_members_from_their_store(self):
        self._remote_epic()
        with mock.patch.object(portal_mod, "read_members", side_effect=self._remote_read):
            row = self.get("/api/epics?refresh=1")[1]["epics"][0]
        status = {i["label"]: i["status"] for i in row["items"]}
        self.assertEqual("done", status["S2"])
        self.assertEqual("unreadable", status["S3"])

    def test_a_tracker_backend_reports_a_foreign_member_unreadable_like_the_cli(self):
        self._remote_epic()
        self.backend.name = "github"
        row = self.get("/api/epics?refresh=1")[1]["epics"][0]
        status = {i["label"]: i["status"] for i in row["items"]}
        self.assertEqual("unreadable", status["S2"])
        self.assertEqual("unreadable", status["S3"])

    def test_an_epic_of_only_cross_repository_members_counts_them(self):
        self.backend.create_spec("plans", """---
title: Program
date: 2026-01-01
workItemType: epic
---

## Tasks

- [ ] S1 There — spec: holetz/quenching#7
- [ ] S2 Gone — spec: holetz/forge#9
""")

        def read(backend, keys, root):
            got, unreadable = self._remote_read(backend, ["holetz/forge#9", "holetz/quenching#7"],
                                                root)
            return got, unreadable

        with mock.patch.object(portal_mod, "read_members", side_effect=read):
            row = self.get("/api/epics?refresh=1")[1]["epics"][0]
        self.assertEqual((1, 2), (row["done"], row["total"]))

    def test_epics_without_cross_repository_members_read_no_other_store(self):
        self.backend.create_spec("plans", """---
title: Program
date: 2026-01-01
workItemType: epic
---

## Tasks

- [ ] S1 Here — spec: #1
""")
        with mock.patch.object(portal_mod, "read_members") as reader:
            self.assertTrue(self.get("/api/epics?refresh=1")[1]["supported"])
        reader.assert_not_called()

    def test_human_lists_a_cross_repository_member_with_its_own_title_and_stage(self):
        self._remote_epic("Autopilot - decidir com o humano")
        with mock.patch.object(portal_mod, "read_members", side_effect=self._remote_read):
            body = self.get("/api/human?refresh=1")[1]
        by_label = {m["label"]: m for m in body["epicMembers"]}
        self.assertNotIn("S2", by_label)  # an archived foreign member is done
        self.assertEqual(("holetz/forge#9", "unreadable", "unreadable"),
                         (by_label["S3"]["id"], by_label["S3"]["stage"],
                          by_label["S3"]["status"]))

    def test_human_needs_the_token(self):
        status, _, _ = self.portal.handle("GET", "/api/human", HOST, b"")
        self.assertEqual(status, 401)

    def test_capture_creates_a_spec_through_the_cli_verb(self):
        status, body = self.post("capture", {"title": "Delta", "problem": "It hurts."})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(len(self.backend.docs), 4)
        self.assertIn("It hurts.", self.backend.docs[4][1])

    def test_capture_without_a_problem_is_refused_and_writes_nothing(self):
        status, body = self.post("capture", {"title": "Delta"})
        self.assertEqual((status, body["code"]), (400, "sp-portal-bad-input"))
        self.assertEqual(len(self.backend.docs), 3)

    def test_section_edit_and_discovery(self):
        status, body = self.post("section", {"spec": 1, "heading": "Problem", "body": "New text."})
        self.assertEqual(status, 200, body)
        self.assertIn("New text.", self.backend.docs[1][1])
        status, body = self.post("discovery", {"spec": 1, "text": "found a thing"})
        self.assertEqual(status, 200, body)
        self.assertIn("- found a thing", self.backend.docs[1][1])

    def version(self, heading, spec=1):
        sections = self.get(f"/api/specs/{spec}?refresh=1")[1]["sections"]
        return next(s["version"] for s in sections if s["heading"] == heading)

    def save(self, version, body, heading="Problem"):
        return self.post("section", {"spec": 1, "heading": heading, "body": body,
                                     "version": version})

    def test_two_writes_from_one_reading_keep_the_first_and_refuse_the_second(self):
        read, answers = self.version("Problem"), []
        people = [threading.Thread(target=lambda t=text: answers.append((t, self.save(read, t))))
                  for text in ("From Ana.", "From Bia.")]
        for person in people:
            person.start()
        for person in people:
            person.join()
        (kept, _), (_, (status, body)) = sorted(answers, key=lambda a: a[1][0])
        self.assertEqual((409, "sp-section-changed"), (status, body["code"]))
        self.assertEqual((kept, self.version("Problem")), (body["current"], body["version"]))
        self.assertIn(kept, self.backend.docs[1][1])
        self.assertEqual(200, self.save(body["version"], "Both.")[0])

    def test_the_text_already_stored_is_not_written_again(self):
        phase, text = self.backend.docs[1]
        for body in ("Something is wrong.", "    code\n\n\n- a  \n\n\n", "um\r\ndois\r\n"):
            stored = text.replace("\nSomething is wrong.\n\n", body)
            self.backend.docs[1] = (phase, stored)
            detail = self.get("/api/specs/1?refresh=1")[1]["sections"]
            read = next(s for s in detail if s["heading"] == "Problem")
            with mock.patch.object(self.backend, "write_spec") as write:
                status, answer = self.save(read["version"], read["body"])
            self.assertEqual((200, "unchanged", read["version"]),
                             (status, answer["action"], answer["version"]), answer)
            write.assert_not_called()
            self.assertEqual(stored, self.backend.docs[1][1])

    def test_the_answers_carry_the_text_they_left(self):
        status, answer = self.save(self.version("Problem"), "One.")
        self.assertEqual((200, "One."), (status, answer["body"].strip()))
        answer = self.post("discovery", {"spec": 1, "text": "found"})[1]
        self.assertEqual("- found", answer["body"].strip())

    def test_a_section_absent_when_read_is_created_once(self):
        read = self.version("Proposal")
        self.assertEqual("absent", read)
        self.assertEqual(200, self.save(read, "First.", "Proposal")[0])
        status, body = self.save(read, "Second.", "Proposal")
        self.assertEqual((409, "First."), (status, body["current"]))
        self.assertIn("First.", self.backend.docs[1][1])

    def test_a_section_removed_after_it_was_read_is_refused_as_absent(self):
        read = self.version("Problem")
        phase, text = self.backend.docs[1]
        self.backend.docs[1] = (phase, text.replace("## Problem\n\nSomething is wrong.\n\n", ""))
        status, body = self.save(read, "Mine.")
        self.assertEqual((409, "absent", ""), (status, body["version"], body["current"]))

    def test_the_same_person_writes_again_with_the_version_of_the_answer(self):
        version, other = self.version("Problem"), self.version("Tasks")
        home = os.path.expanduser("~")
        for text in ("One.", f"Two, in {home}/notes.", "Three.\n\n\n"):
            status, body = self.save(version, text)
            self.assertEqual((200, version), (status, body.get("previous")), body)
            version = body["version"]
            self.assertEqual(version, self.version("Problem"))
        self.assertEqual(other, self.version("Tasks"))  # another section is another version

    def test_repeating_a_write_whose_answer_was_lost_passes(self):
        read = self.version("Problem")
        self.assertEqual([200, 200], [self.save(read, "Mine.")[0] for _ in range(2)])

    def test_a_discovery_answers_the_versions_it_left_and_reached(self):
        read = self.version("Discoveries")
        mine = self.post("discovery", {"spec": 1, "text": "mine"})[1]
        self.assertEqual(("Discoveries", read), (mine["section"], mine["previous"]))
        self.assertEqual(200, self.save(mine["version"], "- mine, better", "Discoveries")[0])
        theirs = self.post("discovery", {"spec": 1, "text": "theirs"})[1]
        self.assertNotEqual(mine["version"], theirs["previous"])

    def test_a_client_without_a_version_writes_and_a_malformed_one_is_refused(self):
        self.post("section", {"spec": 1, "heading": "Problem", "body": "Theirs."})
        self.assertEqual(200, self.post("section", {"spec": 1, "heading": "Problem",
                                                    "body": "Mine."})[0])
        for version, heading in ((None, "Problem"), (3, "Problem"), ("x", "Problem,Tasks")):
            with self.subTest(version=version, heading=heading):
                status, body = self.save(version, "Other.", heading)
                self.assertEqual((400, "sp-portal-bad-input"), (status, body["code"]))
        self.assertIn("Mine.", self.backend.docs[1][1])

    def test_an_empty_section_body_is_refused_and_writes_nothing(self):
        before = self.backend.docs[1][1]
        status, body = self.post("section", {"spec": 1, "heading": "Problem", "body": ""})
        self.assertNotEqual(status, 200, body)
        self.assertEqual(body["code"], "sp-write-empty-body")
        self.assertEqual(self.backend.docs[1][1], before)

    def test_approve_records_a_human_and_is_write_once(self):
        page = self.get("/api/specs/1")[1]
        shown = {"spec": 1, "title": page["spec"]["title"],
                 "versions": {s["heading"]: s["version"] for s in page["sections"]}}
        # The ready gate is not met by a Problem-only document: refused, nothing written.
        status, body = self.post("approve", shown)
        self.assertEqual((status, body["code"]), (422, "sp-portal-not-ready"))
        self.assertNotIn("approved", self.backend.docs[1][1])
        with mock.patch.object(portal_mod, "ready_report",
                               return_value={"ok": True, "missing": [], "malformed": []}):
            status, body = self.post("approve", shown)
            self.assertEqual(status, 200, body)
            self.assertIn("by: human", self.backend.docs[1][1])
            status, body = self.post("approve", shown)
        self.assertEqual((status, body["ok"]), (409, False))
        self.assertEqual(body["code"], "sp-record-write-once")

    def test_reorder_writes_priority_levels(self):
        status, body = self.post("reorder", {"order": [3, 1, 2], "levels": {"1": "", "2": "", "3": ""}})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["written"], 3)
        self.assertEqual(body["levels"], {"3": "1", "1": "2", "2": "3"})
        self.assertFalse(body["batched"])
        ranked = [r["id"] for r in sorted(self.get("/api/specs?refresh=1")[1]["specs"],
                                          key=lambda r: r["rank"])]
        self.assertEqual(ranked, [3, 1, 2])

    def test_reorder_uses_the_batch_helper_when_the_backend_has_one(self):
        calls = []
        self.backend.write_specs = lambda items: calls.append(len(items)) or [
            self.backend.write_spec(i, t) for i, t in items]
        status, body = self.post("reorder", {"order": [2, 3, 1],
                                             "levels": {"1": "", "2": "", "3": ""}})
        self.assertEqual((status, body["batched"], calls), (200, True, [3]))

    def test_reorder_with_an_unknown_id_writes_nothing(self):
        status, body = self.post("reorder", {"order": [1, 99], "levels": {"1": "", "99": ""}})
        self.assertNotEqual(status, 200)
        self.assertFalse(body["ok"])
        self.assertNotIn("priority", self.backend.docs[1][1])

    def test_a_cas_conflict_is_an_error_with_its_code_never_a_success(self):
        stale = StaleMemory()
        stale.docs = dict(self.backend.docs)
        backends_mod._BACKEND_CACHE[self.tmp] = stale
        for route, data in (("section", {"spec": 1, "heading": "Problem", "body": "x"}),
                            ("discovery", {"spec": 1, "text": "x"}),
                            ("reorder", {"order": [2, 1], "levels": {"1": "", "2": ""}})):
            with self.subTest(route=route):
                status, body = self.post(route, data)
                self.assertEqual((status, body["ok"], body["code"]), (409, False,
                                                                       "sp-gh-stale-write"))


READY_FULL = "---\ntitle: {title}\ndate: 2026-01-01\n{extra}---\n\n" + "".join(
    f"## {h}\n\nWritten.\n\n" for h in ("Problem", "Proposal", "Out of Scope", "Impact",
                                         "Validation", "Design", "Alternatives Considered",
                                         "Open Decisions", "Risks")) + "## Tasks\n\n- [ ] 1. first\n"
DAY = "2026-06-30"


class Board(PortalCase):
    """The three-column board: the column, `needsYou`, the delivery badge and the header."""

    def spec(self, title, extra="", phase="plans", text=None):
        self.backend.create_spec(phase, text or READY_FULL.format(title=title, extra=extra))

    def rows(self):
        with mock.patch("quenching.specs.iterations.today", return_value=DAY):
            body = self.get("/api/specs?refresh=1")[1]
        return {r["title"]: r for r in body["specs"]}, body

    def test_the_config_and_the_list_name_the_three_columns(self):
        self.assertEqual(self.get("/api/config")[1]["columns"], ["backlog", "andamento", "concluido"])
        _, body = self.rows()
        self.assertEqual(body["columns"], ["backlog", "andamento", "concluido"])
        self.assertIn("blocked", body["stages"])  # the Gantt and the pills still read the stages

    def test_each_spec_lands_in_its_column(self):
        self.spec("Approved", "approved: {by: human, date: 2026-01-02}\n")
        self.spec("Reviewed", "reviewed: {date: 2026-01-03}\n")
        self.spec("Opened", "pr: {url: https://x/pull/1, date: 2026-01-03}\n")
        self.spec("Done", "outcome: done\n", phase="archive")
        self.spec("Dropped", "outcome: abandoned\n", phase="archive")
        rows, _ = self.rows()
        self.assertEqual(rows["Approved"]["derivedStage"], "approved")
        self.assertEqual({t: r["column"] for t, r in rows.items()},
                         {"Alpha": "andamento", "Beta": "andamento", "Gamma": "andamento",
                          "Approved": "backlog", "Reviewed": "andamento", "Opened": "andamento",
                          "Done": "concluido", "Dropped": None})
        self.assertEqual(rows["Alpha"]["derivedStage"], "executing")

    def test_needs_you_marks_a_pending_approval_and_a_pr_waiting_for_the_merge(self):
        self.spec("Ready")
        self.spec("Approved", "approved: {by: human, date: 2026-01-02}\n")
        self.spec("Opened", "pr: {url: https://x/pull/1, date: 2026-01-03}\n")
        self.spec("Reviewed", "reviewed: {date: 2026-01-03}\n")
        rows, _ = self.rows()
        self.assertEqual(rows["Ready"]["derivedStage"], "ready")
        self.assertEqual({t: r["needsYou"] for t, r in rows.items()},
                         {"Alpha": False, "Beta": False, "Gamma": False, "Ready": True,
                          "Approved": False, "Opened": True, "Reviewed": True})
        human = self.get("/api/human")[1]
        self.assertEqual(sorted(a["title"] for a in human["awaitingMerge"]), ["Opened", "Reviewed"])
        self.assertEqual(human["count"], 3)

    def test_a_concluded_spec_carries_where_it_was_delivered(self):
        self.spec("Dev", "outcome: done\n", phase="archive")
        self.spec("Prod", "outcome: done\nreleased: {date: 2026-06-20}\n", phase="archive")
        self.spec("Rel", "outcome: done\nreleased: {date: 2026-06-20, version: 8.5.0}\n",
                  phase="archive")
        rows, _ = self.rows()
        self.assertEqual([(rows[t]["delivery"], rows[t].get("releaseVersion"))
                          for t in ("Dev", "Prod", "Rel")],
                         [("develop", None), ("production", None), ("release", "8.5.0")])
        self.assertNotIn("delivery", rows["Alpha"])

    def test_the_header_counts_seven_days_and_the_column_opens_on_thirty(self):
        for title, day in (("Fresh", "2026-06-28"), ("Week", "2026-06-24"),
                           ("Month", "2026-06-01"), ("Old", "2026-05-31")):
            self.spec(title, f"outcome: done\nreviewed: {{date: {day}}}\n", phase="archive")
        rows, body = self.rows()
        board = body["board"]
        self.assertEqual((board["concludedSince"], board["concludedRecent"], board["recentDays"]),
                         ("2026-06-01", 2, 7))
        shown = sorted(t for t, r in rows.items()
                       if r["column"] == "concluido" and r["concludedOn"] >= board["concludedSince"])
        self.assertEqual(shown, ["Fresh", "Month", "Week"])
        self.assertEqual(rows["Old"]["concludedOn"], "2026-05-31")

    def test_the_lead_time_is_a_number_only_with_enough_releases(self):
        self.spec("One", "outcome: done\nreviewed: {date: 2026-06-10}\nreleased: {date: 2026-06-20}\n",
                  phase="archive")
        self.assertEqual(self.rows()[1]["board"]["leadTimeP85"], "insufficient-history")
        for n in range(9):
            self.spec(f"R{n}", f"outcome: done\nreviewed: {{date: 2026-06-10}}\n"
                               f"released: {{date: 2026-06-{11 + n}}}\n", phase="archive")
        # captured 2026-01-01: the lead times are 161..170 days, the p85 of ten is the ninth.
        self.assertEqual(self.rows()[1]["board"]["leadTimeP85"], 169)


class Security(PortalCase):
    def test_missing_or_wrong_token_is_401_on_every_api_route(self):
        for route in ("specs", "specs/1", "search?q=a", "epics"):
            with self.subTest(route=route):
                self.assertEqual(self.portal.handle("GET", f"/api/{route}", HOST)[0], 401)
        self.assertEqual(self.portal.handle(
            "GET", "/api/specs", {**HOST, "X-Quenching-Token": "nope"})[0], 401)
        self.assertEqual(self.portal.handle("POST", "/api/capture", {**HOST, **ORIGIN}, b"{}")[0], 401)

    def test_the_query_token_is_never_accepted(self):
        self.assertEqual(self.portal.handle("GET", f"/api/specs?token={TOKEN}", HOST)[0], 401)
        self.assertEqual(self.portal.handle("GET", f"/?token={TOKEN}", HOST)[0], 401)

    def test_the_cookie_authenticates_reads_and_writes(self):
        jar = {**HOST, **ORIGIN, "Cookie": f"qtoken={TOKEN}", "Content-Type": "application/json"}
        self.assertEqual(self.portal.handle("GET", "/api/specs", jar)[0], 200)
        self.assertEqual(self.portal.handle("GET", "/", jar)[0], 200)
        self.assertEqual(self.portal.handle(
            "POST", "/api/reorder", jar, b'{"order":[1],"levels":{"1":""}}')[0], 200)
        bad = {**jar, "Cookie": "qtoken=nope"}
        self.assertEqual(self.portal.handle("GET", "/api/specs", bad)[0], 401)

    def test_a_post_without_origin_is_refused_even_with_a_valid_token(self):
        headers = {**AUTH, "Content-Type": "application/json"}
        status, _, body = self.portal.handle("POST", "/api/reorder", headers, b'{"order":[1]}')
        self.assertEqual((status, json.loads(body)["code"]), (403, "sp-portal-bad-origin"))

    def test_the_nonce_trades_once_for_an_httponly_strict_cookie(self):
        nonce = self.portal.nonce
        status, headers, body = self.portal.handle("GET", f"/?nonce={nonce}", HOST)
        self.assertEqual(status, 200)
        self.assertNotIn("Location", headers)
        self.assertIn(b'<meta http-equiv="refresh" content="0; url=/">', body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        cookie = headers["Set-Cookie"]
        for part in (f"qtoken={TOKEN}", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(part, cookie)
        self.assertEqual(self.portal.handle("GET", f"/?nonce={nonce}", HOST)[0], 401)
        self.assertEqual(self.portal.handle("GET", "/?nonce=wrong", HOST)[0], 401)

    def test_the_redirect_keeps_the_requested_project_and_nothing_else(self):
        status, _, body = self.portal.handle(
            "GET", f"/?nonce={self.portal.nonce}&p=a%20b&x=1", HOST)
        self.assertEqual(status, 200)
        self.assertIn(b'url=/?p=a+b">', body)
        status, _, body = self.portal.handle(
            "GET", f"/?nonce={self.portal.nonce}&p=a%22%3E%3Cb", HOST)
        self.assertNotIn(b'"><b', body)

    def test_the_client_keeps_no_token(self):
        ui = portal_mod.static_dir() / "ui"
        for script in sorted(ui.glob("*.js")):
            js = script.read_text(encoding="utf-8")
            for needle in ("X-Quenching-Token", "sessionStorage", "?token", 'get("token")'):
                with self.subTest(script=script.name, needle=needle):
                    self.assertNotIn(needle, js)

    def test_the_gantt_page_is_routed_linked_and_builds_no_html(self):
        ui = portal_mod.static_dir() / "ui"
        js = (ui / "ui.js").read_text(encoding="utf-8")
        html = (ui / "index.html").read_text(encoding="utf-8")
        self.assertIn("gantt", js)
        self.assertIn('api("schedule")', js)
        self.assertIn('href="#/gantt"', html)
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(needle, js)

    def test_a_cross_repository_id_is_never_opened_by_the_detail_route(self):
        # The detail route serves the local snapshot only, so a reference there is a 404.
        self.assertEqual(self.get("/api/specs/acme/remote%237")[0], 404)

    def test_the_waiting_panel_shows_the_pending_tool_as_a_chip(self):
        js = (portal_mod.static_dir() / "ui" / "sessions.js").read_text(encoding="utf-8")
        self.assertIn('s.pendingTool ? h("span", { class: "chip" }, s.pendingTool) : null', js)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_waiting_panel_says_when_the_question_was_omitted(self):
        harness = r"""
const fs = require("fs"), vm = require("vm");
const base = { state: "waiting", cwd: "/r", pendingQuestion: null, activity: [], subagents: [] };
const answers = { config: { sessions: true }, sessions: { ok: true, windowMinutes: 60, sessions: [
  { ...base, sessionId: "a", questionOmitted: true }, { ...base, sessionId: "b" },
  { ...base, sessionId: "c", pendingQuestion: "Qual?" }] } };
const window = {}, quotes = [];
const fetch = async (url) => ({ ok: true, json: async () => answers[url.split("/api/")[1]] });
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), { window, fetch });
const h = (tag, attrs, ...kids) => { if (tag === "blockquote") quotes.push(kids.join("")); return tag; };
window.QUIViews.sessions({}, { h, base: () => "" }).then(() => console.log(JSON.stringify(quotes)));
"""
        script = portal_mod.static_dir() / "ui" / "sessions.js"
        done = subprocess.run(["node", "-e", harness, str(script)], capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [
            "(texto omitido: a sessão é de outro repositório, dentro deste)",
            "(esperando, sem texto de pergunta)", "Qual?"])

    def test_the_open_url_carries_the_nonce_and_never_the_token(self):
        server = portal_mod.make_server(self.tmp, token=TOKEN)
        self.addCleanup(server.server_close)
        args = mock.Mock(host="127.0.0.1", port=0, read_only=False, json=True, open=True)
        out = mock.Mock()
        opened = []
        with mock.patch.object(portal_mod, "make_server", return_value=server), \
                mock.patch("webbrowser.open", side_effect=opened.append), \
                mock.patch.object(server, "serve_forever", side_effect=KeyboardInterrupt):
            portal_mod.cmd_serve(args, self.tmp, out)
        self.assertEqual(len(opened), 1)
        self.assertNotIn(TOKEN, opened[0])
        self.assertIn(f"nonce={server.portal.nonce}", opened[0])

    def test_a_busy_port_is_a_refusal_with_json_and_exit_2(self):
        from quenching.specs.commands.output import Emitter
        from test_portal_serve import busy_port
        port = busy_port(self)
        args = mock.Mock(host="127.0.0.1", port=port, read_only=False, json=True, open=False,
                         sessions=False, chat=False, chat_budget_usd=None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = portal_mod.cmd_serve(args, self.tmp, Emitter())
        body = json.loads(out.getvalue())
        self.assertEqual((code, body["code"], body["port"]), (2, "sp-serve-bind", port))
        self.assertIn("--port", body["message"])

    def test_the_page_needs_the_token_but_assets_do_not(self):
        self.assertEqual(self.portal.handle("GET", "/", HOST)[0], 401)
        self.assertEqual(self.portal.handle("GET", "/", AUTH)[0], 200)
        self.assertEqual(self.portal.handle("GET", "/ui/ui.js", HOST)[0], 200)

    def test_bad_host_is_refused_even_with_a_valid_token(self):
        for host in ("evil.example", f"evil.example:{PORT}", "127.0.0.1", "127.0.0.1:1"):
            with self.subTest(host=host):
                status, _, body = self.portal.handle("GET", "/api/specs",
                                                     {**AUTH, "Host": host})
                self.assertEqual(status, 403)
                self.assertEqual(json.loads(body)["code"], "sp-portal-bad-host")

    def test_bad_origin_is_refused_and_a_matching_one_passes(self):
        status, _, body = self.portal.handle(
            "POST", "/api/reorder", {**JSON, "Origin": "http://evil.example"}, b'{"order":[1]}')
        self.assertEqual((status, json.loads(body)["code"]), (403, "sp-portal-bad-origin"))
        ok = self.portal.handle("GET", "/api/specs",
                                {**AUTH, **ORIGIN})
        self.assertEqual(ok[0], 200)

    def test_writes_need_json_and_traversal_is_closed(self):
        status, _, _ = self.portal.handle("POST", "/api/reorder", {**AUTH, **ORIGIN}, b'{"order":[1]}')
        self.assertEqual(status, 415)
        self.assertEqual(self.portal.handle("GET", "/..%2f..%2fetc/passwd", HOST)[0], 404)
        self.assertEqual(self.portal.handle("GET", "/../../etc/passwd", HOST)[0], 404)

    def test_non_loopback_host_is_refused_before_binding(self):
        self.assertTrue(portal_mod.is_loopback("127.0.0.1"))
        self.assertFalse(portal_mod.is_loopback("0.0.0.0"))
        self.assertFalse(portal_mod.is_loopback("192.168.1.5"))


class Sessions(PortalCase):
    """`GET /api/sessions` exists only under `--sessions`, and returns fixed fields only."""
    SECRET = "SECRET-do-not-leak"
    FIELDS = {"sessionId", "cwd", "worktree", "state", "status", "statusSince", "lastEvent",
              "pendingQuestion", "pendingTool", "subagents", "activity"}

    def setUp(self):
        super().setUp()
        import os
        import subprocess
        from datetime import datetime, timedelta, timezone
        from quenching.session.transcript import encode_cwd
        subprocess.run(["git", "init", "-q", "-b", "main", self.tmp], check=True)
        self.claude = pathlib.Path(tempfile.mkdtemp(prefix="quenching-claude-"))
        self.addCleanup(__import__("shutil").rmtree, self.claude, True)
        now = datetime.now(timezone.utc)

        def ts(minutes):
            return (now - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        def session(name, sid, cwd, events):
            info = {"pid": os.getpid(), "sessionId": sid, "cwd": cwd, "status": "busy",
                    "statusUpdatedAt": int(now.timestamp() * 1000),
                    "messagingSocketPath": "/tmp/" + self.SECRET, "name": self.SECRET}
            (self.claude / "sessions").mkdir(exist_ok=True)
            (self.claude / "sessions" / f"{name}.json").write_text(json.dumps(info))
            (self.claude / "sessions" / f"{name}.{self.SECRET}.key").write_text(self.SECRET)
            folder = self.claude / "projects" / encode_cwd(cwd)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{sid}.jsonl").write_text(
                "\n".join(json.dumps(e) for e in events) + "\n")
            return folder / sid / "subagents"

        self.session = session
        sub = os.path.join(self.tmp, "sub")
        os.mkdir(sub)
        agents = session("1", "s-in", sub, [
            {"type": "user", "timestamp": ts(3), "message": {"content": self.SECRET}},
            {"type": "assistant", "timestamp": ts(2), "message": {"content": [
                {"type": "tool_use", "id": "b1", "name": "Bash",
                 "input": {"command": self.SECRET}}]}},
            {"type": "user", "timestamp": ts(2), "message": {"content": [
                {"type": "tool_result", "tool_use_id": "b1", "content": self.SECRET}]}},
            {"type": "assistant", "timestamp": ts(1), "message": {"content": [
                {"type": "tool_use", "id": "q1", "name": "AskUserQuestion",
                 "input": {"questions": [{"question": "Merge now?"}]}}]}}])
        agents.mkdir(parents=True)
        (agents / "agent-a.jsonl").write_text(json.dumps(
            {"type": "assistant", "timestamp": ts(1), "message": {"content": self.SECRET}}) + "\n")
        (agents / "agent-a.meta.json").write_text(json.dumps(
            {"agentType": "quenching:spec-runner", "prompt": self.SECRET}))
        session("2", "s-out", "/elsewhere/other-repo", [
            {"type": "user", "timestamp": ts(1), "message": {"content": "x"}}])
        from quenching.session.portal import reader
        self.on = portal_mod.Portal(self.tmp, TOKEN, False, "127.0.0.1", PORT, sessions={
            "read": reader(self.claude, self.claude / "projects")})

    def test_without_the_flag_the_route_is_404_and_nothing_is_read(self):
        with mock.patch("quenching.session.portal.read_live",
                        side_effect=AssertionError("read without --sessions")):
            status, body = self.get("/api/sessions")
        self.assertEqual((status, body["code"]), (404, "sp-portal-not-found"))
        self.assertFalse(self.get("/api/config")[1]["sessions"])

    def test_with_the_flag_only_the_fixed_fields_of_this_repo_surface(self):
        status, _, raw = self.on.handle("GET", "/api/sessions", AUTH)
        self.assertEqual(status, 200)
        self.assertNotIn(self.SECRET, raw.decode("utf-8"))
        body = json.loads(raw)
        self.assertEqual([s["sessionId"] for s in body["sessions"]], ["s-in"])
        row = body["sessions"][0]
        self.assertEqual(set(row), self.FIELDS)
        self.assertEqual((row["state"], row["pendingQuestion"]), ("waiting", "Merge now?"))
        self.assertEqual(row["worktree"]["branch"], "main")
        self.assertEqual(set(row["subagents"][0]), {"agentType", "start", "end", "active"})
        self.assertEqual(row["subagents"][0]["agentType"], "quenching:spec-runner")
        self.assertEqual(len(row["activity"]), body["windowMinutes"])
        self.assertTrue(json.loads(self.on.handle("GET", "/api/config", AUTH)[2])["sessions"])

    def test_the_question_of_a_nested_repository_is_omitted_and_the_session_stays(self):
        nested = os.path.join(self.tmp, "vendor", "nested")
        subprocess.run(["git", "init", "-q", nested], check=True)
        self.session("3", "s-nested", nested, [
            {"type": "assistant", "timestamp": "2026-01-01T00:00:00.000Z", "message": {"content": [
                {"type": "tool_use", "id": "q2", "name": "AskUserQuestion",
                 "input": {"questions": [{"question": self.SECRET}]}}]}}])
        _, _, raw = self.on.handle("GET", "/api/sessions", AUTH)
        self.assertNotIn(self.SECRET, raw.decode("utf-8"))
        rows = {s["sessionId"]: s for s in json.loads(raw)["sessions"]}
        self.assertEqual(set(rows), {"s-in", "s-nested"})
        self.assertEqual(rows["s-in"]["pendingQuestion"], "Merge now?")
        row = rows["s-nested"]
        self.assertEqual(set(row), self.FIELDS | {"questionOmitted"})
        self.assertEqual((row["pendingQuestion"], row["questionOmitted"], row["state"],
                          row["pendingTool"]), (None, True, "waiting", "AskUserQuestion"))

    def _latin1_worktree(self):
        """A linked worktree of `tmp` in a folder whose name is not UTF-8, with a waiting session."""
        path = os.fsencode(tempfile.mkdtemp(prefix="quenching-latin-")) + b"/proje\xe7o"
        self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        for argv in (["commit", "-q", "--allow-empty", "-m", "x"],
                     ["worktree", "add", "-q", "--detach", path]):
            subprocess.run(["git", "-C", self.tmp, *argv], check=True, env=env)
        cwd = os.fsdecode(path)
        self.session("4", "s-latin", cwd, [
            {"type": "assistant", "timestamp": "2026-01-01T00:00:00.000Z", "message": {"content": [
                {"type": "tool_use", "id": "q3", "name": "ExitPlanMode", "input": {}}]}}])
        return cwd

    @unittest.skipUnless(sys.platform == "linux", "only Linux keeps a name that is not UTF-8")
    def test_a_worktree_on_a_path_that_is_not_utf8_is_answered_and_round_trips(self):
        from quenching.portal import serve as serve_mod
        from quenching.session.worktrees import list_worktrees
        cwd = self._latin1_worktree()
        status, headers, raw = self.on.handle("GET", "/api/sessions", AUTH)
        self.assertEqual(status, 200)
        row = {s["sessionId"]: s for s in json.loads(raw)["sessions"]}["s-latin"]
        self.assertEqual((row["cwd"], row["worktree"]["path"], row["pendingQuestion"]),
                         (cwd, cwd, "plan"))
        again = self.on.handle("GET", "/api/sessions", {**AUTH, "If-None-Match": headers["ETag"]})
        self.assertEqual(again[0], 304)
        central = serve_mod.Central(portal_mod, list_worktrees, [{"name": "p", "path": self.tmp}],
                                    TOKEN, host="127.0.0.1", port=PORT,
                                    sessions=self.on.sessions)
        status, _, raw = central.handle("GET", "/api/projects", AUTH)
        self.assertEqual(status, 200)
        self.assertIn(cwd, [w["path"] for w in json.loads(raw)["projects"][0]["worktrees"]])
        self.assertEqual(central.handle("GET", "/p/p/api/sessions", AUTH)[0], 200)

    @unittest.skipUnless(sys.platform == "linux", "only Linux keeps a name that is not UTF-8")
    def test_the_mcp_server_answers_a_path_that_is_not_utf8(self):
        cwd = self._latin1_worktree()
        calls = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                     "protocolVersion": "2025-06-18", "capabilities": {},
                     "clientInfo": {"name": "t", "version": "1"}}},
                 *({"jsonrpc": "2.0", "id": n, "method": "tools/call", "params": {
                     "name": "components_read",
                     "arguments": {"verb": "session_live", "cwd": self.tmp}}} for n in (2, 3))]
        cq = pathlib.Path(portal_mod.__file__).resolve().parents[2] / "cq"
        done = subprocess.run(
            [sys.executable, str(cq), "mcp", "--root", self.tmp], capture_output=True, text=True,
            encoding="utf-8", timeout=60, input="".join(json.dumps(c) + "\n" for c in calls),
            env={**os.environ, "HOME": str(self.claude), "QUENCHING_CLAUDE_ROOT": str(self.claude)})
        answers = {m["id"]: m for m in map(json.loads, done.stdout.splitlines()) if "id" in m}
        self.assertEqual(set(answers), {1, 2, 3}, done.stderr)
        for n in (2, 3):
            payload = json.loads(answers[n]["result"]["content"][0]["text"])
            self.assertIn(cwd, [s["cwd"] for s in payload["sessions"]])

    def test_an_unchanged_poll_is_a_304(self):
        _, headers, _ = self.on.handle("GET", "/api/sessions", AUTH)
        again = self.on.handle("GET", "/api/sessions", {**AUTH, "If-None-Match": headers["ETag"]})
        self.assertEqual(again[0], 304)

    def test_a_copy_without_the_session_reader_refuses_the_flag(self):
        with mock.patch.dict(lent_mod._LENT, clear=True):
            source, refusal = portal_mod.sessions_source()
        self.assertIsNone(source)
        self.assertEqual(refusal["code"], "sp-portal-sessions-unavailable")

    def test_the_lent_reader_answers_the_flag(self):
        with mock.patch.dict(lent_mod._LENT, {portal_mod.SESSIONS: "quenching.session.portal"}), \
                mock.patch.dict("os.environ", {"QUENCHING_CLAUDE_ROOT": str(self.claude)}):
            source, refusal = portal_mod.sessions_source()
        self.assertIsNone(refusal)
        self.assertEqual(set(source), {"read"})

    def test_the_portal_never_imports_the_session_pillar(self):
        source = pathlib.Path(portal_mod.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?m)^\s*(?:from|import) quenching\.session")


class Publish(unittest.TestCase):
    """`POST /api/push` over a real git store: the click publishes, and read-only refuses."""

    def setUp(self):
        import os
        import shutil
        import subprocess
        self.tmp = tempfile.mkdtemp(prefix="quenching-publish-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = os.path.join(self.tmp, "origin.git")
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "--bare", self.origin], check=True)
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for key, value in (("user.email", "test@example.com"), ("user.name", "Test")):
            subprocess.run(["git", "-C", self.repo, "config", key, value], check=True)
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", self.origin],
                       check=True)
        pathlib.Path(self.repo, ".claude").mkdir()
        pathlib.Path(self.repo, ".claude", "quenching.json").write_text(
            '{"backend": "git"}', encoding="utf-8")
        self.cq = str(pathlib.Path(__file__).resolve().parent.parent
                      / "assets" / "bin" / "cq")
        self.spec = str(self.cli("new", "fixture", "--json")["id"])
        self.cli("section", self.spec, "Problem", "--write", "--json",
                 stdin="## Problem\n\nSomething is wrong.\n")

    def cli(self, *argv, cwd=None, stdin=""):
        import subprocess
        proc = subprocess.run([__import__("sys").executable, self.cq, "specs",
                               "--root", cwd or self.repo, *argv],
                              cwd=cwd or self.repo, capture_output=True, text=True,
                              input=stdin, timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def portal(self, read_only=False):
        return portal_mod.Portal(self.repo, TOKEN, read_only, "127.0.0.1", PORT)

    def call(self, portal, method, route, data=None):
        import os
        with mock.patch.dict(os.environ, {"QUENCHING_SPECS_NO_FETCH": "1"}):
            if method == "GET":
                status, _, body = portal.handle("GET", f"/api/{route}", AUTH)
            else:
                status, _, body = portal.handle("POST", f"/api/{route}", JSON,
                                                json.dumps(data or {}).encode())
        return status, json.loads(body)

    def test_the_list_advertises_the_pending_write_and_the_click_publishes_it(self):
        import subprocess
        portal = self.portal()
        status, body = self.call(portal, "GET", "specs")
        self.assertEqual(200, status)
        self.assertEqual([int(self.spec)], body["pending"]["specs"])
        self.assertEqual(1, body["pending"]["count"])
        status, body = self.call(portal, "POST", "push")
        self.assertEqual(200, status, body)
        self.assertEqual([int(self.spec)], body["sent"])
        remote = subprocess.run(["git", "--git-dir", self.origin, "ls-tree", "-r",
                                 "--name-only", "quenching"], capture_output=True, text=True)
        self.assertIn(f"specs/{self.spec}.md", remote.stdout)
        status, body = self.call(portal, "GET", "specs?refresh=1")
        self.assertEqual(0, body["pending"]["count"])

    def test_a_stale_write_blocks_the_push_with_ids_and_the_remedy(self):
        import os
        import subprocess
        portal = self.portal()
        self.call(portal, "POST", "push")
        other = os.path.join(self.tmp, "other")
        subprocess.run(["git", "clone", "-q", "-b", "quenching", self.origin, other], check=True,
                       capture_output=True, text=True)
        for key, value in (("user.email", "other@example.com"), ("user.name", "Other")):
            subprocess.run(["git", "-C", other, "config", key, value], check=True)
        pathlib.Path(other, ".claude").mkdir(exist_ok=True)
        pathlib.Path(other, ".claude", "quenching.json").write_text('{"backend": "git"}',
                                                                    encoding="utf-8")
        spec_file = pathlib.Path(other, "specs", f"{self.spec}.md")
        spec_file.write_text(spec_file.read_text(encoding="utf-8").replace(
            "Something is wrong.", "Something else went wrong."), encoding="utf-8")
        subprocess.run(["git", "-C", other, "add", "specs"], check=True)
        subprocess.run(["git", "-C", other, "commit", "-q", "-m", "remote edit"], check=True)
        subprocess.run(["git", "-C", other, "push", "-q", "origin", "HEAD:quenching"],
                       check=True)
        self.cli("section", self.spec, "Problem", "--write", "--json",
                 stdin="## Problem\n\nThe local edit.\n")
        status, body = self.call(portal, "POST", "push")
        self.assertEqual(409, status, body)
        self.assertEqual("sp-git-stale-write", body["code"])
        self.assertEqual([int(self.spec)], body["ids"])
        self.assertIn("--drop", body["remedy"])

    def test_a_section_another_process_wrote_is_refused_and_its_text_stays(self):
        portal = self.portal()

        def problem():
            detail = self.call(portal, "GET", f"specs/{self.spec}?refresh=1")[1]
            return next(s for s in detail["sections"] if s["heading"] == "Problem")

        def save(version, body):
            return self.call(portal, "POST", "section", {"spec": self.spec, "heading": "Problem",
                                                         "body": body, "version": version})
        read = problem()["version"]
        for text in ("Mine.", "Mine again."):
            status, body = save(read, text)
            self.assertEqual(200, status, body)
            read = body["version"]
        self.cli("section", self.spec, "Problem", "--write", "--json",
                 stdin="## Problem\n\nFrom the agent.\n")
        status, body = save(read, "Mine, late.")
        self.assertEqual(409, status, body)
        # Inside the store's one-second memo its own compare-and-swap is what refuses.
        self.assertIn(body["code"], ("sp-section-changed", "sp-git-stale-write"))
        self.assertEqual("From the agent.", self.cli(
            "section", self.spec, "Problem", "--json")["body"].strip())

    def test_a_read_only_portal_refuses_the_push_and_leaves_the_local_write(self):
        portal = self.portal(read_only=True)
        status, body = self.call(portal, "POST", "push")
        self.assertEqual((403, "sp-read-only"), (status, body["code"]))
        self.assertNotEqual(None, self.call(self.portal(), "GET", "specs")[1]["pending"]["count"])

    def test_the_client_code_carries_the_push_page_and_never_innerhtml(self):
        assets = portal_mod.static_dir() / "ui"
        source = (assets / "write.js").read_text(encoding="utf-8")
        self.assertIn('"push"', source)
        self.assertNotIn("innerHTML", source)
        html = (assets / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="#/push" data-view="push"', html)


class Modules(PortalCase):
    """The Módulos tab's routes: the registry, the versions and the deploy plan, read-only."""

    def test_modules_lists_the_registry_with_the_versions_and_the_command(self):
        status, body = self.get("/api/modules")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertFalse(body["deployed"])
        self.assertIsNone(body["installedVersion"])
        self.assertTrue(body["version"])
        names = [row["name"] for row in body["modules"]]
        self.assertIn("quenching-specs", names)
        self.assertEqual(set(body["modules"][0]),
                         {"name", "short", "installed", "core", "packages", "skills"})
        self.assertTrue(body["command"].startswith("cq deploy --target "))
        self.assertTrue(body["command"].endswith("--write"))

    def test_modules_reads_the_installed_set_from_the_targets_manifest(self):
        manifest = pathlib.Path(self.tmp, ".agents", ".quenching-deploy.json")
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"version": "0.0.1", "modules": ["quenching-git"]}),
                            encoding="utf-8")
        body = self.get("/api/modules")[1]
        self.assertEqual((body["installedVersion"], body["installed"]), ("0.0.1", ["quenching-git"]))
        self.assertEqual([r["name"] for r in body["modules"] if r["installed"]], ["quenching-git"])
        self.assertIn("--modules quenching-git", body["command"])

    def test_the_plan_is_the_function_the_terminal_prints_and_writes_nothing(self):
        from quenching.deploy.cli import deploy_plan
        from quenching.specs.portal_modules import plan_id
        status, body = self.get("/api/deploy-plan")
        self.assertEqual(status, 200)
        want = deploy_plan(pathlib.Path(self.tmp))[1]
        self.assertEqual({k: v for k, v in body.items() if k not in ("planId", "versionJump")}, want)
        self.assertEqual(body["planId"], plan_id(want))
        self.assertEqual(body["versionJump"], {"from": None, "to": want["version"], "major": False})
        self.assertTrue(body["changes"] and body["written"] is False)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_plan_reads_the_chosen_modules_and_refuses_an_unknown_one(self):
        body = self.get("/api/deploy-plan?modules=quenching-specs,quenching-git")[1]
        self.assertEqual(body["modules"], ["quenching-specs", "quenching-git"])
        status, body = self.get("/api/deploy-plan?modules=quenching-nope")
        self.assertEqual((status, body["code"], body["unknown"]),
                         (400, "sp-deploy-bad-modules", ["quenching-nope"]))

    def test_an_installed_major_that_differs_is_incompatible_and_a_major_jump(self):
        from quenching.common.version import VERSION
        from quenching.specs.portal_modules import major_of, version_jump
        manifest = pathlib.Path(self.tmp, ".agents", ".quenching-deploy.json")
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"version": "0.0.1", "modules": ["quenching-specs"]}),
                            encoding="utf-8")
        self.assertIs(self.get("/api/modules")[1]["compatible"], major_of(VERSION) == 0)
        self.assertEqual(version_jump("0.0.1", VERSION)["major"], major_of(VERSION) != 0)
        self.assertEqual(version_jump("8.0.0", "8.3.1"), {"from": "8.0.0", "to": "8.3.1", "major": False})
        self.assertTrue(version_jump("7.9.0", "8.0.0")["major"])
        self.assertIsNone(major_of("dev"))
        manifest.unlink()
        self.assertIsNone(self.get("/api/modules")[1]["compatible"])

    def test_they_need_the_token_and_no_write_route_exists(self):
        for route in ("modules", "deploy-plan"):
            with self.subTest(route=route):
                self.assertEqual(self.portal.handle("GET", f"/api/{route}", HOST)[0], 401)
                status, body = self.post(route, {"write": True})
                self.assertEqual((status, body["code"]), (404, "sp-portal-not-found"))


class Deploy(PortalCase):
    """`POST /api/deploy` (D4 of epic 732): only the confirmed plan is written, one at a time."""

    def plan(self, modules="quenching-specs"):
        status, body = self.get(f"/api/deploy-plan?modules={modules}")
        self.assertEqual(status, 200)
        return body

    def test_a_stale_plan_id_is_refused_with_the_new_plan_and_writes_nothing(self):
        status, body = self.post("deploy", {"modules": ["quenching-specs"], "planId": "0" * 64})
        self.assertEqual((status, body["code"]), (409, "sp-deploy-plan-changed"))
        self.assertEqual(body["plan"]["planId"], self.plan()["planId"])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_confirmed_plan_is_written_and_then_nothing_is_left_to_change(self):
        plan = self.plan()
        status, body = self.post("deploy", {"modules": ["quenching-specs"], "planId": plan["planId"]})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"] and body["written"])
        self.assertEqual(body["planId"], plan["planId"])
        self.assertTrue(pathlib.Path(self.tmp, ".agents", ".quenching-deploy.json").is_file())
        after = self.plan()
        self.assertEqual([c for c in after["changes"] if c["change"] != "unchanged"], [])
        self.assertEqual(self.get("/api/modules")[1]["installed"], ["quenching-specs"])

    def test_a_second_deploy_while_one_runs_is_busy(self):
        from quenching.specs import portal_modules
        plan = self.plan()
        self.assertTrue(portal_modules._DEPLOY_LOCK.acquire(blocking=False))
        try:
            status, body = self.post("deploy", {"modules": ["quenching-specs"], "planId": plan["planId"]})
        finally:
            portal_modules._DEPLOY_LOCK.release()
        self.assertEqual((status, body["code"]), (409, "sp-deploy-busy"))
        self.assertEqual(os.listdir(self.tmp), [])

    def test_the_route_keeps_every_post_gate_and_validates_its_input(self):
        data = json.dumps({"modules": [], "planId": "x"}).encode()
        self.assertEqual(self.portal.handle("POST", "/api/deploy", {**HOST, **ORIGIN,
                         "Content-Type": "application/json"}, data)[0], 401)
        self.assertEqual(self.portal.handle("POST", "/api/deploy", {**AUTH,
                         "Content-Type": "application/json"}, data)[0], 403)
        for payload, code in (({"modules": ["quenching-specs"]}, "sp-deploy-bad-plan"),
                              ({"modules": "x", "planId": "x"}, "sp-deploy-bad-modules"),
                              ({"modules": ["quenching-nope"], "planId": "x"}, "sp-deploy-bad-modules")):
            with self.subTest(payload=payload):
                status, body = self.post("deploy", payload)
                self.assertEqual((status, body["code"]), (400, code))
        self.assertEqual(os.listdir(self.tmp), [])

    def test_a_read_only_portal_refuses_the_deploy(self):
        portal = portal_mod.Portal(self.tmp, TOKEN, True, "127.0.0.1", PORT)
        status, _, body = portal.handle("POST", "/api/deploy", JSON,
                                        json.dumps({"planId": "x"}).encode())
        self.assertEqual((status, json.loads(body)["code"]), (403, "sp-read-only"))
        self.assertEqual(os.listdir(self.tmp), [])


class SettingsWrite(PortalCase):
    """`POST /api/settings` (D4 of epic 732): `cq config set|unset` on project/local, confirmed."""

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.project = pathlib.Path(self.tmp, ".agents", "quenching.json")
        self.local = pathlib.Path(self.tmp, ".agents", "quenching.local.json")

    def set(self, **data):
        return self.post("settings", {"key": "shared.ci.enforce", "layer": "project",
                                      "value": "off", **data})

    def test_a_root_that_is_gone_is_refused_and_nothing_lands_above_it(self):
        above = pathlib.Path(self.tmp, "above")
        root = above / "gone"
        root.mkdir(parents=True)
        portal = portal_mod.Portal(str(root), TOKEN, False, "127.0.0.1", PORT)
        root.rmdir()
        data = {"key": "shared.ci.enforce", "layer": "project", "value": "off", "confirm": True}
        for method, headers, body in (("POST", JSON, json.dumps(data).encode()), ("GET", AUTH, b"")):
            with self.subTest(method=method):
                status, _, out = portal.handle(method, "/api/settings", headers, body)
                self.assertEqual((status, json.loads(out).get("code")),
                                 (410, "sp-portal-root-missing"))
                self.assertIn(str(root), json.loads(out)["message"])
        self.assertEqual(list(above.iterdir()), [])
        self.assertFalse(self.project.exists())

    CONFIRMED = {"key": "shared.ci.enforce", "layer": "project", "value": "off", "confirm": True}

    def settings_of(self, portal, method):
        body = json.dumps(self.CONFIRMED).encode() if method == "POST" else b""
        status, _, out = portal.handle(method, "/api/settings", JSON if method == "POST" else AUTH,
                                       body)
        return status, json.loads(out)

    def test_a_root_recreated_empty_is_refused_until_the_project_is_back(self):
        config = pathlib.Path(".agents", "quenching.json")
        for kind in ("git", "git and config", "config only", "subfolder"):
            with self.subTest(kind=kind):
                above = pathlib.Path(tempfile.mkdtemp(dir=self.tmp))
                repo = above / "repo"
                root = repo / "sub" if kind == "subfolder" else repo
                root.mkdir(parents=True)
                if kind != "config only":
                    subprocess.run(["git", "init", "-q", str(repo)], check=True)
                if "config" in kind:
                    (repo / ".agents").mkdir()
                    (repo / config).write_text("{}\n", encoding="utf-8")
                portal = portal_mod.Portal(str(root), TOKEN, False, "127.0.0.1", PORT)
                self.assertEqual(self.settings_of(portal, "GET")[0], 200)
                repo.rename(above / "away")
                root.mkdir(parents=True)
                for method in ("POST", "GET"):
                    status, body = self.settings_of(portal, method)
                    self.assertEqual((status, body.get("code")), (410, "sp-portal-root-missing"))
                self.assertEqual([p for p in above.rglob("quenching.json")
                                  if "away" not in p.parts], [])
                self.assertEqual(list(root.iterdir()), [])
                __import__("shutil").rmtree(repo)
                (above / "away").rename(repo)
                self.assertEqual(self.settings_of(portal, "GET")[0], 200)

    def test_a_root_without_git_is_still_served(self):
        with tempfile.TemporaryDirectory() as tmp:
            bare, configured = pathlib.Path(tmp, "a", "bare"), pathlib.Path(tmp, "b", "configured")
            bare.mkdir(parents=True)
            (configured / ".agents").mkdir(parents=True)
            file = configured / ".agents" / "quenching.json"
            file.write_text("{}\n", encoding="utf-8")
            for root in (bare, configured):
                with self.subTest(root=root.name):
                    portal = portal_mod.Portal(str(root), TOKEN, False, "127.0.0.1", PORT)
                    for method in ("GET", "POST", "GET"):
                        status, body = self.settings_of(portal, method)
                        self.assertEqual(status, 200, body)
            self.assertEqual(json.loads(file.read_text())["shared"]["ci"]["enforce"], "off")

    def test_without_confirm_it_is_a_preview_and_writes_nothing(self):
        status, body = self.set()
        self.assertEqual(status, 200, body)
        self.assertTrue(body["dryRun"] and body["changed"])
        self.assertEqual((body["previous"], body["value"]), (None, "off"))
        self.assertFalse(self.project.exists())

    def test_confirm_writes_the_layer_and_the_read_returns_it(self):
        status, body = self.set(confirm=True)
        self.assertEqual(status, 200, body)
        self.assertNotIn("dryRun", body)
        self.assertEqual(json.loads(self.project.read_text())["shared"]["ci"]["enforce"], "off")
        row = self.get("/api/settings?key=shared.ci.enforce")[1]["values"]["shared.ci.enforce"]
        self.assertEqual((row["value"], row["source"]), ("off", "repository"))
        status, body = self.post("settings", {"key": "shared.ci.enforce", "layer": "project",
                                              "action": "unset", "confirm": True})
        self.assertEqual((status, body["changed"]), (200, True))
        self.assertNotIn("enforce", self.project.read_text())

    def test_the_local_layer_takes_a_machine_key_and_refuses_a_project_key(self):
        status, body = self.post("settings", {"key": "shared.cache.costStyle", "layer": "local",
                                              "value": "times", "confirm": True})
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(self.local.read_text())["shared"]["cache"]["costStyle"], "times")
        status, body = self.set(layer="local", confirm=True)
        self.assertEqual((status, body["code"]), (400, "cq-config-scope-project"))

    def test_bad_requests_are_refused_and_touch_no_file(self):
        cases = [({"layer": "user"}, "sp-settings-bad-layer"),
                 ({"value": "nope"}, "cq-config-value-invalid"),
                 ({"key": "no.such.key"}, "cq-config-key-unknown"),
                 ({"key": ""}, "sp-settings-bad-input"),
                 ({"action": "drop"}, "sp-settings-bad-input")]
        for extra, code in cases:
            status, body = self.set(confirm=True, **extra)
            self.assertEqual((status, body["code"]), (400, code), extra)
        self.assertFalse(self.project.exists())

    def test_an_unreadable_layer_file_is_a_conflict_and_stays_as_it_was(self):
        self.project.parent.mkdir(parents=True)
        self.project.write_text("[1]")
        status, body = self.set(confirm=True)
        self.assertEqual((status, body["code"]), (409, "cq-config-unparseable"))
        self.assertEqual(self.project.read_text(), "[1]")

    def test_a_read_only_portal_refuses_it(self):
        portal = portal_mod.Portal(self.tmp, TOKEN, True, "127.0.0.1", PORT)
        status, _, body = portal.handle("POST", "/api/settings", JSON, json.dumps(
            {"key": "shared.ci.enforce", "layer": "project", "value": "off", "confirm": True}).encode())
        self.assertEqual((status, json.loads(body)["code"]), (403, "sp-read-only"))
        self.assertFalse(self.project.exists())


class Docs(PortalCase):
    """The Docs tab's route: links and the skill catalog read from the target's disk, read-only."""

    def put(self, rel, text):
        path = pathlib.Path(self.tmp, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_the_links_say_which_paths_exist_and_the_site_comes_from_zensical(self):
        self.put("quenching/README.md", "# manual\n")
        self.put("zensical.toml", '[project]\n  site_url = "http://127.0.0.1:8000/"\n')
        status, body = self.get("/api/docs")
        self.assertEqual(status, 200)
        exists = {row["id"]: row["exists"] for row in body["links"]}
        self.assertEqual(exists, {"manual": True, "index": False, "configuration": False})
        self.assertEqual(body["site"], "http://127.0.0.1:8000/")
        self.assertEqual(body["commands"], [])

    def test_an_installed_target_resolves_the_deployed_standard_and_falls_back_to_the_published_manual(self):
        installed = ".agents/quenching/references/specs-align/plugin-configuration.md"
        self.put(installed, "# configuration\n")
        links = {row["id"]: row for row in self.get("/api/docs")[1]["links"]}
        self.assertEqual((links["configuration"]["exists"], links["configuration"]["path"]), (True, installed))
        self.assertNotIn("url", links["configuration"])
        self.assertFalse(links["manual"]["exists"])
        self.assertTrue(links["manual"]["url"].startswith("https://"))
        self.assertFalse(links["index"]["exists"])
        self.assertNotIn("url", links["index"])

    def test_a_target_with_none_of_the_files_links_the_published_standard(self):
        link = {row["id"]: row for row in self.get("/api/docs")[1]["links"]}["configuration"]
        self.assertEqual(link["path"], "docs/standards/workflows/plugin-configuration.md")
        self.assertFalse(link["exists"])
        self.assertTrue(link["url"].startswith("https://"))

    def test_no_site_url_is_none_and_a_non_http_one_is_ignored(self):
        self.assertIsNone(self.get("/api/docs")[1]["site"])
        self.put("zensical.toml", 'site_url = "javascript:alert(1)"\n')
        self.assertIsNone(self.get("/api/docs")[1]["site"])

    def test_the_catalog_comes_from_the_installed_skill_descriptions(self):
        self.put(".claude/skills/quenching-git/SKILL.md",
                 '---\nname: quenching-git\ndescription: "Run one git flow: branch, commit. branch: x."\n---\nbody\n')
        self.put(".agents/skills/quenching-git/SKILL.md",
                 '---\nname: quenching-git\ndescription: "duplicate"\n---\n')
        self.put(".agents/skills/release/SKILL.md", "---\nname: release\ndescription: Publish it\n---\n")
        self.put(".agents/skills/broken/SKILL.md", "no frontmatter\n")
        commands = self.get("/api/docs")[1]["commands"]
        self.assertEqual([c["name"] for c in commands], ["quenching-git", "release"])
        self.assertEqual(commands[0]["flows"], ["branch", "commit"])
        self.assertEqual(commands[1]["flows"], [])
        self.assertEqual(commands[1]["description"], "Publish it")

    def test_it_needs_the_token_and_no_write_route_exists(self):
        self.assertEqual(self.portal.handle("GET", "/api/docs", HOST)[0], 401)
        status, body = self.post("docs", {"write": True})
        self.assertEqual((status, body["code"]), (404, "sp-portal-not-found"))


class Settings(PortalCase):
    """The configuration tab's route: the same carrier as `cq config schema --values`, read-only."""

    def test_the_route_serves_the_schema_with_each_value_layer_and_file(self):
        status, body = self.get("/api/settings")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["categories"] and body["keys"])
        key = body["keys"][0]["key"]
        self.assertEqual(set(body["values"][key]), {"value", "source", "path"})
        self.assertEqual(set(body["layerPaths"]), {"project", "local"})
        self.assertIn("pt-BR", body["keys"][0]["copy"])

    def test_it_is_the_function_the_terminal_prints(self):
        from quenching.config import schema_payload
        want, _ = schema_payload(self.tmp, None, None, values=True)
        self.assertEqual(self.get("/api/settings")[1], want)

    def test_the_filters_narrow_and_an_unknown_category_is_refused(self):
        status, body = self.get("/api/settings?category=autonomy&key=shared.autonomy")
        self.assertEqual(status, 200)
        self.assertTrue(body["keys"])
        self.assertTrue(all(k["key"].startswith("shared.autonomy") for k in body["keys"]))
        self.assertEqual([c["id"] for c in body["categories"]], ["autonomy"])
        status, body = self.get("/api/settings?category=zz")
        self.assertEqual((status, body["code"]), (404, "cq-config-category-unknown"))

    def test_the_read_and_the_write_need_the_token(self):
        self.assertEqual(self.portal.handle("GET", "/api/settings", HOST)[0], 401)
        status, _, _ = self.portal.handle("POST", "/api/settings", {**HOST, "Origin": JSON["Origin"],
                                                                    "Content-Type": "application/json"}, b"{}")
        self.assertEqual(status, 401)


class ReadOnly(PortalCase):
    read_only = True

    def test_every_write_route_is_refused_server_side_and_nothing_is_written(self):
        before = dict(self.backend.docs)
        for route, data in (("capture", {"title": "x", "problem": "y"}),
                            ("section", {"spec": 1, "heading": "Problem", "body": "z"}),
                            ("approve", {"spec": 1}), ("reorder", {"order": [1, 2]}),
                            ("discovery", {"spec": 1, "text": "d"})):
            with self.subTest(route=route):
                status, body = self.post(route, data)
                self.assertEqual((status, body["code"]), (403, "sp-read-only"))
        self.assertEqual(self.backend.docs, before)
        self.assertEqual(self.get("/api/specs")[0], 200)
        self.assertFalse(self.get("/api/config")[1]["writable"])


class ReadOnlyBackend(PortalCase):
    def test_a_read_only_backend_disables_writes_without_the_flag(self):
        with mock.patch.object(SpecBackend, "read_only", True):
            status, body = self.post("reorder", {"order": [1, 2]})
        self.assertEqual((status, body["code"]), (403, "sp-read-only"))


class LiveServer(PortalCase):
    def test_a_real_socket_serves_the_page_and_rejects_a_forged_host(self):
        server = portal_mod.make_server(self.tmp, token=TOKEN)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        self.assertEqual(server.server_address[0], "127.0.0.1")
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/specs",
                                     headers={TOKEN_HEADER: TOKEN})
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(json.loads(resp.read())["count"], 3)
        forged = urllib.request.Request(f"http://127.0.0.1:{port}/api/specs",
                                        headers={TOKEN_HEADER: TOKEN, "Host": "evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(forged)
        self.assertEqual(ctx.exception.code, 403)


class StdoutIsolation(unittest.TestCase):
    def test_two_portals_never_capture_each_others_verb_output(self):
        import time
        roots = ["/repo/a", "/repo/b"]
        portals = [portal_mod.Portal(r, TOKEN, False, "127.0.0.1", PORT) for r in roots]

        def verb(args, root, emitter):
            time.sleep(0.01)
            print(json.dumps({"ok": True, "root": root}))
            return 0

        results, errors = [], []

        def run(portal, root):
            for _ in range(10):
                try:
                    results.append((root, portal._verb(verb, {})))
                except Exception as e:  # noqa: BLE001
                    errors.append(e)

        threads = [threading.Thread(target=run, args=(p, r)) for p, r in zip(portals, roots)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 20)
        for root, payload in results:
            self.assertEqual(payload.get("root"), root)


TOKEN_HEADER = portal_mod.TOKEN_HEADER

if __name__ == "__main__":
    unittest.main()


class SignedMemory(MemoryBackend):
    """A memory store that reports an index signature, as the git backend does, and counts reads."""
    def __init__(self):
        super().__init__()
        self.listings = 0
        self.batches = 0
        self.singles = 0

    def index_signature(self):
        return (len(self.docs), sum(len(t) for _, t in self.docs.values()))

    def list_specs(self, phase=None, lean=False):
        self.listings += 1
        return super().list_specs(phase, lean)

    def read_spec(self, spec_id):
        self.singles += 1
        return super().read_spec(spec_id)

    def read_specs(self, spec_ids):
        self.batches += 1
        out = {}
        for spec_id in spec_ids:
            doc = self.docs.get(int(spec_id))
            out[str(spec_id)] = None if doc is None else \
                __import__("quenching.specs.parse", fromlist=["derive_info"]).derive_info(
                    self._descriptor(int(spec_id)), doc[1])
        return out


class IndexBench(unittest.TestCase):
    """The persistent index: one batched read, reused while the refs' signature holds."""
    N = 1300

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-portal-")
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.backend = SignedMemory()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for i in range(self.N):
            self.backend.create_spec("plans", READY.format(title=f"Spec {i}"))
        self.portal = portal_mod.Portal(self.tmp, TOKEN, False, "127.0.0.1", PORT)

    def get(self):
        status, _, body = self.portal.handle("GET", "/api/specs", AUTH)
        return status, json.loads(body)

    def warm(self):
        """Read once, lapse the TTL while the refs hold, and return the listings count before the warm read."""
        self.get()
        self.portal._cache["at"] -= portal_mod.TTL_SECONDS + 1
        return self.backend.listings

    def test_index_cold_is_batched(self):
        status, body = self.get()
        self.assertEqual((status, body["count"]), (200, self.N))
        self.assertEqual((self.backend.batches, self.backend.singles), (1, 0))

    @unittest.skipUnless(os.environ.get("QUENCHING_BENCH") == "1",
                         "wall-clock bound: opt in with QUENCHING_BENCH=1 (it is noise on shared runners)")
    def test_index_cold_is_under_two_seconds(self):
        import time
        start = time.monotonic()
        self.get()
        self.assertLess(time.monotonic() - start, 2.0)

    def test_index_warm_list_skips_the_store(self):
        listings = self.warm()
        status, body = self.get()
        self.assertEqual((status, body["count"]), (200, self.N))
        self.assertEqual(self.backend.listings, listings)

    @unittest.skipUnless(os.environ.get("QUENCHING_BENCH") == "1",
                         "wall-clock bound: opt in with QUENCHING_BENCH=1 (it is noise on shared runners)")
    def test_index_warm_list_is_under_100ms(self):
        import time
        self.warm()
        start = time.monotonic()
        self.get()
        self.assertLess(time.monotonic() - start, 0.1)

    def test_index_rebuilds_when_the_signature_moves(self):
        self.get()
        self.portal._cache["at"] -= portal_mod.TTL_SECONDS + 1
        self.backend.create_spec("plans", READY.format(title="New"))
        self.assertEqual(self.get()[1]["count"], self.N + 1)
