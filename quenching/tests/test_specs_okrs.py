"""Objectives and key results (`quenching.specs.okrs`): the element's rules, the join of
`keyResults` by id, and the `okr-set`/`okrs` verbs over a temporary git store. Every objective
here is invented."""

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.specs import elements, okrs
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.migrate import migrate, migrate_to_github
from quenching.specs.backends.memory import MemoryBackend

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


if __name__ == "__main__":
    unittest.main()
