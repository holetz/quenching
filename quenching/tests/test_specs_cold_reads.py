"""A new process that lists or ranks the open specs reads no archived document (spec 3116)."""
from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.next import _next_front
from quenching.specs.commands.output import Emitter
from test_specs_git_backend import GitStoreFixture
from test_specs_promote_gate import _document

next_module = importlib.import_module("quenching.specs.commands.next")


def _front(backend, root: str) -> dict:
    with patch.object(next_module, "open_backend", return_value=(backend, {})), \
            contextlib.redirect_stdout(io.StringIO()) as out:
        code = _next_front(argparse.Namespace(json=True), root, Emitter())
    assert code == 0, out.getvalue()
    return json.loads(out.getvalue())


class ArchiveStaysUnread(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.root = self.clone("a")
        writer = GitBackend(self.root)
        writer.create_spec("plans", _document("- [ ] 1.1 Open\n"))
        writer.create_spec("plans", _document("- [x] 1.1 Done\n- [ ] 1.2 Open\n"))
        writer.create_spec("archive", _document("- [x] 1.1 Old\n"))
        self.archived = {blob for _, blob in writer.archive_key()}
        self.assertEqual(1, len(self.archived))

    def new_process(self, act):
        """`act(backend)` on a backend that holds nothing, with the blobs it loaded."""
        loaded: set[str] = set()
        real = GitBackend._texts

        def spy(backend, blobs, *args, **kwargs):
            loaded.update(blobs)
            return real(backend, blobs, *args, **kwargs)

        with patch.object(GitBackend, "_texts", spy):
            got = act(GitBackend(self.root))
        return got, loaded

    def test_listing_the_open_specs_loads_no_archived_document(self):
        for _ in range(2):                  # a cold lean cache, then a warm one
            rows, loaded = self.new_process(lambda b: b.list_specs("plans", lean=True))
            self.assertEqual([1, 2], [r["id"] for r in rows])
            self.assertFalse(loaded & self.archived)

    def test_the_other_phases_list_what_they_did(self):
        self.new_process(lambda b: b.list_specs("plans", lean=True))
        everything, loaded = self.new_process(lambda b: b.list_specs(None, lean=True))
        self.assertEqual([1, 2, 3], [r["id"] for r in everything])
        self.assertTrue(loaded >= self.archived)
        archived, _ = self.new_process(lambda b: b.list_specs("archive", lean=True))
        self.assertEqual([r for r in everything if r["phase"] == "archive"], archived)

    def test_the_front_loads_no_archived_document(self):
        got, loaded = self.new_process(lambda b: _front(b, self.root))
        self.assertEqual([2, 1], [c["id"] for c in got["candidates"]])
        self.assertFalse(loaded & self.archived)


class UnreadableCandidate(unittest.TestCase):
    def test_the_front_keeps_the_refusal_of_a_spec_it_cannot_read(self):
        backend = MemoryBackend()
        for _ in range(2):
            backend.create_spec("plans", _document("- [ ] 1.1 Open\n"))
        real = backend.read_spec

        def refuse_the_second(spec_id):
            if str(spec_id) == "2":
                return None, {"code": "sp-fixture-unread", "exit": 2}
            return real(spec_id)

        with patch.object(backend, "read_spec", side_effect=refuse_the_second):
            got = {c["id"]: c for c in _front(backend, ".")["candidates"]}
        self.assertEqual({1: None, 2: "sp-fixture-unread"},
                         {i: c["unreadable"] for i, c in got.items()})
        self.assertEqual("", got[2]["title"])


if __name__ == "__main__":
    unittest.main()
