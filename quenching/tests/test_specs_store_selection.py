"""One spec store, the `quenching` branch, and what is said when a repository still names or still
keeps another (spec 3131), with the real `cq` over the old stores of `_legacy_store`."""
import json
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.config import keeps_git_store, store_declaration


class TheDeclaredStore(unittest.TestCase):
    def test_each_document_answers_one_word(self):
        for document, said, kept in (
                (None, "undeclared", True), ({}, "undeclared", True), ({"backend": None}, "undeclared", True),
                ({"backend": "  "}, "undeclared", True), ({"backend": 3}, "undeclared", True),
                ({"backend": "git"}, "git", True), ({"backend": " git "}, "git", True),
                ({"backend": "github"}, "tracker", False), ({"backend": "azure-boards"}, "tracker", False),
                ({"backend": "files"}, "unknown", False), ({"backend": "gitlab"}, "unknown", False)):
            with self.subTest(json.dumps(document)):
                self.assertEqual((said, kept), (store_declaration(document), keeps_git_store(document)))


if __name__ == "__main__":
    unittest.main()
