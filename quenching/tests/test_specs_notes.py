"""Notes between agents and managers (spec 2792): the store's line-by-line union of the
append-only logs. Temporary bare remotes only."""

import unittest
from unittest import mock

import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching.specs import notes as model
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend


def _row(text: str):
    return lambda writer: [{"id": f"{text}-{writer}", "at": "2026-01-02T00:00:00Z",
                            "subject": "risk", "target": {"kind": "milestone", "id": "m1"},
                            "text": text}]


class Union(GitStoreFixture):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(git_mod, "FETCH_TTL_S", 0),
                      mock.patch.object(GitBackend, "_writer", lambda self: "0" * 12)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_two_clones_sharing_a_file_keep_both_lines(self):
        a, b = self.clone("a"), self.clone("b")
        GitBackend(a).append_log("notes", "2026-01-02T00:00:00Z", _row("a"))
        GitBackend(b).append_log("notes", "2026-01-02T00:00:00Z", _row("b"))
        GitBackend(a).push()
        GitBackend(b).push()
        held = model.parse_notes(GitBackend(self.clone("c")).read_log("notes"))
        self.assertEqual(["a", "b"], sorted(n["text"] for n in held))


if __name__ == "__main__":
    unittest.main()
