"""`migrate --to git` does not drop configuration in silence (spec 2862). A real git store on a
temporary bare remote and in-memory doubles."""

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

import _paths  # noqa: F401
from test_specs_migrate_loss import Store
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter


def tracker():
    source = MemoryBackend()
    source.name = "github"
    source.create_spec("plans", "---\ntitle: One\n---\n\n## Problem\n\np\n")
    return source


class ToGit(Store):
    FILE = {"milestones": [{"id": "m1", "due": "2026-12-31", "extra": "x"},
                           {"id": "mSrcOnly", "due": "2027-01-01"}],
            "flow": {"minSamples": 3}, "people": [{"id": "ana"}],
            "artifactLanguage": "pt-BR", "mystery": 1}

    def target(self):
        target = GitBackend(self.clone("a"))
        target.write_config({"milestones": [{"id": "m1", "due": "2026-01-01"}]})
        return target

    def test_the_dry_run_names_what_the_branch_replaces(self):
        report = migrate_mod.migrate(tracker(), self.target(), dict(self.FILE), write=False)
        self.assertEqual({"configEntries": 1}, report["loss"])
        self.assertEqual([{"key": "milestones", "id": "m1",
                           "values": self.FILE["milestones"][0]}], report["discarded"])
        self.assertFalse(report["ok"])

    def test_the_write_refuses_naming_the_values_and_writes_nothing(self):
        target = self.target()
        tip = self.remote_tip()
        with self.assertRaises(BackendRefusal) as caught:
            migrate_mod.migrate(tracker(), target, dict(self.FILE), write=True)
        self.assertEqual("sp-migrate-data-loss", caught.exception.err["code"])
        self.assertIn("2026-12-31", caught.exception.err["message"])
        self.assertEqual(tip, self.remote_tip())

    def test_entries_only_the_file_holds_are_written_and_only_carried_keys_may_go(self):
        report = migrate_mod.migrate(tracker(), self.target(), dict(self.FILE), write=True,
                                     accept_loss=True)
        held = json.loads(self.remote_file("quenching.json"))["specs"]
        self.assertEqual([{"id": "m1", "due": "2026-01-01"},
                          {"id": "mSrcOnly", "due": "2027-01-01"}], held["milestones"])
        self.assertEqual(["flow", "people"], report["configChange"]["remove"])
        self.assertEqual(["artifactLanguage", "milestones", "mystery"],
                         report["configChange"]["keep"])

    def test_a_scalar_the_branch_holds_differently_is_named(self):
        target = self.target()
        target.write_config({"flow": {"minSamples": 9}})
        report = migrate_mod.migrate(tracker(), target, {"flow": {"minSamples": 3}}, write=False)
        self.assertEqual([{"key": "flow", "values": {"minSamples": 3}}], report["discarded"])
        self.assertNotIn("flow", report["configChange"]["remove"])

    def test_a_shadowing_element_names_the_values_of_the_file(self):
        target = GitBackend(self.clone("a"))
        target.update_element("milestone", "m1", lambda current, specs: (
            {"id": "m1", "due": "2026-01-01"}, specs))
        report = migrate_mod.migrate(tracker(), target,
                                     {"milestones": [self.FILE["milestones"][0]]}, write=False)
        self.assertEqual(self.FILE["milestones"][0], report["discarded"][0]["values"])

    def test_the_command_prints_the_values_and_takes_accept_loss(self):
        target = self.target()
        args = argparse.Namespace(json=False, to="git", write=False, accept_loss=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(migrate_mod, "load_config", return_value={"backend": "github"}), \
                mock.patch.object(migrate_mod, "repository_specs", return_value=dict(self.FILE)), \
                mock.patch.object(migrate_mod, "open_source", return_value=(tracker(), {})), \
                mock.patch.object(migrate_mod, "open_git_backend", return_value=(target, {})):
            self.assertEqual(1, migrate_mod.cmd_migrate(args, target.repo_root, Emitter()))
        said = out.getvalue()
        for needle in ("2026-12-31", '"extra": "x"', "--accept-loss", "keep: artifactLanguage"):
            self.assertIn(needle, said)
        self.assertNotIn("the branch's wins", said)
        target.write_config({**target.read_config(), "artifactLanguage": "en"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(migrate_mod, "load_config", return_value={"backend": "github"}), \
                mock.patch.object(migrate_mod, "repository_specs", return_value=dict(self.FILE)), \
                mock.patch.object(migrate_mod, "open_source", return_value=(tracker(), {})), \
                mock.patch.object(migrate_mod, "open_git_backend", return_value=(target, {})):
            migrate_mod.cmd_migrate(args, target.repo_root, Emitter())
        self.assertIn('artifactLanguage: the branch says "en" and the file "pt-BR"; '
                      "the branch's wins", out.getvalue())


if __name__ == "__main__":
    unittest.main()
