"""The card layer and `migrate --to git`, offline: a bare repository is the remote, the card
client is a recorder (backend rules) or `gh`/`az` themselves are mocked at their runner
(transport rules). Nothing here reaches a network, and no real tracker is ever written."""

import argparse
import contextlib
import io
import json
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import cards
from quenching.specs.backends import azure as az_mod
from quenching.specs.backends import github as gh_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import create as create_mod
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.parse import board_state_of, derive_info
from quenching.specs.parse.edit import upsert_section
from quenching.specs.parse.epics import derive_composition, parse_items
from quenching.specs.parse.fields import set_frontmatter_record


class FakeCard(cards.CardClient):
    """Records every request; allocates numbers from `next_number` like a tracker would."""
    provider = "fake"

    def __init__(self, next_number=900, fail_updates=False):
        self.calls = []
        self.next_number = next_number
        self.fail_updates = fail_updates
        self.items = {}

    def create(self, state):
        number, self.next_number = self.next_number, self.next_number + 1
        self.calls.append(("create", number, state))
        return number

    def update(self, number, state):
        self.calls.append(("update", number, state))
        if self.fail_updates:
            raise BackendRefusal({"code": "sp-gh-api-error", "exit": 2, "message": "HTTP 503"})

    def read(self, number):
        return self.items[number]

    def verbs(self):
        return [c[0] for c in self.calls]


def _doc_with_tasks(title="Alpha"):
    doc = canonical._case_doc(title)
    info = derive_info({"phase": "plans"}, doc)
    doc, _ = upsert_section(info, "Problem", "## Problem\n\nWhy this exists.\n\nSecond paragraph.\n")
    info = derive_info({"phase": "plans"}, doc)
    doc, _ = upsert_section(info, "Tasks", "## Tasks\n\n- [ ] 1.1 first\n- [ ] 1.2 second\n")
    return doc


class SpecItem(unittest.TestCase):
    """`spec_item`: the tracker item a spec provably owns, else None (spec 2505)."""

    def info(self, sid, card=None):
        fm = {} if card is None else {"card": card}
        return {"id": sid, "frontmatter": fm}

    def test_a_github_store_spec_is_its_issue(self):
        self.assertEqual({"provider": "github", "number": 7},
                         cards.spec_item(self.info(7), "github"))

    def test_an_azure_store_spec_is_its_work_item(self):
        self.assertEqual({"provider": "azure-boards", "number": 7},
                         cards.spec_item(self.info(7), "azure-boards"))

    def test_a_git_store_spec_with_a_github_record_of_the_same_number(self):
        self.assertEqual({"provider": "github", "number": 777},
                         cards.spec_item(self.info(777, {"number": 777, "provider": "github"}), "git"))

    def test_a_git_store_spec_with_a_different_number_reports_the_record_number(self):
        self.assertEqual({"provider": "github", "number": 777},
                         cards.spec_item(self.info(778, {"number": 777, "provider": "github"}), "git"))

    def test_an_azure_card_is_never_reported_as_a_github_issue(self):
        item = cards.spec_item(self.info(778, {"number": 777, "provider": "azure-boards"}), "git")
        self.assertEqual({"provider": "azure-boards", "number": 777}, item)

    def test_no_proof_is_none(self):
        # card off at capture, an old spec, a record without provider, an unknown provider
        for rec in (None, {"number": 777}, {"number": 777, "provider": "none"},
                    {"number": "x", "provider": "github"}, "garbage"):
            self.assertIsNone(cards.spec_item(self.info(777, rec), "git"), rec)
        self.assertIsNone(cards.spec_item(self.info(7), "files"))


