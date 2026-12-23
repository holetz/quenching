"""The portal's kept answer about a member of another repository (spec 2774): it follows that
repository's store once the background renewal ran, without any fetch on a request."""

import os
import shutil
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_epic_members as fixture
from quenching.common.config import find_repo_root
from quenching.specs import backends as backends_mod
from quenching.specs import members, store_loan
from quenching.specs.backends.git import NO_FETCH_ENV, GitBackend
from quenching.specs.parse.fields import set_frontmatter_key

REF = "holetz/quenching#2"


class KeptAnswerOfAForeignMember(unittest.TestCase):
    def setUp(self):
        fixture.TwoStores.setUp(self)     # its fixture, without running its tests again
        self.local.create_spec("plans", "---\ntitle: Program\ndate: 2026-10-24\n"
                               "workItemType: epic\n---\n\n## Problem\n\nx\n\n" + fixture.EPIC_TASKS)
        self.root = find_repo_root(self.forge)
        backends_mod._BACKEND_CACHE[self.root] = self.local
        # `create` and `getattr`: without the fix these names are absent and the assertions fail
        for name in ("_SIGNATURES", "_USED", "_STARTED", "_FETCHED", "_RUNNING"):
            held = getattr(members, name, set())
            held.clear()
            self.addCleanup(held.clear)
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        self.later = 0.0        # the renewal's clock runs this far ahead: no test sleeps
        for name, value in (("_RENEWED", True),     # what `serve_in_background` sets
                            ("_clock", lambda: time.monotonic() + self.later)):
            patcher = mock.patch.object(members, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.fetches = []
        real = GitBackend._fetch

        def spy(backend, *a, **kw):
            if backend.read_only:
                self.fetches.append(backend.remote_url)
            return real(backend, *a, **kw)

        patcher = mock.patch.object(GitBackend, "_fetch", spy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def renew(self, after=30.0):
        """What the background thread does `after` seconds later."""
        self.later += after
        renew_due = getattr(members, "renew_due", None)
        if renew_due is None:
            return members.refresh_foreign()
        return renew_due(spawn=lambda work: work())

    def sleep_until(self, at):
        """The scheduler thread up to `at` on its clock: it laps when woken or when its timer ends."""
        while True:
            if members._WAKE.is_set():
                members._WAKE.clear()
                wait = members.renew_due(spawn=lambda work: work())
                self.timer = None if wait is None else members._clock() + wait
            elif self.timer is not None and self.timer <= at:
                self.later += max(0.0, self.timer - members._clock())
                members._WAKE.set()
            else:
                self.later += max(0.0, at - members._clock())
                return

    def member(self):
        code, got = store_loan.verb(self.root, ["status", "2"])
        self.assertEqual(0, code, got)
        return next(i["status"] for i in got["composition"]["items"] if i["spec"] == REF)

    def drop_the_member(self):
        info, _ = self.seed.read_spec(2)
        self.seed.write_spec(info, set_frontmatter_key(info["text"], "outcome", "dropped"))
        self.seed.move_spec(self.seed.read_spec(2)[0], "archive")
        self.seed.push()

    def test_a_push_in_the_other_repository_shows_after_the_renewal(self):
        before = self.member()
        self.drop_the_member()
        del self.fetches[:]
        self.assertEqual(before, self.member())
        self.assertEqual([], self.fetches, "a request fetched")
        self.renew()
        self.assertEqual("dropped", self.member())

    def test_a_store_that_stops_answering_is_unread_until_it_answers_again(self):
        before = self.member()
        shutil.move(self.quenching_remote, self.quenching_remote + ".gone")
        self.renew()
        self.assertEqual("unreadable", self.member())
        shutil.move(self.quenching_remote + ".gone", self.quenching_remote)
        del self.fetches[:]
        self.assertEqual("unreadable", self.member())
        self.assertEqual([], self.fetches, "a request fetched")
        self.renew()
        self.assertEqual(before, self.member())

    def test_a_store_unreachable_at_the_first_read_is_fetched_by_the_renewal_only(self):
        shutil.move(self.quenching_remote, self.quenching_remote + ".gone")
        self.assertEqual("unreadable", self.member())
        del self.fetches[:]
        self.assertEqual("unreadable", self.member())
        self.assertEqual([], self.fetches, "a request fetched")
        shutil.move(self.quenching_remote + ".gone", self.quenching_remote)
        self.renew()
        self.assertNotEqual("unreadable", self.member())


    def test_a_push_right_after_the_first_load_shows_by_the_second_poll(self):
        self.timer = None
        members._WAKE.set()     # the thread starts, finds nothing in use and sleeps
        loaded = members._clock()
        self.sleep_until(loaded)
        before = self.member()
        self.sleep_until(loaded + 1)
        self.drop_the_member()
        seen = []
        for poll in (1, 2):     # each a moment before the renewal's own 30 s are up
            self.sleep_until(loaded + 30 * poll - 0.1)
            seen.append(self.member())
        self.assertEqual([before, "dropped"], seen)

    def test_a_slow_remote_in_steady_renewal_is_not_unread(self):
        before = self.member()
        self.renew()
        self.later += 30
        members.used(list(members._FOREIGN))
        members.renew_due(spawn=lambda work: None)      # the next one, still running
        self.later += 27
        self.assertEqual(before, self.member())

    def test_it_is_renewed_while_answers_need_it_and_left_alone_when_idle(self):
        self.member()
        del self.fetches[:]
        for _ in range(5):
            self.renew()
            self.member()
        self.assertEqual(5, len(self.fetches), "one per 30 s in use")
        del self.fetches[:]
        for _ in range(120):    # an hour with no request
            self.renew()
        self.assertLessEqual(len(self.fetches), 2)
        del self.fetches[:]
        self.assertIsNone(self.renew())
        self.assertEqual([], self.fetches)

    def test_the_first_request_after_idle_answers_at_once_and_renews(self):
        before = self.member()
        self.renew(3600)
        self.drop_the_member()
        del self.fetches[:]
        self.assertEqual(before, self.member())
        self.assertEqual([], self.fetches, "a request fetched")
        self.assertTrue(members._WAKE.is_set())
        self.renew(0)
        self.assertEqual("dropped", self.member())

    def test_a_renewal_that_hangs_reads_unread_before_the_next_poll(self):
        self.member()
        held = []
        self.later += 3600
        members.used(list(members._FOREIGN))
        members.renew_due(spawn=held.append)
        members.renew_due(spawn=held.append)
        self.assertEqual(1, len(held), "one renewal at a time per store")
        self.later += 25
        self.assertEqual("unreadable", self.member())
        held[0]()
        self.assertNotEqual("unreadable", self.member())

    def test_a_repository_removed_from_the_epic_stops_being_renewed(self):
        self.member()
        info, _ = self.local.read_spec(2)
        self.local.write_spec(info, info["text"].split("## Tasks")[0])
        self.renew()
        store_loan.verb(self.root, ["status", "2"])
        self.renew(60)
        del self.fetches[:]
        store_loan.verb(self.root, ["status", "2"])
        self.renew()
        self.assertEqual([], self.fetches)

    def test_no_fetch_keeps_both_renewals_off_the_network(self):
        self.member()
        del self.fetches[:]
        with mock.patch.dict(os.environ, {NO_FETCH_ENV: "1"}):
            for _ in range(3):
                self.renew()
                self.member()
            self.assertEqual([], self.fetches)
            own = mock.Mock(spec=["fetch_on_read", "has_local_ref", "refresh_remote"])
            own.has_local_ref.return_value = False
            laps = []
            with mock.patch.object(store_loan.claims, "keep"), \
                    mock.patch.object(store_loan.claims, "refresh", lambda root: laps[0].set()), \
                    mock.patch.object(threading.Thread, "start", autospec=True) as start:
                laps.append(store_loan.keep_fresh(self.root, own))
                start.call_args.args[0]._target()      # one lap of the thread, here
            own.refresh_remote.assert_not_called()


if __name__ == "__main__":
    unittest.main()
