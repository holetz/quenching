"""The rules of a repair (`quenching.specs.repair`): the list of cases, the places, what counts as a
defect and the state. Pure: no store, no git."""

import copy
import json
import unittest

import _paths  # noqa: F401
from quenching.specs import repair as model
from quenching.specs.backends.base import BackendRefusal

F1, F2 = "20261226-00000001", "20261226-00000002"
BASE, HEAD, NEXT, LAST = "a" * 40, "b" * 40, "c" * 40, "d" * 40
GUARD, OTHER, TESTS = "src/guard.py", "src/other.py", "tests/test_guard.py"
DAY = "2026-12-26"
REAL = {"how": "bash -c", "exit": 0, "output": ""}


def case(finding=F1, kind="report", side="refuse", text=None, base=None, **more):
    text = text or f"{finding} {kind} {side}"
    base = base or ("red" if kind == "report" else "green")
    return {"finding": finding, "kind": kind, "side": side, "input": text,
            "expect": "deny" if side == "refuse" else "allow", "real": REAL,
            "test": f"{TESTS}::{text}", "base": base,
            **({"varies": "one thing"} if kind == "sibling" else {}), **more}


def whole(*findings):
    """A complete list: the report and a sibling on each side, for each finding."""
    cases = [c for f in findings or (F1,) for c in (
        case(f), case(f, "sibling"), case(f, "sibling", "pass"))]
    return {"base": BASE, "cases": cases, "rounds": [],
            "red": [{"test": c["test"], "command": "run it", "exit": 1, "line": "got allow"}
                    for c in cases if c["base"] == "red"]}


def named(text="x", *, of="-", where=f"{GUARD}:3", base="deny", tip="allow", expect="deny"):
    return {"input": text, "expect": expect, "where": where, "of": of, "why": "a neighbour",
            "base": base, "tip": tip}


def review(doc, *inputs, head=HEAD, **more):
    checks = [{"finding": c["finding"], "input": c["input"], "tip": c["expect"],
               "base": c["expect"] if c["base"] == "green" else "wrong"}
              for c in doc["cases"] if c["kind"] == "report" or c["side"] == "pass"]
    return {"head": head, "reviewer": "fresh", "checks": checks,
            **({"inputs": list(inputs)} if inputs else {"none": True}), **more}


class Case(unittest.TestCase):
    def refused(self, code, call, *args):
        with self.assertRaises(BackendRefusal) as caught:
            call(*args)
        self.assertEqual((code, 2), (caught.exception.err["code"], caught.exception.err["exit"]),
                         caught.exception.err)
        return caught.exception.err["message"]

    def round(self, doc, given, findings=(F1,), held=None):
        findings = list(findings)
        held = held or {f: [GUARD] for f in findings}
        return model.add_round(doc, model.review_given(json.dumps(given)), findings, held, DAY)

    def lacks(self, doc, text, findings=(F1,), finding=F1):
        found = model.incomplete(doc, list(findings))
        self.assertTrue([p for p in found if text in p["problem"] and p["finding"] == finding],
                        found)