class CardCreation(GitStoreFixture):
    def test_the_card_is_created_first_and_its_number_is_the_spec_id(self):
        fake = FakeCard(next_number=777)
        backend = GitBackend(self.clone("a"), card=fake)
        locator = backend.create_spec("plans", _doc_with_tasks())
        self.assertEqual("quenching:specs/777.md", locator)
        self.assertEqual(["create"], fake.verbs())
        self.assertEqual("Why this exists.", fake.calls[0][2]["summary"])
        self.assertEqual(set_frontmatter_record(_doc_with_tasks(), "card",
                                                {"number": 777, "provider": "fake"}),
                         self.remote_file("specs/777.md"))
        self.assertEqual("778\n", self.remote_file("specs/.next-id"))

    def test_the_capture_records_the_provider_that_created_the_card(self):
        """The proof `spec_item` reads: without it the store cannot tell a spec created with a
        card from one created before the card was turned on (spec 2505)."""
        fake = FakeCard(next_number=777)
        fake.provider = "github"
        backend = GitBackend(self.clone("a"), card=fake)
        backend.create_spec("plans", _doc_with_tasks())
        info, _ = backend.read_spec(777)
        self.assertEqual({"provider": "github", "number": 777}, cards.spec_item(info, "git"))
        bare = GitBackend(self.clone("b"), card=None)
        bare.create_spec("plans", _doc_with_tasks("Beta"))
        info, _ = bare.read_spec(778)
        self.assertIsNone(cards.spec_item(info, "git"))

    def test_status_reports_the_item_the_spec_provably_owns(self):
        from quenching.specs.commands import read as read_mod
        fake = FakeCard(next_number=777)
        fake.provider = "azure-boards"
        path = self.clone("a")
        backend = GitBackend(path, card=fake)
        backend.create_spec("plans", _doc_with_tasks())
        GitBackend(path, card=None).create_spec("plans", _doc_with_tasks("Beta"))

        def status(spec):
            buf = io.StringIO()
            with mock.patch.object(read_mod, "open_backend", return_value=(backend, {})), \
                    contextlib.redirect_stdout(buf):
                code = read_mod.cmd_status(argparse.Namespace(
                    json=True, spec=spec, epic=None, no_fetch=False), path, Emitter())
            self.assertEqual(0, code)
            return json.loads(buf.getvalue())

        self.assertEqual({"provider": "azure-boards", "number": 777}, status("777")["item"])
        self.assertIsNone(status("778")["item"])

    def test_a_card_failure_at_create_writes_no_spec(self):
        fake = FakeCard()
        fake.create = mock.Mock(side_effect=BackendRefusal(
            {"code": "sp-gh-api-error", "exit": 2, "message": "HTTP 401"}))
        backend = GitBackend(self.clone("a"), card=fake)
        with self.assertRaises(BackendRefusal):
            backend.create_spec("plans", _doc_with_tasks())
        self.assertEqual([], backend.list_specs())

    def test_a_card_number_the_store_holds_moves_the_spec_to_the_next_free_id(self):
        """A legacy archived spec already owns the card's number: the spec takes the counter's
        next id, the `card` record keeps the number, and the card is pointed at that spec."""
        fake = FakeCard(next_number=1)
        backend = GitBackend(self.clone("a"), card=None)
        backend.create_spec("plans", _doc_with_tasks())
        backend = GitBackend(self.clone("b"), card=fake)
        locator = backend.create_spec("plans", _doc_with_tasks("Beta"))
        self.assertEqual("quenching:specs/2.md", locator)
        info, _ = backend.read_spec(2)
        self.assertEqual("1", str(info["frontmatter"]["card"]["number"]))
        self.assertEqual(1, cards.card_number(info))
        self.assertEqual(["create", "update"], fake.verbs())
        number, state = fake.calls[1][1], fake.calls[1][2]
        self.assertEqual((1, 2), (number, state["id"]))
        self.assertEqual("Beta", state["title"])
        self.assertEqual("3\n", self.remote_file("specs/.next-id"))

    def test_a_moved_spec_s_transitions_update_its_card_number(self):
        fake = FakeCard(next_number=1)
        GitBackend(self.clone("a"), card=None).create_spec("plans", _doc_with_tasks())
        path = self.clone("b")
        GitBackend(path, card=fake).create_spec("plans", _doc_with_tasks("Beta"))
        fake.calls.clear()
        backend = GitBackend(path, card=fake)
        info, _ = backend.read_spec(2)
        backend.write_spec(info, info["text"].replace("- [ ] 1.1", "- [x] 1.1"))
        backend.push()
        self.assertEqual([("update", 1)], [(c[0], c[1]) for c in fake.calls])

    def test_the_card_link_names_the_spec_id_not_the_card_number(self):
        card = cards.GitHubCard("o/r", ".")
        link, text = card._link({"phase": "plans", "id": 2}, 1)
        self.assertEqual("specs/2.md", text)
        self.assertTrue(link.endswith("/specs/2.md"))

    def test_without_a_record_the_card_number_is_the_spec_id(self):
        self.assertEqual(7, cards.card_number({"id": 7, "frontmatter": {}}))

    def test_the_orphan_is_closed_when_the_tracker_allows_it(self):
        fake = FakeCard(next_number=10)
        fake.close_orphan = mock.Mock(return_value=True)
        backend = GitBackend(self.clone("a"), card=fake)
        with mock.patch.object(GitBackend, "_push",
                               return_value=(128, "fatal: unable to access the remote")):
            with self.assertRaises(BackendRefusal) as caught:
                backend.create_spec("plans", _doc_with_tasks())
        fake.close_orphan.assert_called_once_with(10)
        self.assertTrue(caught.exception.err["orphanClosed"])
        self.assertIn("closed as not planned", caught.exception.err["message"])

    def test_the_card_client_follows_the_config_and_is_never_memoized(self):
        backend = GitBackend(self.clone("a"))
        with mock.patch.object(cards, "resolve_card_client",
                               side_effect=[FakeCard(), None]) as resolve:
            self.assertIsNotNone(backend.card())
            self.assertIsNone(backend.card())
        self.assertEqual(2, resolve.call_count)

    def test_a_pending_conflict_refuses_the_creation_before_the_card(self):
        fake = FakeCard(next_number=10)
        path = self.clone("a")
        backend = GitBackend(path, card=fake)
        backend.create_spec("plans", _doc_with_tasks())
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"] + "\nlocal\n")
        other = GitBackend(self.clone("b"), card=None)
        info, _ = other.read_spec(10)
        other.write_spec(info, info["text"] + "\nremote\n")
        other.push()
        fake.calls.clear()
        for _ in range(2):          # a retry orphans nothing either
            with mock.patch("quenching.specs.backends.git.FETCH_TTL_S", 0):
                with self.assertRaises(BackendRefusal) as caught:
                    GitBackend(path, card=fake).create_spec("plans", _doc_with_tasks("Beta"))
            self.assertEqual(("sp-git-stale-write", [10]),
                             (caught.exception.err["code"], caught.exception.err["ids"]))
            self.assertIn("no card and no spec were created", caught.exception.err["message"])
        self.assertEqual([], fake.verbs())

    def test_any_refusal_after_the_card_names_the_orphan(self):
        fake = FakeCard(next_number=10)
        backend = GitBackend(self.clone("a"), card=fake)
        with mock.patch.object(GitBackend, "_push",
                               return_value=(128, "fatal: unable to access the remote")):
            with self.assertRaises(BackendRefusal) as caught:
                backend.create_spec("plans", _doc_with_tasks())
        err = caught.exception.err
        self.assertEqual(("sp-git-push-failed", 10), (err["code"], err["orphanCard"]))
        self.assertIn("card #10 was already created and is now an orphan", err["message"])

    def test_without_a_provider_the_counter_allocates_and_no_card_exists(self):
        backend = GitBackend(self.clone("a"), card=None)
        self.assertEqual("quenching:specs/1.md", backend.create_spec("plans", _doc_with_tasks()))

    def test_adoption_keeps_the_number_and_rewrites_the_card_once(self):
        fake = FakeCard()
        fake.items[5] = {"title": "Human issue", "body": "The human's own words.",
                         "closed": False}
        backend = GitBackend(self.clone("a"), card=fake)
        text = canonical._case_doc("Adopted")
        self.assertEqual("quenching:specs/5.md", backend.create_spec("plans", text, card=5))
        self.assertEqual(["update"], fake.verbs())
        self.assertEqual(5, fake.calls[0][1])

    def test_new_card_turns_the_issue_body_into_problem(self):
        fake = FakeCard()
        fake.items[5] = {"title": "Human issue", "body": "The human's own words.",
                         "closed": False}
        path = self.clone("a")
        backend = GitBackend(path, card=fake)
        args = argparse.Namespace(name="Adopted", title=None, verification=None, subject=None,
                                  type=None, tags=None, complexity=None, card=5, json=True)
        buf = io.StringIO()
        with mock.patch.object(create_mod, "open_backend", lambda _r: (backend, {})), \
                mock.patch("sys.stdin", io.StringIO("")), \
                contextlib.redirect_stdout(buf):
            code = create_mod.cmd_new(args, path, Emitter())
        self.assertEqual(0, code, buf.getvalue())
        self.assertEqual(5, json.loads(buf.getvalue())["id"])
        info, _ = backend.read_spec(5)
        self.assertIn("The human's own words.", info["sections"]["Problem"]["body"])
        self.assertEqual(["update"], fake.verbs())


