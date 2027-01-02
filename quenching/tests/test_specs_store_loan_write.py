"""A host writes nothing to the store, the rank included, whatever the repository declares. Temporary bare remotes
only."""

import json
import os
import subprocess
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import _sh
from test_specs_notes import PEOPLE, Store
from quenching.specs import backends as backends_mod
from quenching.specs import store_loan
from quenching.specs.backends import git as git_mod

SHARED = "refs/quenching/pending/quenching"
HOSTED = "refs/quenching/pending-host/"


def rank(spec, level):
    return ["record", str(spec), "priority", f"--set=level={level}"]


class Hosted(Store):
    """A clone of a store with two specs that grants a host `rank`; the process itself runs as Ana, a `po`, and the
    request is Bruno's unless a test says otherwise."""

    def setUp(self):
        super().setUp()
        self.declare()
        self.root = os.path.realpath(self.a)
        store_loan._ANSWERS.clear()
        self.addCleanup(git_mod._STORES.clear)
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.before = self.tip()

    def declare(self, people=None, **specs):
        document = {"backend": "git", "specs": {
            "people": people or [PEOPLE[0], {**PEOPLE[1], "roles": ["po"]}], "hostWrites": ["rank"], **specs}}
        with open(os.path.join(self.a, ".agents", "quenching.json"), "w") as handle:
            json.dump(document, handle)

    def tip(self):
        return _sh(self.remote, "rev-parse", "refs/heads/quenching").strip()

    def held(self, ref):
        return subprocess.run(["git", "-C", self.a, "rev-parse", "-q", "--verify", ref],
                              capture_output=True, text=True).stdout.strip()

    def host_refs(self):
        return _sh(self.a, "for-each-ref", "--format=%(refname)", HOSTED).split()


class NothingIsWritten(Hosted):
    def test_no_write_is_lent_to_a_host_over_the_branch(self):
        for name in ("host_refusal", "HostWrite"):
            self.assertFalse(hasattr(store_loan, name), name)
        with store_loan.acting("b@example.com", "bruno"), store_loan.writing(("owner", "rank")):
            code, payload = store_loan.verb(self.root, rank(1, 7))
        self.assertNotEqual(0, code, "a write over the branch waits in the clone, so none is open there")
        self.untouched()

    def test_a_rank_under_a_declared_grant_is_refused_and_leaves_every_ref(self):
        with store_loan.acting("b@example.com", "bruno"):
            code, payload = store_loan.verb(self.root, rank(1, 7))
        self.assertNotEqual(0, code, payload)
        self.untouched()

    def untouched(self):
        self.assertEqual((self.before, "", []), (self.tip(), self.held(SHARED), self.host_refs()))


if __name__ == "__main__":
    unittest.main()