class Cases(Case):
    def test_a_whole_list_lacks_nothing(self):
        self.assertEqual([], model.incomplete(whole(F1, F2), [F1, F2]))

    def test_no_finding_is_no_pass(self):
        self.lacks(whole(), "holds no finding", (), None)

    def test_a_finding_with_no_case(self):
        self.lacks(whole(F1), "no case of what was reported", (F1, F2), F2)

    def test_the_report_fails_on_the_base(self):
        doc = whole()
        doc["cases"][0]["base"] = "green"
        self.lacks(doc, "did not fail on the base")

    def test_a_sibling_on_each_side(self):
        for side, index in (("refuse", 1), ("pass", 2)):
            with self.subTest(side=side):
                doc = whole()
                del doc["cases"][index]
                self.lacks(doc, f"no sibling on the {side} side")

    def test_a_sibling_across_from_the_report_passes_on_the_base(self):
        doc = whole()
        doc["cases"][2]["base"] = "red"
        doc["red"].append({**doc["red"][0], "test": doc["cases"][2]["test"]})
        self.lacks(doc, "on the other side of the report passes on the base")

    def test_the_side_of_the_report_decides_which_one_is_across(self):
        doc = whole()
        doc["cases"][0].update(side="pass", expect="allow")
        self.assertEqual([], model.incomplete(doc, [F1]))
        self.assertEqual(["refuse"], [c["side"] for c in model.guards(doc, F1)])

    def test_one_input_twice_on_either_side(self):
        for index in (1, 2):
            with self.subTest(index=index):
                doc = whole()
                doc["cases"][index]["input"] = f" {doc['cases'][0]['input']} "
                self.lacks(doc, "the same input twice")

    def test_a_sibling_says_what_it_varies(self):
        for value in (None, "", "n/a", 3):
            with self.subTest(value=value):
                doc = whole()
                doc["cases"][1]["varies"] = value
                self.lacks(doc, "`varies`")

    def test_the_real_program_or_why_there_is_none(self):
        for real in (None, {}, "bash", {"how": "bash", "output": "x"},
                     {"how": "bash", "exit": "0", "output": "x"}, {"how": "bash", "exit": 0},
                     {"how": " ", "exit": 0, "output": "x"}, {"none": ""}, {"none": "n/a"},
                     {"how": "bash", "exit": True, "output": "x"}):
            with self.subTest(real=real):
                doc = whole()
                doc["cases"][1]["real"] = real
                self.lacks(doc, "`real`")
        doc = whole()
        doc["cases"][1]["real"] = {"none": "the rule is our own"}
        self.assertEqual([], model.incomplete(doc, [F1]))

    def test_a_test_with_an_empty_part(self):
        for test in ("tests/a.py", "tests/a.py::", "::name", " :: "):
            with self.subTest(test=test):
                doc = whole()
                doc["cases"][1]["test"] = test
                self.lacks(doc, "not `path::name`")

    def test_a_red_case_has_its_own_entry(self):
        for change in ({"test": f"{TESTS}::another"}, {"exit": 0}, {"exit": "1"}, {"line": ""},
                       {"command": " "}):
            with self.subTest(change=change):
                doc = whole()
                doc["red"][0].update(change)
                self.lacks(doc, "no entry of its own")

    def test_an_empty_input_or_result(self):
        for change in ({"input": ""}, {"expect": " "}):
            with self.subTest(change=change):
                doc = whole()
                doc["cases"][1].update(change)
                self.lacks(doc, "no input or no expected result")

    def test_the_defect_of_a_round_becomes_a_case(self):
        doc, _ = self.round(whole(), review(whole(), named("a\\\r\nb")))
        self.lacks(doc, "a defect of an earlier review is no case", finding=None)
        doc["cases"].append(case(F1, "sibling", text="a\\\r\nb"))
        self.assertEqual([], model.incomplete(doc, [F1]))

    def test_the_defect_of_a_finding_that_left_owes_no_case(self):
        doc, _ = self.round(whole(F1, F2), review(whole(F1, F2), named(of=F2)), (F1, F2))
        self.lacks(doc, "a defect of an earlier review", (F1, F2), F2)
        self.assertEqual([], model.incomplete(doc, [F1]))


class Files(Case):
    def given(self, **change):
        doc = {k: v for k, v in whole().items() if k != "rounds"}
        return json.dumps({**doc, **change})

    def test_a_list_as_given(self):
        said = model.cases_given(self.given(base="ABCDEF1"), [F1])
        self.assertEqual("abcdef1", said["base"])

    def test_what_is_no_list_of_cases(self):
        good = whole()["cases"][0]
        for text in ("", "[]", "{}", self.given(rounds=[]), self.given(more=1), self.given(base=None),
                     self.given(base="main"), self.given(cases={}), self.given(red=["x"]),
                     self.given(cases=["x"]), self.given(cases=[{**good, "kind": "other"}]),
                     self.given(cases=[{**good, "side": "other"}]),
                     self.given(cases=[{**good, "base": "grey"}]),
                     self.given(cases=[{**good, "input": 3}]),
                     self.given(cases=[{**good, "finding": F2}])):
            with self.subTest(text=text[:60]):
                self.refused("sp-repair-invalid", model.cases_given, text, [F1])

    def test_the_rounds_are_never_taken_from_a_file(self):
        self.assertIn("`--review`", self.refused("sp-repair-invalid", model.cases_given,
                                                 self.given(rounds=[]), [F1]))

    def test_a_stored_one_is_read_whole_or_not_at_all(self):
        doc, _ = self.round(whole(), review(whole(), named()))
        self.assertEqual(doc, model.read(model.render(doc)))
        self.assertEqual([], model.read(None)["cases"])
        for change in ({"cases": ["x"]}, {"rounds": [{}]}, {"base": 3}, {"more": 1},
                       {"rounds": [{**doc["rounds"][0], "defects": [
                           {"input": "x", "of": "-", "files": []}]}]}):
            with self.subTest(change=change):
                self.assertIsNone(model.read(json.dumps({**doc, **change})))
        self.assertIsNone(model.read("{"))

    def test_a_text_no_public_store_takes(self):
        doc = whole()
        doc["cases"][0]["input"] = "ana@example.com"
        self.refused("sp-email-in-text", model.render, doc)
        doc["cases"][0]["input"] = "\ud800"
        self.refused("sp-repair-invalid", model.render, doc)