class CardTransitions(GitStoreFixture):
    """Card transitions run at the sync: one request per spec whose lifecycle facts changed
    between the remote tip and the pushed commit, never one per local write."""

    def _spec(self):
        fake = FakeCard(next_number=10)
        backend = GitBackend(self.clone("a"), card=fake)
        backend.create_spec("plans", _doc_with_tasks())
        fake.calls.clear()
        return backend, fake

    def test_ticks_after_the_stage_moved_and_section_edits_make_no_card_call(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        # The FIRST tick moves the derived stage to `executing` (`spec:built`): the start of
        # construction is a lifecycle transition, so it costs exactly one request.
        backend.write_spec(info, info["text"].replace("- [ ] 1.1 first", "- [x] 1.1 first"))
        self.assertEqual([], fake.calls)      # a local write never reaches the tracker
        backend.push()
        self.assertEqual(["update"], fake.verbs())
        self.assertEqual(["spec:built"], fake.calls[0][2]["labels"])
        fake.calls.clear()
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"].replace("- [ ] 1.2 second", "- [x] 1.2 second"))
        info, _ = backend.read_spec(10)
        edited, _ = upsert_section(info, "Problem", "## Problem\n\nRewritten entirely.\n")
        backend.write_spec(info, edited)
        backend.push()
        self.assertEqual([], fake.calls)
        self.assertEqual(["[skip ci] specs: write 10"], self.remote_log())

    def test_two_transitions_between_syncs_cost_one_request(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"].replace("title: Alpha", "title: Beta"))
        info, _ = backend.read_spec(10)
        backend.write_spec(info, set_frontmatter_record(info["text"], "approved",
                                                        {"by": "human", "date": "2026-01-02"}))
        backend.push()
        self.assertEqual(["update"], fake.verbs())
        self.assertEqual("Beta", fake.calls[0][2]["title"])
        self.assertIn("spec:approved", fake.calls[0][2]["labels"])

    def test_a_record_is_one_card_request_carrying_the_label_and_progress(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        approved = set_frontmatter_record(info["text"], "approved",
                                          {"by": "human", "date": "2026-01-02"})
        backend.write_spec(info, approved)
        backend.push()
        self.assertEqual(["update"], fake.verbs())
        state = fake.calls[0][2]
        self.assertIn("spec:approved", state["labels"])
        self.assertEqual((0, 2), (state["checked"], state["total"]))
        self.assertFalse(state["closed"])

    def test_archive_is_one_request_that_closes_the_card(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"] + "\n<!-- outcome stamp -->\n")
        self.assertEqual([], fake.calls)
        info, _ = backend.read_spec(10)
        backend.move_spec(info, "archive")
        self.assertEqual(["update"], fake.verbs())
        self.assertTrue(fake.calls[0][2]["closed"])
        info, _ = backend.read_spec(10)
        backend.move_spec(info, "plans")
        self.assertFalse(fake.calls[-1][2]["closed"])

    def test_a_title_change_is_a_transition(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"].replace("title: Alpha", "title: Beta"))
        backend.push()
        self.assertEqual(["update"], fake.verbs())
        self.assertEqual("Beta", fake.calls[0][2]["title"])

    def test_a_card_failure_is_reported_beside_the_push_and_never_rolls_the_spec_back(self):
        backend, fake = self._spec()
        fake.fail_updates = True
        info, _ = backend.read_spec(10)
        approved = set_frontmatter_record(info["text"], "approved",
                                          {"by": "human", "date": "2026-01-02"})
        backend.write_spec(info, approved)
        result = backend.push()      # the push landed: a card that did not follow never raises
        self.assertEqual("collapsed", result["history"])
        (failure,) = result["cardFailures"]
        self.assertEqual(("sp-card-failed", 10), (failure["code"], failure["id"]))
        self.assertIn("not rolled back", failure["message"])
        self.assertEqual(approved, self.remote_file("specs/10.md"))
        self.assertIsNone(backend._pending())

    def test_a_card_client_that_cannot_be_resolved_after_the_push_is_a_card_failure(self):
        backend, _ = self._spec()
        info, _ = backend.read_spec(10)
        approved = set_frontmatter_record(info["text"], "approved",
                                          {"by": "human", "date": "2026-01-02"})
        backend.write_spec(info, approved)
        syncing = GitBackend(backend.repo_root)     # resolves its card client only at the sync
        unresolved = BackendRefusal({"code": "sp-az-no-project", "exit": 2,
                                     "message": "no Azure DevOps project is configured"})
        with mock.patch.object(cards, "resolve_card_client", side_effect=unresolved):
            result = syncing.push()  # the push landed: an unresolvable client never raises
        self.assertEqual("collapsed", result["history"])
        (failure,) = result["cardFailures"]
        self.assertEqual(("sp-card-failed", 10, "sp-az-no-project"),
                         (failure["code"], failure["id"], failure["cause"]))
        self.assertIn("no Azure DevOps project is configured", failure["message"])
        self.assertEqual(approved, self.remote_file("specs/10.md"))
        self.assertIsNone(syncing._pending())

    def test_a_create_is_local_and_the_push_carries_the_failed_card(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"].replace("- [ ] 1.1 first", "- [x] 1.1 first"))
        fake.fail_updates = True
        buf = io.StringIO()
        args = argparse.Namespace(name="Eleven", title=None, verification=None, subject=None,
                                  type=None, tags=None, complexity=None, card=None, json=True)
        before = self.remote_tip()
        with mock.patch.object(create_mod, "open_backend", lambda _r: (backend, {})), \
                mock.patch("sys.stdin", io.StringIO("")), \
                contextlib.redirect_stdout(buf):
            code = create_mod.cmd_new(args, backend.repo_root, Emitter())
        got = json.loads(buf.getvalue())
        self.assertEqual(0, code, got)
        self.assertEqual(11, got["id"])                  # the new spec and its card exist once
        self.assertEqual([11], [c[1] for c in fake.calls if c[0] == "create"])
        self.assertNotIn("cardFailures", got)            # nothing synced, so nothing to report
        self.assertEqual(before, self.remote_tip())      # the capture pushed nothing
        backend.push()
        self.assertIn("specs/11.md", _sh(self.remote, "ls-tree", "-r", "--name-only",
                                         "quenching"))
        self.assertEqual([10], [f["id"] for f in backend.last_sync["cardFailures"]])

    def _capture(self, backend, title):
        buf = io.StringIO()
        args = argparse.Namespace(name=title, title=None, verification=None, subject=None,
                                  type=None, tags=None, complexity=None, card=None, json=True)
        with mock.patch.object(create_mod, "open_backend", lambda _r: (backend, {})), \
                mock.patch("sys.stdin", io.StringIO("")), \
                contextlib.redirect_stdout(buf):
            code = create_mod.cmd_new(args, backend.repo_root, Emitter())
        self.assertEqual(0, code, buf.getvalue())
        return json.loads(buf.getvalue())

    def test_a_create_never_repeats_the_failure_of_an_earlier_push(self):
        backend, fake = self._spec()                     # one backend, as the portal keeps it
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"].replace("- [ ] 1.1 first", "- [x] 1.1 first"))
        fake.fail_updates = True
        self.assertEqual([10], [f["id"] for f in backend.push()["cardFailures"]])
        for title in ("Eleven", "Twelve"):
            self.assertNotIn("cardFailures", self._capture(backend, title))

    def test_a_create_that_syncs_reports_the_failure_of_its_own_push(self):
        backend, fake = self._spec()
        info, _ = backend.read_spec(10)
        backend.write_spec(info, info["text"].replace("- [ ] 1.1 first", "- [x] 1.1 first"))
        fake.fail_updates = True
        stored = backend.create_spec
        with mock.patch.object(backend, "create_spec",
                               lambda phase, text, **kw: stored(phase, text, **{**kw, "push": True})):
            got = self._capture(backend, "Eleven")
        self.assertEqual([10], [f["id"] for f in got["cardFailures"]])

    def test_a_batch_costs_one_request_per_changed_spec(self):
        fake = FakeCard(next_number=20)
        backend = GitBackend(self.clone("a"), card=fake)
        for title in ("A", "B", "C"):
            backend.create_spec("plans", _doc_with_tasks(title))
        fake.calls.clear()
        infos = [backend.read_spec(n)[0] for n in (20, 21, 22)]
        backend.write_specs([
            (infos[0], set_frontmatter_record(infos[0]["text"], "priority", {"level": "high"})),
            (infos[1], infos[1]["text"] + "\n<!-- note -->\n"),
            (infos[2], set_frontmatter_record(infos[2]["text"], "priority", {"level": "low"}))])
        backend.push()
        self.assertEqual([20, 22], [c[1] for c in fake.calls])
        self.assertEqual(["[skip ci] specs: write 20 21 22"], self.remote_log())


class CardSyncRequests(GitStoreFixture):
    """What one sync asks of the tracker, pinned transition by transition. Specs 20 and 21 are
    leaves; 22 is a composite of both, of a spec the store does not hold and of one kept in
    another repository; 23 is a leaf of no composite."""

    def setUp(self):
        super().setUp()
        self.fake = FakeCard(next_number=20)
        self.backend = GitBackend(self.clone("a"), card=self.fake)
        for title in ("A", "B"):
            self.backend.create_spec("plans", _doc_with_tasks(title))
        self.backend.create_spec("plans", _doc_with_tasks("Composite").replace(
            "## Tasks\n\n", "## Tasks\n\n- [ ] S1 One \u2014 spec: #20\n- [ ] S2 Two \u2014 spec: #21\n"
            "- [ ] S3 Gone \u2014 spec: #999\n- [ ] S4 Far \u2014 spec: acme/other#5\n"))
        self.backend.create_spec("plans", _doc_with_tasks("Alone"))
        self.backend.push()
        self.fake.calls.clear()

    def _text(self, sid):
        return self.backend.read_spec(sid)[0]["text"]

    def _write(self, sid, text):
        self.backend.write_spec(self.backend.read_spec(sid)[0], text)

    def _approve(self, sid):
        self._write(sid, set_frontmatter_record(self._text(sid), "approved",
                                                {"by": "human", "date": "2026-01-02"}))

    def _asked(self):
        return [(verb, number, state["title"], state["phase"], state["board"], state["level"],
                 [(m["id"], m["status"]) for m in state["members"]])
                for verb, number, state in self.fake.calls]

    def _rows(self, one="ready", two="not-ready"):
        return [("20", one), ("21", two), ("999", "unreadable"), ("acme/other#5", "unreadable")]

    def test_a_write_that_changes_no_spec_asks_nothing(self):
        self.backend.write_artifact(20, "note.md", "a note\n")
        self.assertNotIn("cardFailures", self.backend.push())
        self.assertEqual([], self._asked())

    def test_a_member_that_moved_asks_for_itself_and_its_epic_once(self):
        self._approve(20)
        self.backend.push()
        self.assertEqual([("update", 20, "A", "plans", "approved", "story", []),
                          ("update", 22, "Composite", "plans", "executing", "feature",
                           self._rows())], self._asked())

    def test_a_leaf_of_no_composite_asks_for_itself(self):
        self._approve(23)
        self.backend.push()
        self.assertEqual([("update", 23, "Alone", "plans", "approved", "story", [])],
                         self._asked())

    def test_a_changed_composite_carries_the_state_of_its_members(self):
        self._approve(20)
        self.backend.push()
        self.fake.calls.clear()
        self._approve(22)
        self.backend.push()
        self.assertEqual([("update", 22, "Composite", "plans", "executing", "feature",
                           self._rows())], self._asked())

    def test_a_composite_and_its_member_changed_together(self):
        self._approve(21)
        self._approve(22)
        self.backend.push()
        self.assertEqual([("update", 21, "B", "plans", "approved", "story", []),
                          ("update", 22, "Composite", "plans", "executing", "feature",
                           self._rows("not-ready", "ready"))], self._asked())

    def test_a_composite_whose_lifecycle_did_not_move_asks_nothing(self):
        self._write(22, self._text(22) + "\n<!-- note -->\n")
        self.backend.push()
        self.assertEqual([], self._asked())

    def test_a_created_spec_asks_for_no_update(self):
        self.backend.create_spec("plans", _doc_with_tasks("New"))
        self.backend.push()
        self.assertEqual(["create"], self.fake.verbs())

    def test_an_archived_member_asks_for_itself_and_the_composite_reads_it(self):
        self.backend.move_spec(self.backend.read_spec(21)[0], "archive")
        self.assertEqual([("update", 21, "B", "archive", "archived", "story", [])], self._asked())
        self.fake.calls.clear()
        self._approve(22)
        self.backend.push()
        self.assertEqual(self._rows("not-ready", "dropped"), self._asked()[0][6])

    def test_a_removed_spec_asks_nothing(self):
        self.backend._store(lambda snapshot: ({"specs/21.md": None}, []), "remove 21")
        self.assertNotIn("specs/21.md", _sh(self.remote, "ls-tree", "-r", "--name-only",
                                            "quenching"))
        self.assertEqual([], self._asked())

    def test_a_provider_that_cannot_be_resolved_fails_each_changed_spec_only(self):
        self.backend.write_artifact(20, "note.md", "a note\n")
        quiet = GitBackend(self.backend.repo_root)
        unresolved = BackendRefusal({"code": "sp-az-no-project", "exit": 2, "message": "none"})
        with mock.patch.object(cards, "resolve_card_client", side_effect=unresolved):
            self.assertNotIn("cardFailures", quiet.push())
        self._approve(20)
        self._approve(22)
        syncing = GitBackend(self.backend.repo_root)
        with mock.patch.object(cards, "resolve_card_client", side_effect=unresolved):
            failures = syncing.push()["cardFailures"]
        self.assertEqual([("sp-card-failed", 20, "sp-az-no-project"),
                          ("sp-card-failed", 22, "sp-az-no-project")],
                         [(f["code"], f["id"], f["cause"]) for f in failures])

    def _reads(self):
        """The `git cat-file` and `git grep` processes one cold sync spends on the cards."""
        syncing = GitBackend(self.backend.repo_root, card=self.fake)
        real, cards_of = syncing._git, syncing._sync_cards
        ran, inside = [], []

        def git(*argv, **kw):
            if inside:
                ran.append(argv[0])
            return real(*argv, **kw)

        def sync_cards(before, after):
            syncing._blob_text.clear()          # the worst case: nothing read on the way here
            inside.append(True)
            try:
                return cards_of(before, after)
            finally:
                inside.clear()

        with mock.patch.object(syncing, "_git", git), \
                mock.patch.object(syncing, "_sync_cards", sync_cards):
            syncing.push()
        return ran.count("cat-file"), ran.count("grep")

    def test_a_write_that_changes_no_spec_reads_no_document(self):
        self.backend.write_artifact(20, "note.md", "a note\n")
        self.assertEqual((0, 0), self._reads())

    def test_a_changed_leaf_that_did_not_move_costs_one_read_and_no_search(self):
        self._write(23, self._text(23) + "\n<!-- note -->\n")
        self.assertEqual((1, 0), self._reads())

    def test_a_moved_leaf_of_no_composite_costs_one_read_and_one_search(self):
        self._approve(23)
        self.assertEqual((1, 1), self._reads())

    def test_a_moved_member_of_one_epic_costs_three_reads_and_one_search(self):
        self._approve(20)
        self.assertEqual((3, 1), self._reads())

    def test_a_changed_composite_costs_one_more_for_its_members(self):
        self._write(22, self._text(22) + "\n<!-- note -->\n")
        self.assertEqual((2, 0), self._reads())


def _epic_doc(title, *members):
    items = "".join(f"- [ ] S{n} Item {n} \u2014 spec: #{sid}\n" for n, sid in enumerate(members, 1))
    return _doc_with_tasks(title).replace("## Tasks\n\n- [ ] 1.1 first\n- [ ] 1.2 second\n",
                                          "## Tasks\n\n" + items)


class EpicCards(GitStoreFixture):
    """A push that moves a member asks the card of each composite that holds it, when its lane
    differs. 20 and 21 are stories; each test creates the composites it needs from 22 on."""

    def setUp(self):
        super().setUp()
        self.fake = FakeCard(next_number=20)
        self.backend = GitBackend(self.clone("a"), card=self.fake)
        for title in ("A", "B"):
            self.backend.create_spec("plans", _doc_with_tasks(title))

    def _epic(self, title, *members):
        self.backend.create_spec("plans", _epic_doc(title, *members))

    def _push(self):
        self.fake.calls.clear()
        result = self.backend.push()
        return [(c[1], c[2]["board"]) for c in self.fake.calls if c[0] == "update"], result

    def _asked(self):
        return [number for number, _ in self._push()[0]]

    def _write(self, sid, edit):
        info = self.backend.read_spec(sid)[0]
        self.backend.write_spec(info, edit(info["text"]))

    def _record(self, sid, name, value):
        self._write(sid, lambda t: set_frontmatter_record(t, name, value))

    def _approve(self, sid):
        self._record(sid, "approved", {"by": "human", "date": "2026-01-02"})

    def _done(self, sid):
        self._write(sid, lambda t: t.replace("---\n", "---\noutcome: done\n", 1))
        self.backend.move_spec(self.backend.read_spec(sid)[0], "archive")

    def test_several_members_in_one_push_ask_their_epic_once(self):
        self._epic("Epic", 20, 21)
        self._push()
        self._approve(20)
        self._approve(21)
        self.assertEqual([20, 21, 22], self._asked())

    def test_an_archived_done_member_that_unblocks_a_sibling_asks_the_epic(self):
        self.backend.create_spec("plans", _epic_doc("Epic", 20, 21).replace(
            "spec: #21", "spec: #21 \u2014 after: S1"))
        self._approve(21)
        self._push()
        self.fake.calls.clear()
        self._done(20)                  # `move_spec` pushes by itself
        self.assertEqual([(20, "archived"), (22, "executing")],
                         [(c[1], c[2]["board"]) for c in self.fake.calls])

    def test_a_member_moved_from_one_epic_to_another_asks_each_once(self):
        self._epic("From", 20)
        self._epic("To", 21)
        self._approve(20)
        self._push()
        self._write(22, lambda t: t.replace("spec: #20", "spec: #999"))
        self._write(23, lambda t: t.replace("spec: #21", "spec: #20"))
        self._record(20, "reviewed", {"date": "2026-01-03"})
        self.assertEqual([20, 22, 23], self._asked())

    def test_an_item_taken_off_asks_the_epic_though_no_member_moved(self):
        self._epic("Epic", 20, 21)
        self._approve(20)
        self._push()
        self._write(22, lambda t: t.replace("- [ ] S1 Item 1 \u2014 spec: #20\n", ""))
        asked, _ = self._push()
        self.assertEqual([22], [n for n, _ in asked])
        self.assertNotEqual("executing", asked[0][1])

    def test_an_epic_and_its_member_changed_together_ask_it_once(self):
        self._epic("Epic", 20)
        self._push()
        self._approve(20)
        self._write(22, lambda t: t + "\n<!-- note -->\n")
        self.assertEqual([20, 22], self._asked())

    def test_a_removed_live_member_asks_the_epic(self):
        self._epic("Epic", 20)
        self._approve(20)
        self._push()
        self.fake.calls.clear()
        self.backend._store(lambda snapshot: ({"specs/20.md": None}, []), "remove 20")
        self.assertEqual([22], [c[1] for c in self.fake.calls])

    def test_every_written_form_of_the_reference_is_found(self):
        self.backend.create_spec("plans", _epic_doc("Bare", 20).replace("spec: #20", "spec:20"))
        self.backend.create_spec("plans", _epic_doc("Wide", 20).replace("spec: #20", "SPEC : 20"))
        self._push()
        self._approve(20)
        self.assertEqual([20, 22, 23], self._asked())

    def test_a_section_edit_and_a_later_tick_search_and_ask_no_epic(self):
        self._epic("Epic", 20)
        self._write(20, lambda t: t.replace("- [ ] 1.1 first", "- [x] 1.1 first"))
        self._approve(20)
        self._push()
        real, ran = self.backend._git, []
        with mock.patch.object(self.backend, "_git",
                               lambda *a, **kw: ran.append(a[0]) or real(*a, **kw)):
            self._write(20, lambda t: t + "\n<!-- note -->\n")
            self._write(20, lambda t: t.replace("- [ ] 1.2 second", "- [x] 1.2 second"))
            self.assertEqual([], self._asked())
        self.assertNotIn("grep", ran)

    def test_an_epic_whose_lane_stays_is_reviewed_or_is_archived_is_not_asked(self):
        self._epic("Stays", 20, 21)
        self._epic("Reviewed", 20)
        self._epic("Archived", 20)
        self._approve(21)
        self._record(23, "reviewed", {"date": "2026-01-03"})
        self.backend.move_spec(self.backend.read_spec(24)[0], "archive")
        self._push()
        self._approve(20)
        self.assertEqual([20], self._asked())

    def test_only_the_direct_holder_of_nested_epics_is_asked(self):
        self._epic("Direct", 20)
        self._epic("Above", 22)
        self._push()
        self._approve(20)
        self.assertEqual([20, 22], self._asked())

    def test_a_failed_epic_request_keeps_the_push_and_is_not_repeated(self):
        self._epic("Epic", 20)
        self._push()
        self._approve(20)
        self.fake.fail_updates = True
        _, result = self._push()
        self.assertEqual("collapsed", result["history"])
        self.assertEqual([("sp-card-failed", 20), ("sp-card-failed", 22)],
                         [(f["code"], f["id"]) for f in result["cardFailures"]])
        self.fake.fail_updates = False
        self._write(20, lambda t: t + "\n<!-- note -->\n")
        self.assertEqual([], self._asked())

    def test_an_unreadable_member_costs_only_its_own_composite_the_card(self):
        self._epic("One", 20)                                               # 22
        self._epic("Two", 20, 21)                                           # 23
        self._push()
        self._approve(20)
        view = self.backend._view()
        bad = view.blobs[self.backend._index(view)[21][1]]
        real = self.backend._texts

        def texts(blobs, *args):
            if bad in blobs:
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
            return real(blobs, *args)

        with mock.patch.object(self.backend, "_texts", texts):
            asked, result = self._push()
        self.assertEqual([20, 22], [n for n, _ in asked])
        self.assertEqual([23], [f["id"] for f in result["cardFailures"]])

    def test_a_failed_holder_search_is_a_card_failure_and_never_a_failed_push(self):
        self._epic("Epic", 20)
        self._push()
        self._approve(20)
        real = self.backend._git

        def git(*argv, **kw):
            return (2, b"", "boom") if argv[0] == "grep" else real(*argv, **kw)

        with mock.patch.object(self.backend, "_git", git):
            asked, result = self._push()
        self.assertEqual("collapsed", result["history"])
        self.assertEqual([20], [n for n, _ in asked])
        self.assertEqual([("sp-card-failed", 20, "sp-git-failed")],
                         [(f["code"], f["id"], f["cause"]) for f in result["cardFailures"]])


class NestedEpicLanes(GitStoreFixture):
    """A member's status in a composite comes from the member's own document, so only the composite
    that holds a moved spec can change lane: what is above it reads a document that did not move."""

    def test_a_member_move_changes_no_lane_above_its_direct_holder(self):
        backend = GitBackend(self.clone("a"), card=FakeCard(next_number=20))
        backend.create_spec("plans", _doc_with_tasks("Member"))              # 20
        backend.create_spec("plans", _epic_doc("Direct", 20))                # 21
        backend.create_spec("plans", _epic_doc("Above", 21))                 # 22
        backend.create_spec("plans", _epic_doc("Top", 22))                   # 23

        def lane(sid):
            info = backend.read_spec(sid)[0]
            keys = [str(i["spec"]) for i in parse_items(info)]
            derived = derive_composition(info, backend.read_specs(keys))
            return board_state_of(info, [{"status": i["status"]} for i in derived["items"]])

        def write(edit):
            info = backend.read_spec(20)[0]
            backend.write_spec(info, edit(info["text"]))

        moves = [
            lambda: write(lambda t: set_frontmatter_record(t, "approved",
                                                           {"by": "human", "date": "2026-01-02"})),
            lambda: write(lambda t: t.replace("- [ ] 1.1 first", "- [x] 1.1 first")),
            lambda: write(lambda t: t.replace("---\n", "---\noutcome: done\n", 1)),
            lambda: backend.move_spec(backend.read_spec(20)[0], "archive"),
        ]
        direct, above = [lane(21)], [(lane(22), lane(23))]
        for move in moves:
            move()
            direct.append(lane(21))
            above.append((lane(22), lane(23)))
        self.assertGreater(len(set(direct)), 1, direct)      # the moves do move the holder
        self.assertEqual([above[0]] * len(above), above)


class CardConfiguration(GitStoreFixture):
    def test_the_card_is_off_unless_a_provider_is_declared(self):
        for card, wanted in ((None, "none"), ({}, "none"), ({"at": "capture"}, "none"), ({"provider": "none"}, "none"),
                             ({"provider": "gitlab"}, "none"), ({"provider": "github"}, "github"), ("github", "github"),
                             ({"provider": "azure-boards", "at": "capture"}, "azure-boards")):
            with self.subTest(card):
                self.assertEqual({"provider": wanted, "at": "capture"}, cards.card_settings({"card": card}))

    def test_a_github_remote_gets_no_card_by_itself(self):
        path = self.clone("a")
        _sh(path, "config", "remote.origin.url", "git@github.com:org/repo.git")
        with mock.patch("quenching.specs.config.load_config", return_value={"provider": "github", "card": {}}):
            self.assertIsNone(cards.resolve_card_client(path))

    def test_the_branch_config_declares_the_card(self):
        from quenching.specs import config as config_mod
        path = self.clone("a")
        import os
        os.makedirs(os.path.join(path, ".claude"), exist_ok=True)
        with open(os.path.join(path, ".claude", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": "git"}, fh)
        GitBackend(self.clone("b"), card=None).write_config(
            {"card": {"provider": "azure-boards", "at": "capture"}})
        self.assertEqual({"provider": "azure-boards", "at": "capture"},
                         config_mod.load_config(path)["card"])


class GitHubTransport(unittest.TestCase):
    def _run(self, calls, reply):
        def fake(cwd, *argv, stdin=None):
            calls.append({"argv": list(argv), "payload": json.loads(stdin) if stdin else None})
            return 0, json.dumps(reply), "", 1
        return mock.patch.object(gh_mod, "_gh_run", fake)

    def _state(self, phase="plans", **extra):
        doc = _doc_with_tasks()
        if phase == "archive":
            doc = set_frontmatter_record(doc, "approved", {"by": "human", "date": "2026-01-02"})
        info = derive_info({"id": 31, "phase": phase}, doc)
        return {**cards.card_state(info), **extra}

    def test_create_is_one_post_with_the_thin_body(self):
        calls = []
        with self._run(calls, {"number": 31}):
            number = cards.GitHubCard("o/r", ".").create(self._state())
        self.assertEqual(31, number)
        self.assertEqual(1, len(calls))
        self.assertEqual(["api", "-X", "POST", "repos/o/r/issues"], calls[0]["argv"][:4])
        body = calls[0]["payload"]["body"]
        self.assertTrue(body.startswith(cards.CARD_MARKER))
        self.assertIn("Tasks 0/2", body)
        self.assertIn("https://github.com/o/r/tree/quenching/specs", body)
        self.assertNotIn("quenching-spec", body)

    def test_update_is_one_patch_with_state_labels_and_the_file_link(self):
        calls = []
        with self._run(calls, {"number": 31}):
            cards.GitHubCard("o/r", ".").update(31, self._state("archive"))
        self.assertEqual(1, len(calls))
        payload = calls[0]["payload"]
        self.assertEqual("closed", payload["state"])
        self.assertIn("spec:approved", payload["labels"])
        self.assertIn("https://github.com/o/r/blob/quenching/specs/archive/31.md",
                      payload["body"])

    def test_close_orphan_is_one_patch_as_not_planned(self):
        calls = []
        with self._run(calls, {"number": 31}):
            self.assertTrue(cards.GitHubCard("o/r", ".").close_orphan(31))
        self.assertEqual({"state": "closed", "state_reason": "not_planned"}, calls[0]["payload"])
        with mock.patch.object(gh_mod, "_gh_run", lambda *a, **k: (1, "", "boom", 1)):
            self.assertFalse(cards.GitHubCard("o/r", ".").close_orphan(31))

    def test_adopting_a_pull_request_is_refused(self):
        calls = []
        with self._run(calls, {"number": 3, "pull_request": {}}):
            with self.assertRaises(BackendRefusal) as caught:
                cards.GitHubCard("o/r", ".").read(3)
        self.assertEqual("sp-card-not-an-issue", caught.exception.err["code"])


class AzureTransport(unittest.TestCase):
    def _run(self, calls, reply):
        def fake(cwd, *argv, stdin=None):
            calls.append(list(argv))
            return 0, json.dumps(reply), ""
        return mock.patch.object(az_mod, "_az_run", fake)

    def _client(self):
        return cards.AzureCard("https://dev.azure.com/org", "TI", ".",
                               placement={"areaPath": "TI\\Area", "iterationPath": "TI\\Sprint"},
                               states={"plans": "Active", "archive": "Closed"})

    def _state(self, phase="plans"):
        return cards.card_state(derive_info({"id": 8, "phase": phase}, _doc_with_tasks()))

    def test_create_uses_the_boards_cli_with_placement_and_never_az_rest(self):
        calls = []
        with self._run(calls, {"id": 8}):
            self.assertEqual(8, self._client().create(self._state()))
        self.assertEqual(1, len(calls))
        argv = calls[0]
        self.assertEqual(["boards", "work-item", "create"], argv[:3])
        self.assertNotIn("rest", argv)
        self.assertEqual("TI\\Area", argv[argv.index("--area") + 1])
        self.assertEqual("TI\\Sprint", argv[argv.index("--iteration") + 1])
        description = argv[argv.index("--description") + 1]
        self.assertIn("quenching-card", description)
        self.assertIn("branch quenching", description)

    def test_a_transition_is_one_update_with_the_declared_state(self):
        calls = []
        with self._run(calls, {"id": 8}):
            self._client().update(8, self._state("archive"))
        self.assertEqual(1, len(calls))
        argv = calls[0]
        self.assertEqual(["boards", "work-item", "update"], argv[:3])
        self.assertNotIn("rest", argv)
        self.assertEqual("Closed", argv[argv.index("--state") + 1])
        self.assertEqual("TI\\Area", argv[argv.index("--area") + 1])


class CompositionCards(unittest.TestCase):
    """The composite's card: level, member list, board lane and predecessor links."""

    def _info(self):
        text = _doc_with_tasks().replace(
            "## Tasks\n\n", "## Tasks\n\n- [ ] S1 Foundation — spec: #9\n")
        return derive_info({"id": 8, "phase": "plans"}, text)

    def _rows(self, status="in-progress"):
        return [{"id": 9, "label": "S1", "title": "Foundation", "status": status}]

    def test_the_state_carries_the_level_the_members_and_the_lane(self):
        state = cards.card_state(self._info(), self._rows())
        self.assertEqual(("feature", "executing"), (state["level"], state["board"]))
        self.assertEqual((0, 1), (state["specs"]["done"], state["specs"]["total"]))
        body = cards.render_card_body(state, None, "branch quenching, specs/8.md")
        self.assertIn("Level: Feature", body)
        self.assertIn("Specs 0/1", body)
        self.assertIn("S1 spec 9 — in-progress: Foundation", body)

    def test_a_member_moving_changes_the_lifecycle_key(self):
        info = self._info()
        self.assertNotEqual(cards.lifecycle_key(info, self._rows("ready")),
                            cards.lifecycle_key(info, self._rows("done")))

    def test_azure_adds_a_predecessor_and_never_a_parent(self):
        calls = []

        def fake(cwd, *argv, stdin=None):
            calls.append(list(argv))
            if "show" in argv:
                return 0, json.dumps({"id": 8}), ""
            return 0, json.dumps({"id": 8}), ""

        client = cards.AzureCard("https://dev.azure.com/org", "TI", ".")
        with mock.patch.object(az_mod, "_az_run", fake):
            client.update(8, cards.card_state(self._info(), self._rows()))
        self.assertEqual(["boards", "work-item", "relation", "add"], calls[-1][:4])
        # `az` resolves the displayed name and refuses the reference name
        self.assertEqual("Predecessor", calls[-1][calls[-1].index("--relation-type") + 1])
        self.assertEqual("9", calls[-1][calls[-1].index("--target-id") + 1])
        self.assertNotIn("Hierarchy-Reverse", " ".join(calls[-1]))

    def test_an_existing_predecessor_is_not_linked_twice(self):
        calls = []

        def fake(cwd, *argv, stdin=None):
            calls.append(list(argv))
            if "show" in argv:
                return 0, json.dumps({"id": 8, "relations": [{
                    "rel": "System.LinkTypes.Dependency-Reverse",
                    "url": "https://dev.azure.com/org/_apis/wit/workItems/9"}]}), ""
            return 0, json.dumps({"id": 8}), ""

        client = cards.AzureCard("https://dev.azure.com/org", "TI", ".")
        with mock.patch.object(az_mod, "_az_run", fake):
            client.update(8, cards.card_state(self._info(), self._rows()))
        self.assertEqual(["boards", "work-item", "update"], calls[0][:3])
        self.assertEqual(["boards", "work-item", "show"], calls[1][:3])
        self.assertEqual(2, len(calls))


class Migration(GitStoreFixture):
    class NativeSource(MemoryBackend):
        """A tracker-shaped source: tags and assignee are native fields, not in the text."""
        name = "github"

        def read_spec(self, spec_id):
            info, err = super().read_spec(spec_id)
            if info and info["id"] == 1:
                info["frontmatter"]["tags"] = ["alpha", "beta"]
                info["frontmatter"]["assignee"] = "ana"
            return info, err

    def _source(self):
        source = self.NativeSource()
        source.create_spec("plans", _doc_with_tasks("One"))
        source.create_spec("plans", _doc_with_tasks("Two"))
        source.create_spec("archive", canonical._case_doc("Old"))
        source.docs[5] = ("plans", _doc_with_tasks("Five"))
        return source

    def _target(self):
        return GitBackend(self.clone("target"), card=None)

    def test_a_dry_run_reads_everything_and_writes_nothing(self):
        target = self._target()
        report = migrate_mod.migrate(self._source(), target, {"subjects": {"s": {}}},
                                     write=False)
        self.assertTrue(report["ok"], report)
        self.assertEqual((4, 3, 1), (report["count"], report["open"], report["closed"]))
        self.assertEqual({"backend": "git"}, report["configChange"]["set"])
        self.assertIsNone(report["configChange"]["card"])
        self.assertEqual([], target.list_specs())
        self.assertEqual("", _sh(self.remote, "branch", "--list", "quenching").strip())

    def test_write_is_one_commit_with_the_same_ids_and_the_config(self):
        target = self._target()
        source = self._source()
        report = migrate_mod.migrate(source, target, {"subjects": {"s": {"name": "S"}},
                                                      "hooks": {"x": 1}}, write=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual([], report["diffs"])
        self.assertEqual(["[skip ci] specs: import 4 specs"], self.remote_log())
        listing = {r["id"]: r["phase"] for r in target.list_specs()}
        self.assertEqual({1: "plans", 2: "plans", 3: "archive", 5: "plans"}, listing)
        self.assertIn("specs/archive/3.md",
                      _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching"))
        branch_config = json.loads(self.remote_file("quenching.json"))["specs"]
        self.assertEqual({"name": "S"}, branch_config["subjects"]["s"])
        self.assertNotIn("hooks", branch_config)
        self.assertNotIn("card", branch_config)
        self.assertEqual("6\n", self.remote_file("specs/.next-id"))

    def test_native_fields_are_reassembled_into_the_frontmatter(self):
        target = self._target()
        migrate_mod.migrate(self._source(), target, {}, write=True)
        text = self.remote_file("specs/1.md")
        self.assertIn('tags: ["alpha", "beta"]', text)
        self.assertIn("assignee: ana", text)
        info, _ = target.read_spec(1)
        self.assertEqual(["alpha", "beta"], info["frontmatter"]["tags"])
        self.assertEqual(self.remote_file("specs/2.md"), _doc_with_tasks("Two"))

    def test_a_rerun_is_idempotent_and_a_conflict_refuses_the_batch(self):
        target = self._target()
        source = self._source()
        migrate_mod.migrate(source, target, {}, write=True)
        migrate_mod.migrate(source, target, {}, write=True)
        self.assertEqual(1, len(self.remote_log()))
        source.docs[2] = ("plans", _doc_with_tasks("Changed"))
        with self.assertRaises(BackendRefusal) as caught:
            migrate_mod.migrate(source, target, {}, write=True)
        self.assertEqual("sp-git-id-taken", caught.exception.err["code"])
        self.assertEqual(1, len(self.remote_log()))

    def test_equality_reports_the_differences_it_finds(self):
        source = self._source()
        infos, _ = migrate_mod.read_front(source)
        other = [dict(i) for i in infos]
        other[0] = derive_info(other[0], other[0]["text"].replace("title: One", "title: Uno"))
        self.assertEqual([{"id": 1, "kind": "differs", "fields": ["title"]}],
                         migrate_mod.diff_fronts(infos, other))
        self.assertEqual([{"id": 3, "kind": "missing-in-target"}],
                         migrate_mod.diff_fronts(infos, infos[:-1]))

    def test_a_declared_card_is_carried_and_an_undeclared_one_stays_undeclared(self):
        self.assertNotIn("card", migrate_mod.migration_config({}, {}))
        for declared, wanted in (({"card": {"at": "capture"}}, {"at": "capture"}),
                                 ({"card": {"provider": "github"}}, {"provider": "github"}),
                                 ({"card": "github"}, "github")):
            with self.subTest(declared):
                self.assertEqual(wanted, migrate_mod.migration_config(declared, {})["card"])
        self.assertEqual("github", migrate_mod.migration_config({}, {"card": "github"})["card"])

    def _cmd(self, **flags):
        args = argparse.Namespace(json=True, to="git", write=False, dry_run=False, **flags)
        buf = io.StringIO()
        path = self.clone("cmd")
        target = GitBackend(path, card=None)
        with mock.patch.object(migrate_mod, "open_source", lambda _r, _n: (self._source(), {})), \
                mock.patch.object(migrate_mod, "open_git_backend", lambda _r: (target, {})), \
                contextlib.redirect_stdout(buf):
            code = migrate_mod.cmd_migrate(args, path, Emitter())
        return code, json.loads(buf.getvalue())

    def test_the_command_is_a_dry_run_by_default(self):
        code, payload = self._cmd()
        self.assertEqual(0, code)
        self.assertTrue(payload["dryRun"])
        self.assertEqual("", _sh(self.remote, "branch", "--list", "quenching").strip())

    def test_the_command_writes_with_write(self):
        args = argparse.Namespace(json=True, to="git", write=True, dry_run=False)
        path = self.clone("cmd2")
        target = GitBackend(path, card=None)
        buf = io.StringIO()
        with mock.patch.object(migrate_mod, "open_source", lambda _r, _n: (self._source(), {})), \
                mock.patch.object(migrate_mod, "open_git_backend", lambda _r: (target, {})), \
                contextlib.redirect_stdout(buf):
            code = migrate_mod.cmd_migrate(args, path, Emitter())
        self.assertEqual(0, code, buf.getvalue())
        self.assertFalse(json.loads(buf.getvalue())["dryRun"])
        self.assertEqual(4, len(target.list_specs()))

    def test_a_missing_destination_refuses(self):
        buf = io.StringIO()
        args = argparse.Namespace(json=True, to=None, write=False, dry_run=False)
        with contextlib.redirect_stdout(buf):
            self.assertEqual(2, migrate_mod.cmd_migrate(args, self.tmp, Emitter()))
        self.assertEqual("sp-local-backend-removed", json.loads(buf.getvalue())["code"])


if __name__ == "__main__":
    unittest.main()
