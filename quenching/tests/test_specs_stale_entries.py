"""A clone that read the store before another one removed an entry never writes it back, and
`--remove` of what is not there refuses. Two clones over one temporary git store."""

import contextlib
import json
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_okrs as okrs
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import okrs as okrs_cmd
from quenching.specs.commands import plan, projects

_DROP = object()


class Race(okrs.VerbFixture):
    def seed(self, key: str, value) -> None:
        GitBackend(self.path).update_config(lambda specs: {**specs, key: value})
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()

    @contextlib.contextmanager
    def elsewhere(self, module, key: str, value=_DROP):
        """Another clone changes `specs.<key>` right after this one read its configuration."""
        self.clones = getattr(self, "clones", 0) + 1
        other = GitBackend(self.clone(f"other{self.clones}"))
        real, done = module.load_config, []

        def read_then_race(*args, **kwargs):
            cfg = real(*args, **kwargs)
            if not done:
                done.append(True)
                other.update_config(lambda specs: {
                    **{k: v for k, v in specs.items() if k != key},
                    **({} if value is _DROP else {key: value})})
            return cfg
        with mock.patch.object(module, "load_config", read_then_race):
            yield

    def declared(self, key: str):
        self.clones = getattr(self, "clones", 0) + 1
        return GitBackend(self.clone(f"fresh{self.clones}")).read_config().get(key)

    def element_ids(self, kind: str) -> list[str]:
        return sorted(e["id"] for e in GitBackend(self.clone("els")).list_elements(kind)[0])

    def test_milestone_order_writes_back_no_removed_entry(self):
        self.seed("milestones", [{"id": "a"}, {"id": "b"}])
        with self.elsewhere(plan, "milestones"):
            code, said = self.cli("milestone-order", "a")
        self.assertEqual((2, "sp-unknown-milestone"), (code, said.get("code")), said)
        self.assertEqual((None, []), (self.declared("milestones"), self.element_ids("milestone")))

    def test_milestone_set_writes_back_no_removed_entry(self):
        self.seed("milestones", [{"id": "a", "name": "old"}, {"id": "b"}])
        with self.elsewhere(plan, "milestones"):
            code, said = self.cli("milestone-set", "a", "--due", "2027-01-01")
        self.assertEqual((0, True, None), (code, said["created"], said["milestone"].get("name")),
                         said)
        self.assertIsNone(self.declared("milestones"))

    def test_an_old_format_milestone_removed_meanwhile_is_refused(self):
        self.seed("milestones", [{"id": "a b"}, {"id": "c d"}])
        with self.elsewhere(plan, "milestones", [{"id": "c d"}]):
            code, said = self.cli("milestone-set", "a b", "--due", "2027-01-01")
        self.assertEqual((2, "sp-unknown-milestone"), (code, said.get("code")), said)
        self.assertEqual([{"id": "c d"}], self.declared("milestones"))

    def test_removing_a_milestone_another_clone_removed_is_refused(self):
        for ident in ("a", "a b"):
            self.seed("milestones", [{"id": ident}, {"id": "keep"}])
            # Distinct from what this clone would write: two identical commits are one.
            kept = [{"id": "keep", "name": "theirs"}]
            with self.elsewhere(plan, "milestones", kept):
                code, said = self.cli("milestone-set", ident, "--remove")
            self.assertEqual((2, "sp-unknown-milestone"), (code, said.get("code")), said)
            self.assertEqual(kept, self.declared("milestones"))

    def test_okr_set_writes_back_no_removed_entry(self):
        self.seed("okrs", [{"id": "o1", "name": "um"}, {"id": "o2", "name": "dois"}])
        with self.elsewhere(okrs_cmd, "okrs"):
            code, said = self.cli("okr-set", "o1", "--name", "n")
        self.assertEqual(0, code, said)
        self.assertEqual((None, ["o1"]), (self.declared("okrs"), self.element_ids("okr")))

    def test_project_set_writes_back_no_removed_entry(self):
        self.seed("projects", [{"id": "p1", "name": "um", "specs": ["7"]},
                               {"id": "p2", "name": "dois"}])
        with self.elsewhere(projects, "projects"):
            code, said = self.cli("project-set", "p1", "--name", "n")
        self.assertEqual((0, []), (code, said["project"].get("specs", [])), said)
        self.assertIsNone(self.declared("projects"))

    def test_the_repository_file_still_stands_in_for_a_key_the_store_lacks(self):
        with open(pathlib.Path(self.path, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"backend": "git", "specs": {"milestones": [{"id": "f", "name": "file"},
                                                                  {"id": "g"}]}}, fh)
        code, said = self.cli("milestone-set", "f", "--due", "2027-01-01")
        self.assertEqual((0, "file"), (code, said["milestone"]["name"]), said)
        self.assertEqual([{"id": "g"}], self.declared("milestones"))

    def test_removing_what_a_project_does_not_link_is_refused_and_writes_nothing(self):
        self.assertEqual(0, self.cli("milestone-set", "m1", "--name", "M")[0])
        self.assertEqual(0, self.cli("project-set", "p1", "--name", "n",
                                     "--add-milestones", "m1")[0])
        tip = self.remote_tip()
        for argv in (["--remove", "99"], ["--remove-milestones", "m1,no"],
                     ["--remove", "99", "--name", "outro"]):
            code, said = self.cli("project-set", "p1", *argv)
            self.assertEqual((2, "sp-not-linked"), (code, said.get("code")), (argv, said))
        self.assertEqual(tip, self.remote_tip())

    def test_removing_a_linked_milestone_names_the_projects(self):
        self.assertEqual(0, self.cli("milestone-set", "m1", "--name", "M")[0])
        self.assertEqual(0, self.cli("project-set", "p1", "--name", "n",
                                     "--add-milestones", "m1")[0])
        code, said = self.cli("milestone-set", "m1", "--remove")
        self.assertEqual((0, ["p1"]), (code, said.get("linkedBy")), said)
        self.assertEqual(["p1"], self.element_ids("project"))


if __name__ == "__main__":
    unittest.main()