class Places(unittest.TestCase):
    def places(self, tasks=(), **where):
        rows = {f: {"where": [{"path": p, "line": 1} for p in paths]}
                for f, paths in where.items()}
        return model.places(rows, [{"text": f"1.1 {i}", "files": f} for i, f in tasks])

    def test_the_files_of_the_finding_and_of_its_task_less_the_tests(self):
        self.assertEqual({"f1": [GUARD, OTHER]}, self.places(
            [("f1", [f"{OTHER} (new)", TESTS]), ("f2", ["src/no.py"])], f1=[GUARD]))

    def test_the_tests_when_there_is_nothing_else(self):
        self.assertEqual({"f1": [TESTS]}, self.places(f1=[TESTS]))

    def test_a_finding_with_no_file_still_has_a_place(self):
        held = self.places(f1=[], f2=[])
        self.assertTrue(held["f1"] and held["f1"] != held["f2"], held)

    def test_two_that_share_a_file_share_the_place(self):
        held = self.places(f1=[GUARD], f2=[GUARD, OTHER], f3=[OTHER, "src/x.py"], f4=["src/y.py"])
        self.assertEqual([GUARD, OTHER, "src/x.py"], held["f1"])
        self.assertEqual((held["f1"], held["f1"]), (held["f2"], held["f3"]))
        self.assertEqual(["src/y.py"], held["f4"])


