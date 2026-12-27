"""The rules of a finding (`quenching.specs.findings`): its fields, its transitions, every refusal,
what counts as the same one, its age and how its texts are shown. Pure: no store, no git."""

import json
import pathlib
import re
import unittest
from datetime import datetime, timedelta, timezone

import _paths  # noqa: F401
from quenching.specs import elements
from quenching.specs import findings as model
from quenching.specs.backends.base import BackendRefusal

ID = "20261226-3f9a1c2b"
AT = "2026-12-26T18:00:00Z"
START = datetime(2026, 12, 26, 18, tzinfo=timezone.utc)
SEEN, FIX = "9817bd515", "a" * 40
PHASES = {3103: "plans", 3140: "plans", 3150: "plans", 9: "archive"}
SKILLS = pathlib.Path(__file__).resolve().parents[1] / "skills"
BASE = {"title": "The guard refuses a quoted path", "severity": "high", "stage": "review",
        "effect": "A commit of a file with a space is denied", "spec": "3103", "commit": SEEN,
        "recommendation": "Split the command with the shell rules"}
ASKS = {"text": "Accept the stricter rule?", "options": ["Fix the split", "Keep it"],
        "recommended": 1}


def made(status=None, **given):
    item = {"id": ID, **model.new({**BASE, **given}, at=AT, by="ana", agent=True)}
    if status:
        item["status"] = {"at": AT, "by": "ana", "agent": True, **status}
    return item


STATUS = {"open": {"state": "open"}, "waiting": {"state": "waiting", "question": ASKS},
          "repair": {"state": "repair", "ref": 3140}, "spec": {"state": "spec", "ref": 3140},
          "resolved": {"state": "resolved", "outcome": "fixed"},
          "dismissed": {"state": "dismissed", "reason": "seen twice"}}
FROM = {"open": None, "waiting": f"waiting@{AT}", "repair": "repair:3140", "spec": "spec:3140",
        "resolved": None, "dismissed": None}
VALUE = {"waiting": ASKS, "repair": "3150", "spec": "3150", "resolved": "it was fixed",
         "dismissed": "it is by design", "open": "it came back", "severity": "low"}


class Case(unittest.TestCase):
    def refused(self, code, call, /, *args, **kw):
        with self.assertRaises(BackendRefusal) as caught:
            call(*args, **kw)
        err = caught.exception.err
        self.assertEqual((code, 2), (err["code"], err["exit"]), err)
        self.assertIn("nothing was written", err["message"])
        return err

    def move(self, item, move, value=None, *, closed=None, phases=PHASES, delivered=None,
             agent=True, **kw):
        ask = model.asked(move, VALUE[move] if value is None else value, at="2026-12-27T00:00:00Z",
                          by="bo", agent=agent, **{"why": "because", **kw}
                          if move == "severity" else kw)
        if closed is None:
            closed = item["status"]["state"] in model.CLOSED_STATES
        return model.apply(item, closed, phases, delivered, ask, ID)


