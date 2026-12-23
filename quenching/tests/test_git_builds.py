"""`cq git builds` — only temporary directories: HOME is one too, so nothing of the machine's is
ever listed or removed."""
from __future__ import annotations

import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.git import builds
from test_git import RepoCase, _run


@unittest.skipUnless(builds._supported(), "removal needs directory descriptors")
class Builds(RepoCase):
    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(self.tmp)
        self.home = self._dir("home")
        patch = mock.patch.dict(os.environ, {"HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        self.builds = self._dir("builds")
        self._declare(self.builds)

    def _dir(self, *parts):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def _file(self, *parts, text="x" * 5000):
        path = os.path.join(self.tmp, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pathlib.Path(path).write_text(text, encoding="utf-8")
        return path

    def _declare(self, *paths):
        config = pathlib.Path(self.repo, ".agents", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"buildDirs": list(paths)}}), encoding="utf-8")

    def _entries(self):
        return {os.path.basename(e["path"]): e
                for f in builds.survey(self.repo)["folders"] for e in f["entries"]}

    def _delete(self, *names):
        return builds.delete(self.repo, [os.path.join(self.builds, n) for n in names])

    def _clone(self, name):
        """A build slot: a clone with one pushed commit."""
        origin = self._dir("origin-" + name)
        _run(origin, "init", "-q", "--bare")
        path = self._dir("builds", name)
        _run(path, "init", "-q")
        _run(path, "config", "user.email", "t@example.com")
        _run(path, "config", "user.name", "t")
        self._file("builds", name, "a.txt")
        _run(path, "add", "-A")
        _run(path, "commit", "-qm", "a")
        _run(path, "remote", "add", "origin", origin)
        _run(path, "push", "-q", "origin", "HEAD")
        return path

    def test_nothing_declared_lists_nothing(self):
        self._declare()
        self.assertEqual(builds.survey(self.repo)["folders"], [])

    def test_the_listing_sizes_and_removes_nothing(self):
        kept = self._file("builds", "one", "out.bin")
        entry = self._entries()["one"]
        self.assertGreaterEqual(entry["bytes"], 5000)
        self.assertEqual(entry["blockers"], [])
        self.assertTrue(os.path.exists(kept))

    def test_only_the_named_listed_path_is_removed(self):
        self._file("builds", "one", "deep", "out.bin")
        other = self._file("builds", "two", "out.bin")
        refusal, result = self._delete("one")
        self.assertIsNone(refusal)
        self.assertEqual(result["removed"], [os.path.join(self.builds, "one")])
        self.assertGreaterEqual(result["freedBytes"], 5000)
        self.assertTrue(os.path.exists(other))

    def test_an_unlisted_path_refuses_the_whole_call(self):
        kept = self._file("builds", "one", "out.bin")
        outside = self._file("elsewhere", "f")
        for path in (outside, self.builds, os.path.join(self.builds, "one", "out.bin"),
                     os.path.join(self.builds, "one", "..", "one")):
            refusal, _ = builds.delete(self.repo, [os.path.join(self.builds, "one"), path])
            self.assertEqual(refusal["code"], "git-builds-not-listed", path)
        self.assertTrue(os.path.exists(kept) and os.path.exists(outside))

    def test_dangerous_declarations_are_refused(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.builds, link)
        inside = os.path.join(self.repo, "out")
        os.makedirs(inside)
        for declared in ("/", self.home, self.tmp, self.repo, inside, link, "~"):
            self._declare(declared)
            folder = builds.survey(self.repo)["folders"][0]
            self.assertTrue(folder["refused"], declared)
            self.assertEqual(folder["entries"], [])

    def test_a_symlink_is_never_followed(self):
        outside = self._file("elsewhere", "precious")
        self._dir("builds", "one")
        os.symlink(os.path.dirname(outside), os.path.join(self.builds, "one", "out"))
        os.symlink(os.path.dirname(outside), os.path.join(self.builds, "alias"))
        self.assertEqual(self._entries()["alias"]["blockers"], ["symlink"])
        refusal, result = self._delete("one", "alias")
        self.assertIsNone(refusal)
        self.assertEqual(result["removed"], [os.path.join(self.builds, "one")])
        self.assertTrue(os.path.exists(outside))

    def test_a_pushed_clean_clone_is_removed(self):
        self._clone("slot")
        self.assertEqual(self._entries()["slot"]["blockers"], [])
        self.assertEqual(self._delete("slot")[1]["refused"], [])
        self.assertFalse(os.path.exists(os.path.join(self.builds, "slot")))

    def test_uncommitted_unpushed_and_stashed_work_stays(self):
        dirty = self._clone("dirty")
        self._file("builds", "dirty", "new.txt")
        ahead = self._clone("ahead")
        _run(ahead, "commit", "-qm", "b", "--allow-empty")
        stashed = self._clone("stashed")
        self._file("builds", "stashed", "a.txt", text="changed")
        _run(stashed, "stash")
        hidden = self._clone("hidden")
        _run(hidden, "update-index", "--assume-unchanged", "a.txt")
        entries = self._entries()
        self.assertIn("uncommitted-changes", entries["dirty"]["blockers"])
        self.assertIn("unpushed-commits", entries["ahead"]["blockers"])
        self.assertIn("unpushed-commits", entries["stashed"]["blockers"])
        self.assertIn("changes-hidden-from-status", entries["hidden"]["blockers"])
        result = self._delete("dirty", "ahead", "stashed", "hidden")[1]
        self.assertEqual((result["removed"], len(result["refused"])), ([], 4))
        self.assertTrue(os.path.exists(dirty))

    def test_a_worktree_of_this_repository_and_a_bare_one_stay(self):
        _run(self.repo, "worktree", "add", "-q", "-b", "w", os.path.join(self.builds, "wt"))
        _run(self._dir("builds", "bare"), "init", "-q", "--bare")
        entries = self._entries()
        self.assertEqual(entries["wt"]["blockers"], ["worktree-of-this-repository"])
        self.assertIn("bare-repository", entries["bare"]["blockers"])

    def test_the_recheck_sees_work_that_appeared_after_the_listing(self):
        path = self._clone("slot")
        first = builds.survey
        calls = []

        def survey(cwd, only=None):
            calls.append(1)
            if len(calls) == 2:
                self._file("builds", "slot", "late.txt")
            return first(cwd, only)

        with mock.patch.object(builds, "survey", survey):
            result = self._delete("slot")[1]
        self.assertEqual(result["refused"][0]["blockers"], ["uncommitted-changes"])
        self.assertTrue(os.path.exists(path))

    def test_what_another_user_owns_stays_and_is_reported(self):
        mine = self._file("builds", "one", "mine")
        theirs = self._file("builds", "one", "theirs", "f")
        inode = os.stat(os.path.dirname(theirs)).st_ino
        real = os.stat

        def stat_as_root(*args, **kwargs):
            info = real(*args, **kwargs)
            if info.st_ino != inode or "dir_fd" not in kwargs:
                return info
            values = list(info)
            values[4] = 0 if os.geteuid() else 1
            return os.stat_result(values, {"st_blocks": info.st_blocks})

        with mock.patch.object(builds, "_supported", return_value=True), \
                mock.patch.object(builds.os, "stat", stat_as_root):
            result = self._delete("one")[1]
        self.assertEqual(result["kept"], [os.path.dirname(theirs)])
        self.assertEqual(result["removed"], [])
        self.assertTrue(os.path.exists(theirs))
        self.assertFalse(os.path.exists(mine))


if __name__ == "__main__":
    unittest.main()
