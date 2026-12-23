"""Objectives and key results (`quenching.specs.okrs`): the element's rules, the join of
`keyResults` by id, and the `okr-set`/`okrs` verbs over a temporary git store. Every objective
here is invented."""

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
from quenching.specs import contract, elements, okrs, roles
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.migrate import migrate, migrate_to_github
from quenching.specs.backends.memory import MemoryBackend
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
        report = migrate(MemoryBackend(), target, {"okrs": [{"id": "o1"}, {"id": "o2"}]},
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
        backend = GitBackend(self.path)
        for field, value in [(f, v) for f in fields for v in VALUES.values()] + inner:
            if value == "\ud800" or "ud800" in json.dumps(value):
                continue                     # no configuration file holds it
            with self.subTest((field, value if value != HUGE else "huge")):
                backend.write_config({"okrs": [{**stored, "id": "o1", field: value}]})
                for argv in (["okrs"], ["okrs", "o1"], ["doctor"]):
                    self.assertIn(self.cli(*argv)[0], (0, 1, 2))
                self.mcp("specs_read", "okrs")
                self.mcp("specs_write", "okr_set", okr="o1", kr=json.dumps(SHARE))
                backend.write_config({"okrs": [{**stored, "id": "o1", field: value}]})
                self.assertIn(self.cli("okr-set", "o1", "--start", "2027-02-01")[0], (0, 2))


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


if __name__ == "__main__":
    unittest.main()