class Reviews(Case):
    def defects(self, *inputs, findings=(F1,), held=None, **more):
        doc = whole(*findings)
        return self.round(doc, review(doc, *inputs, **more), findings, held)[1]["defects"]

    def test_none_is_clean(self):
        doc, said = self.round(whole(), review(whole()))
        self.assertEqual(((0, "clean"), []), (model.counted(doc), said["defects"]))
        self.assertEqual(HEAD, model.reviewed_head(doc))

    def test_what_passes_on_the_base_and_fails_on_the_tip_counts(self):
        self.assertEqual([GUARD], self.defects(named())[0]["files"])
        self.assertEqual([], self.defects(named(tip="deny")))

    def test_what_fails_on_both_counts_only_when_it_is_of_a_finding_here(self):
        doc = whole()
        new, said = self.round(doc, review(doc, named("old", base="allow")))
        self.assertEqual(((0, "clean"), ["old"]), (model.counted(new), said["register"]))
        self.assertEqual(1, len(self.defects(named(base="allow", of=F1))))

    def test_the_place_is_of_the_path_then_of_the_finding_then_every_one(self):
        held, both = {F1: [GUARD], F2: [OTHER]}, (F1, F2)
        for given, files in (({"where": f"{OTHER}:1", "of": F1}, [OTHER]),
                             ({"where": "src/caller.py:1", "of": F2}, [OTHER]),
                             ({"where": "src/caller.py:1"}, [GUARD, OTHER])):
            with self.subTest(given=given):
                self.assertEqual(files, self.defects(named(**given), findings=both,
                                                     held=held)[0]["files"])

    def test_a_case_that_fails_on_the_tip_is_a_defect(self):
        for index in (0, 1):
            with self.subTest(index=index):
                doc = whole()
                given = review(doc)
                given["checks"][index]["tip"] = "wrong"
                new, said = self.round(doc, given)
                self.assertEqual(((1, "defect"), F1), (model.counted(new), said["defects"][0]["of"]))

    def test_an_empty_review(self):
        for change in ({"none": False}, {"none": False, "inputs": []}):
            with self.subTest(change=change):
                self.refused("sp-repair-not-run", self.round, whole(), review(whole(), **change))

    def test_an_input_or_a_case_nobody_ran(self):
        doc = whole()
        for change in ({"tip": ""}, {"base": None}):
            with self.subTest(change=change):
                self.assertIn('"x y"', self.refused(
                    "sp-repair-not-run", self.round, doc, review(doc, {**named("x y"), **change})))
        for index in (0, 1):
            given = review(doc)
            del given["checks"][index]
            with self.subTest(left=index):
                self.refused("sp-repair-not-run", self.round, doc, given)
        given = review(doc)
        given["checks"][0]["tip"] = ""
        self.refused("sp-repair-not-run", self.round, doc, given)

    def test_the_person_answers_for_what_cannot_be_run(self):
        doc = whole()
        said = {"input": "x", "notRun": "it needs a credential", "answer": "accept",
                "by": "human-in-context"}
        new, _ = self.round(doc, review(doc, said))
        self.assertEqual(((0, "clean"), "accept"),
                         (model.counted(new), new["rounds"][0]["inputs"][0]["answer"]))
        self.assertEqual([GUARD], self.defects({**said, "answer": "defect"})[0]["files"])
        for change in ({"by": "agent"}, {"by": None}, {"answer": "maybe"}, {"notRun": "n/a"}):
            with self.subTest(change=change):
                self.refused("sp-repair-not-run", self.round, doc, review(doc, {**said, **change}))

    def test_what_is_no_review(self):
        doc = whole()
        for given in (review(doc, head="main"), review(doc, reviewer="me"), review(doc, more=1),
                      review(doc, named(), none=True), review(doc, "x"), review(doc, checks=["x"]),
                      review(doc, named(of=F2)), review(doc, named(where="/etc/x:1")),
                      review(doc, {**named(), "where": None}), review(doc, {**named(), "why": 1}),
                      review(doc, named(expect=" ")),
                      review(doc, checks=[{"finding": F1, "input": "no case", "base": "a",
                                           "tip": "a"}])):
            with self.subTest(given=str(given)[:80]):
                code = "sp-finding-invalid" if "/etc/x:1" in str(given) else "sp-repair-invalid"
                self.refused(code, self.round, doc, given)

    def test_a_list_that_lacks_a_side_is_never_reviewed(self):
        doc = whole()
        given = review(doc)
        del doc["cases"][2]
        self.assertIn(F1, self.refused("sp-repair-incomplete", self.round, doc, given))


