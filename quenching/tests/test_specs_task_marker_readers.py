"""Every reader that counts `## Tasks` over a line the grammar does not read (spec 2563).

Spec 2560 made `next --spec`, `promote`, `validate` and `status --spec` refuse the line. The other
readers still counted only what they read, so an epic was finished with a member never launched."""
import argparse
import contextlib
import importlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.common.config import find_repo_root
from quenching.git import pull
from quenching.portal import panel as pm
from quenching.portal.panels import tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import cards, store_loan
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.output import Emitter
from test_specs_promote_gate import _document

MODULES = {name: importlib.import_module(f"quenching.specs.commands.{name}")
           for name in ("delegate", "epic", "estimate", "forecast", "granular", "next", "plan",
                        "read")}
BAD = "* [ ] 1.2 b"
HALF = f"- [x] 1.1 a\n{BAD}\n"
DONE = "- [x] 1.1 a\n"
NODE = shutil.which("node")
SCREENS = pathlib.Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell" / "screens"


class _Readers(unittest.TestCase):
    """The verbs over a memory store and an empty directory: no store, network or session."""

    modules = MODULES

    def setUp(self):
        self.backend = MemoryBackend()
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = root.name
        for module in self.modules.values():
            p = patch.object(module, "open_backend", return_value=(self.backend, {}))
            p.start()
            self.addCleanup(p.stop)

    def spec(self, tasks, phase="plans", fm="approved: {date: 2026-08-15, by: human}\n"):
        text = _document(tasks).replace("---\n", "---\n" + fm, 1)
        self.backend.create_spec(phase, text)
        return max(self.backend.docs)

    def call(self, verb, as_json=True, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = verb(argparse.Namespace(json=as_json, **kw), self.root, Emitter())
        return code, json.loads(buf.getvalue()) if as_json else buf.getvalue()


class TheEpic(_Readers):
    def setUp(self):
        super().setUp()
        self.done = self.spec(DONE, "archive", "outcome: done\n")
        self.open = self.spec("- [ ] 1.1 a\n")

    def epic(self, last, phase="plans", fm=""):
        return self.spec(f"- [ ] S1 One — spec: #{self.done}\n{last}\n", phase, fm)

    def next(self, epic, **kw):
        return self.call(MODULES["next"].cmd_next, spec=None, front=False, epic=epic, **kw)

    def status(self, epic, **kw):
        return self.call(MODULES["read"].cmd_status, spec=None, epic=epic, **kw)

    def test_a_malformed_member_line_never_finishes_the_epic(self):
        line = f"* [ ] S2 Two — spec: #{self.open}"
        epic = self.epic(line)
        code, obj = self.next(epic)
        self.assertEqual((code, obj["finished"], obj["remaining"]), (0, False, 1))
        self.assertEqual(obj["malformedTasks"][0]["text"], line)
        code, obj = self.status(epic)
        self.assertEqual((obj["progress"]["done"], obj["progress"]["total"]), (1, 2))
        self.assertEqual(obj["malformedTasks"][0]["text"], line)
        _, obj = self.call(MODULES["read"].cmd_status, spec=epic)
        self.assertEqual(obj["composition"]["progress"]["total"], 2)
        for text in (self.next(epic, as_json=False)[1], self.status(epic, as_json=False)[1],
                     self.call(MODULES["read"].cmd_status, as_json=False, spec=epic)[1]):
            self.assertIn(line, text)
            self.assertNotIn("every item is done", text)

    def test_an_epic_with_only_malformed_lines_is_not_done(self):
        epic = self.spec(f"* [ ] S1 One — spec: #{self.open}\n")
        self.assertFalse(self.next(epic)[1]["finished"])
        self.assertNotIn("every item is done", self.next(epic, as_json=False)[1])

    def test_the_other_ready_members_are_still_offered(self):
        epic = self.epic(f"- [ ] S2 Two — spec: #{self.open}\n* [ ] S3 Three — spec: #9")
        self.assertEqual([r["label"] for r in self.next(epic)[1]["ready"]], ["S2"])

    def test_a_member_next_refuses_is_held_and_not_offered(self):
        epic = self.epic(f"- [ ] S2 Two — spec: #{self.spec(HALF)}")
        obj = self.next(epic)[1]
        self.assertEqual((obj["ready"], obj["finished"]), ([], False))
        held = self.status(epic)[1]["blocked"][0]
        self.assertEqual((held["label"], held["status"]), ("S2", "blocked"))
        self.assertIn(BAD, held["reasons"][0])

    def test_an_archived_document_does_not_hold_the_epic(self):
        old = self.spec(HALF, "archive", "outcome: done\n")
        self.assertTrue(self.next(self.epic(f"- [ ] S2 Two — spec: #{old}"))[1]["finished"])
        archived = self.epic("* [ ] S2 Two — spec: #9", "archive", "outcome: done\n")
        self.assertTrue(self.next(archived)[1]["finished"])

    def test_a_clean_epic_gains_no_field(self):
        epic = self.epic(f"- [ ] S2 Two — spec: #{self.done}")
        for obj in (self.next(epic)[1], self.status(epic)[1]):
            self.assertNotIn("malformedTasks", obj)
        self.assertTrue(self.next(epic)[1]["finished"])

    def test_link_add_refuses_instead_of_giving_the_label_twice(self):
        epic = self.epic("* [ ] S2 Two — spec: #9")
        code, obj = self.call(MODULES["epic"].cmd_epic, link_cmd="add", epic=epic, spec=self.open,
                              after=None, group=None, label=None)
        self.assertEqual((code, obj["code"]), (2, "sp-task-malformed"))

    def test_link_add_of_a_member_already_linked_still_succeeds(self):
        epic = self.epic("* [ ] S2 Two — spec: #9")
        before = self.backend.read_spec(epic)[0]["text"]
        code, obj = self.call(MODULES["epic"].cmd_epic, link_cmd="add", epic=epic, spec=self.done,
                              after=None, group=None, label=None)
        self.assertEqual((code, obj.get("label"), obj.get("changed")), (0, "S1", False))
        self.assertEqual(self.backend.read_spec(epic)[0]["text"], before)


class TheOtherVerbs(_Readers):
    def front(self, **kw):
        return self.call(MODULES["next"].cmd_next, spec=None, front=True, epic=None, **kw)

    def test_the_front_names_the_code_and_never_calls_the_spec_complete(self):
        sid = self.spec(HALF)
        row = next(c for c in self.front()[1]["candidates"] if c["id"] == sid)
        self.assertEqual(row["state"], "sp-task-malformed")
        self.assertEqual((row["tasks"]["checked"], row["tasks"]["total"]), (1, 2))
        self.assertLess(row["progress"], 1)
        self.assertEqual(row["malformedTasks"][0]["text"], BAD)
        self.assertIn("sp-task-malformed", row["reason"])
        for table in (False, True):
            text = self.front(as_json=False, table=table)[1]
            self.assertIn("sp-task-malformed", text)
            self.assertNotIn("sp-spec-complete", text)

    def test_a_clean_spec_keeps_its_state_and_gains_no_field(self):
        self.spec(DONE)
        row = self.front()[1]["candidates"][0]
        self.assertEqual(row["state"], "sp-spec-complete")
        self.assertNotIn("malformedTasks", row)
        self.assertNotIn("malformed", self.front(as_json=False)[1])

    def test_list_counts_the_line_of_an_open_spec_only(self):
        self.spec(HALF)
        self.spec(HALF, "archive", "outcome: done\n")
        args = dict(phase="all", full=True)
        rows = self.call(MODULES["read"].cmd_list, **args)[1]["specs"]
        got = {r["phase"]: (r["tasks"]["total"], "malformedTasks" in r) for r in rows}
        self.assertEqual(got, {"plans": (2, True), "archive": (1, False)})
        self.assertIn("1 malformed", self.call(MODULES["read"].cmd_list, as_json=False, **args)[1])

    def test_show_maps_the_line(self):
        sid = self.spec(HALF)
        kw = dict(spec=sid, task=None, full=False)
        self.assertEqual(self.call(MODULES["granular"].cmd_show, **kw)[1]["malformedTasks"][0]["text"], BAD)
        self.assertIn(BAD, self.call(MODULES["granular"].cmd_show, as_json=False, **kw)[1])

    def test_the_milestone_rows_count_the_line(self):
        self.spec(HALF, fm="milestone: r1\n")
        cfg = {"milestones": [{"id": "r1"}], "teams": [], "areas": []}
        with patch.object(MODULES["plan"], "spec_plan", return_value={"milestone": "r1", "milestoneDue": None}), \
                patch.object(MODULES["plan"], "spec_scope", return_value={"team": None}):
            rows, _ = MODULES["plan"]._committed(self.root, "milestone", "r1", cfg, Emitter(), True)
        self.assertEqual((rows[0]["tasks"]["total"], rows[0]["malformedTasks"][0]["text"]), (2, BAD))

    def test_the_estimate_is_not_complete_over_the_line(self):
        info = self.backend.read_spec(self.spec(HALF))[0]
        est = MODULES["estimate"].estimate_build(info, self.root)
        self.assertFalse(est["complete"])
        self.assertEqual(est["malformedTasks"][0]["text"], BAD)

    def test_the_epic_forecast_counts_the_unread_member(self):
        member = self.spec("- [ ] 1.1 a\n")
        epic = self.spec(f"- [ ] S1 One — spec: #{member}\n* [ ] S2 Two — spec: #9\n")
        kw = dict(epic=epic, items=None, milestone=None, until=None, dues=False,
                  due=None, trials=None, seed=1, team=None, area=None)
        code, obj = self.call(MODULES["forecast"].cmd_forecast, **kw)
        self.assertEqual((code, obj["target"]["items"]), (0, 2), obj)
        self.assertIn("* [ ] S2 Two", obj["target"]["malformedTasks"][0]["text"])
        self.assertIn("* [ ] S2 Two", self.call(MODULES["forecast"].cmd_forecast, as_json=False, **kw)[1])


class ThePortal(_Readers):
    """The project portal reads the store only through the verbs it borrows (`store_loan.verb`,
    spec 2695): the rows, the detail and the epic it reads carry the line."""

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.store_root = find_repo_root(os.path.realpath(self.root))
        backends_mod._BACKEND_CACHE[self.store_root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.pop, self.store_root, None)

    def get(self, *argv):
        code, body = store_loan.verb(self.store_root, list(argv))
        self.assertEqual(code, 0, body)
        return body

    def row(self, sid):
        return next(r for r in self.get("list", "--full")["specs"] if r["id"] == sid)

    def test_the_board_row_and_the_detail_show_the_line(self):
        sid = self.spec(HALF)
        row = self.row(sid)
        self.assertEqual((row["tasks"]["checked"], row["tasks"]["total"]), (1, 2))
        self.assertEqual(row["malformedTasks"][0]["text"], BAD)
        self.assertEqual(self.get("status", str(sid))["promote"]["malformedTasks"][0]["text"], BAD)

    def test_the_epic_shows_the_line_even_when_no_member_was_read(self):
        done = self.spec(DONE, "archive", "outcome: done\n")
        line = "* [ ] S2 Two — spec: #9"
        epic = self.spec(f"- [ ] S1 One — spec: #{done}\n{line}\n", fm="title: Decidir com o humano\n")
        got = self.get("status", str(epic))["composition"]
        self.assertEqual((got["progress"]["done"], got["progress"]["total"]), (1, 2))
        self.assertEqual(got["malformedTasks"][0]["text"], line)
        alone = self.get("status", str(self.spec(f"{line}\n", fm="title: Decidir com o humano\n")))
        self.assertIsNone(alone.get("composition"))
        self.assertEqual(alone["promote"]["malformedTasks"][0]["text"], line)

    def test_a_leaf_line_that_only_mentions_spec_is_no_epic(self):
        for line in ("* [ ] 1.2 ajustar spec: x", "* [ ] 1.2 ajustar - spec: #9"):
            with self.subTest(line):
                leaf = self.spec(f"{DONE}{line}\n", fm="title: Decidir com o humano\n")
                self.assertIsNone(self.row(leaf)["workItemType"])
                self.assertEqual(self.row(leaf)["malformedTasks"][0]["text"], line)

    def test_a_clean_or_archived_spec_gains_no_field(self):
        clean = self.spec(DONE)
        self.assertNotIn("malformedTasks", self.row(clean))
        self.assertEqual(self.get("status", str(clean))["promote"]["malformedTasks"], [])

class TheProjectPortal(ThePortal):
    """The Tarefas panel shows the line as the old portal did (spec 2563): the card stands in the
    `blocked` column, Decidir gives the line as the reason, the detail and the epic list it."""

    def setUp(self):
        super().setUp()
        self.panel = tarefas.Tarefas(loan=store_loan)
        self.ctx = pm.PortalContext(self.store_root, "p")

    def card(self, sid):
        board = self.panel.board(self.ctx, {})
        return next(c for col in board["columns"] for c in col["cards"] if c["id"] == str(sid))

    def test_the_board_the_detail_and_the_human_queue_show_the_line(self):
        sid = self.spec(HALF)
        card = self.card(sid)
        self.assertEqual((card["stage"], card["blocked"], card["malformed"][0]["text"]), ("blocked", True, BAD))
        self.assertEqual(self.panel.spec(self.ctx, {"id": str(sid)})["malformedTasks"][0]["text"], BAD)
        (item,) = self.panel.decide(self.ctx, {})["items"]
        self.assertEqual((item["spec"], item["kind"]), (str(sid), "decision"))
        self.assertIn(BAD, item["reason"])

    def test_the_epic_shows_the_line_even_when_no_member_was_read(self):
        done = self.spec(DONE, "archive", "outcome: done\n")
        line = "* [ ] S2 Two — spec: #9"
        epic = self.panel.epic(self.ctx, {"id": str(self.spec(f"- [ ] S1 One — spec: #{done}\n{line}\n"))})
        self.assertEqual((epic["progress"]["done"], epic["progress"]["total"]), (1, 2))
        self.assertEqual(epic["malformedTasks"][0]["text"], line)
        with self.assertRaises(pm.Refused) as refused:
            self.panel.epic(self.ctx, {"id": str(self.spec(f"{line}\n"))})
        self.assertEqual((refused.exception.status, refused.exception.extra["malformedTasks"][0]["text"]),
                         (422, line))
        self.assertIn(line, refused.exception.message)

    def test_a_leaf_line_that_only_mentions_spec_is_no_epic(self):
        for line in ("* [ ] 1.2 ajustar spec: x", "* [ ] 1.2 ajustar - spec: #9"):
            with self.subTest(line):
                leaf = str(self.spec(f"{DONE}{line}\n"))
                self.assertNotIn(leaf, [e["id"] for e in self.panel.epics(self.ctx, {})["epics"]])
                self.assertEqual(self.panel.spec(self.ctx, {"id": leaf})["malformedTasks"][0]["text"], line)

    def test_a_clean_or_archived_spec_gains_no_field(self):
        clean, old = self.spec(DONE), self.spec(HALF, "archive", "outcome: done\n")
        for sid in (clean, old):
            self.assertNotIn("malformedTasks", self.panel.spec(self.ctx, {"id": str(sid)}))
        self.assertEqual(self.card(clean)["malformed"], [])
        self.assertEqual(self.panel.decide(self.ctx, {})["items"], [])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_page_draws_each_line_and_nothing_without_one(self):
        js = (SCREENS / "tarefas" / "detail.js").read_text(encoding="utf-8")
        fn = re.search(r"export function Malformed\(\{ lines \}\) \{.*?\n\}\n", js, re.S).group(0)
        script = ("const html=(s,...v)=>s.reduce((a,p,i)=>a+p+(i<v.length?[v[i]].flat().join(''):''),'');"
                  + fn.replace("export ", "") + "console.log(JSON.stringify(["
                  "Malformed({lines:undefined}),Malformed({lines:[]}),Malformed({lines:[{line:7,text:'* [ ] x'}]})]));")
        out = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True,
                                        check=True, timeout=30).stdout)
        self.assertEqual(out[:2], [None, None])
        self.assertIn("linha 7: * [ ] x", out[2])
        self.assertIn("<${Malformed} lines=${s.malformedTasks} />", js)
        self.assertIn("<${Malformed} lines=${e.malformedTasks} />", js)
        self.assertIn("card.malformed", (SCREENS / "tarefas.js").read_text(encoding="utf-8"))

