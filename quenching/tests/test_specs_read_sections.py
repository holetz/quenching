"""`read_sections`: chosen sections of many specs, without handing over, or deriving, a document."""
import unittest
from unittest import mock

import _paths  # noqa: F401
from _bare_store import BareStore
from _store_cases import document
from test_specs_git_backend import GitStoreFixture, _git_spawns

from quenching.specs.backends import tree as tree_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend


def fill(store) -> None:
    for title in ("One", "Two", "Three"):
        store.create_spec("plans", document(title, f"problem of {title}", more="\n## Risks\n\nr\n"))
    store.move_spec(store.read_spec(3)[0], "archive")


class Sections(GitStoreFixture):
    EVERY = {i: {"Problem": f"problem of {title}"} for i, title in ((1, "One"), (2, "Two"), (3, "Three"))}

    def test_the_default_of_the_interface_answers_the_same_from_the_documents(self):
        for store in (BareStore(), MemoryBackend()):
            with self.subTest(store=store.name):
                fill(store)
                self.assertEqual(self.EVERY, store.read_sections(["Problem"]))
                self.assertEqual({3: {"Problem": "problem of Three"}},
                                 store.read_sections(["Problem"], "archive"))

    def test_the_text_of_a_section_is_what_the_document_says(self):
        store = MemoryBackend()
        store.create_spec("plans", document("One", "a\n\n```\n## no heading\n```", more="\n## Odd\n\nz\n"))
        self.assertEqual({1: {"Problem": "a\n\n```\n## no heading\n```", "Odd": "z"}},
                         store.read_sections(["Problem", "Odd", "Design"]))

    def test_git_reads_every_spec_in_one_batch_and_derives_none(self):
        fill(GitBackend(self.clone("a"), card=None))
        store = GitBackend(self.clone("b"), card=None)
        with _git_spawns() as spawns, \
                mock.patch.object(tree_mod, "derive_info", side_effect=AssertionError("derived")):
            self.assertEqual(self.EVERY, store.read_sections(["Problem"]))
        self.assertEqual(1, spawns.count("cat-file"), spawns)


if __name__ == "__main__":
    unittest.main()
