"""Objectives and key results (`quenching.specs.okrs`): the element's rules, the join of
`keyResults` by id, and the `okr-set`/`okrs` verbs over a temporary git store. Every objective
here is invented."""

import argparse
import contextlib
import io
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.mcp import cli as mcp_cli
from quenching.specs import contract, elements, okrs, roles, store_loan
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.migrate import migrate, migrate_to_github
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli as cli_mod
from quenching.specs.commands.cli import build_parser, main

MEASURE = {"id": "tempo", "name": "Tempo de espera", "kind": "measure", "unit": "min/mês",
           "direction": "down", "combine": "sum", "baseline": 400, "target": 100,
           "when": "a spec encurta uma espera", "how": "minutos poupados por mês"}
SHARE = {"id": "adesao", "name": "Adesão", "kind": "participation", "target": 3,
         "when": "a spec muda o cadastro"}


def _write(backend, sync=True, ident="o1", **changes):
    def change(current, specs):
        element, _ = elements.revise(current or {"id": ident}, changes, at="t", actor="ana",
                                     agent=False)
        return element, None
    backend.update_element("okr", ident, change, sync=sync)


def _result(element, ident):
    return next(r for r in element["keyResults"] if r["id"] == ident)


class Rules(unittest.TestCase):
    def test_a_measure_without_unit_or_direction_says_what_is_missing(self):
        bad = {k: v for k, v in MEASURE.items() if k not in ("unit", "direction")}
        missing, wrong = okrs.result_problems(bad)
        self.assertEqual((["unit", "direction"], []), (missing, wrong))
        self.assertIn("`unit`, `direction`", okrs.described(missing, wrong))

    def test_a_result_without_when_is_refused(self):
        for result in (MEASURE, SHARE):
            missing, _ = okrs.result_problems({k: v for k, v in result.items() if k != "when"})
            self.assertEqual(["when"], missing)

    def test_both_kinds_are_whole_and_a_participation_takes_no_measure(self):
        self.assertEqual(([], []), okrs.result_problems(MEASURE))
        self.assertEqual(([], []), okrs.result_problems(SHARE))
        _, wrong = okrs.result_problems({**SHARE, "unit": "specs", "target": 1.5})
        self.assertEqual(2, len(wrong), wrong)

    def test_a_patch_replaces_only_what_it_gives_and_null_clears(self):
        out = okrs.apply_result([MEASURE], {"id": "tempo", "target": 90, "baseline": None})
        self.assertEqual((90, False, "min/mês"),
                         (out[0]["target"], "baseline" in out[0], out[0]["unit"]))
        self.assertEqual(["tempo", "adesao"],
                         [r["id"] for r in okrs.apply_result(out, SHARE)])

    def test_the_period_and_the_state_are_checked(self):
        _, wrong = okrs.objective_problems(
            {"name": "n", "state": "done", "period": {"start": "2027-02-01", "end": "2027-01-01"}})
        self.assertEqual(2, len(wrong), wrong)

    def test_a_measure_with_no_how_is_a_finding(self):
        item = {"id": "o1", "name": "n",
                "keyResults": [{k: v for k, v in MEASURE.items() if k != "how"}, SHARE]}
        self.assertEqual(["sp-okr-measure-without-how"],
                         [i["code"] for i in okrs.issues(None, [item], [])])


def _row(**given):
    return okrs.corrected(None, "o1", "tempo", {"why": "parcela da spec", **given}, MEASURE)


class Contributions(unittest.TestCase):
    VALUE = {"value": 30, "unit": "min/mês", "basis": "measured", "evidence": "relatório X"}

    def test_a_value_takes_evidence_the_unit_of_the_result_and_a_basis(self):
        self.assertIsNone(okrs.contribution_problem(_row(**self.VALUE), MEASURE))
        for key, code in (("evidence", "sp-okr-no-evidence"), ("unit", "sp-okr-unit"),
                          ("basis", "sp-okr-invalid")):
            row = _row(**{k: v for k, v in self.VALUE.items() if k != key})
            self.assertEqual(code, okrs.contribution_problem(row, MEASURE)[0], key)
        row = _row(**{**self.VALUE, "unit": "h/mês"})
        self.assertEqual("sp-okr-unit", okrs.contribution_problem(row, MEASURE)[0])
        for given in ({**self.VALUE, "value": "30"}, {**self.VALUE, "evidence": "ana@x.io"},
                      {**self.VALUE, "why": ""}, {**self.VALUE, "evidence": "a\nb"}):
            self.assertIsNotNone(okrs.contribution_problem(_row(**given), MEASURE), given)

    def test_without_a_measurement_it_is_pending_and_holds_no_number(self):
        row = _row()
        self.assertEqual(("pending", None), (row["status"], okrs.contribution_problem(row, MEASURE)))
        back = okrs.corrected(_row(**self.VALUE), "o1", "tempo", {"status": "pending"}, MEASURE)
        self.assertEqual({"okr", "kr", "why", "status"}, set(back))
        self.assertIsNotNone(okrs.contribution_problem(_row(status="pending", unit="min/mês"),
                                                       MEASURE))

    def test_a_participation_holds_the_link_alone(self):
        row = okrs.corrected(None, "o1", "adesao", {"why": "muda o cadastro"}, SHARE)
        self.assertEqual(("linked", None), (row["status"], okrs.contribution_problem(row, SHARE)))
        self.assertIsNotNone(okrs.contribution_problem({**row, "status": "pending"}, SHARE))
        self.assertIsNotNone(okrs.contribution_problem({**row, "value": 1}, SHARE))

    def test_totals_keep_measured_and_estimated_apart(self):
        held = {7: _row(**self.VALUE), 8: _row(**{**self.VALUE, "value": 10, "basis": "estimated"}),
                9: _row(), 10: _row(status="planned"), 11: _row(**{**self.VALUE, "value": 12})}
        self.assertEqual({"specs": [7, 8, 9, 11], "planned": [10], "pending": [9], "count": 4,
                          "measured": 42, "estimated": 10,
                          "progress": {"measured": 0.14, "estimated": 0.0333}},
                         okrs.totals(MEASURE, held))
        gone = okrs.totals(MEASURE, held, {8, 11})
        self.assertEqual(([7, 9], [8, 11], 30, None), tuple(
            gone[k] for k in ("specs", "abandoned", "measured", "estimated")))
        self.assertEqual(21, okrs.totals({**MEASURE, "combine": "average"}, held)["measured"])
        self.assertEqual({"linked": 5, "measured": 2, "estimated": 1, "pending": 2},
                         okrs.summary(list(held.values())))

    def test_a_level_is_placed_between_the_baseline_and_the_target(self):
        level = {**MEASURE, "combine": "latest"}
        held = {7: _row(**{**self.VALUE, "value": 250})}
        self.assertEqual(0.5, okrs.totals(level, held)["progress"]["measured"])
        for missing in ("baseline", "target"):
            bare = {k: v for k, v in level.items() if k != missing}
            self.assertIsNone(okrs.totals(bare, held)["progress"]["measured"], missing)

    def test_an_artifact_of_another_shape_is_not_read_as_empty(self):
        self.assertEqual({"contributions": [], "history": []}, okrs.contributions(None))
        for bad in ("{", "[]", '{"contributions": 1}', '{"contributions": [1]}'):
            self.assertIsNone(okrs.contributions(bad), bad)

    def test_the_kind_and_unit_are_locked_only_while_specs_contribute(self):
        other = {**MEASURE, "unit": "h/mês"}
        self.assertIn("#7", okrs.locked_change([MEASURE], other, [7]))
        self.assertIsNone(okrs.locked_change([MEASURE], other, []))
        self.assertIsNone(okrs.locked_change([MEASURE], {**MEASURE, "target": 1}, [7]))


