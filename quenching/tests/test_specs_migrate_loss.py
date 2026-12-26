"""`migrate --to github|azure` counts what the destination cannot hold and refuses to write while
anything would be lost (spec 2862). A real git store on a temporary bare remote, and the
in-memory tracker double: no real host is ever reached."""

import argparse
import contextlib
import io
import json
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from test_specs_migrate_github import GitHubDouble
from quenching.common.frontmatter import parse_frontmatter
from quenching.specs import claims
from quenching.specs.activity import now_utc, stamp
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.fields import set_frontmatter_record

NOTE = {"author": None, "agent": True, "subject": "question", "refs": [], "text": "who decides?",
        "replyTo": None, "target": {"kind": "spec", "id": 1}}


def contribution(spec_text="evidence text"):
    return json.dumps({"contributions": [
        {"okr": "o1", "kr": "k1", "status": "valued", "value": 3, "unit": "min",
         "evidence": spec_text, "why": "w", "by": None, "agent": True, "at": "2026-12-01"}],
        "history": []})


class Store(GitStoreFixture):
    def backend(self, name="a"):
        backend = GitBackend(self.clone(name))
        record = set_frontmatter_record(canonical._case_doc("One"), "okr",
                                        {"measured": "1", "date": "2026-12-01"})
        backend.create_spec("plans", record)
        backend.create_spec("plans", canonical._case_doc("Two"))
        return backend

    def fill(self, backend):
        """One of every kind the store holds beside the documents and the elements."""
        backend.write_artifact(1, "okr.json", contribution())
        backend.write_artifact(1, "handoff-x.md", "handoff")
        backend.write_artifact(None, "handoff-y.md", "loose handoff")
        at = stamp(now_utc())
        backend.append_log("notes", at, lambda writer: [{**NOTE, "id": "n1", "at": at},
                                                         {**NOTE, "id": "n2", "at": at}])
        backend.append_log("reads", at, lambda writer: [
            {"id": "r1", "at": at, "note": "n1", "reader": "store", "agent": False}])
        backend.push()
        store = claims.Store(backend.repo_root)
        lease = claims.new_lease("2", "machine/session", None, 60, claims.now())
        self.assertTrue(store.swap("2", store.make(lease), None))
        claims.invalidate()

    def snapshot_of(self):
        return _sh(self.remote, "ls-tree", "-r", "quenching")


