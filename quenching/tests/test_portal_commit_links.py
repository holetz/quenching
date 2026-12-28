"""The address of a task's commit page comes from `origin`, without any user or password of it (spec 3035)."""
import json
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_marcos as marcos_case
from quenching.common.remote import commit_base
from quenching.specs import store_loan


class CommitBase(unittest.TestCase):
    def test_github_in_every_form_is_one_https_base(self):
        for remote in ("git@github.com:Owner/repo.git", "ssh://git@ssh.github.com:443/Owner/repo",
                       "https://github.com/Owner/repo.git", "https://me:secret-token@github.com/Owner/repo/"):
            with self.subTest(remote=remote):
                self.assertEqual(commit_base(remote), "https://github.com/Owner/repo/commit/")

    def test_azure_devops_in_every_form_is_one_https_base(self):
        for remote in ("git@ssh.dev.azure.com:v3/org/My%20Project/repo",
                       "https://me:secret-token@dev.azure.com/org/My%20Project/_git/repo",
                       "https://org.visualstudio.com/My%20Project/_git/repo"):
            with self.subTest(remote=remote):
                self.assertEqual(commit_base(remote), "https://dev.azure.com/org/My%20Project/_git/repo/commit/")

    def test_any_other_remote_gets_no_link(self):
        for remote in ("", "git@gitlab.com:o/r.git", "https://github.example.com/o/r.git", "git@work:o/r.git",
                       "git@work-azure:v3/org/project/repo", "/srv/git/r.git", "https://github.com/only-owner"):
            with self.subTest(remote=remote):
                self.assertEqual(commit_base(remote), "")


class SpecRead(marcos_case.MarcosCase):
    def test_the_detail_names_the_commit_pages_of_origin_without_its_password(self):
        remote = "https://me:secret-token@github.com/Owner/repo.git"
        with mock.patch.object(store_loan, "origin_url", return_value=remote):
            data = self.tasks.spec(self.ctx, {"id": self.story})
        self.assertEqual(data["commit_base"], "https://github.com/Owner/repo/commit/")
        self.assertNotIn("secret-token", json.dumps(data, default=str))

    def test_an_origin_on_another_host_names_none(self):
        self.assertEqual(self.tasks.spec(self.ctx, {"id": self.story})["commit_base"], "")


if __name__ == "__main__":
    unittest.main()
