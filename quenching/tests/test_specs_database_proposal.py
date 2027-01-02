"""The repository name proposed from `origin` for a `_git` path on any host (no server)."""
import unittest

import _paths  # noqa: F401

from quenching.specs.commands.database import proposed_repository


class AzureDevOpsServer(unittest.TestCase):
    def test_a_git_path_proposes_project_and_repository(self):
        for url, name in (("http://tfs:8080/tfs/DefaultCollection/Shop/_git/widgets", "Shop/widgets"),
                          ("https://tfs.example.test/Collection/Shop/_git/widgets.git", "Shop/widgets"),
                          ("ssh://tfs.example.test:22/tfs/Collection/Shop/_git/widgets", "Shop/widgets"),
                          ("git@tfs.example.test:Collection/Shop/_git/widgets", "Shop/widgets"),
                          ("https://tfs.example.test/_git/widgets", "widgets/widgets"),
                          ("https://tfs.example.test/Collection/My%20Shop/_git/widgets", None),
                          ("git@github.com:acme/widgets.git", "acme/widgets"),
                          ("https://dev.azure.com/org/project/_git/widgets", "project/widgets")):
            with self.subTest(url):
                self.assertEqual(name, proposed_repository(url))


if __name__ == "__main__":
    unittest.main()