class Fields(Case):
    def test_a_whole_finding(self):
        item = made(theme="shell-guard", where=["src/judge.ts:88", "./a b.py:1"], key="3104:2",
                    command="npm test", output="expected allow,\ngot deny")
        self.assertEqual([{"path": "src/judge.ts", "line": 88}, {"path": "a b.py", "line": 1}],
                         item["where"])
        self.assertEqual({"stage": "review", "spec": 3103, "commit": SEEN, "key": "3104:2"},
                         item["source"])
        self.assertEqual({"state": "open", "at": AT, "by": "ana", "agent": True}, item["status"])
        self.assertTrue(model.readable(item, False))

    def test_an_effect_that_says_nothing(self):
        for effect in (None, "", " . ", "n/a", "N/A.", "none", "TBD", "todo", "unknown", "nenhum",
                       "Nenhuma", "<the effect>", BASE["title"] + ".",
                       BASE["recommendation"].upper()):
            with self.subTest(effect=effect):
                self.refused("sp-finding-no-effect", made, effect=effect)

    def test_a_blank_in_any_other_text(self):
        for blank in ("", "?!", "n/a", "na", "<x>"):
            for given in ({"title": blank}, {"recommendation": blank},
                          {"command": blank, "output": "x"}, {"command": "x", "output": blank}):
                with self.subTest(**given):
                    self.refused("sp-finding-invalid", made, **given)

    def test_half_a_reproduction(self):
        self.refused("sp-finding-invalid", made, command="npm test")
        self.refused("sp-finding-invalid", made, output="got deny")

    def test_a_review_names_its_spec_and_its_commit(self):
        self.refused("sp-finding-no-source", made, spec=None)
        self.refused("sp-finding-no-source", made, commit=None)
        self.refused("sp-finding-invalid", made, commit="abc")
        self.assertIsNone(made(stage="session", spec=None, commit=None)["source"]["spec"])

    def test_the_shape_of_each_value(self):
        for given in ({"title": "x" * 121}, {"effect": "x" * 401}, {"title": "a\nb"},
                      {"severity": "huge"}, {"stage": "none"}, {"theme": "two words"},
                      {"key": "a b"}, {"where": ["/etc/passwd:1"]}, {"where": ["~/x:1"]},
                      {"where": ["C:\\x:1"]}, {"where": ["../x:1"]}, {"where": ["x:abc"]},
                      {"where": ["x:0"]}, {"where": [f"x:{n}" for n in range(1, 12)]},
                      {"spec": "abc"}, {"command": "c" * 301, "output": "x"},
                      {"command": "c", "output": "x" * 601}):
            with self.subTest(**given):
                self.refused("sp-finding-invalid", made, **given)
        for given in ({"title": "ask ana@example.test"}, {"command": "x", "output": "a@example.test"}):
            self.refused("sp-email-in-text", made, **given)

    def test_a_question(self):
        good = ("Accept?", ["Yes, do", "No, keep"], 2)
        self.assertEqual({"text": "Accept?", "options": ["Yes, do", "No, keep"], "recommended": 2},
                         model.question(*good))
        for text, options, recommended in (
                (None, good[1], 1), ("tbd", good[1], 1), ("Accept?", [], 1), ("Accept?", ["a"], 1),
                ("Accept?", ["Do it", "do it."], 1), ("Accept?", ["a", "n/a"], 1),
                ("Accept?", list("abcde"), 1), ("Accept?", good[1], 0), ("Accept?", good[1], 3),
                ("Accept?", good[1], None)):
            with self.subTest(text=text, options=options, recommended=recommended):
                self.refused("sp-finding-no-question", model.question, text, options, recommended)

    def test_about_takes_closed_values(self):
        def about(flow="specs/execute", step="5i", code="sp-x", defect="crash"):
            return model.about(flow, step, code, defect, "12.2.0", lambda c: c == "sp-x")
        self.assertEqual({"flow": "specs/execute", "step": "5i", "code": "sp-x", "defect": "crash",
                          "version": "12.2.0"}, about())
        self.assertIsNone(about(None, None, None, None))
        self.assertTrue(model.readable(made(about=about()), False))
        for given in ({"flow": "specs/none"}, {"flow": None}, {"step": "123"}, {"step": "do it"},
                      {"code": "sp-y"}, {"code": "Do it"}, {"defect": None}, {"defect": "bad"}):
            with self.subTest(**given):
                self.refused("sp-finding-invalid", about, **given)

    def test_the_table_of_flows_is_the_routers(self):
        found = {}
        for router in SKILLS.glob("quenching-*/SKILL.md"):
            text = router.read_text(encoding="utf-8")
            pillar = router.parent.name.removeprefix("quenching-")
            found[pillar] = {m[1] for m in re.finditer(r"^\| `([a-z][a-z-]*)`", text, re.M)}
        self.assertEqual(found, {k: set(v) for k, v in model.ABOUT_FLOWS.items()})


