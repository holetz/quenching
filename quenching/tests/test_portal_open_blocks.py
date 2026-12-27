"""The inherited blocks a borrowed read derives are kept while the store stands (spec 3246). One portal process stays
up; every write is another process's, unsent in its own clone or pushed from another one and fetched."""
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_git_backend import GitStoreFixture
from quenching.specs import members, store_loan
from quenching.specs.backends import open_backend
from quenching.specs.backends.git import GitBackend

CQ = str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq")
STORY = "---\ntitle: Story {n}\ndate: 2026-01-01\n---\n\n## Problem\n\nx\n"


def _id(path):
    """The id in the path `create_spec` answers, `quenching:specs/<id>.md`."""
    return pathlib.PurePosixPath(path).stem


class AKeptPortal(GitStoreFixture):
    def setUp(self):
        super().setUp()
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        self.a, self.b = self.clone("a"), self.clone("b")
        for path in (self.a, self.b):
            os.makedirs(os.path.join(path, ".agents"))
            with open(os.path.join(path, ".agents", "quenching.json"), "w") as handle:
                handle.write('{"backend": "git"}')
        seed = GitBackend(self.a)
        self.story, other = (_id(seed.create_spec("plans", STORY.format(n=n))) for n in (1, 2))
        self.epic = _id(seed.create_spec("plans", "---\ntitle: E\ndate: 2026-01-01\nlevel: epic\n---\n\n## Tasks\n\n"
                                         f"- [ ] S1 a — spec: #{self.story}\n- [ ] S2 b — spec: #{other}\n"))
        seed.push()

    def write(self, clone, *argv, stdin=None):
        run = subprocess.run([sys.executable, CQ, "specs", "--root", clone, *argv], input=stdin,
                             capture_output=True, text=True)
        self.assertEqual(0, run.returncode, run.stderr + run.stdout)

    def held(self):
        """The reason the story is held by, as the portal reads it now; None when nothing holds it."""
        with store_loan.one_read(self.a):
            code, data = store_loan.verb(self.a, ["status", self.story])
        self.assertEqual(0, code, data)
        return (data.get("openBlock") or {}).get("reason")

    def walk(self, clone, arrive):
        self.assertIsNone(self.held())
        for argv, stdin, want in (
                (("discover", self.epic, "blocked: first"), None, "first"),
                (("discover", self.epic, "unblocked: decided"), None, None),
                (("discover", self.epic, "blocked: second"), None, "second"),
                (("section", self.epic, "Discoveries", "--write"), "- none — removed\n", None)):
            with self.subTest(argv=argv, stdin=stdin):
                self.write(clone, *argv, stdin=stdin)
                arrive()
                said = self.held()
                self.assertEqual(want is None, said is None, said)
                self.assertIn(want or "", said or "")

    def test_a_local_unsent_write_shows_on_the_next_read(self):
        tip = self.remote_tip()
        self.walk(self.a, lambda: None)
        self.assertEqual(tip, self.remote_tip(), "nothing was sent: the pending commit alone changed")

    def test_a_fetched_write_shows_on_the_next_read(self):
        store_loan.hold(self.a, open_backend(self.a)[0])

        def arrive():
            GitBackend(self.b).push()
            store_loan.refresh(self.a)
        GitBackend(self.b).refresh_remote()
        self.walk(self.b, arrive)

    def test_one_state_is_derived_once_and_a_write_derives_fresh(self):
        self.write(self.a, "discover", self.epic, "blocked: first")
        with mock.patch.object(members, "inherited_blocks", wraps=members.inherited_blocks) as derived:
            for argv in (["status", self.story], ["list"], ["status", self.epic]):
                self.assertEqual(0, store_loan.verb(self.a, argv)[0])
            self.assertEqual(1, derived.call_count)
            backend = open_backend(self.a)[0]
            members.open_blocks(backend)
            members.open_blocks(backend)
            self.assertEqual(3, derived.call_count, "outside a borrowed read nothing is kept")


if __name__ == "__main__":
    unittest.main()
