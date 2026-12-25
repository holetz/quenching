"""`migrate --to github|azure` reads the remote before it moves anything, refuses a configuration
that would have no effect and an open conflict, and does not call equal what changed meanwhile
(spec 2939). A real git store on a temporary bare remote and the in-memory tracker double."""

import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from test_specs_migrate_github import GitHubDouble
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter


class HookedDouble(GitHubDouble):
    """Calls `hook` as the `at`-th creation starts."""

    def __init__(self, at=0, hook=None):
        super().__init__()
        self.at, self.hook = at, hook

    def create_spec(self, phase, text):
        if self.created + 1 == self.at:
            self.hook()
        return super().create_spec(phase, text)


class Fixture(GitStoreFixture):
    def build(self):
        self.a = GitBackend(self.clone("a"))
        for title in ("One", "Two", "Three"):
            self.a.create_spec("plans", canonical._case_doc(title))
        self.a.push()
        return self.a

    def other(self):
        return GitBackend(os.path.join(self.tmp, "b") if os.path.isdir(
            os.path.join(self.tmp, "b")) else self.clone("b"))

    def edit(self, backend, spec_id, mark, sync=True):
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + f"\n{mark}\n")
        if sync:
            backend.push()

    def run_migrate(self, *, write=True, target=None, provider=("github", "github.com"),
                    to="github", as_json=True):
        args = argparse.Namespace(json=as_json, to=to, write=write, thin_open_cards=False,
                                  accept_loss=True)
        self.target = target or GitHubDouble()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(migrate_mod, "load_config", lambda _r: {"backend": "git"}), \
                mock.patch.object(migrate_mod, "open_git_backend", lambda _r: (self.a, {})), \
                mock.patch.object(migrate_mod, "open_github_backend",
                                  lambda _r: (self.target, {})), \
                mock.patch.object(migrate_mod, "open_azure_backend",
                                  lambda _r: (self.target, {})), \
                mock.patch.object(migrate_mod, "detect_provider", lambda _r: provider), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = migrate_mod.cmd_migrate(args, self.a.repo_root, Emitter())
        self.said = out.getvalue() + err.getvalue()
        return code, json.loads(out.getvalue()) if as_json else out.getvalue()


class Freshness(Fixture):
    def test_what_another_clone_sent_is_migrated(self):
        self.build()
        self.a.read_spec(1)              # the cache is fresh
        other = self.other()
        self.edit(other, 1, "NEW TEXT")
        other.create_spec("plans", canonical._case_doc("Four"))
        other.push()
        code, payload = self.run_migrate()
        self.assertEqual((0, 4), (code, payload["count"]), payload)
        info, _ = self.target.read_spec(payload["idMap"]["1"])
        self.assertIn("NEW TEXT", info["text"])

    def test_a_remote_that_is_down_refuses_the_dry_run_and_the_write(self):
        self.build()
        _sh(self.a.repo_root, "remote", "set-url", "origin", os.path.join(self.tmp, "gone.git"))
        for write in (False, True):
            code, payload = self.run_migrate(write=write)
            self.assertEqual((2, "sp-git-fetch-failed"), (code, payload["code"]), payload)
            self.assertEqual(0, self.target.created)

    def test_a_change_during_the_run_is_named_and_is_not_equal(self):
        self.build()
        other = self.other()

        def change():
            self.edit(other, 1, "LATE", sync=False)
            info, _ = other.read_spec(2)
            other.move_spec(info, "archive")
            other.create_spec("plans", canonical._case_doc("Four"))
            other.push()

        code, payload = self.run_migrate(target=HookedDouble(2, change))
        self.assertEqual(1, code, payload)
        self.assertEqual([{"id": 1, "change": "edited"}, {"id": 2, "change": "archived"},
                          {"id": 4, "change": "added"}], payload["changedDuringRun"]["specs"])

    def test_a_remote_gone_by_the_end_leaves_the_equality_unproved(self):
        self.build()
        gone = os.path.join(self.tmp, "gone.git")
        code, payload = self.run_migrate(target=HookedDouble(
            3, lambda: _sh(self.a.repo_root, "remote", "set-url", "origin", gone)))
        self.assertEqual((1, "sp-git-fetch-failed"), (code, payload["recheck"]["code"]), payload)
        self.assertEqual(3, len(payload["idMap"]))

    def test_unsent_writes_migrate_and_are_named(self):
        self.build()
        self.edit(self.a, 2, "UNSENT", sync=False)
        for write in (False, True):
            code, payload = self.run_migrate(write=write)
            self.assertEqual((0, [2]), (code, payload["unsent"]["specs"]), payload)
        info, _ = self.target.read_spec(payload["idMap"]["2"])
        self.assertIn("UNSENT", info["text"])

    def test_a_store_never_pushed_migrates(self):
        self.a = GitBackend(self.clone("a"))
        self.a._store(lambda view: ({"specs/1.md": canonical._case_doc("Local")}, None),
                      "local", sync=False)
        code, payload = self.run_migrate(as_json=False)
        self.assertEqual(0, code, self.said)
        self.assertIn("unsent", payload)
        self.assertEqual(1, self.target.created)

    def test_a_conflict_refuses_the_dry_run_and_the_write_with_the_way_out(self):
        self.build()
        self.edit(self.a, 1, "MINE", sync=False)
        self.edit(self.other(), 1, "THEIRS")
        for write in (False, True):
            code, payload = self.run_migrate(write=write)
            self.assertEqual((2, "sp-git-stale-write"), (code, payload["code"]), payload)
            self.assertIn("cq specs push --drop", payload["message"])
            self.assertEqual(0, self.target.created)


class Effect(Fixture):
    def test_a_backend_the_remote_overrides_refuses_before_creating(self):
        self.build()
        for write in (False, True):
            for to, provider in (("azure", ("github", "github.com")),
                                 ("github", ("azure-boards", "dev.azure.com")),
                                 ("github", (None, "gitlab.com")), ("azure", (None, None))):
                code, payload = self.run_migrate(write=write, to=to, provider=provider)
                self.assertEqual((2, "sp-migrate-config-no-effect"), (code, payload["code"]),
                                 (to, provider, payload))
                self.assertEqual(0, self.target.created)

    def test_an_ssh_alias_of_the_destinations_shape_takes_the_declared_backend(self):
        with mock.patch.object(migrate_mod, "detect_provider", lambda _r: (None, "work")), \
                mock.patch.object(migrate_mod, "origin_remote", lambda _r: "git@work:o/r.git"):
            self.assertIsNone(migrate_mod.takes_effect(".", "github"))
            self.assertIsNotNone(migrate_mod.takes_effect(".", "azure-boards"))


if __name__ == "__main__":
    unittest.main()
