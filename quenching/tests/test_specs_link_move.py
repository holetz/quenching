"""`link move`: members change parent in one write, or nothing moves."""
import json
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
from test_specs_links import doc, link, run
from quenching.specs import claims
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.parse.epics import parse_items


def move(backend, *specs, source=None, dest=None, after=None, group=None):
    try:
        return run(epic_cmd.cmd_epic, backend, link_cmd="move", specs=list(specs), source=source,
                   dest=dest, after=after, group=group)
    except epic_cmd.BackendRefusal as refused:
        return 2, refused.err


class Move(unittest.TestCase):
    def setUp(self):
        self.b = MemoryBackend()
        for n, title in enumerate(("Feature A", "Feature B", "One", "Two", "Three", "Epic"), 1):
            fm = "level: epic\n" if title == "Epic" else ""
            self.b.create_spec("plans", doc(title, fm=fm))
        link(self.b, 1, 3)
        link(self.b, 1, 4)
        link(self.b, 2, 5)

    def members(self, composite):
        return [i["spec"] for i in parse_items(self.b.read_spec(composite)[0])]

    def refused(self, code, *specs, **kw):
        before = dict(self.b.docs)
        rc, got = move(self.b, *specs, **kw)
        self.assertEqual((2, code), (rc, got.get("code")), got)
        self.assertEqual(before, self.b.docs)
        return got

    def test_two_members_leave_one_parent_for_another(self):
        rc, got = move(self.b, "3", "4", source="1", dest="2", group="Wave 2")
        self.assertEqual(0, rc, got)
        self.assertEqual(([], ["5", "3", "4"]), (self.members(1), self.members(2)))
        self.assertEqual(["S2", "S3"], [m["label"] for m in got["members"]])

    def test_without_from_a_loose_spec_enters_and_without_to_it_leaves(self):
        self.assertEqual(0, move(self.b, "3", source="1")[0])
        self.assertEqual(["4"], self.members(1))
        self.assertEqual(0, move(self.b, "3", dest="6")[0])
        self.assertEqual(["3"], self.members(6))

    def test_the_parent_that_was_shown_is_checked_and_the_present_one_named(self):
        got = self.refused("sp-link-moved", "3", "5", source="1", dest="6")
        self.assertEqual(("5", ["2"]), (got["id"], got["homes"]))
        self.refused("sp-link-moved", "3", dest="2")

    def test_a_release_is_no_home(self):
        self.b.create_spec("plans", doc("Release 2026-01-01"))        # 7
        link(self.b, 7, 3)
        self.refused("sp-link-level", "3", source="1", dest="7")
        self.assertEqual(0, move(self.b, "3", source="1", dest="2")[0])
        self.assertEqual(["3"], self.members(7))

    def test_the_wrong_level_is_refused(self):
        self.refused("sp-link-level", "6", dest="2")                    # an epic goes nowhere
        self.refused("sp-link-level", "2", dest="1")                    # a feature into a feature
        link(self.b, 6, 2)
        self.refused("sp-link-level", "4", source="1", dest="5")        # under a feature
        self.assertEqual(0, move(self.b, "1", dest="6")[0])             # a feature into an epic

    def test_a_spec_never_goes_under_its_own_descendant(self):
        self.refused("sp-link-self", "3", source="1", dest="3")
        link(self.b, 6, 1)
        self.b.create_spec("plans", doc("Epic two", fm="level: epic\n"))   # 7
        link(self.b, 1, 7)
        self.refused("sp-link-member-cycle", "1", source="6", dest="7")

    def test_a_sibling_that_waits_holds_the_move_unless_it_moves_too(self):
        self.b.create_spec("plans", doc("Four"))                        # 7
        link(self.b, 1, 7, after="S1")
        got = self.refused("sp-epic-move-dependents", "3", source="1", dest="2")
        self.assertEqual(["S3 (#7)"], got["waiting"])
        self.assertEqual(0, move(self.b, "3", "7", source="1", dest="2")[0])
        self.assertEqual([[], []], [i["after"] for i in parse_items(self.b.read_spec(2)[0])][1:])

    def test_the_live_claim_of_another_session_holds_the_move_and_says_whose(self):
        lease = {"holder": "other:s1", "label": "builder", "expires": "2999-01-01T00:00:00Z",
                 "mine": False, "live": True}
        with mock.patch.object(claims, "reading", lambda _, i: lease if i == "1" else None):
            got = self.refused("sp-link-claimed", "3", source="1", dest="2")
        self.assertIn("builder", got["message"])

    def test_nothing_to_do_is_refused(self):
        for kw in ({}, {"source": "1", "dest": "1"}, {"source": "1", "group": "g"}):
            self.refused("sp-link-move-nothing", "3", **kw)


class OneCommit(store.GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        backend = GitBackend(self.path)
        ids = [backend.create_spec("plans", doc(t)).rsplit("/", 1)[1].split(".")[0]
               for t in ("Feature A", "Feature B", "One")]
        self.a, self.b, self.one = ids
        link(backend, self.a, self.one)

    def test_both_parents_change_in_one_write_of_the_store(self):
        backend = GitBackend(self.path)
        with mock.patch.object(backend, "_store", wraps=backend._store) as stored:
            rc, got = move(backend, self.one, source=self.a, dest=self.b)
        self.assertEqual((0, 1), (rc, stored.call_count), json.dumps(got))
        held = GitBackend(self.path).read_specs([self.a, self.b])
        self.assertEqual([[], [self.one]],
                         [[i["spec"] for i in parse_items(held[str(k)])] for k in (self.a, self.b)])


if __name__ == "__main__":
    unittest.main()