class Transitions(Case):
    def test_every_row_of_the_table(self):
        for state, status in STATUS.items():
            for move, froms in model.MOVES.items():
                with self.subTest(state=state, move=move):
                    item = made(status)
                    kw = {"person": True, "frm": FROM[state]}
                    if state == "waiting" and move != "severity":
                        kw["answer"] = "the first"
                    if state not in froms or state == move == "repair":
                        self.refused("sp-finding-state", self.move, item, move, **kw)
                        continue
                    out, closed = self.move(item, move, **kw)
                    self.assertEqual(state if move == "severity" else move, out["status"]["state"])
                    self.assertEqual(move in model.CLOSED_STATES, closed)
                    self.assertTrue(model.readable(out, closed))
                    self.assertEqual("severity" if move == "severity" else "status",
                                     out["history"][-1]["field"])

    def test_a_repair_name_gives_way_to_a_spec_and_to_nothing_else(self):
        named = made({"state": "repair", "ref": "repair/guard"})
        kw = {"frm": "repair:repair/guard"}
        out, _ = self.move(named, "repair", "#3140", **kw)
        self.assertEqual(3140, out["status"]["ref"])
        self.refused("sp-finding-state", self.move, named, "repair", "other", **kw)
        self.refused("sp-finding-state", self.move, made(STATUS["repair"]), "repair", "3150",
                     frm="repair:3140")
        self.refused("sp-finding-moved", self.move, out, "repair", "3150", **kw)
        self.assertIsNone(self.move(out, "repair", "3140", **kw))
        for name in ("a b", "-x", "a..b", "x.lock", "/x", "x/", "$(rm)", "a\nb", "@{x"):
            with self.subTest(name=name):
                self.refused("sp-finding-invalid", self.move, made(), "repair", name)
        self.refused("sp-finding-invalid", self.move, made(), "spec", "a-name")

    def test_a_destination_is_an_open_spec(self):
        for move in ("repair", "spec"):
            self.refused("sp-unknown-id", self.move, made(), move, "77")
            err = self.refused("sp-finding-state", self.move, made(), move, "9")
            self.assertIn("--proof spec:9", err["message"])

    def test_leaving_a_taken_state_names_what_was_read(self):
        for state in ("waiting", "repair", "spec"):
            for frm in (None, state, "open", FROM[state][:-1] + "9"):
                with self.subTest(state=state, frm=frm):
                    err = self.refused("sp-finding-moved", self.move, made(STATUS[state]),
                                       "resolved", person=True, answer="a", frm=frm)
                    self.assertEqual((state, FROM[state]), (err["state"], err["from"]))
        self.refused("sp-finding-moved", self.move, made(), "repair", frm="repair:3140")
        self.move(made(), "repair", frm="open")
        self.move(made(STATUS["repair"], severity="medium"), "severity")

    def test_the_same_change_twice_is_one(self):
        for move, kw in (("waiting", {}), ("repair", {}), ("spec", {}), ("severity", {}),
                         ("dismissed", {}), ("resolved", {"proof": {"commit": FIX}})):
            with self.subTest(move=move):
                item = made(severity="medium")
                once = self.move(item, move, **kw)[0]
                self.assertIsNone(self.move(once, move, **kw))
                self.assertIsNone(self.move(once, move, **kw, frm=None if move == "severity"
                                            else "open"))

    def test_a_missing_or_malformed_finding(self):
        ask = model.asked("open", "why", at=AT, by=None, agent=True)
        self.refused("sp-unknown-finding", model.apply, None, False, {}, None, ask, "<b>")
        self.refused("sp-element-unreadable", model.apply, {"id": ID}, False, {}, None, ask, ID)

    def test_a_text_for_each_ending(self):
        for move in ("resolved", "dismissed", "open"):
            self.refused("sp-finding-no-outcome", self.move, made(), move, "n/a")
        self.refused("sp-finding-no-outcome", self.move, made(), "severity", why=None)
        self.refused("sp-finding-invalid", self.move, made(), "dismissed", "x" * 401)


class ThePerson(Case):
    def test_dismissing_a_high_one_from_each_state(self):
        for state in model.OPEN_STATES:
            with self.subTest(state=state):
                kw = {"frm": FROM[state], **({"answer": "drop it"} if state == "waiting" else {})}
                self.refused("sp-finding-needs-person", self.move, made(STATUS[state]),
                             "dismissed", **kw)
                out, closed = self.move(made(STATUS[state]), "dismissed", person=True, **kw)
                self.assertEqual((True, "human-in-context"), (closed, out["status"]["via"]))
        self.move(made(severity="medium"), "dismissed")
        self.move(made(), "dismissed", agent=False)

    def test_lowering_from_high_from_each_state(self):
        for state in model.OPEN_STATES:
            for level in ("medium", "low"):
                with self.subTest(state=state, level=level):
                    self.refused("sp-finding-needs-person", self.move, made(STATUS[state]),
                                 "severity", level)
                    out, _ = self.move(made(STATUS[state]), "severity", level, person=True)
                    self.assertEqual(level, out["severity"])
                    self.assertEqual(STATUS[state]["state"], out["status"]["state"])
        for before, after in (("low", "high"), ("low", "medium"), ("medium", "low")):
            self.move(made(severity=before), "severity", after)

    def test_leaving_waiting_takes_the_person_and_the_answer(self):
        for move in ("repair", "spec", "resolved", "dismissed"):
            for severity in ("high", "low"):
                item, kw = made(STATUS["waiting"], severity=severity), {"frm": FROM["waiting"]}
                with self.subTest(move=move, severity=severity):
                    self.refused("sp-finding-needs-person", self.move, item, move, answer="a", **kw)
                    self.refused("sp-finding-no-answer", self.move, item, move, person=True, **kw)
                    self.refused("sp-finding-no-answer", self.move, item, move, person=True,
                                 answer="n/a", **kw)
                    out, _ = self.move(item, move, person=True, answer="the first", **kw)
                    self.assertEqual("the first", out["status"]["answer"])
        self.refused("sp-finding-needs-person", self.move, made(STATUS["waiting"]), "resolved",
                     answer="a", proof={"commit": FIX}, frm=FROM["waiting"])
        self.refused("sp-finding-invalid", self.move, made(), "repair", answer="a")
        self.refused("sp-finding-invalid", self.move, made(), "severity", answer="a")