class WhatLeavesTheMachine(_Readers):
    def body(self, sid):
        with patch.object(pull, "open_backend", return_value=(self.backend, None)):
            return pull._spec_body(str(sid))

    def test_the_pull_request_body_never_claims_all_done(self):
        body = self.body(self.spec(HALF))
        self.assertIn("1/2 tasks checked", body)
        self.assertIn(BAD, body)
        self.assertIn("0/1 tasks checked", self.body(self.spec(f"{BAD}\n")))
        self.assertTrue(self.body(self.spec(DONE)).endswith("1/1 tasks checked."))

    def test_the_pull_request_body_of_an_archived_spec_keeps_its_count(self):
        body = self.body(self.spec("- [x] 1.1 a\n* [x] 1.2 b\n", "archive", "outcome: done\n"))
        self.assertTrue(body.endswith("1/1 tasks checked."), body)

    def test_the_card_counts_the_line(self):
        def card(tasks):
            info = self.backend.read_spec(self.spec(tasks))[0]
            return cards.render_card_body(cards.card_state(info), None, "x")
        self.assertIn("Tasks 1/2 (1 malformed, sp-task-malformed)", card(HALF))
        self.assertIn("Tasks 1/1 · phase", card(DONE))

    def test_delegate_refuses_before_any_request(self):
        module = MODULES["delegate"]
        sid = self.spec(HALF, fm="approved: {by: human}\nbranch: {base: main, work: plan/1-x}\n")
        with patch.object(module, "_gh_agent_task") as gh, patch.object(module, "_git") as git:
            code, obj = self.call(module.cmd_delegate, spec=sid, send=True)
        self.assertEqual((code, obj["code"]), (2, "sp-task-malformed"))
        gh.assert_not_called()
        git.assert_not_called()


if __name__ == "__main__":
    unittest.main()
