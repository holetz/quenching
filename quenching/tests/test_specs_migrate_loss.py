"""What the move to git leaves alone on a branch that already holds things (spec 2862). A real git
store on a temporary bare remote and the in-memory double: no real host is ever reached."""

import json
import unittest

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import claims
from quenching.specs.activity import now_utc, stamp
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import migrate as migrate_mod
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