class Loss(Store):
    KINDS = {"contributions": 1, "okrRecords": 1, "artifacts": 1, "handoffs": 1, "notes": 2,
             "readMarks": 1, "claims": 1}

    def test_the_dry_run_counts_what_would_be_lost_by_kind(self):
        source = self.backend()
        self.fill(source)
        for profile in (migrate_mod.GITHUB_PROFILE, migrate_mod.AZURE_PROFILE):
            target = GitHubDouble()
            report = migrate_mod.migrate_to_tracker(source, target, profile, write=False)
            loss = report["loss"]
            self.assertEqual(self.KINDS, {k: loss.get(k) for k in self.KINDS}, loss)
            self.assertGreater(loss["events"], 0)
            self.assertEqual(set(self.KINDS) | {"events"}, set(loss))
            self.assertFalse(report["ok"])
            self.assertEqual(0, target.created)

    def test_the_write_refuses_while_anything_would_be_lost(self):
        source = self.backend()
        self.fill(source)
        before = self.snapshot_of()
        target = GitHubDouble()
        with self.assertRaises(BackendRefusal) as caught:
            migrate_mod.migrate_to_github(source, target, write=True)
        self.assertEqual("sp-migrate-data-loss", caught.exception.err["code"])
        self.assertEqual(2, caught.exception.err["loss"]["notes"])
        self.assertEqual(0, target.created)
        self.assertEqual(before, self.snapshot_of())

    def test_an_acknowledged_write_repeats_the_counts_and_drops_the_okr_record(self):
        source = self.backend()
        self.fill(source)
        before = self.snapshot_of()
        dry = migrate_mod.migrate_to_github(source, GitHubDouble(), write=False,
                                            accept_loss=True)
        self.assertTrue(dry["ok"], dry)
        target = GitHubDouble()
        report = migrate_mod.migrate_to_github(source, target, write=True, accept_loss=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(dry["loss"], report["loss"])
        for new in report["idMap"].values():
            info, _ = target.read_spec(new)
            self.assertNotIn("okr", parse_frontmatter(info["text"]))
        self.assertEqual(before, self.snapshot_of())

    def test_a_record_with_no_contribution_file_is_dropped_too(self):
        source = self.backend()
        report = migrate_mod.migrate_to_github(source, GitHubDouble(), write=False)
        self.assertEqual(1, report["loss"]["okrRecords"])

    def test_an_unreadable_element_is_counted(self):
        source = self.backend()
        source.write_artifact(None, "x.md", "x")
        source._store(lambda view: ({"specs/artifacts/_milestones/m1.json": "not json"}, None),
                      "broken", sync=False)
        report = migrate_mod.migrate_to_github(source, GitHubDouble(), write=False)
        self.assertEqual(1, report["loss"]["unreadableElements"])

    def test_the_artifact_language_is_listed_to_be_copied(self):
        source = self.backend()
        source.write_config({"artifactLanguage": "pt-BR"})
        report = migrate_mod.migrate_to_github(source, GitHubDouble(), write=False)
        self.assertEqual("pt-BR", report["configChange"]["specs"]["artifactLanguage"])

    def test_the_command_takes_accept_loss_and_says_the_counts(self):
        source = self.backend()
        self.fill(source)
        args = argparse.Namespace(json=False, to="github", write=True, accept_loss=False)
        for accept, code in ((False, 2), (True, 0)):
            args.accept_loss = accept
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    mock.patch.object(migrate_mod, "load_config",
                                      return_value={"backend": "git"}), \
                    mock.patch.object(migrate_mod, "open_git_backend",
                                      return_value=(source, {})), \
                    mock.patch.object(migrate_mod, "open_github_backend",
                                      return_value=(GitHubDouble(), {})), \
                    mock.patch.object(migrate_mod, "takes_effect", return_value=None):
                got = migrate_mod.cmd_migrate(args, source.repo_root, Emitter())
            said = out.getvalue() + err.getvalue()
            self.assertEqual(code, got, said)
            self.assertIn("notes: 2" if accept else "2 notes", said)


class Import(Store):
    def test_an_import_overwrites_nothing_the_branch_holds(self):
        target = self.backend()
        self.fill(target)
        target._store(lambda view: ({"quenching.json": json.dumps(
            {"other": {"kept": True}, "specs": {"people": [{"id": "ana"}]}})}, None), "config")
        before = {line.split("\t")[1]: line.split()[2]
                  for line in self.snapshot_of().splitlines()}
        target.import_specs([(9, "plans", canonical._case_doc("Nine"))],
                            config={"card": {"provider": "none", "at": "capture"}})
        after = {line.split("\t")[1]: line.split()[2] for line in self.snapshot_of().splitlines()}
        for path, blob in before.items():
            if path in ("quenching.json", "specs/.next-id") or path.startswith("specs/events/"):
                continue
            self.assertEqual(blob, after[path], path)
        held = json.loads(self.remote_file("quenching.json"))
        self.assertEqual({"kept": True}, held.get("other"))

    def test_entries_the_branch_lists_stay_listed(self):
        target = self.backend()
        target.update_element("milestone", "m1", lambda current, specs: (
            {"id": "m1", "name": "One"},
            {**specs, "milestones": [{"id": "m1", "due": "2026-12-31"}]}))
        source = MemoryBackend()
        source.name = "github"
        source.create_spec("plans", target.read_spec(1)[0]["text"])
        report = migrate_mod.migrate(source, target, {}, write=True)
        self.assertEqual([{"id": "m1", "due": "2026-12-31"}],
                         report["branchConfig"]["milestones"])


if __name__ == "__main__":
    unittest.main()