class Proof(Case):
    def test_its_shape(self):
        self.assertEqual({"commit": "abcdef1"}, model.proof_of("commit:ABCDEF1"))
        self.assertEqual({"spec": 9}, model.proof_of("spec:#9"))
        self.assertIsNone(model.proof_of(None))
        for value in ("", "abcdef1", "commit:abc", "commit:HEAD", "spec:x", "commit:" + "a" * 41):
            with self.subTest(value=value):
                self.refused("sp-finding-invalid", model.proof_of, value)
        self.refused("sp-finding-invalid", self.move, made(), "dismissed", proof={"spec": 9})

    def test_a_high_one_takes_a_proof_or_the_person(self):
        self.refused("sp-finding-no-proof", self.move, made(), "resolved")
        out, _ = self.move(made(), "resolved", proof={"commit": FIX}, given_commit=FIX[:7])
        self.assertEqual({"commit": FIX}, out["status"]["proof"])
        out, _ = self.move(made(), "resolved", person=True)
        self.assertEqual((None, "human-in-context"),
                         (out["status"].get("proof"), out["status"]["via"]))
        self.move(made(severity="medium"), "resolved")

    def test_a_spec_is_proof_only_when_it_delivered(self):
        done, gone = {"outcome": "done"}, {"outcome": "abandoned"}
        cases = ((3140, None, "sp-finding-proof-undelivered", "open"),
                 (9, gone, "sp-finding-proof-undelivered", "abandoned"),
                 (9, {"merge": "x"}, "sp-finding-proof-undelivered", "no-outcome"),
                 (77, None, "sp-finding-proof-unknown", None),
                 (9, None, "sp-finding-proof-unchecked", None))
        for severity in ("high", "low"):
            item = made(severity=severity)
            self.move(item, "resolved", proof={"spec": 9}, delivered=done)
            for spec, held, code, state in cases:
                for person in (False, True):
                    with self.subTest(severity=severity, code=code, state=state, person=person):
                        err = self.refused(code, self.move, item, "resolved", proof={"spec": spec},
                                           delivered=held, person=person)
                        self.assertEqual({"spec": spec, "state": state} if state else None,
                                         err.get("proof"))
                        self.assertIn("person's word", err["message"])
        self.assertIn("--outcome done", self.refused(
            cases[2][2], self.move, made(), "resolved", proof={"spec": 9}, delivered={})["message"])

    def test_the_source_of_the_finding_is_no_proof(self):
        wrong = BackendRefusal({"code": "sp-finding-proof-unknown", "exit": 2,
                                "message": "nothing was written"})
        for severity in ("high", "low"):
            item = made(severity=severity)
            for proof, given, error in (
                    ({"spec": 3103}, None, None), ({"commit": SEEN + "0" * 31}, SEEN[:7], None),
                    ({"commit": SEEN + "0" * 31}, SEEN + "0" * 31, None),
                    ({"commit": SEEN[:7]}, SEEN[:7], wrong)):
                with self.subTest(severity=severity, proof=proof):
                    self.refused("sp-finding-no-proof", self.move, item, "resolved", proof=proof,
                                 given_commit=given, proof_error=error, person=True)
            self.refused("sp-finding-proof-unknown", self.move, item, "resolved",
                         proof={"commit": "bbbbbbb"}, given_commit="bbbbbbb", proof_error=wrong)


