"""The address of a task's commit page comes from `origin`, without any user or password of it (spec 3035)."""
import json
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_marcos as marcos_case
from quenching.common.remote import commit_base, github_slug, is_github
from quenching.specs import store_loan


#: A password with a raw `/`, in each shape, on each host and transport.
LEAKS = tuple(template.format(password) for password in ("pa/SECRETTOK", "/SECRETTOK", "12/SECRETTOK")
              for template in ("https://u:{}@github.com/o/r", "https://u:{}@dev.azure.com/org/p/_git/r",
                               "https://u:{}@org.visualstudio.com/_git/r", "ssh://u:{}@github.com/o/r",
                               "ssh://u:{}@ssh.dev.azure.com/v3/org/p/r", "u:{}@github.com:o/r",
                               "u:{}@vs-ssh.visualstudio.com:v3/org/p/r"))


class CommitBase(unittest.TestCase):
    def test_github_in_every_form_is_one_https_base(self):
        for remote in ("git@github.com:Owner/repo.git", "ssh://git@ssh.github.com:443/Owner/repo",
                       "https://github.com/Owner/repo.git", "https://me:secret-token@github.com/Owner/repo/"):
            with self.subTest(remote=remote):
                self.assertEqual(commit_base(remote), "https://github.com/Owner/repo/commit/")

    def test_ssh_on_port_443_gives_owner_and_name(self):
        for remote in ("ssh://git@ssh.github.com:443/o/n.git", "ssh://git@ssh.github.com:443/o/n"):
            with self.subTest(remote=remote):
                self.assertEqual(github_slug(remote), "o/n")

    def test_the_default_port_of_the_scheme_names_the_repository(self):
        for remote in ("https://github.com:443/o/n", "http://github.com:80/o/n", "ssh://git@github.com:22/o/n",
                       "ssh://git@ssh.github.com:22/o/n", "https://u:t@github.com:443/o/n.git"):
            with self.subTest(remote=remote):
                self.assertEqual(github_slug(remote), "o/n")
        for remote in ("ssh://git@ssh.github.com:2222/o/n", "ssh://git@github.com:443/o/n",
                       "https://github.com:8443/o/n"):
            with self.subTest(remote=remote):
                self.assertEqual(github_slug(remote), "")
        self.assertEqual(github_slug("git@github.com:443/n"), "443/n")  # the scp form has no port

    def test_the_forge_name_in_the_path_or_query_of_another_host_is_not_github(self):
        for remote in ("https://evil.example/a@github.com/o/n", "http://evil.example/x?y=@github.com:o/n",
                       "https://evil.example/@github.com/o/n.git", "evil.example:a@github.com/o/n",
                       "https://evil.example/github.com/o/n"):
            with self.subTest(remote=remote):
                self.assertFalse(is_github(remote))
                self.assertEqual(github_slug(remote), "")
        self.assertEqual(github_slug("https://github.com/o/n?u=github.com/x/y"), "")

    def test_another_host_a_bracket_or_a_second_at_gives_no_repository(self):
        for remote in ("ssh://git@example.com:443/o/n", "ssh://git@ssh.github.com.example.com:443/o/n",
                       "ssh://git@[ssh.github.com]:443/o/n", "git@github.com:o/n[1]",
                       "ssh://git@x@ssh.github.com:443/o/n", "git@x@github.com:o/n"):
            with self.subTest(remote=remote):
                self.assertEqual(github_slug(remote), "")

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

    def test_a_password_with_a_raw_slash_never_becomes_a_name(self):
        for remote in LEAKS:
            with self.subTest(remote=remote):
                self.assertEqual(commit_base(remote), "")

    def test_a_name_with_a_character_it_cannot_hold_gets_no_link(self):
        for remote in ("https://dev.azure.com/org/pro%40ject/_git/r", "https://dev.azure.com/org/p/_git/r%3Ax",
                       "https://dev.azure.com/org/a%2Fb/_git/r", "git@ssh.dev.azure.com:v3/org/p@x/r",
                       "git@ssh.dev.azure.com:v3/org/p/r:x", "https://dev.azure.com/or%40g/p/_git/r",
                       "https://github.com/o:x/r", "https://github.com/o/r%40x", "git@github.com:o/r@x",
                       "https://token-SECRETTOK@vs-ssh.visualstudio.com/p/_git/r"):
            with self.subTest(remote=remote):
                self.assertEqual(commit_base(remote), "")


class SpecRead(marcos_case.MarcosCase):
    def test_the_detail_names_the_commit_pages_of_origin_without_its_password(self):
        remote = "https://me:secret-token@github.com/Owner/repo.git"
        with mock.patch.object(store_loan, "origin_url", return_value=remote):
            data = self.tasks.spec(self.ctx, {"id": self.story})
        self.assertEqual(data["commit_base"], "https://github.com/Owner/repo/commit/")
        self.assertNotIn("secret-token", json.dumps(data, default=str))

    def test_no_read_of_a_story_feature_or_epic_carries_a_password_of_origin(self):
        reads = [(self.tasks.spec, ident) for ident in (self.story, self.feature, self.epic)]
        reads += [(self.tasks.epic, ident) for ident in (self.feature, self.epic)]
        for remote in LEAKS:
            with mock.patch.object(store_loan, "origin_url", return_value=remote):
                for read, ident in reads:
                    with self.subTest(remote=remote, read=read.__name__, spec=ident):
                        data = read(self.ctx, {"id": ident})
                        self.assertNotIn("SECRETTOK", json.dumps(data, default=str))
                        self.assertEqual(data.get("commit_base", ""), "")

    def test_an_origin_on_another_host_names_none(self):
        self.assertEqual(self.tasks.spec(self.ctx, {"id": self.story})["commit_base"], "")


if __name__ == "__main__":
    unittest.main()
