"""The block `migrate --to github` prints, applied exactly as printed, keeps every entry the reads
showed before, or names what it drops before any write (spec 2862). A real git store on a
temporary bare remote and the in-memory tracker double."""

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
from test_specs_migrate_github import GitHubDouble
from quenching.specs import backends as backends_mod
from quenching.specs import okrs, projects
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.output import Emitter
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.config import load_config

LIST_KEYS = ("people", "teams", "areas", "milestones", "okrs", "projects")
KINDS = {"milestones": "milestone", "okrs": "okr", "projects": "project"}


def entry(key, ident, name):
    out = {"id": ident, "name": name}
    if key == "areas":
        out.update(team="t0", globs=[f"{ident}/**"])
    return out


class Fixture(GitStoreFixture):
    def build(self, file_specs, branch_specs, elements=()):
        self.repo = self.clone("a")
        os.makedirs(os.path.join(self.repo, ".agents"), exist_ok=True)
        self.config = os.path.join(self.repo, ".agents", "quenching.json")
        with open(self.config, "w") as handle:
            json.dump({"backend": "git", "specs": file_specs}, handle)
        store = GitBackend(self.repo)
        store.create_spec("plans", "---\ntitle: One\n---\n\n## Problem\n\np\n")
        store.write_config(branch_specs)
        for kind, item in elements:
            store.update_element(kind, item["id"], lambda current, specs: (dict(item), specs))

    def fresh(self):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()

    def reads(self) -> dict:
        """`{key: {id: entry}}` of every list, as a command shows it."""
        self.fresh()
        cfg = load_config(self.repo)
        held = {key: [] for key in KINDS}
        if cfg["backend"] == "git":
            store = GitBackend(self.repo)
            held = {key: store.list_elements(kind)[0] for key, kind in KINDS.items()}
        shown = {**{key: cfg[key] for key in LIST_KEYS},
                 "okrs": okrs.with_elements(cfg["okrs"], held["okrs"]),
                 "projects": projects.with_elements(cfg["projects"], held["projects"])}
        return {key: {e["id"]: e for e in value} for key, value in shown.items()}

    def report(self) -> dict:
        self.fresh()
        return migrate_mod.migrate_to_github(GitBackend(self.repo), GitHubDouble(), write=False)

    def apply(self, change):
        with open(self.config) as handle:
            document = json.load(handle)
        document.update(change["set"])
        document.update(change.get("topLevel", {}))
        document.setdefault("specs", {}).update(change.get("specs", {}))
        with open(self.config, "w") as handle:
            json.dump(document, handle)

    def check(self, key, file_specs, branch_specs, elements=()):
        self.build(file_specs, branch_specs, elements)
        before = self.reads()
        report = self.report()
        named = [(row["key"], row["values"]) for row in report.get("discarded", [])]
        dropped = [values for where, values in named if where == key]
        if named:
            self.fresh()
            with self.assertRaises(BackendRefusal) as caught:
                migrate_mod.migrate_to_github(GitBackend(self.repo), GitHubDouble(), write=True)
            self.assertIn(json.dumps(dropped[0], ensure_ascii=False), caught.exception.err["message"])
        self.apply(report["configChange"])
        after = self.reads()
        for ident, was in before[key].items():
            now = after[key].get(ident, {})
            self.assertEqual(was.get("name"), now.get("name"), (key, ident, after[key]))
        for item in file_specs.get(key, []):
            if after[key].get(item["id"], {}).get("name") != item["name"]:
                self.assertIn(item, dropped, (key, item, after[key]))
        return before, after, dropped


class Applied(Fixture):
    """One test per list key and place it is declared."""


def _case(key, scenario, side):
    def test(self):
        mine, theirs = entry(key, "f1", "file"), entry(key, "b1", "branch")
        if scenario == "same_id":
            theirs = entry(key, "f1", "branch")
        base = {"teams": [entry("teams", "t0", "Zero")]} if key == "areas" else {}
        file_specs = {**base, **({} if scenario == "branch_only" else {key: [mine]})}
        branch_specs, held = dict(base), []
        if scenario != "file_only":
            if side == "element":
                held = [(KINDS[key], theirs)]
            else:
                branch_specs[key] = [theirs]
        before, after, dropped = self.check(key, file_specs, branch_specs, held)
        self.assertTrue(before[key], (key, before))
        self.assertEqual([mine] if scenario == "same_id" else [], dropped)
    return test