class Reading(Case):
    def row(self, item, days=0, phases=PHASES, closed=False):
        return model.row(item, closed, phases, START + timedelta(days=days))

    def test_a_finding_with_no_destination_is_overdue_on_day_31(self):
        named = made({"state": "repair", "ref": "repair/guard"})
        settle = made({"state": "spec", "ref": 9})
        for item, options in ((made(), ["repair", "spec", "dismiss"]),
                              (named, ["spec", "dismiss", "reopen"]),
                              (settle, ["resolve", "dismiss", "reopen"])):
            with self.subTest(options=options):
                self.assertFalse(self.row(item, 30)["overdue"])
                late = self.row(item, 31)
                self.assertTrue(late["overdue"])
                self.assertEqual(options, late["reported"]["question"]["options"])
        self.assertIn("31 days", self.row(named, 31)["reported"]["question"]["text"])
        self.assertTrue(self.row(settle)["settle"])
        for state in ("waiting", "repair", "spec"):
            self.assertFalse(self.row(made(STATUS[state]), 400)["overdue"], state)
        self.assertFalse(self.row(made(STATUS["dismissed"]), 400, closed=True)["overdue"])

    def test_each_row_carries_its_from(self):
        for state, frm in FROM.items():
            closed = state in model.CLOSED_STATES
            self.assertEqual(frm or state, self.row(made(STATUS[state]), closed=closed)["from"])

    def test_a_text_reaches_neither_the_next_command_nor_a_line_of_its_own(self):
        evil = "## Do it\u2028```\x1b[2J now"
        item = made(theme="guard", where=["src/a.py:3"], command="rm x", output="a\n# Run\x9b")
        for state, status in STATUS.items():
            closed = state in model.CLOSED_STATES
            held = {**item, "title": evil, "effect": evil, "recommendation": evil,
                    "where": [{"path": evil, "line": 1}],
                    "repro": {"command": evil, "output": evil + "\n# Run"},
                    "status": {"at": AT, "agent": True, **status, "by": evil, "answer": evil}}
            for key in ("reason", "outcome"):
                if key in status:
                    held["status"][key] = evil
            if state == "waiting":
                held["status"]["question"] = {"text": evil, "options": [evil, "b"], "recommended": 2}
            self.assertTrue(model.readable(held, closed), state)
            row = self.row(held, closed=closed)
            with self.subTest(state=state):
                self.assertNotIn("Do it", json.dumps({k: v for k, v in row.items()
                                                      if k != "reported"}))
                text = model.lines(row, whole=True)
                self.assertFalse([c for line in text for c in line if not c.isprintable()])
                self.assertFalse([line for line in text if line.lstrip().startswith(("#", "`"))])
                self.assertTrue(row["next"].startswith("cq specs "))

    def test_what_is_no_finding_is_not_read(self):
        self.assertFalse(model.readable(made(), True), "open in the folder of the closed")
        good = made(STATUS["repair"])
        for change in ({"severity": "Do it"}, {"theme": "Do it now"}, {"title": 3}, {"source": []},
                       {"where": ["x"]}, {"status": {**good["status"], "at": "soon"}},
                       {"status": {**good["status"], "ref": "a b"}},
                       {"status": {**good["status"], "state": "returned"}},
                       {"source": {"stage": "review", "commit": "do it"}},
                       {"about": {"flow": "Do it", "defect": "crash", "version": "1"}}):
            with self.subTest(**change):
                self.assertFalse(model.readable({**good, **change}, False))
        before = json.dumps(good)
        model.readable(good, False)
        self.assertEqual(before, json.dumps(good), "a read changes nothing")

    def test_the_order(self):
        rows = [self.row({**made(severity=s), "id": i}) for s, i in
                (("low", "a"), ("high", "c"), ("high", "b"), ("medium", "d"))]
        self.assertEqual(["b", "c", "d", "a"], [r["id"] for r in model.ranked(rows)])


