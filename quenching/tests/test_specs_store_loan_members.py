"""The portal's kept answer about a member of another repository (spec 2774): it follows that
repository's store once the background renewal ran, without any fetch on a request."""

import shutil
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_epic_members as fixture
from quenching.common.config import find_repo_root
from quenching.specs import backends as backends_mod
from quenching.specs import members, store_loan
from quenching.specs.backends.git import GitBackend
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
        for cache in (store_loan._ANSWERS, getattr(members, "_SIGNATURES", {})):
            cache.clear()
            self.addCleanup(cache.clear)
        # what `serve_in_background` sets
        patcher = mock.patch.object(members, "_RENEWED", True, create=True)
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

    def renew(self):
        """One lap of the background renewal."""
        def by_hand():
            for store in members._FOREIGN.values():
                store.refresh_remote()

        getattr(members, "refresh_foreign", by_hand)()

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


if __name__ == "__main__":
    unittest.main()
