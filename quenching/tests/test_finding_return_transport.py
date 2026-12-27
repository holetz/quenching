"""The transport of a returned finding (spec 3132): a temporary repository that is no clone fetches
the store branch and pushes one element back, with `GitBackend` as it is. Every remote is a local
bare repository reached by `file://`."""

import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import elements
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend

NEUTRAL = "quenching <quenching@localhost>"
MIDNIGHT = "2026-12-26T00:00:00+0000"
HELD, SENT, OTHER = "20261225-00000001", "20261226-0000000a", "20261226-0000000b"
SENT_PATH = elements.element_path("finding", SENT)


def finding(ident):
    return {"id": ident, "title": ident, "status": {"state": "open"}}


def add(backend, ident):
    backend.update_element("finding", ident, lambda _current, _specs: (finding(ident), None))


class Transport(GitStoreFixture):
    def setUp(self):
        super().setUp()
        pause = mock.patch.object(git_mod.random, "uniform", return_value=0)
        pause.start()
        self.addCleanup(pause.stop)
        self.writer = GitBackend(self.clone("writer"))
        for title in ("One", "Two"):
            self.writer.create_spec("plans", canonical._case_doc(title))
        info, _ = self.writer.read_spec(2)
        self.writer.move_spec(info, "archive")
        self.writer.write_artifact(1, "notes.md", "# Ação\n")
        self.writer.push()
        add(self.writer, HELD)
        self.before = self.files()

    def files(self):
        """`path -> mode, type and sha` of every file of the remote branch."""
        rows = _sh(self.remote, "ls-tree", "-r", "-z", "quenching").split("\0")
        return {path: entry for entry, _, path in (row.partition("\t") for row in rows) if path}

    def temporary(self):
        """`GitBackend` over a new repository outside every other one, with the neutral identity
        and none of the person's git configuration."""
        base = tempfile.mkdtemp(dir=self.tmp)
        home, repo = os.path.join(base, "home"), os.path.join(base, "repo")
        os.mkdir(home)
        name, email = NEUTRAL[:-1].split(" <")
        patcher = mock.patch.dict(os.environ, {
            "HOME": home, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
               for what, value in (("NAME", name), ("EMAIL", email), ("DATE", MIDNIGHT))}})
        patcher.start()
        self.addCleanup(patcher.stop)
        _sh(base, "init", "--quiet", "--template=", "--object-format=sha1", repo)
        _sh(repo, "remote", "add", "origin", pathlib.Path(self.remote).as_uri())
        return GitBackend(repo, card=None)

    def signed(self, *parents):
        """The tip is the neutral author's, at midnight UTC, over `parents`."""
        shown = _sh(self.remote, "log", "-1", "--format=%an <%ae>%n%cn <%ce>%n%aI%n%cI%n%P",
                    "quenching").split("\n")
        day = [stamp.replace("Z", "+00:00") for stamp in shown[2:4]]
        self.assertEqual([NEUTRAL, NEUTRAL, *["2026-12-26T00:00:00+00:00"] * 2, " ".join(parents)],
                         [*shown[:2], *day, shown[4]])

    def sound(self):
        run = subprocess.run(["git", "fsck", "--full", "--strict"], cwd=self.remote,
                             capture_output=True, text=True)
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)

    def kept(self, *added):
        """Every file the remote had is there as it was, and nothing but `added` is new."""
        after = self.files()
        self.assertEqual(set(self.before) | set(added), set(after))
        self.assertEqual(self.before, {path: after[path] for path in self.before})
        self.sound()

    def test_one_element_is_pushed_and_every_other_file_stays(self):
        backend = self.temporary()
        add(backend, SENT)
        self.kept(SENT_PATH)
        self.signed()
        self.assertEqual(elements.render(finding(SENT)), self.remote_file(SENT_PATH))
        self.assertEqual(("collapsed", 1), (backend.last_sync["history"],
                                            backend.last_sync["attempts"]))

    def test_the_fetch_brings_every_object_with_no_filter(self):
        backend = self.temporary()
        tip = backend._fetch()
        self.assertEqual(self.remote_tip(), tip)
        listed = _sh(backend.repo_root, "rev-list", "--objects", "--missing=print", tip)
        self.assertNotIn("?", [line[:1] for line in listed.splitlines()])
        config = _sh(backend.repo_root, "config", "--local", "--list")
        self.assertNotIn("promisor", config)
        self.assertNotIn("partialclonefilter", config)

    def test_a_second_writer_in_between_is_retried_and_its_file_kept(self):
        backend, real, moved = self.temporary(), GitBackend._push, []

        def push(this, *args, **kw):
            if this is backend and not moved:
                moved.append(True)
                add(GitBackend(self.writer.repo_root), OTHER)
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push):
            add(backend, SENT)
        self.assertEqual(2, backend.last_sync["attempts"])
        self.kept(SENT_PATH, elements.element_path("finding", OTHER))
        self.signed()

    def test_a_remote_that_refuses_the_forced_update_gets_a_child_commit(self):
        _sh(self.remote, "config", "receive.denyNonFastForwards", "true")
        tip, backend = self.remote_tip(), self.temporary()
        add(backend, SENT)
        self.assertEqual("appended", backend.last_sync["history"])
        self.kept(SENT_PATH)
        self.signed(tip)


if __name__ == "__main__":
    unittest.main()
