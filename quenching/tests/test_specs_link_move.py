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
from test_specs_git_backend import _sh
from test_specs_links import doc, link, run
from quenching.specs import claims
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.parse.derive import derive_info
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

    def test_a_claim_of_the_session_the_caller_names_holds_nothing(self):
        lease = {"holder": "here:s1", "label": None, "expires": "2999-01-01T00:00:00Z",
                 "mine": True, "live": True}
        with mock.patch.object(claims, "reading", lambda _, i: lease if i == "1" else None), \
                mock.patch.object(claims, "session_id", lambda explicit=None: explicit or claims.NONE):
            self.refused("sp-link-claimed", "3", source="1", dest="2")
            rc, got = run(epic_cmd.cmd_epic, self.b, link_cmd="move", specs=["3"], source="1",
                          dest="2", after=None, group=None, session="s1")
        self.assertEqual(0, rc, got)

    def archive(self, spec_id):
        self.b.docs[spec_id] = ("archive", self.b.docs[spec_id][1])

    def test_an_archived_destination_from_or_member_is_refused(self):
        self.archive(2)
        for specs, kw, held in ((("3",), {"source": "1", "dest": "2"}, "2"),      # destination
                                (("5",), {"source": "2", "dest": "1"}, "2"),      # --from
                                (("5",), {"source": "2"}, "2")):
            got = self.refused("sp-place-closed", *specs, **kw)
            self.assertEqual(held, got["id"], got)
            self.assertIn(f"spec {held} is archived", got["message"])
        self.archive(3)
        for kw in ({"source": "1"}, {"source": "1", "dest": "6"}):               # member
            self.assertEqual("3", self.refused("sp-place-closed", "4", "3", **kw)["id"])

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