class Racing(store.GitStoreFixture):
    def test_two_clones_writing_the_artifact_of_one_spec_keep_both_rows(self):
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        ident = int(a.create_spec("plans", "---\ntitle: t\ndate: 2026-01-01\n---\n").rsplit(
            "/", 1)[1].split(".")[0])
        b.refresh_remote()

        def add(kr, then=None):
            def change(document, artifact, held, specs):
                rows = okrs.contributions(artifact)["contributions"]
                if then:
                    then.pop()()                        # the other clone writes in between
                return document, json.dumps({"contributions": [*rows, {"kr": kr}]})
            return change

        a.update_spec_artifact(ident, "okr.json",
                               add("a", [lambda: b.update_spec_artifact(ident, "okr.json",
                                                                        add("b"))]))
        held = GitBackend(self.clone("c")).read_spec_artifacts("okr.json")
        self.assertEqual(["b", "a"],
                         [r["kr"] for r in okrs.contributions(held[ident])["contributions"]])


class Bounds(unittest.TestCase):
    OK = {"status": "valued", "unit": "min/mês", "basis": "measured", "evidence": "e"}

    def test_a_value_past_the_limit_is_refused(self):
        for value in (10**308, 1e308, -(10**16)):
            row = _row(value=value, unit="min/mês", basis="measured", evidence="e")
            self.assertEqual("sp-okr-invalid",
                             (okrs.contribution_problem(row, MEASURE) or ("",))[0], value)

    def test_stored_data_past_the_limit_never_breaks_a_total(self):
        stored = [10**308, 10**308, 1.5, 1e308, 1e308, float("inf"), float("nan")]
        held = {i: {**self.OK, "value": v} for i, v in enumerate(stored, 1)}
        for how in ("sum", "average", "latest"):
            out = okrs.totals({**MEASURE, "combine": how}, held)
            self.assertEqual(1.5, out["measured"], how)
            json.dumps(out, allow_nan=False)
        self.assertEqual([1, 2, 4, 5, 6, 7], out["outOfRange"])

    def test_a_non_json_number_in_the_artifact_is_read_as_text(self):
        doc = okrs.contributions('{"contributions": [{"value": Infinity}, {"value": 1e999},'
                                 ' {"value": NaN}]}')
        json.dumps(doc, allow_nan=False)
        self.assertEqual(["Infinity", "1e999", "NaN"],
                         [r["value"] for r in doc["contributions"]])

    def test_a_value_with_no_evidence_is_not_counted(self):
        held = {1: {**self.OK, "value": 999, "evidence": " "},
                2: {k: v for k, v in {**self.OK, "value": 999}.items() if k != "evidence"},
                3: {**self.OK, "value": 2}}
        out = okrs.totals(MEASURE, held)
        self.assertEqual((2, [1, 2]), (out["measured"], out["noEvidence"]))
        self.assertEqual(1, okrs.summary(list(held.values()))["measured"])


class Join(unittest.TestCase):
    BASE = {"id": "o1", "keyResults": [{"id": "a", "target": 1}, {"id": "b", "target": 1}]}

    def _side(self, *results):
        return {"id": "o1", "keyResults": list(results)}

    def test_edits_of_different_results_are_both_kept(self):
        merged, conflicts = elements.merge(
            self.BASE, self._side({"id": "a", "target": 2}, {"id": "b", "target": 1}),
            self._side({"id": "a", "target": 1}, {"id": "b", "target": 3}, {"id": "c"}))
        self.assertEqual([], conflicts)
        self.assertEqual([{"id": "a", "target": 2}, {"id": "b", "target": 3}, {"id": "c"}],
                         merged["keyResults"])

    def test_the_same_field_of_one_result_keeps_the_local_value_and_names_the_other(self):
        merged, conflicts = elements.merge(
            self.BASE, self._side({"id": "a", "target": 2, "name": "x"}, {"id": "b", "target": 1}),
            self._side({"id": "a", "target": 3}, {"id": "b", "target": 1}))
        self.assertEqual({"id": "a", "target": 2, "name": "x"}, _result(merged, "a"))
        self.assertEqual([{"field": "keyResults.a.target", "kept": 2, "replaced": 3}], conflicts)

    def test_a_removal_one_side_left_alone_stands(self):
        merged, _ = elements.merge(self.BASE, self._side({"id": "a", "target": 1}), self.BASE)
        self.assertEqual(["a"], [r["id"] for r in merged["keyResults"]])

    def test_the_history_names_the_result_and_the_field(self):
        element, replaced = elements.revise(
            self.BASE, {"keyResults": [{"id": "a", "target": 2}, {"id": "b", "target": 1},
                                       {"id": "c"}]}, at="t", actor="ana", agent=False)
        self.assertEqual(["keyResults.a.target", "keyResults.c"],
                         [r["field"] for r in element["history"]])
        self.assertEqual({"keyResults.a.target": 1}, replaced)


class Store(store.GitStoreFixture):
    def test_two_clones_editing_different_results_of_one_objective_keep_both(self):
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        _write(a, name="Atender mais rápido", keyResults=[MEASURE, SHARE])
        b.refresh_remote()
        _write(a, sync=False, keyResults=[{**MEASURE, "target": 90}, SHARE])
        _write(b, keyResults=[MEASURE, {**SHARE, "target": 5}])
        a.push()
        element = GitBackend(self.clone("c")).list_elements("okr")[0][0]
        self.assertEqual((90, 5), (_result(element, "tempo")["target"],
                                   _result(element, "adesao")["target"]))

    def test_the_move_to_a_tracker_carries_the_objectives_with_the_milestones(self):
        backend = GitBackend(self.clone("a"))
        _write(backend, name="Atender mais rápido")

        class Empty(MemoryBackend):
            pass
        report = migrate_to_github(backend, Empty(), write=False)
        self.assertEqual(["o1"], [o["id"] for o in report["configChange"]["specs"]["okrs"]])

    def test_the_move_to_git_does_not_copy_back_an_objective_held_as_an_element(self):
        target = GitBackend(self.clone("a"))
        _write(target, name="Atender mais rápido")
        source = MemoryBackend()
        source.create_spec("plans", "---\ntitle: One\n---\n\n## Problem\n\np\n")
        report = migrate(source, target, {"okrs": [{"id": "o1"}, {"id": "o2"}]},
                         write=False)
        self.assertEqual([{"id": "o2"}], report["branchConfig"]["okrs"])

