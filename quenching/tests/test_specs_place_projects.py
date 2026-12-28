"""`place --batch` takes several projects per spec, in the one commit of the batch (spec 3264)."""

import json
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.specs import backends as backends_mod
from quenching.specs.backends.git import GitBackend

from test_specs_projects import VerbFixture


class SeveralProjects(VerbFixture):
    def setUp(self):
        super().setUp()
        backends_mod._BACKEND_CACHE.clear()
        self.one = self.spec("um")
        for argv in (["milestone-set", "a", "--name", "A"], ["milestone-set", "b", "--name", "B"],
                     ["project-set", "x", "--name", "X"], ["project-set", "y", "--name", "Y"]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        GitBackend(self.path).push()

    def place(self, row):
        return self.cli("place", "--batch", json.dumps([row]))

    def linked(self):
        return {p["id"]: p.get("specs") or [] for p in self.fresh("projects")[1]["projects"]}

    def test_both_of_each_are_written_in_one_commit(self):
        with mock.patch.object(GitBackend, "_push", autospec=True,
                               side_effect=GitBackend._push) as push:
            code, said = self.place({"spec": self.one, "milestones": ["a", "b"],
                                     "projects": ["x", "y"]})
        self.assertEqual((0, 1), (code, push.call_count), said)
        self.assertEqual(["x", "y"], said["placed"][0]["projects"])
        self.assertEqual(["a", "b"], self.fresh("milestone", self.one)[1]["milestones"])
        self.assertEqual({"x": [self.one], "y": [self.one]}, self.linked())

    def test_one_unknown_project_refuses_all_of_it(self):
        tip = self.remote_tip()
        code, said = self.place({"spec": self.one, "milestones": ["a"], "projects": ["x", "nope"]})
        self.assertEqual((2, "sp-unknown-project", tip), (code, said["code"], self.remote_tip()), said)

    def test_project_stays_accepted_beside_projects(self):
        code, said = self.place({"spec": self.one, "project": "x", "projects": ["y", "x"]})
        self.assertEqual((0, ["x", "y"]), (code, said["placed"][0]["projects"]), said)

    def test_projects_that_are_no_ids_are_refused(self):
        code, said = self.place({"spec": self.one, "projects": [1]})
        self.assertEqual((2, "sp-place-invalid"), (code, said["code"]), said)


if __name__ == "__main__":
    unittest.main()