for _key in LIST_KEYS:
    for _scenario in ("file_only", "branch_only", "different_ids", "same_id"):
        setattr(Applied, f"test_{_key}_{_scenario}_list", _case(_key, _scenario, "list"))
for _key in KINDS:
    for _scenario in ("branch_only", "different_ids", "same_id"):
        setattr(Applied, f"test_{_key}_{_scenario}_element", _case(_key, _scenario, "element"))


class Scalars(Fixture):
    def test_a_value_the_block_replaces_is_named(self):
        file_specs = {"artifactLanguage": "pt-BR", "tagCatalog": {"a": "file"}, "mystery": 1,
                      "flow": {"minSamples": 3}}
        self.build(file_specs, {"artifactLanguage": "en", "tagCatalog": {"b": "branch"},
                                "mystery": 2, "flow": {"minSamples": 3}})
        report = self.report()
        self.assertEqual({"artifactLanguage": "pt-BR", "tagCatalog": {"a": "file"}, "mystery": 1},
                         {r["key"]: r["values"] for r in report["discarded"]})

    def test_a_top_level_key_of_the_file_is_not_written_over(self):
        self.build({}, {})
        self.fresh()
        GitBackend(self.repo)._store(lambda view: ({"quenching.json": json.dumps(
            {"shared": {"x": 2}, "specs": {}})}, None), "config")
        with open(self.config, "w") as handle:
            json.dump({"backend": "git", "shared": {"x": 1}}, handle)
        report = self.report()
        self.assertNotIn("topLevel", report["configChange"])
        self.assertEqual([{"key": "shared", "values": {"x": 2}}], report["discarded"])

    def test_the_artifact_language_a_tracker_does_not_read_is_named(self):
        self.build({}, {"artifactLanguage": "pt-BR"})
        self.assertEqual(["artifactLanguage"], self.report()["configChange"]["notRead"])

    def test_a_secret_or_an_address_in_a_discarded_value_is_masked(self):
        token, address = "ghp_" + "a1" * 18, "someone" + "@" + "example.org"
        was = {"id": "m1", "name": f"see {token}", "owner": address}
        self.build({"milestones": [was]}, {}, [("milestone", {"id": "m1", "name": "branch"})])
        report = self.report()
        self.fresh()
        with self.assertRaises(BackendRefusal) as caught:
            migrate_mod.migrate_to_github(GitBackend(self.repo), GitHubDouble(), write=True)
        for said in (json.dumps(report), json.dumps(caught.exception.err)):
            self.assertNotIn(token, said)
            self.assertNotIn(address, said)
        row = report["discarded"][0]
        self.assertEqual(("milestones", "m1"), (row["key"], row["id"]))


class PersonalLayer(Fixture):
    """The user and local layers are one person's: migration leaves them where they are."""
    MINE = {"milestones": [{"id": "mine-m", "name": "personal-milestone"}],
            "projects": [{"id": "mine-p", "name": "personal-project"}],
            "people": [{"id": "mine-h", "name": "personal-human"}]}

    def personal(self, layer):
        self.build({}, {})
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

    def run_cli(self, to, **patches):
        args = argparse.Namespace(to=to, write=to == "git", json=False, accept_loss=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.multiple(migrate_mod, **patches):
            migrate_mod.cmd_migrate(args, self.repo, Emitter())
        return out.getvalue()

    def test_towards_a_tracker(self):
        for layer in ("user", "local"):
            with self.subTest(layer):
                self.setUp()
                self.personal(layer)
                # The fixture's `origin` is a local path, where the printed backend has no effect.
                said = self.run_cli("github", takes_effect=lambda root, backend: None,
                                    open_github_backend=lambda root: (GitHubDouble(), None))
                for key in self.MINE:
                    self.assertEqual(1, said.count(f"`{key}` is also in the personal layer"), said)
                for entries in self.MINE.values():
                    self.assertNotIn(entries[0]["name"], said)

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
                said = self.run_cli("git", open_source=lambda root, _n: (source, None))
                self.fresh()
                written = GitBackend(self.repo).read_config()
                for key in self.MINE:
                    self.assertNotIn(key, written)
                    self.assertEqual(1, said.count(f"`{key}` is also in the personal layer"), said)
                    self.assertNotIn(f"remove: {key}", said)
                self.assertNotIn("personal-", said)


if __name__ == "__main__":
    unittest.main()