class VerbFixture(store.GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self._repo("a", {})

    def _repo(self, name: str, specs: dict, backend: str = "git") -> str:
        path = self.clone(name)
        os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
        with open(os.path.join(path, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": backend, "specs": specs}, fh)
        return path

    def cli(self, *argv, root=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--root", root or self.path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def mcp(self, group, verb, **args):
        payload, failed = mcp_cli.surface().call_tool(group, {"verb": verb, **args},
                                                      self.path, None)
        return failed, payload


class Verbs(VerbFixture):
    def test_an_objective_is_created_read_and_edited_with_the_same_answer(self):
        code, made = self.cli("okr-set", "o1", "--name", "Atender mais rápido", "--start",
                              "2027-01-01", "--end", "2027-03-31", "--kr", json.dumps(MEASURE))
        self.assertEqual((0, True, "active"), (code, made["created"], made["okr"]["state"]), made)
        failed, edited = self.mcp("specs_write", "okr_set", okr="o1", kr=json.dumps(SHARE))
        self.assertFalse(failed, edited)
        _, edited = self.mcp("specs_write", "okr_set", okr="o1", why="meta revista",
                             kr=json.dumps({"id": "tempo", "target": 90}))
        self.assertEqual({"keyResults.tempo.target": 100}, edited["replaced"], edited)
        code, read = self.cli("okrs", "o1", "--contract", "management/v1")
        self.assertEqual([], contract.validate(read, "okrDetail"), read)
        _, same = self.mcp("specs_read", "okrs", okr="o1")
        self.assertEqual(read["okr"], same["okr"])
        self.assertEqual(["tempo", "adesao"], [r["id"] for r in read["okr"]["keyResults"]])
        code, listed = self.cli("okrs", "--contract", "management/v1")
        self.assertEqual([], contract.validate(listed, "okrList"), listed)

    def test_a_measure_without_unit_is_refused_and_nothing_is_written(self):
        bad = {k: v for k, v in MEASURE.items() if k not in ("unit", "direction")}
        code, obj = self.cli("okr-set", "o1", "--name", "n", "--kr", json.dumps(bad))
        self.assertEqual((2, "sp-okr-invalid", ["unit", "direction"]),
                         (code, obj["code"], obj["missing"]), obj)
        self.assertEqual(0, self.cli("okrs")[1]["count"])

    def test_a_store_that_is_not_git_refuses_the_write_and_says_why(self):
        path = self._repo("b", {}, backend="github")
        with mock.patch("quenching.specs.commands.okrs.open_backend",
                        return_value=(MemoryBackend(), None)):
            code, obj = self.cli("okr-set", "o1", "--name", "n", root=path)
        self.assertEqual((2, "sp-element-unsupported"), (code, obj["code"]), obj)
        self.assertIn("only the git store", obj["message"])
        self.assertEqual("", self.remote_tip())

    def test_an_objective_of_the_list_becomes_an_element_on_its_first_edit(self):
        GitBackend(self.path).write_config({"okrs": [{"id": "o1", "name": "Antes"}]})
        code, obj = self.cli("okr-set", "o1", "--state", "closed")
        self.assertEqual((0, "closed", "Antes"),
                         (code, obj["okr"]["state"], obj["okr"]["name"]), obj)
        self.assertEqual([], GitBackend(self.path).read_config()["okrs"])

    def test_the_doctor_names_a_measure_with_no_how(self):
        bare = {k: v for k, v in MEASURE.items() if k != "how"}
        self.cli("okr-set", "o1", "--name", "n", "--kr", json.dumps(bare))
        _, obj = self.cli("doctor")
        self.assertIn("sp-okr-measure-without-how", [f["code"] for f in obj["findings"]])


HUGE = 10 ** 400
# One value of each JSON type, and the edges of each.
VALUES = {"null": None, "true": True, "zero": 0, "negative": -1, "float": 1.5, "huge": HUGE,
          "infinity": float("inf"), "empty": "", "blank": "  ", "word": "x", "list": [],
          "items": ["x"], "object": {}, "pairs": {"a": 1}, "surrogate": "\ud800"}
CLEARS = {"null", "empty", "blank"}          # a field given as one of these is removed
NUMBERS = {"zero", "negative", "float"}
# field -> the labels of VALUES a measure, then a participation, accepts in it.
ACCEPTED = {
    "id": ({"word"}, {"word"}),
    "name": ({"word"}, {"word"}),
    "kind": (set(), set()),
    "unit": ({"word"}, CLEARS),
    "direction": (set(), CLEARS),
    "combine": (set(), CLEARS),
    "baseline": (CLEARS | NUMBERS, CLEARS),
    "target": (CLEARS | NUMBERS, CLEARS),
    "when": ({"word"}, {"word"}),
    "how": (CLEARS | {"word"}, CLEARS),
}


def _parser_state(parser):
    """Everything a parse could read from an earlier one: each parser's and action's settings."""
    for action in parser._actions:
        yield (parser.prog, action.dest, tuple(action.option_strings), action.nargs, action.required,
               repr(action.default), repr(action.const),
               None if isinstance(action.choices, dict) else repr(action.choices))
        for value in (action.default, action.const):
            assert not isinstance(value, (list, dict, set)), (parser.prog, action.dest)
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                yield from _parser_state(child)
    for name, value in sorted(parser._defaults.items()):
        assert not isinstance(value, (list, dict, set)), (parser.prog, name)
        yield parser.prog, name, repr(value)


class OneParserPerProcess(VerbFixture):
    """The MCP server and the portal run `main` again and again in one process, on one parser."""

    def test_no_call_of_the_server_or_the_portal_leaves_anything_to_the_next(self):
        parser = build_parser()[0]
        self.assertIs(parser, build_parser()[0])
        built = list(_parser_state(parser))
        seen = []

        def spy(args, root, out):
            seen.append({k: list(v) if isinstance(v, list) else v for k, v in vars(args).items()})
            for value in vars(args).values():
                if isinstance(value, list):
                    value.append("left by the earlier call")   # the worst a command could do
            return 0

        with mock.patch.dict(cli_mod.DISPATCH, {"record": spy}):
            full = ["record", "7", "branch", "--set", "base=a", "--set", "work=b"]

            def mcp(fields):
                return self.mcp("specs_write", "record", spec="7", name="branch", fields=fields)

            both = ["base=a", "work=b"]
            for way, send, then in (
                    ("portal", lambda: store_loan.verb(self.path, full),
                     (lambda: store_loan.verb(self.path, full[:3]), None)),
                    ("mcp", lambda: mcp({"base": "a", "work": "b"}),
                     (lambda: mcp({"base": "z"}), ["base=z"]))):
                with self.subTest(way):
                    seen.clear()
                    send(), then[0](), send()
                    self.assertEqual([both, then[1], both], [one["set"] for one in seen])
                    self.assertEqual(seen[0], seen[2])
        self.assertEqual(built, list(_parser_state(parser)))


class MalformedResults(VerbFixture):
    """No JSON in a key result ends in a traceback: it is written, or refused by name."""

    def send(self, way: str, ident: str, patch) -> dict:
        kr = patch if isinstance(patch, str) else json.dumps(patch)
        if way == "cli":
            return self.cli("okr-set", ident, "--name", "n", "--kr", kr)[1]
        return self.mcp("specs_write", "okr_set", okr=ident, name="n", kr=kr)[1]

    def assertRefused(self, obj: dict, ident: str, why):
        self.assertEqual("sp-okr-invalid", obj.get("code"), (why, obj))
        self.assertNotIn(ident, [o["id"] for o in self.cli("okrs")[1]["okrs"]], why)

    def test_every_json_type_in_every_field_is_written_or_refused(self):
        number = 0
        for field, accepted in ACCEPTED.items():
            for base, allowed in zip((MEASURE, SHARE), accepted):
                for label, value in VALUES.items():
                    number += 1
                    way, ident = ("cli", "mcp")[number % 2], f"o{number}"
                    why = (way, base["kind"], field, label)
                    with self.subTest(why):
                        obj = self.send(way, ident, {**base, field: value})
                        if label in allowed:
                            self.assertTrue(obj.get("ok"), (why, obj))
                        else:
                            self.assertRefused(obj, ident, why)

    def test_each_reported_input_is_refused_through_cli_and_mcp(self):
        cases = {"kind list": {**MEASURE, "kind": []}, "kind object": {**MEASURE, "kind": {}},
                 "blank id": {**MEASURE, "id": "   "},
                 "huge target": {**MEASURE, "target": 10 ** 400},
                 "huge participation": {**SHARE, "target": 10 ** 400},
                 "unknown surrogate field": {**MEASURE, "\ud800": 1},
                 "deep": '{"id":"a","name":' + "[" * 100000 + "]" * 100000 + "}"}
        for way in ("cli", "mcp"):
            for number, (label, patch) in enumerate(cases.items()):
                with self.subTest((way, label)):
                    self.assertRefused(self.send(way, f"{way}{number}", patch),
                                       f"{way}{number}", label)

    def test_an_id_is_trimmed_once_and_edits_the_same_result(self):
        for way in ("cli", "mcp"):
            made = self.send(way, way, {**MEASURE, "id": "  tempo  "})
            self.assertEqual(["tempo"], [r["id"] for r in made["okr"]["keyResults"]], made)
            edited = self.send(way, way, {"id": "tempo ", "target": 7})
            self.assertEqual([7], [r["target"] for r in edited["okr"]["keyResults"]], edited)

    def test_every_flag_with_text_no_file_can_hold_is_refused(self):
        for flag in ("name", "owner", "text", "why", "start", "end"):
            with self.subTest(flag):
                given = {"name": "n", flag: "\ud800"}
                argv = [part for key, value in given.items() for part in (f"--{key}", value)]
                self.assertEqual(2, self.cli("okr-set", "o1", *argv)[0])
                failed, obj = self.mcp("specs_write", "okr_set", okr="o1", **given)
                self.assertTrue(failed, obj)
        self.assertEqual(0, self.cli("okrs")[1]["count"])

    def test_every_json_type_stored_in_an_objective_is_read_and_edited_without_a_traceback(self):
        """A hand-edited `specs.okrs` entry is JSON input too."""
        stored = {"name": "n", "period": {"start": "2027-01-01"}, "owner": "ana",
                  "keyResults": [MEASURE]}
        fields = ("id", "name", "owner", "state", "text", "period", "keyResults")
        inner = [("period", {"start": v, "end": v}) for v in VALUES.values()] \
            + [("keyResults", [v, MEASURE]) for v in VALUES.values()] \
            + [("keyResults", [{**MEASURE, "kind": v}]) for v in VALUES.values()]
        backend, _ = git_mod.open_git_backend(self.path)    # the verbs' own store: it sees each write

        def local(store, apply, message, what):
            store._store(apply, message, sync=False)

        # Every write stays in this clone: the pushes were about half of the cost, and what a push
        # does is the subject of other tests (spec 3075).
        self.enterContext(mock.patch.object(GitBackend, "_send_at_once", local))
        def hand_edit(entry):
            # The accepted writes leave an element, which wins over the entry: each write by hand
            # removes it, in the same commit, so that the entry is what is read (spec 3102).
            backend.update_element("okr", "o1", lambda *_: (None, {"okrs": [entry]}), sync=False)

        for field, value in [(f, v) for f in fields for v in VALUES.values()] + inner:
            if value == "\ud800" or "ud800" in json.dumps(value):
                continue                     # no configuration file holds it
            with self.subTest((field, value if value != HUGE else "huge")):
                hand_edit({**stored, "id": "o1", field: value})
                for argv in (["okrs"], ["okrs", "o1"], ["doctor"]):
                    self.assertIn(self.cli(*argv)[0], (0, 1, 2))
                self.mcp("specs_read", "okrs")
                self.mcp("specs_write", "okr_set", okr="o1", kr=json.dumps(SHARE))
                hand_edit({**stored, "id": "o1", field: value})
                self.assertIn(self.cli("okr-set", "o1", "--start", "2027-02-01")[0], (0, 2))


class SharedBase(VerbFixture):
    """What the milestones got on the element base, over objectives."""

    def fresh(self, *argv, root=None):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return self.cli(*argv, root=root)

    def lose(self, ident: str) -> None:
        sha = store._sh(self.path, "rev-parse", "refs/remotes/origin/quenching:"
                        + elements.element_path("okr", ident)).strip()
        os.remove(os.path.join(self.path, ".git", "objects", sha[:2], sha[2:]))

    def test_the_same_objective_created_in_two_clones_loses_nothing_in_silence(self):
        other = self._repo("b", {})
        self.cli("okrs")                                    # `a` holds a view with no objective
        store_b = GitBackend(other)

        def change(current, specs):
            element, _ = elements.revise({"id": "o1"}, {"name": "de b", "keyResults": [SHARE]},
                                         at="t", actor="bo", agent=False)
            return element, None
        store_b.update_element("okr", "o1", change)
        code, said = self.cli("okr-set", "o1", "--name", "de a", "--kr", json.dumps(MEASURE))
        self.assertEqual((0, False, "de b"), (code, said["created"], said["replaced"]["name"]),
                         said)
        self.assertEqual(["adesao", "tempo"], [r["id"] for r in said["okr"]["keyResults"]])
        self.assertIn("de b", [r["to"] for r in said["okr"]["history"] if r["field"] == "name"])

    def test_pending_creations_of_one_objective_are_merged_and_warned(self):
        a, b = GitBackend(self.clone("m")), GitBackend(self.clone("n"))
        b.refresh_remote()
        _write(a, sync=False, name="local", keyResults=[MEASURE])
        _write(b, name="remoto", keyResults=[SHARE])
        with contextlib.redirect_stderr(io.StringIO()) as warned:
            a.push()
        element = GitBackend(self.clone("z")).list_elements("okr")[0][0]
        self.assertEqual("local", element["name"])
        self.assertIn("remoto", warned.getvalue())
        self.assertEqual({"adesao", "tempo"}, {r["id"] for r in element["keyResults"]})
        self.assertEqual({"local", "remoto"},
                         {r["to"] for r in element["history"] if r["field"] == "name"})

    def test_entries_dropped_by_a_write_are_said_as_discarded(self):
        self.cli("okr-set", "o1", "--name", "do elemento")
        GitBackend(self.path).update_config(lambda specs: {**specs, "okrs": [
            {"id": "o1", "name": "um"}, {"id": "o1", "name": "dois"}]})
        _, doctor = self.fresh("doctor")
        self.assertIn("sp-okr-duplicate-id", [f["code"] for f in doctor["findings"]])
        code, said = self.fresh("okr-set", "o1", "--state", "closed")
        self.assertEqual((0, ["um", "dois"]), (code, said["discarded"]["name"]), said)
        self.assertEqual({"um", "dois"}, {r["from"] for r in said["okr"]["history"]
                                          if r["why"] and "dropped" in r["why"]})
        self.assertEqual([], GitBackend(self.path).read_config()["okrs"])

    def test_a_read_that_failed_is_told_through_store_read(self):
        path = self._repo("c", {})
        self.cli("okr-set", "o1", "--name", "n")
        os.rename(self.remote, self.remote + ".gone")
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cold")}):
            code, said = self.cli("okrs", root=path)
            self.assertEqual((0, 0, "sp-git-fetch-failed"),
                             (code, said["count"], said["storeRead"]["refusal"]), said)
            code, said = self.cli("okrs", "o1", root=path)
            self.assertIn("could not be read", said["message"])

    def test_one_unreadable_objective_is_named_and_the_others_answered(self):
        self.cli("okr-set", "o1", "--name", "um")
        self.cli("okr-set", "o2", "--name", "dois")
        self.lose("o1")
        code, said = self.fresh("okrs")
        self.assertEqual((0, ["o2"]), (code, [o["id"] for o in said["okrs"]]), said)
        self.assertIn("`o1`", said["storeRead"]["message"])
        tip = self.remote_tip()
        for argv in (["okrs", "o1"], ["okr-set", "o1", "--name", "outro"]):
            self.assertEqual(2, self.fresh(*argv)[0], argv)
        self.assertEqual(tip, self.remote_tip())
        self.assertIn("`o1`", self.fresh("doctor")[1]["storeRead"]["message"])
        self.assertEqual(0, self.fresh("okr-set", "o2", "--state", "closed")[0])

    def test_an_objective_that_is_no_object_is_named_and_not_written_over(self):
        self.cli("okr-set", "o2", "--name", "dois")
        path = elements.element_path("okr", "o1")
        GitBackend(self.path)._store(lambda view: ({path: "not json"}, None), "hand edit")
        _, said = self.fresh("okrs")
        self.assertEqual((["o1"], ["o2"]),
                         (said["unreadable"], [o["id"] for o in said["okrs"]]), said)
        code, said = self.fresh("okr-set", "o1", "--name", "n")
        self.assertEqual((2, "sp-element-unreadable"), (code, said["code"]), said)

    def test_reading_the_objectives_keeps_what_the_milestones_could_not_read(self):
        self.cli("milestone-set", "r1", "--name", "M")
        self.cli("okr-set", "o1", "--name", "um")
        sha = store._sh(self.path, "rev-parse", "refs/remotes/origin/quenching:"
                        + elements.element_path("milestone", "r1")).strip()
        os.remove(os.path.join(self.path, ".git", "objects", sha[:2], sha[2:]))
        _, said = self.fresh("okrs")
        self.assertEqual(["o1"], [o["id"] for o in said["okrs"]], said)
        self.assertIn("`r1`", said["storeRead"]["message"])
        backend = git_mod.open_git_backend(self.path)[0]
        backend.refresh_remote()
        self.assertIn("`r1`", backend.read_notice()["message"])

    def test_the_read_only_lock_refuses_before_acting(self):
        self.cli("okr-set", "o1", "--name", "um")
        tip = self.remote_tip()
        with mock.patch.dict(os.environ, {"QUENCHING_SPECS_READ_ONLY": "1"}):
            code, said = self.fresh("okr-set", "o1", "--name", "outro")
        self.assertEqual((2, "sp-read-only", tip), (code, said["code"], self.remote_tip()), said)

    def test_an_unread_role_policy_refuses_the_write(self):
        self.cli("okr-set", "o1", "--name", "um")
        GitBackend(self.path).write_config({"rolePolicy": {"mode": "enforce"}})
        GitBackend(self.path).push()
        tip = self.remote_tip()
        blob = store._sh(self.path, "rev-parse",
                         "refs/remotes/origin/quenching:quenching.json").strip()
        os.remove(os.path.join(self.path, ".git", "objects", blob[:2], blob[2:]))
        code, said = self.fresh("okr-set", "o1", "--name", "outro")
        self.assertEqual((2, "sp-role-policy-unread", tip),
                         (code, said["code"], self.remote_tip()), said)


# The shapes of a declaration that is no list of objects, and what the answer calls each.
DECLARED = {"a number": 5, "a boolean": True, "an object": {"id": "o1"}, "a string": "o1",
            "no object": ["o9", 7, None]}


class DeclaredShapes(VerbFixture):
    """`specs.okrs` and `specs.milestones` that are no list of objects: the setter writes the
    element, leaves what was declared and says what it found."""

    fresh = SharedBase.fresh
    SETTERS = {"okrs": ("okr-set", "sp-okr-malformed", "okrs"),
               "milestones": ("milestone-set", "sp-milestone-malformed", "milestones")}

    def test_every_shape_is_written_around_left_in_place_and_said(self):
        number = 0
        for key, (verb, code, reader) in self.SETTERS.items():
            for found, value in DECLARED.items():
                number += 1
                ident = f"x{number}"
                with self.subTest((key, found)):
                    GitBackend(self.path).update_config(lambda specs: {**specs, key: value})
                    exit_, said = self.fresh(verb, ident, "--name", "n")
                    self.assertEqual(0, exit_, said)
                    self.assertIn(found, said["declared"])
                    self.assertIn(f"specs.{key}", said["declared"])
                    self.assertEqual(value, GitBackend(self.path).read_config()[key])
                    self.assertIn(ident, [i["id"] for i in self.fresh(reader)[1][key]])
                    self.assertIn(code, [f["code"] for f in self.fresh("doctor")[1]["findings"]])

    def test_a_shape_declared_in_the_repository_file_is_said_too(self):
        for number, (key, (verb, _, _)) in enumerate(self.SETTERS.items()):
            with self.subTest(key):
                path = self._repo(f"file{number}", {key: 5})
                exit_, said = self.fresh(verb, f"f{number}", "--name", "n", root=path)
                self.assertEqual(0, exit_, said)
                self.assertIn(f"specs.{key}", said["declared"])

    def test_the_mcp_answers_the_same(self):
        GitBackend(self.path).update_config(lambda specs: {**specs, "okrs": 5})
        failed, said = self.mcp("specs_write", "okr_set", okr="o1", name="n")
        self.assertEqual((False, True), (failed, "a number" in said.get("declared", "")), said)

    def test_a_value_that_stopped_being_a_list_after_the_read_is_not_written_over(self):
        for number, (key, (verb, _, reader)) in enumerate(self.SETTERS.items()):
            with self.subTest(key):
                ident = f"y{number}"
                GitBackend(self.path).update_config(
                    lambda specs: {**specs, key: [{"id": ident, "name": "listed"}]})
                self.fresh(reader)                       # this clone now holds the list
                other = self._repo(f"other{number}", {})
                GitBackend(other).update_config(lambda specs: {**specs, key: 5})
                exit_, said = self.cli(verb, ident, "--name", "n")
                self.assertEqual(0, exit_, said)
                git_mod._STORES.clear()
                backends_mod._BACKEND_CACHE.clear()
                self.assertEqual(5, GitBackend(self.path).read_config()[key])

    def test_a_list_that_became_a_number_refuses_an_old_format_milestone(self):
        GitBackend(self.path).update_config(
            lambda specs: {**specs, "milestones": [{"id": "old id", "name": "listed"}]})
        self.fresh("milestones")
        other = self._repo("old", {})
        GitBackend(other).update_config(lambda specs: {**specs, "milestones": 5})
        exit_, said = self.cli("milestone-set", "old id", "--name", "n")
        self.assertEqual((2, "sp-milestone-malformed"), (exit_, said["code"]), said)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        self.assertEqual(5, GitBackend(self.path).read_config()["milestones"])

    def test_a_malformed_history_in_the_entry_is_kept_and_does_not_break_the_write(self):
        for number, bad in enumerate((5, True, "text", {"a": 1}, ["row", 3])):
            with self.subTest(bad=bad):
                ident = f"h{number}"
                GitBackend(self.path).update_config(lambda specs: {**specs, "okrs": [
                    {"id": ident, "name": "n", "history": bad}]})
                exit_, said = self.fresh("okr-set", ident, "--name", "outro")
                self.assertEqual(0, exit_, said)
                self.assertIn(bad, [r["from"] for r in said["okr"]["history"]
                                    if r["field"] == "history"], said)


class Link(VerbFixture):
    DOC = "---\ntitle: t\ndate: 2026-01-01\n---\n"
    VALUE = ("--value", "30", "--unit", "min/mês", "--basis", "measured", "--evidence",
             "relatório semanal")

    def setUp(self):
        super().setUp()
        self.cli("okr-set", "o1", "--name", "n", "--kr", json.dumps(MEASURE))
        self.cli("okr-set", "o1", "--kr", json.dumps(SHARE))
        self.spec = self.new_spec()

    def new_spec(self, phase="plans"):
        path = GitBackend(self.path).create_spec(phase, self.DOC)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return path.rsplit("/", 1)[1].split(".")[0]

    def link(self, *argv, spec=None, kr="tempo"):
        return self.cli("okr-link", spec or self.spec, "o1", kr, *argv)

    def result(self, ident="tempo"):
        _, read = self.cli("okrs", "o1", "--contract", "management/v1")
        self.assertEqual([], contract.validate(read, "okrDetail"), read)
        return _result(read["okr"], ident)["totals"]

    def test_a_measured_value_is_recorded_with_its_unit_basis_and_evidence(self):
        code, said = self.link(*self.VALUE, "--why", "tira a conferência manual")
        self.assertEqual((0, "valued"), (code, said["contribution"]["status"]), said)
        self.assertEqual("1", said["record"]["measured"])
        self.assertEqual((30, None, [int(self.spec)]),
                         tuple(self.result()[k] for k in ("measured", "estimated", "specs")))
        info = GitBackend(self.path).read_spec(self.spec)[0]
        self.assertEqual("1", str(info["frontmatter"]["okr"]["linked"]))

    def test_a_value_with_no_evidence_or_another_unit_changes_nothing(self):
        tip = self.remote_tip()
        for flags, expected in ((self.VALUE[:-2], "sp-okr-no-evidence"),
                                ((*self.VALUE, "--unit", "h/mês"), "sp-okr-unit")):
            code, said = self.link(*flags, "--why", "w")
            self.assertEqual((2, expected), (code, said["code"]), said)
        self.assertEqual(tip, self.remote_tip())

    def test_a_reopened_spec_returns_its_contribution_to_the_totals(self):
        self.DOC = self.DOC + "\n## Problem\n\nAlgo.\n\n## Outcome\n\nSem efeito.\n"       # an archive asks for it
        self.spec = self.new_spec()
        self.link(*self.VALUE, "--why", "tira a conferência manual")
        counted = [int(self.spec)]
        self.assertEqual((30, counted), (self.result()["measured"], self.result()["specs"]))
        code, said = self.cli("promote", self.spec, "--to", "archive", "--outcome", "abandoned")
        self.assertEqual(0, code, said)
        gone = self.result()
        self.assertEqual((None, [], counted), (gone["measured"], gone["specs"], gone["abandoned"]))
        code, said = self.cli("promote", self.spec, "--to", "plans")
        self.assertEqual(0, code, said)
        back = self.result()
        self.assertEqual((30, counted, []),
                         (back["measured"], back["specs"], back.get("abandoned", [])))

    def test_a_later_measurement_enters_an_archived_spec_and_moves_the_total(self):
        spec = self.new_spec("archive")
        code, said = self.link("--why", "w", spec=spec)
        self.assertEqual((0, "pending"), (code, said["contribution"]["status"]), said)
        self.assertEqual((None, [int(spec)]),
                         (self.result()["measured"], self.result()["pending"]))
        failed, said = self.mcp("specs_write", "okr_link", spec=spec, okr="o1", kr="tempo",
                                value="12.5", unit="min/mês", basis="estimated",
                                evidence="cálculo: 5 x 2,5")
        self.assertFalse(failed, said)
        self.assertEqual(12.5, self.result()["estimated"])
        _, said = self.link("--remove", "--why", "engano", spec=spec)
        self.assertEqual((True, []), (said["removed"], said["contributions"]), said)
        self.assertEqual([], self.result()["specs"])
        history = okrs.contributions(GitBackend(self.path).read_artifact(spec, "okr.json"))
        self.assertEqual(3, len(history["history"]))

    def test_saying_the_same_twice_writes_nothing_and_a_fourth_result_is_refused(self):
        self.link("--why", "w", kr="adesao")
        tip = self.remote_tip()
        self.assertEqual(0, self.link("--why", "w", kr="adesao")[0])
        self.assertEqual(tip, self.remote_tip())
        for ident in ("b", "c", "d"):
            self.cli("okr-set", "o1", "--kr", json.dumps({**SHARE, "id": ident}))
        self.link("--why", "w", kr="b")
        self.link("--why", "w", kr="c")
        code, said = self.link("--why", "w", kr="d")
        self.assertEqual((2, "sp-okr-too-many"), (code, said["code"]), said)

    def test_a_result_with_contributions_keeps_its_kind_and_unit(self):
        self.link("--why", "w")
        tip = self.remote_tip()
        for patch in ({"unit": "h/mês"},
                      {"kind": "participation", "unit": None, "direction": None, "how": None,
                       "combine": None, "baseline": None}):
            code, said = self.cli("okr-set", "o1", "--kr", json.dumps({"id": "tempo", **patch}))
            self.assertEqual((2, "sp-okr-locked", [int(self.spec)]),
                             (code, said["code"], said["specs"]), said)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual(0, self.cli("okr-set", "o1", "--kr",
                                     json.dumps({"id": "tempo", "target": 50}))[0])
        self.link("--remove")
        self.assertEqual(0, self.cli("okr-set", "o1", "--kr",
                                     json.dumps({"id": "tempo", "unit": "h/mês"}))[0])

    def test_a_unit_changed_under_contributions_goes_back_to_theirs_and_nowhere_else(self):
        self.link(*self.VALUE, "--why", "w")
        self.link("--why", "w", spec=self.new_spec())          # pending: it has no unit
        # What a clone of an older version could do: change the unit with no lock.
        backend = GitBackend(self.path)

        def change(current, specs):
            results = okrs.apply_result(current["keyResults"], {"id": "tempo", "unit": "h/mês"})
            return {**current, "keyResults": results}, None

        backend.update_element("okr", "o1", change)
        self.assertIsNone(self.result()["measured"])
        tip = self.remote_tip()
        for patch in ({"unit": "dias"},
                      {"unit": "min/mês", "kind": "participation", "direction": None,
                       "how": None, "combine": None, "baseline": None}):
            code, said = self.cli("okr-set", "o1", "--kr", json.dumps({"id": "tempo", **patch}))
            self.assertEqual((2, "sp-okr-locked"), (code, said["code"]), said)
        self.assertEqual(tip, self.remote_tip())
        code, said = self.cli("okr-set", "o1", "--kr",
                              json.dumps({"id": "tempo", "unit": "min/mês"}))
        self.assertEqual(0, code, said)
        self.assertEqual(30, self.result()["measured"])

    def test_contributions_in_two_units_leave_the_unit_locked(self):
        self.link(*self.VALUE, "--why", "w")
        other = self.new_spec()
        backend = GitBackend(self.path)

        def move(unit):
            def change(current, specs):
                results = okrs.apply_result(current["keyResults"], {"id": "tempo", "unit": unit})
                return {**current, "keyResults": results}, None
            backend.update_element("okr", "o1", change)
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()

        move("h/mês")
        self.link(*self.VALUE, "--unit", "h/mês", "--why", "w", spec=other)
        code, said = self.cli("okr-set", "o1", "--kr",
                              json.dumps({"id": "tempo", "unit": "min/mês"}))
        self.assertEqual((2, "sp-okr-locked"), (code, said["code"]), said)

    def test_the_reason_of_a_change_takes_a_version_and_a_package_but_no_e_mail(self):
        code, said = self.cli("okr-set", "o1", "--name", "n", "--why",
                              "sobe para react@18.x e @scope/pkg")
        self.assertEqual(0, code, said)
        tip = self.remote_tip()
        code, said = self.cli("okr-set", "o1", "--name", "m", "--why", "pedido de ana@exemplo.test")
        self.assertEqual((2, "sp-bad-scalar"), (code, said.get("code")), said)
        self.assertNotIn("ana@", json.dumps(said))
        self.assertEqual(tip, self.remote_tip())

    def test_the_documented_call_concludes_what_was_planned(self):
        for kr, concluded in (("adesao", "linked"), ("tempo", "pending")):
            self.link("--status", "planned", "--why", "previsto", kr=kr)
            _, said = self.link("--why", "entregue", kr=kr)
            self.assertEqual(concluded, said["contribution"]["status"], said)
        self.assertEqual([int(self.spec)], self.result("adesao")["specs"])

    def test_an_empty_or_null_value_keeps_no_old_number_under_new_evidence(self):
        self.link(*self.VALUE, "--why", "w")
        tip = self.remote_tip()
        for value in ("null", "", "  ", "true", '"7"'):
            code, said = self.link("--value", value, "--evidence", "outro relatório")
            self.assertEqual((2, "sp-okr-invalid"), (code, said.get("code")), (value, said))
        self.assertEqual(tip, self.remote_tip())

    def test_the_reason_of_a_removal_has_the_limit_of_the_other_texts(self):
        self.link("--why", "w")
        tip = self.remote_tip()
        code, said = self.link("--remove", "--why", "x" * 201)
        self.assertEqual((2, "sp-okr-invalid"), (code, said.get("code")), said)
        self.assertEqual(tip, self.remote_tip())

    def test_the_generic_artifact_verbs_leave_the_contributions_alone(self):
        self.link(*self.VALUE, "--why", "w")
        held = GitBackend(self.path).read_artifact(self.spec, "okr.json")
        source = os.path.join(self.path, "forged.json")
        with open(source, "w", encoding="utf-8") as fh:
            json.dump({"contributions": [{"okr": "o1", "kr": "tempo", "status": "valued",
                                          "value": 999}], "history": []}, fh)
        tip = self.remote_tip()
        for code, said in (
                self.cli("artifact", "write", "--name", "okr.json", "--spec", self.spec, "--from", source),
                self.cli("artifact", "rm", "--name", "okr.json", "--spec", self.spec),
                self.cli("artifact", "write", "--name", "okr.json", "--from", source)):
            self.assertEqual((2, "sp-artifact-reserved"), (code, said.get("code")), said)
            self.assertIn("okr-link", said["message"])
        for verb, args in (("artifact_write", {"from_path": source}), ("artifact_rm", {})):
            failed, said = self.mcp("specs_write", verb, spec=self.spec, name="okr.json", **args)
            self.assertEqual((True, "sp-artifact-reserved"), (failed, said.get("code")), said)
        self.assertEqual((tip, held), (self.remote_tip(), GitBackend(self.path).read_artifact(
            self.spec, "okr.json")))
        self.assertEqual(0, self.cli("artifact", "read", "--name", "okr.json", "--spec", self.spec)[0])
        self.assertEqual(0, self.cli("artifact", "write", "--name", "notes.json", "--spec", self.spec,
                                     "--from", source)[0])

    def test_a_secret_in_the_evidence_is_refused(self):
        token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        code, said = self.link(*self.VALUE[:-1], f"curl -H {token}", "--why", "w")
        self.assertEqual(2, code, said)
        self.assertNotIn(token, json.dumps(said))


class Expected(VerbFixture):
    """What a screen writes with: the `version` it read, checked inside the write."""
    VALUE = Link.VALUE

    def setUp(self):
        super().setUp()
        self.cli("okr-set", "o1", "--name", "n", "--kr", json.dumps(MEASURE))
        self.spec = self.new_spec()

    new_spec, link = Link.new_spec, Link.link
    DOC = Link.DOC

    def read(self):
        return self.cli("okrs", "o1")[1]["okr"]

    def rows(self):
        return _result(self.read(), "tempo")["contributions"]

    def test_a_write_on_a_stale_version_writes_nothing(self):
        seen = self.read()["version"]
        self.assertEqual(0, self.cli("okr-set", "o1", "--name", "novo", "--expect", seen)[0])
        tip = self.remote_tip()
        for expected in (seen, ""):
            code, said = self.cli("okr-set", "o1", "--name", "outro", "--expect", expected)
            self.assertEqual((2, "sp-okr-changed"), (code, said["code"]), said)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual(0, self.cli("okr-set", "o2", "--name", "n", "--expect", "")[0])

        self.assertEqual(0, self.link(*self.VALUE, "--why", "w", "--expect", "")[0])
        held = self.rows()[0]["version"]
        self.assertEqual(0, self.link("--value", "31", "--motive", "releitura",
                                      "--expect", held)[0])
        tip = self.remote_tip()
        for argv in (("--value", "32", "--expect", held), ("--remove", "--expect", held),
                     (*self.VALUE, "--why", "w", "--expect", "")):
            code, said = self.link(*argv)
            self.assertEqual((2, "sp-okr-changed"), (code, said["code"]), said)
        self.assertEqual(tip, self.remote_tip())
        history = okrs.contributions(GitBackend(self.path).read_artifact(self.spec, "okr.json"))
        self.assertEqual("releitura", history["history"][-1]["why"])

    def test_a_motive_with_an_email_is_refused(self):
        code, said = self.link("--why", "w", "--motive", "pergunte a ana@exemplo.invalid")
        self.assertEqual((2, "sp-okr-invalid"), (code, said["code"]), said)

    def test_an_abandoned_spec_leaves_the_counts_and_the_text_says_why(self):
        gone = self.new_spec("archive")
        self.link(*self.VALUE, "--why", "w", spec=gone)
        backend = GitBackend(self.path)
        info = backend.read_spec(gone)[0]
        backend.write_spec(info, info["text"].replace("title: t\n",
                                                      "title: t\noutcome: abandoned\n"))
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        result = _result(self.read(), "tempo")
        self.assertEqual(([], [int(gone)], None), tuple(
            result["totals"][k] for k in ("specs", "abandoned", "measured")))
        self.assertEqual("abandoned", result["contributions"][0]["left"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--root", self.path, "okrs", "o1"])
        self.assertIn(f"#{gone} 30 min/mês — the spec was abandoned", out.getvalue())


class StatusObjectives(VerbFixture):
    def test_status_says_how_many_objectives_there_are_only_when_there_is_one(self):
        path = GitBackend(self.path).create_spec("plans", "---\ntitle: t\ndate: 2026-01-01\n---\n")
        ident = path.rsplit("/", 1)[1].split(".")[0]

        def status():
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
            code, said = self.cli("status", "--spec", ident, "--contract", "management/v1")
            self.assertEqual((0, []), (code, contract.validate(said, "specStatus")), said)
            return said

        self.assertNotIn("objectives", status())
        self.cli("okr-set", "o1", "--name", "n")
        self.assertEqual(1, status()["objectives"])
        code, said = self.cli("status", "--specs", ident, "--fields", "objectives")
        self.assertEqual((0, 1), (code, said["specs"][0]["objectives"]), said)


class Roles(unittest.TestCase):
    PEOPLE = [{"id": "ana", "roles": ["dev"]}]

    def test_name_state_and_kr_alone_pass_through_the_role_policy(self):
        parser = build_parser()[0]
        for flag, value in (("--name", "n"), ("--state", "closed"), ("--kr", "{}")):
            args = parser.parse_args(["okr-set", "o1", flag, value])
            action = roles.action_of("okr-set", args)
            self.assertEqual("prioritize", action, flag)
            verdict = roles.decide(action, roles.DEFAULT_POLICY, self.PEOPLE,
                                   {"actor": self.PEOPLE[0]}, agent=False)
            self.assertEqual("refuse", verdict["decision"], flag)
        self.assertIsNone(roles.action_of("okr-set", parser.parse_args(["okr-set", "o1"])))

    def test_a_contribution_is_the_work_of_who_delivers(self):
        args = build_parser()[0].parse_args(["okr-link", "7", "o1", "tempo", "--remove"])
        self.assertEqual("assign", roles.action_of("okr-link", args))


if __name__ == "__main__":
    unittest.main()
