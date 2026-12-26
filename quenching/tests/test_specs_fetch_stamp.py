"""The fetch stamp of a clone lives in its git directory, and the old folder is swept (spec 3116)."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import stat
import tempfile
import time
import unittest
from unittest.mock import patch

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.cache import cache_path
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from test_specs_git_backend import GitStoreFixture, _sh
from test_specs_promote_gate import _document

OLD = time.time() - 3 * 24 * 3600


def _fetches(backend: GitBackend) -> int:
    """How many fetches a first read of `backend` makes."""
    with patch.object(GitBackend, "_fetch", autospec=True, side_effect=GitBackend._fetch) as fetch:
        backend.list_specs("plans")
    return fetch.call_count


class CloneStamp(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.root = self.clone("a")
        GitBackend(self.root).create_spec("plans", _document("- [ ] 1.1 Open\n"))
        self.old = pathlib.Path(cache_path("git"))

    def stamps(self, folder) -> list[str]:
        return [p.name for p in pathlib.Path(folder).glob("quenching-specs-fetched-*.json")]

    def test_two_worktrees_share_the_stamp_and_a_read_inside_the_ttl_does_not_fetch(self):
        other = os.path.join(self.tmp, "wt")
        _sh(self.root, "commit", "--quiet", "--allow-empty", "-m", "base")
        _sh(self.root, "worktree", "add", "--quiet", "--detach", other)
        self.assertEqual(GitBackend(self.root)._stamp_file(), GitBackend(other)._stamp_file())
        self.assertEqual(1, len(self.stamps(os.path.join(self.root, ".git"))))
        self.assertEqual(0, _fetches(GitBackend(other)))
        self.assertEqual([], list(self.old.glob("*.json")))

    def test_past_the_ttl_the_read_fetches_again(self):
        path = pathlib.Path(GitBackend(self.root)._stamp_file())
        path.write_text(json.dumps({"version": git_mod.CACHE_VERSION, "fetchedAt": OLD}))
        self.assertEqual(1, _fetches(GitBackend(self.root)))

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "permission bits do not bind here")
    def test_a_read_only_git_directory_keeps_the_stamp_in_the_user_cache(self):
        folder = os.path.join(self.root, ".git")
        for name in self.stamps(folder):
            os.unlink(os.path.join(folder, name))
        mode = stat.S_IMODE(os.stat(folder).st_mode)
        os.chmod(folder, 0o500)
        self.addCleanup(os.chmod, folder, mode)
        backend = GitBackend(self.root)
        self.assertEqual(self.old, pathlib.Path(backend._stamp_file()).parent)
        self.assertEqual([1], [r["id"] for r in backend.list_specs("plans")])
        self.assertEqual(0, _fetches(GitBackend(self.root)))


class Sweep(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="quenching-sweep-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = self.tmp / "git"
        self.folder.mkdir()

    def put(self, name: str, text: str, when: float = OLD) -> pathlib.Path:
        path = self.folder / name
        path.write_text(text)
        os.utime(path, (when, when))
        return path

    def stamp(self, index: int, when: float = OLD) -> pathlib.Path:
        return self.put(f"{index:032x}.json", json.dumps({"version": 1, "fetchedAt": when}), when)

    def test_only_an_old_file_that_is_a_stamp_by_name_and_content_goes(self):
        gone = self.stamp(1)
        kept = [self.stamp(2, time.time()),
                self.put("notes.json", json.dumps({"version": 1, "fetchedAt": OLD})),
                self.put(f"{3:032x}.json", "not json"),
                self.put(f"{4:032x}.json", json.dumps({"version": 1, "fetchedAt": OLD, "x": 1})),
                self.put(f"{5:032x}.json", json.dumps({"fetchedAt": OLD})),
                self.put(f"{6:032x}.json", json.dumps({"version": 1, "fetchedAt": OLD}) + " " * 200),
                self.put(f"{7:032x}.json", json.dumps({"version": 1, "fetchedAt": time.time()}))]
        (self.folder / f"{8:032x}.json").mkdir()
        git_mod.sweep_old_stamps(str(self.folder))
        self.assertFalse(gone.exists())
        self.assertEqual([], [p.name for p in kept if not p.exists()])
        self.assertTrue((self.folder / f"{8:032x}.json").is_dir())

    @unittest.skipIf(os.name == "nt", "a link needs a privilege there")
    def test_a_link_is_neither_followed_nor_removed(self):
        target = self.tmp / "target.json"
        target.write_text(json.dumps({"version": 1, "fetchedAt": OLD}))
        os.utime(target, (OLD, OLD))
        link = self.folder / f"{9:032x}.json"
        link.symlink_to(target)
        os.utime(link, (OLD, OLD), follow_symlinks=False)
        git_mod.sweep_old_stamps(str(self.folder))
        self.assertTrue(link.is_symlink() and target.exists())
        stamp = self.stamp(1)
        (self.folder / ".swept").unlink()
        alias = self.tmp / "alias"
        alias.symlink_to(self.folder)
        git_mod.sweep_old_stamps(str(alias))
        self.assertTrue(stamp.exists())

    def test_a_call_is_bounded_and_the_folder_is_swept_once(self):
        for index in range(5):
            self.stamp(index)
        with patch.object(git_mod, "SWEEP_MAX", 2), patch.object(git_mod, "SWEEP_BUDGET_S", 60):
            left = []
            for _ in range(3):
                git_mod.sweep_old_stamps(str(self.folder))
                left.append(len(list(self.folder.glob("*.json"))))
        self.assertEqual([3, 1, 0], left)
        self.assertTrue((self.folder / ".swept").exists())
        later = self.stamp(1)
        git_mod.sweep_old_stamps(str(self.folder))
        self.assertTrue(later.exists())

    def test_a_young_stamp_keeps_the_sweep_open(self):
        self.stamp(1, time.time())
        git_mod.sweep_old_stamps(str(self.folder))
        self.assertFalse((self.folder / ".swept").exists())

    def test_a_failure_is_swallowed(self):
        stamp = self.stamp(1)
        with patch.object(git_mod.os, "unlink", side_effect=PermissionError):
            git_mod.sweep_old_stamps(str(self.folder))
        self.assertTrue(stamp.exists())
        self.assertFalse((self.folder / ".swept").exists())
        git_mod.sweep_old_stamps(str(self.tmp / "absent"))


if __name__ == "__main__":
    unittest.main()
