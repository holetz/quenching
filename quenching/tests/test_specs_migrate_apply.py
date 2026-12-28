"""`migrate --to git` leaves the user and local layers of the configuration where they are
(spec 2862). A real git store on a temporary bare remote and the in-memory source double."""

import json
import os
import argparse
import contextlib
import io
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.output import Emitter
from quenching.specs.commands import migrate as migrate_mod


class Fixture(GitStoreFixture):
    def build(self):
        self.repo = self.clone("a")
        os.makedirs(os.path.join(self.repo, ".agents"), exist_ok=True)
        self.config = os.path.join(self.repo, ".agents", "quenching.json")
        with open(self.config, "w") as handle:
            json.dump({"backend": "git", "specs": {}}, handle)
        store = GitBackend(self.repo)
        store.create_spec("plans", "---\ntitle: One\n---\n\n## Problem\n\np\n")
        store.write_config({})

    def fresh(self):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()


class Scalars(Fixture):
    def test_a_secret_or_an_address_in_a_discarded_value_is_masked(self):
        token, address = "ghp_" + "a1" * 18, "someone" + "@" + "example.org"
        was = {"id": "m1", "name": f"see {token}", "owner": address}
        self.build()
        GitBackend(self.repo).write_config({"milestones": [{"id": "m1", "name": "branch"}]})
        with open(self.config, "w") as handle:
            json.dump({"backend": "github", "specs": {"milestones": [was]}}, handle)
        source = MemoryBackend()
        source.name = "github"
        source.create_spec("plans", GitBackend(self.repo).read_spec(1)[0]["text"])
        said = []
        for as_json, write, accept in ((True, False, False), (False, False, False),
                                       (True, True, False), (True, True, True),
                                       (False, True, True)):
            self.fresh()
            args = argparse.Namespace(to="git", from_="github", json=as_json, write=write, accept_loss=accept)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                    mock.patch.object(migrate_mod, "load_config",
                                      return_value={"backend": "github"}), \
                    mock.patch.object(migrate_mod, "open_source", return_value=(source, None)):
                migrate_mod.cmd_migrate(args, self.repo, Emitter())
            said.append(out.getvalue())
        for answer in said:
            self.assertIn("m1", answer)         # the discarded entry is named in every answer
            self.assertNotIn(token, answer)
            self.assertNotIn(address, answer)


class PersonalLayer(Fixture):
    """The user and local layers are one person's: migration leaves them where they are."""
    MINE = {"milestones": [{"id": "mine-m", "name": "personal-milestone"}],
            "projects": [{"id": "mine-p", "name": "personal-project"}],
            "people": [{"id": "mine-h", "name": "personal-human"}]}

    def personal(self, layer):
        self.build()
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"specs": self.MINE}, handle)
        self.addCleanup(os.unlink, handle.name)
        user = handle.name
        if layer == "local":
            with open(os.path.join(self.repo, ".agents", "quenching.local.json"), "w") as out:
                json.dump({"specs": self.MINE}, out)
            user += ".absent"
        patch = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": user})
        patch.start()
        self.addCleanup(patch.stop)
        self.fresh()

    def left_there(self, report, *more):
        self.assertEqual(sorted(self.MINE), report["personalLayer"])
        said = json.dumps(report) + "".join(more)
        for entry_ in (*self.MINE["milestones"], *self.MINE["projects"], *self.MINE["people"]):
            self.assertNotIn(entry_["name"], said)

    def run_cli(self, **patches):
        args = argparse.Namespace(to="git", write=True, json=False, accept_loss=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.multiple(migrate_mod, **patches):
            migrate_mod.cmd_migrate(args, self.repo, Emitter())
        return out.getvalue()

    def test_towards_git(self):
        for layer in ("user", "local"):
            with self.subTest(layer):
                self.setUp()
                self.personal(layer)
                with open(self.config, "w") as handle:
                    json.dump({"backend": "github", "specs": {}}, handle)
                self.fresh()
                source = MemoryBackend()
                source.name = "github"
                source.create_spec("plans", GitBackend(self.repo).read_spec(1)[0]["text"])
                said = self.run_cli(open_source=lambda root, _n: (source, None))
                self.fresh()
                written = GitBackend(self.repo).read_config()
                for key in self.MINE:
                    self.assertNotIn(key, written)
                    self.assertEqual(1, said.count(f"`{key}` is also in the personal layer"), said)
                    self.assertNotIn(f"remove: {key}", said)
                self.assertNotIn("personal-", said)


if __name__ == "__main__":
    unittest.main()
