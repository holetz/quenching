"""Projects (`quenching.specs.projects`): the element's rules, the join of the link lists, the
scope, and the verbs over a temporary git store. Every project here is invented."""

import pathlib
import sys
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.specs import elements, projects
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.migrate import migrate, migrate_to_github


def _write(backend, sync=True, ident="p1", **changes):
    def change(current, specs):
        element, _ = elements.revise(current or {"id": ident}, changes, at="t", actor="ana",
                                     agent=False)
        return element, None
    backend.update_element("project", ident, change, sync=sync)


class Rules(unittest.TestCase):
    def test_a_project_needs_a_name_and_a_known_state(self):
        missing, wrong = projects.problems({"state": "closed", "specs": "3", "goal": "a@b.co"})
        self.assertEqual(["name"], missing)
        self.assertEqual(3, len(wrong), wrong)
        self.assertEqual(([], []), projects.problems({"name": "n", "state": "paused"}))

    def test_a_link_list_is_read_as_ids_and_anything_else_as_none(self):
        self.assertEqual(["3", "4"], projects.links({"specs": [3, "#4", "3", None, {}]}, "specs"))
        self.assertEqual([], projects.links({"specs": "3"}, "specs"))

    def test_two_writers_of_one_link_list_keep_what_either_added_and_removed(self):
        base = {"id": "p1", "specs": ["1", "2"]}
        merged, conflicts = elements.merge(base, {"id": "p1", "specs": ["2", "3"]},
                                           {"id": "p1", "specs": ["1", "2", "4"]})
        self.assertEqual((["2", "4", "3"], []), (merged["specs"], conflicts))
        merged, _ = elements.merge(None, {"id": "p1", "epics": ["1"]},
                                   {"id": "p1", "epics": ["2"]})
        self.assertEqual(["2", "1"], merged["epics"])


class Store(store.GitStoreFixture):
    def test_pending_creations_of_one_project_keep_the_links_of_both(self):
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        b.refresh_remote()
        _write(a, sync=False, name="local", specs=["1"])
        _write(b, name="remoto", specs=["2"])
        a.push()
        element = GitBackend(self.clone("c")).list_elements("project")[0][0]
        self.assertEqual(("local", ["2", "1"]), (element["name"], element["specs"]))
        self.assertEqual({"local", "remoto"},
                         {r["to"] for r in element["history"] if r["field"] == "name"})

    def test_the_move_to_a_tracker_carries_the_projects(self):
        backend = GitBackend(self.clone("a"))
        _write(backend, name="Portal", specs=["1"])
        report = migrate_to_github(backend, MemoryBackend(), write=False)
        self.assertEqual(["p1"], [p["id"] for p in report["configChange"]["specs"]["projects"]])

    def test_the_move_to_git_does_not_copy_back_a_project_held_as_an_element(self):
        target = GitBackend(self.clone("a"))
        _write(target, name="Portal")
        report = migrate(MemoryBackend(), target, {"projects": [{"id": "p1"}, {"id": "p2"}]},
                         write=False)
        self.assertEqual([{"id": "p2"}], report["branchConfig"]["projects"])


if __name__ == "__main__":
    unittest.main()
