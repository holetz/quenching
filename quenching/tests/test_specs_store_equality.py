"""Every store answers the same: the one list of cases (`_store_cases.py`) over each of them."""
import datetime
import os
import shutil
import tempfile
import unittest
from itertools import count
from unittest import mock

import _paths  # noqa: F401
import _postgres
import _store_cases
from test_specs_git_backend import GitStoreFixture

from quenching.specs import activity
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.backends.pg_transport import Address
from quenching.specs.backends.postgres import READS, PostgresBackend
from quenching.specs.backends.tree import TreeBackend


class Equality(GitStoreFixture):
    def setUp(self):
        super().setUp()
        for patcher in (mock.patch.dict(os.environ, {"QUENCHING_ACTOR": ""}),
                        mock.patch.object(GitBackend, "_writer", MemoryBackend._writer),
                        mock.patch.object(GitBackend, "_signature", MemoryBackend._signature),
                        mock.patch.object(PostgresBackend, "_writer", MemoryBackend._writer),
                        mock.patch.object(PostgresBackend, "_signature", MemoryBackend._signature)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def git(self) -> _store_cases.Bench:
        """A new remote with two clones. `other` is the second, over what the first one sent."""
        top = tempfile.mkdtemp(dir=self.tmp)
        self.addCleanup(shutil.rmtree, top, True)
        self.remote = os.path.join(top, "remote.git")
        shutil.copytree(os.path.join(self.tmp, "remote.git"), self.remote)
        name = os.path.basename(top)
        store = GitBackend(self.clone(os.path.join(name, "a")), card=None)

        def other():
            store.push()
            return GitBackend(self.clone(os.path.join(name, "b")), card=None)
        return _store_cases.Bench(self, store, other, ("on branch 'quenching'", "the branch",
                                                       "branch 'quenching'"))

    def memory(self) -> _store_cases.Bench:
        store = MemoryBackend()
        return _store_cases.Bench(self, store, lambda: store, ("in the memory store",
                                                               "the memory store"))

    def postgres(self) -> _store_cases.Bench:
        """A repository of its own. `other` is a second connection to it."""
        server, repository = _postgres.server(), _postgres.repository()
        at = Address(server.host, server.database, server.user, server.port, server.password, psql=server.psql)

        def connected():
            store = PostgresBackend(at, repository)
            self.addCleanup(store.close)
            return store
        return _store_cases.Bench(self, connected(), connected, ("in the Postgres store", "the Postgres store"),
                                  stale="sp-pg-stale-write")

    def run_case(self, case, store: str):
        ticks = count()
        start = datetime.datetime(2027, 1, 1, 12, tzinfo=datetime.timezone.utc)
        with mock.patch.object(activity, "now_utc",
                               lambda: start + datetime.timedelta(microseconds=next(ticks))):
            return case(getattr(self, store)())

    def test_every_case_over_every_store(self):
        for case in _store_cases.CASES:
            with self.subTest(case=case.__name__):
                self.assertEqual(self.run_case(case, "git"), self.run_case(case, "memory"))

    def test_every_case_over_postgres(self):
        _postgres.server()
        for case in _store_cases.CASES:
            with self.subTest(case=case.__name__):
                memory, postgres = self.run_case(case, "memory"), self.run_case(case, "postgres")
                if case is _store_cases.refusals_of_a_document:
                    memory = memory[1:]         # the lost race, which each of the two says in its own words
                self.assertEqual(memory, postgres)

    def test_the_rules_are_inherited_and_not_written_again(self):
        """The fake gives a transport: a rule it overrides is a rule two stores may answer apart."""
        rules = {name for name, held in vars(TreeBackend).items()
                 if callable(held) and not name.startswith("_")}
        self.assertEqual(set(), rules & set(vars(MemoryBackend)))
        # Postgres runs the rules that read over one revision, and reads chosen sections without the rest.
        again = {name for name in rules & set(vars(PostgresBackend))
                 if getattr(vars(PostgresBackend)[name], "__wrapped__", None) is not vars(TreeBackend)[name]}
        self.assertEqual({"read_sections", "kept_by_heads", "read_notice"} & rules, again)
        self.assertLessEqual(set(READS), rules)


if __name__ == "__main__":
    unittest.main()