class TwoClones(store.GitStoreFixture):
    """Two clones of one store: the parent is judged on what the remote holds."""

    def setUp(self):
        super().setUp()
        self.first, self.second = self.clone("a"), self.clone("b")
        backend = GitBackend(self.first)
        self.one, self.two, self.e2, self.e3, self.e4 = [
            backend.create_spec("plans", doc(t, fm=fm)).rsplit("/", 1)[1].split(".")[0]
            for t, fm in (("One", ""), ("Two", ""), *((f"Epic {n}", "level: epic\n") for n in "234"))]
        link(backend, self.e2, self.one)
        link(backend, self.e2, self.two)
        backend.push()
        GitBackend(self.second).fetch_now()      # b has seen this state, and nothing after it

    def members(self, composite):
        """Off the remote itself."""
        info = derive_info({"phase": "plans"}, self.remote_file(f"specs/{composite}.md"))
        return [i["spec"] for i in parse_items(info)]

    def move(self, path, *specs, **kw):
        """One run of the verb and the sync that follows it, as a person does them."""
        rc, got = move(GitBackend(path), *specs, **kw)
        if not rc:
            GitBackend(path).push()
        return rc, got

    def homes(self):
        return [self.members(e) for e in (self.e2, self.e3, self.e4)]

    def epic_left_unsent(self):
        return GitBackend(self.second).create_spec(
            "plans", doc("Epic 5", fm="level: epic\n"), push=False).rsplit("/", 1)[1].split(".")[0]

    def archive(self, path, spec_id):
        """The spec goes to the archive and the remote receives it."""
        backend = GitBackend(path)
        backend.move_spec(backend.read_spec(spec_id)[0], "archive")
        backend.push()

    def held(self):
        return {n: _sh(self.remote, "rev-parse", f"quenching:{n}")
                for n in _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").split()}

    def assert_archived_refused(self, held, path, *specs, **kw):
        before = self.held()
        rc, got = self.move(path, *specs, **kw)
        self.assertEqual((2, "sp-place-closed", held), (rc, got.get("code"), got.get("id")), got)
        self.assertEqual(before, self.held())

    def test_an_epic_archived_by_another_clone_takes_no_member(self):
        self.archive(self.first, self.e3)                      # b still sees it open
        self.assert_archived_refused(self.e3, self.second, self.one, source=self.e2, dest=self.e3)

    def test_an_epic_archived_by_another_clone_gives_no_member(self):
        self.archive(self.first, self.e2)
        self.assert_archived_refused(self.e2, self.second, self.one, source=self.e2, dest=self.e3)

    def test_a_member_archived_by_another_clone_stays(self):
        self.archive(self.first, self.one)
        self.assert_archived_refused(self.one, self.second, self.one, source=self.e2, dest=self.e3)

    def test_one_clone_alone_is_refused_an_archived_destination(self):
        self.archive(self.first, self.e3)
        self.assert_archived_refused(self.e3, self.first, self.one, source=self.e2, dest=self.e3)

    def test_the_second_mover_is_refused_and_the_spec_keeps_one_home(self):
        self.assertEqual(0, self.move(self.first, self.one, source=self.e2, dest=self.e3)[0])
        rc, got = self.move(self.second, self.one, source=self.e2, dest=self.e4)
        self.assertEqual((2, "sp-link-moved", [self.e3]), (rc, got.get("code"), got.get("homes")), got)
        self.assertIn("run the move again", got["message"])
        self.assertEqual([[self.two], [self.one], []], self.homes())

    def test_a_move_with_no_to_or_no_from_is_judged_on_the_remote_too(self):
        self.assertEqual(0, self.move(self.first, self.one, source=self.e2, dest=self.e3)[0])
        rc, got = self.move(self.second, self.one, source=self.e2)
        self.assertEqual((2, "sp-link-moved"), (rc, got.get("code")), got)
        self.assertEqual(0, self.move(self.first, self.two, source=self.e2)[0])
        GitBackend(self.second).fetch_now()
        self.assertEqual(0, self.move(self.first, self.two, dest=self.e3)[0])
        rc, got = self.move(self.second, self.two, dest=self.e4)
        self.assertEqual((2, "sp-link-moved"), (rc, got.get("code")), got)
        self.assertEqual([[], [self.one, self.two], []], self.homes())

    def test_a_push_that_lands_between_the_judgment_and_the_send_is_judged_again(self):
        backend = GitBackend(self.second)
        send, raced = backend._push, []

        def push(*args, **kwargs):
            if not raced:
                raced.append(self.move(self.first, self.one, source=self.e2, dest=self.e3)[0])
            return send(*args, **kwargs)

        with mock.patch.object(backend, "_push", push):
            rc, got = move(backend, self.one, source=self.e2, dest=self.e4)
            if not rc:
                backend.push()
        self.assertEqual([0], raced)
        self.assertEqual((2, "sp-link-moved"), (rc, got.get("code")), got)
        self.assertEqual([[self.two], [self.one], []], self.homes())

    def test_moves_of_two_specs_of_one_epic_both_land(self):
        self.assertEqual(0, self.move(self.first, self.one, source=self.e2, dest=self.e3)[0])
        rc, got = self.move(self.second, self.two, source=self.e2, dest=self.e4)
        self.assertEqual(0, rc, got)
        self.assertEqual([[], [self.one], [self.two]], self.homes())

    def test_a_refused_move_leaves_the_unsent_writes_of_the_clone_whole(self):
        five = self.epic_left_unsent()
        before = self.unsent(GitBackend(self.second))
        self.assertEqual(0, self.move(self.first, self.one, source=self.e2, dest=self.e3)[0])
        rc, got = move(GitBackend(self.second), self.one, source=self.e2, dest=five)
        self.assertEqual((2, "sp-link-moved"), (rc, got.get("code")), got)
        self.assertEqual(before, self.unsent(GitBackend(self.second)))
        rc, got = move(GitBackend(self.second), self.one, source=self.e3, dest=five)
        self.assertEqual(0, rc, got)                    # the epic created just before takes it
        self.assertEqual([self.one], self.members(five))
        self.assertEqual([[self.two], [], []], self.homes())


if __name__ == "__main__":
    unittest.main()