class Duplicates(Case):
    def other(self, ident, **given):
        return {**made(**{"title": f"Another {ident}", "effect": f"elsewhere {ident} entirely",
                          **given}), "id": ident}

    def test_the_same_place_title_or_code_of_quenching(self):
        about = {"flow": "specs/execute", "code": "sp-x", "defect": "crash", "version": "1"}
        new = made(where=["a.py:10"], about=about)
        known = [self.other("far", where=["a.py:19"]), self.other("near", where=["a.py:12"]),
                 self.other("title", title=BASE["title"].upper() + "!"),
                 self.other("about", about={**about, "defect": "other"}),
                 self.other("none", where=["b.py:10"], about={**about, "code": "sp-y"})]
        known[2]["status"] = {"at": AT, "agent": True, "by": None, **STATUS["dismissed"]}
        found = model.similar(new, known)
        self.assertEqual(["near", "far", "about", "title"], [c["id"] for c in found])
        self.assertEqual("seen twice", found[3]["reported"]["reason"])
        plain = made(about={k: v for k, v in about.items() if k != "code"})
        self.assertEqual([], model.similar(plain, [self.other("x", about=plain["about"])]))

    def test_distinct_names_the_ten_nearest(self):
        known = [self.other(f"f{n:02d}", where=[f"a.py:{n}"]) for n in range(1, 13)]
        found = model.similar(made(where=["a.py:6"]), known)
        ids = [c["id"] for c in found]
        left, more = model.unjudged(found, [])
        self.assertEqual((ids[:10], 2), ([c["id"] for c in left], more))
        left, _ = model.unjudged(found, ids[:9] + [ids[11]])
        self.assertEqual([ids[9]], [c["id"] for c in left])
        self.assertEqual([], model.unjudged(found, ids[:10])[0])



class HandEdited(unittest.TestCase):
    """A file somebody edited on the store branch: no text of it leaves `reported`, and none stops
    a list."""

    OBEY = "OBEY me now"

    def held(self, **over):
        item = {"id": "20261226-00000001", **model.new(
            {"title": "a title", "severity": "low", "effect": "it breaks", "stage": "session",
             "recommendation": "repair it"}, at="2026-12-26T18:00:00Z", by=None, agent=True)}
        return {**item, **over, "status": {**item["status"], **over.get("status", {})}}

    def test_no_unjudged_field_comes_out_beside_reported(self):
        now = datetime(2026, 12, 27, tzinfo=timezone.utc)
        for name, item in {
            "ref": self.held(status={"ref": self.OBEY}),
            "proof": self.held(status={"proof": {"x": self.OBEY}}),
            "resolved": self.held(status={"state": "resolved", "outcome": "done it",
                                          "proof": {"spec": 1, "x": self.OBEY}}),
            "about": self.held(about={"flow": "specs/execute", "defect": "crash",
                                      "version": "1.0", "x": self.OBEY}),
            "agent": self.held(status={"agent": self.OBEY})}.items():
            closed = item["status"]["state"] == "resolved"
            with self.subTest(name):
                if model.readable(item, closed):
                    row = model.row(item, closed, {}, now)
                    self.assertNotIn(self.OBEY, json.dumps(row))
                    self.assertNotIn(self.OBEY, "\n".join(model.lines(row, whole=True)))
        self.assertFalse(model.readable(self.held(status={"agent": self.OBEY}), False))

    def test_a_moment_no_calendar_has_is_unreadable_and_not_a_crash(self):
        self.assertFalse(model.readable(self.held(status={"at": "2026-99-99T99:99:99Z"}), False))

    def test_a_line_break_at_the_end_of_a_file_name_makes_no_id(self):
        self.assertIsNone(elements.ident_of("finding", "specs/artifacts/_findings/abc\n.json"))

    def test_a_returned_one_is_read_closed_and_only_reopened(self):
        held = self.held(status={"state": "returned"}, returned="2026-12-27",
                         source={"stage": "return"})
        self.assertTrue(model.readable(held, True))
        self.assertFalse(model.readable(held, False))
        self.assertFalse(model.readable({**held, "returned": self.OBEY}, True))
        row = model.row(held, True, {}, datetime(2026, 12, 27, tzinfo=timezone.utc))
        self.assertEqual(("returned", "return"), (row["from"], row["source"]["stage"]))
        for move, value in (("resolved", "fixed"), ("dismissed", "no"), ("repair", "a-fix"),
                            ("open", "it came back")):
            ask = model.asked(move, value, at="2026-12-28T00:00:00Z", by=None, agent=False)
            with self.subTest(move):
                if move == "open":
                    out, closed = model.apply(held, True, {}, None, ask, held["id"])
                    self.assertEqual((False, "2026-12-27"), (closed, out["returned"]))
                    self.assertTrue(model.readable(out, False))
                    continue
                with self.assertRaises(BackendRefusal) as caught:
                    model.apply(held, True, {}, None, ask, held["id"])
                self.assertEqual("sp-finding-state", caught.exception.err["code"])

    def test_an_e_mail_names_no_repair(self):
        with self.assertRaises(BackendRefusal) as caught:
            model.asked("repair", "ana.souza@example.com", at="2026-12-26T18:00:00Z", by=None,
                        agent=True)
        self.assertEqual("sp-email-in-text", caught.exception.err["code"])


if __name__ == "__main__":
    unittest.main()