class Counting(Case):
    def defect(self, doc, text, head, where=f"{GUARD}:1", findings=(F1,), held=None, of="-"):
        """One review with one defect, which then becomes a case, as the flow does."""
        doc, _ = self.round(doc, review(doc, named(text, where=where, of=of), head=head), findings,
                            held)
        doc = copy.deepcopy(doc)
        doc["cases"].append(case(findings[0], "sibling", text=text))
        return doc

    def test_the_second_defect_in_one_place_stops(self):
        doc = self.defect(whole(), "x", HEAD)
        self.assertEqual((1, "defect"), model.counted(doc))
        doc = self.defect(doc, "y", NEXT)
        self.assertEqual((2, "stopped"), model.counted(doc))
        self.refused("sp-repair-state", self.round, doc, review(doc, head=LAST))

    def test_a_clean_one_between_them_forgives_nothing(self):
        doc, _ = self.round(self.defect(whole(), "x", HEAD), review(self.defect(whole(), "x", HEAD),
                                                                   head=NEXT))
        self.assertEqual(((1, "clean"), 1), (model.counted(doc), model.fixed(doc)))
        self.assertEqual((2, "stopped"), model.counted(self.defect(doc, "y", LAST)))

    def test_defects_in_two_places_are_counted_apart(self):
        held, both = {F1: [GUARD], F2: [OTHER]}, (F1, F2)
        doc = self.defect(whole(*both), "x", HEAD, f"{GUARD}:1", both, held)
        doc = self.defect(doc, "y", NEXT, f"{OTHER}:1", both, held)
        self.assertEqual((2, "defect"), model.counted(doc))
        self.assertEqual((3, "stopped"),
                         model.counted(self.defect(doc, "z", LAST, f"{OTHER}:9", both, held)))

    def test_two_defects_of_one_review_are_one_round(self):
        doc, _ = self.round(whole(), review(whole(), named("x"), named("y")))
        self.assertEqual((1, "defect"), model.counted(doc))

    def test_a_finding_that_leaves_takes_no_round_with_it(self):
        held, both = {F1: [GUARD], F2: [GUARD]}, (F1, F2)
        doc = self.defect(whole(*both), "x", HEAD, "src/caller.py:1", both, held, of=F2)
        self.assertEqual((2, "stopped"), model.counted(self.defect(doc, "y", NEXT)))

    def test_the_chain_of_the_guard_stops_at_its_second_defect(self):
        # What the reviews after 2453, 2455, 2457 and 2459 found, as data. The files are invented:
        # what is proved is the count, not that a reviewer would have found these earlier.
        held = {F1: ["hooks/guard.py", "plugin/judge.ts"]}
        chain = (("2455", "echo x \\\r\ngit push --force origin main", "hooks/guard.py:40"),
                 ("2457", "git push --force\\\r\n-with-lease origin main", "plugin/judge.ts:88"),
                 ("2459", "cd repo\\\r\n; git worktree add x", "hooks/guard.py:120"))
        doc, reached = whole(), []
        for (spec, text, where), head in zip(chain, (HEAD, NEXT, LAST)):
            if model.counted(doc)[1] == "stopped":
                break
            doc = self.defect(doc, text, head, where, held=held)
            reached.append(spec)
        self.assertEqual((["2455", "2457"], (2, "stopped")), (reached, model.counted(doc)))


class Again(Case):
    def test_a_head_with_a_defect_is_not_reviewed_twice(self):
        doc, _ = self.round(whole(), review(whole(), named()))
        self.refused("sp-repair-unfixed", self.round, doc, review(doc, named("y")))

    def test_the_same_file_again_is_one_round(self):
        for inputs in ((), (named(),)):
            with self.subTest(inputs=len(inputs)):
                given = review(whole(), *inputs)
                doc, _ = self.round(whole(), given)
                again, said = self.round(doc, given)
                self.assertEqual((doc, True), (again, said["already"]))

    def test_a_clean_head_again_is_known_unless_a_defect_is_brought(self):
        doc, _ = self.round(whole(), review(whole()))
        again, said = self.round(doc, review(doc, named(tip="deny")))
        self.assertEqual((doc, True, False), (again, said["known"], said["already"]))
        again, _ = self.round(doc, review(doc, named()))
        self.assertEqual((1, "defect"), model.counted(again))

    def test_other_cases_ask_for_another_review(self):
        given = review(whole())
        doc, _ = self.round(whole(), given)
        doc = copy.deepcopy(doc)
        doc["cases"].append(case(F1, "sibling", text="one more"))
        self.assertEqual((0, "open"), model.counted(doc))
        again, said = self.round(doc, given)
        self.assertEqual(((0, "clean"), 2, False),
                         (model.counted(again), len(again["rounds"]), said["already"]))


class Record(Case):
    def test_the_review_is_the_spec_and_seven_digits(self):
        def seen(**source):
            return model.review_of({"source": {"stage": "review", "spec": 7, "commit": "abcdef1",
                                               **source}})
        self.assertEqual(seen(), seen(commit="ABCDEF1" + "0" * 33))
        self.assertEqual(4, len({seen(), seen(spec=8), seen(commit="abcdef2"), seen(stage="build")}))

    def test_the_record_differs_from_the_artifact(self):
        doc, _ = self.round(whole(), review(whole()))
        kept = model.record("7@abcdef1", [F1], doc, DAY)
        held = model.held_by({"repair": kept})
        self.assertEqual([F1], held["findings"])
        self.assertEqual([], model.problems(held, doc))
        self.assertIn("the record says open", model.problems({**held, "state": "open"}, doc)[0])
        self.assertIn("cannot be read", model.problems(held, None)[0])
        self.assertIn("no case was written", model.problems(held, model.read(None))[0])
        self.assertIsNone(model.held_by({}))


if __name__ == "__main__":
    unittest.main()
