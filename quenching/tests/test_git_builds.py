"""`cq git builds` — only temporary directories: HOME is one too, so nothing of the machine's is
ever listed or removed."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.git import builds
from test_git import RepoCase


@unittest.skipUnless(builds._supported(), "removal needs directory descriptors")
class Builds(RepoCase):
    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(self.tmp)
        self.home = self._dir("home")
        patch = mock.patch.dict(os.environ, {"HOME": self.home,
                                             "XDG_CONFIG_HOME": os.path.join(self.home, ".config")})
        patch.start()
        self.addCleanup(patch.stop)
        for key in [k for k in os.environ if k.startswith("GIT_")]:
            del os.environ[key]
        self.builds = self._dir("builds")
        self._declare(self.builds)

    def _git(self, path, *args):
        """`git -C` on an absolute path of this test's own tree; any failure stops the test."""
        assert os.path.realpath(path).startswith(os.path.realpath(self.tmp) + os.sep), path
        subprocess.run(["git", "-C", path, "-c", "user.email=t@example.com", "-c", "user.name=t",
                        "-c", "protocol.file.allow=always", *args],
                       check=True, capture_output=True, text=True)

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
        self._git(origin, "init", "-q", "--bare")
        path = self._dir("builds", name)
        self._git(path, "init", "-q")
        self._git(path, "config", "user.email", "t@example.com")
        self._git(path, "config", "user.name", "t")
        self._file("builds", name, "a.txt")
        self._git(path, "add", "-A")
        self._git(path, "commit", "-qm", "a")
        self._git(path, "remote", "add", "origin", origin)
        self._git(path, "push", "-q", "origin", "HEAD")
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
        self._git(ahead, "commit", "-qm", "b", "--allow-empty")
        stashed = self._clone("stashed")
        self._file("builds", "stashed", "a.txt", text="changed")
        self._git(stashed, "stash")
        hidden = self._clone("hidden")
        self._git(hidden, "update-index", "--assume-unchanged", "a.txt")
        entries = self._entries()
        self.assertIn("uncommitted-changes", entries["dirty"]["blockers"])
        self.assertIn("unpushed-commits", entries["ahead"]["blockers"])
        self.assertIn("unpushed-commits", entries["stashed"]["blockers"])
        self.assertIn("changes-hidden-from-status", entries["hidden"]["blockers"])
        result = self._delete("dirty", "ahead", "stashed", "hidden")[1]
        self.assertEqual((result["removed"], len(result["refused"])), ([], 4))
        self.assertTrue(os.path.exists(dirty))

    def test_a_worktree_of_this_repository_and_a_bare_one_stay(self):
        self._git(self.repo, "worktree", "add", "-q", "-b", "w", os.path.join(self.builds, "wt"))
        self._git(self._dir("builds", "bare"), "init", "-q", "--bare")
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

    def _super(self, name="slot"):
        """A clean, pushed clone holding a pushed submodule `lib`."""
        lib = self._clone("lib-" + name)
        upstream = os.path.join(self.tmp, "origin-lib-" + name)
        os.rename(lib, os.path.join(self.tmp, "seed-" + name))
        path = self._clone(name)
        self._git(path, "submodule", "add", "-q", upstream, "lib")
        self._git(path, "commit", "-qm", "lib")
        self._git(path, "push", "-q", "origin", "HEAD")
        return path, os.path.join(path, "lib")

    def _assert_kept(self, name, blocker):
        self.assertIn(blocker, self._entries()[name]["blockers"])
        self.assertEqual(self._delete(name)[1]["removed"], [])
        self.assertTrue(os.path.exists(os.path.join(self.builds, name)))

    def _orphan_work(self, lib):
        self._git(lib, "checkout", "-q", "-b", "never-pushed")
        self._git(lib, "commit", "-qm", "work", "--allow-empty")
        self._git(lib, "checkout", "-q", "--detach", "HEAD~1")

    def test_a_clean_clone_with_a_submodule_is_still_removed(self):
        path, _lib = self._super()
        self.assertEqual(self._entries()["slot"]["blockers"], [])
        self._git(path, "submodule", "deinit", "-q", "-f", "lib")
        self.assertEqual(self._entries()["slot"]["blockers"], [])
        self.assertEqual(self._delete("slot")[1]["removed"], [path])

    def test_work_in_a_deinited_submodule_stays(self):
        path, lib = self._super()
        self._orphan_work(lib)
        self._git(path, "submodule", "deinit", "-q", "-f", "lib")
        self._assert_kept("slot", "unpushed-commits")

    def test_work_in_a_removed_submodule_stays(self):
        path, lib = self._super()
        self._file("builds", "slot", "lib", "a.txt", text="stashed")
        self._git(lib, "stash")
        self._git(path, "rm", "-q", "lib")
        self._git(path, "commit", "-qm", "rm lib")
        self._git(path, "push", "-q", "origin", "HEAD")
        self._assert_kept("slot", "unpushed-commits")

    def test_work_in_a_submodule_of_a_linked_worktree_stays(self):
        path, _lib = self._super("main")
        away = os.path.join(self.builds, "linked")
        self._git(path, "worktree", "add", "-q", "--detach", away)
        self._git(away, "submodule", "update", "-q", "--init")
        self._orphan_work(os.path.join(away, "lib"))
        self._git(away, "submodule", "deinit", "-q", "-f", "--all")
        self._assert_kept("linked", "unpushed-commits")
        self._assert_kept("main", "unpushed-commits")

    def test_an_unpushed_tag_stays_and_a_pushed_one_does_not(self):
        path = self._clone("slot")
        self._git(path, "tag", "-a", "v1", "-m", "v1")
        self._assert_kept("slot", "unpushed-tags")
        self._git(path, "push", "-q", "origin", "v1")
        self.assertEqual(self._entries()["slot"]["blockers"], [])

    def test_a_tag_check_keeps_what_it_cannot_ask_and_runs_no_command_of_the_repository(self):
        path = self._clone("slot")
        self._git(path, "tag", "v1")
        self._git(path, "push", "-q", "origin", "v1")
        ran = os.path.join(self.tmp, "ran")
        self._git(path, "config", "remote.origin.uploadpack", f"touch {ran}; git-upload-pack")
        self.assertEqual(self._entries()["slot"]["blockers"], [])
        self.assertFalse(os.path.exists(ran))
        self._git(path, "remote", "set-url", "origin", os.path.join(self.tmp, "nowhere"))
        self._assert_kept("slot", "tags-unverified")

    def test_an_index_lock_stays(self):
        self._clone("slot")
        self._file("builds", "slot", ".git", "index.lock", text="")
        self._assert_kept("slot", "index-lock")

    def test_what_cannot_be_read_keeps_the_folder(self):
        kept = self._file("builds", "one", "f")
        for name, blocker in (("processes_in", "process-lookup-unavailable"),
                              ("_mount_points", "mount-lookup-unavailable")):
            with mock.patch.object(builds, name, return_value=None):
                self._assert_kept("one", blocker)
        self.assertTrue(os.path.exists(kept))

    def test_a_very_deep_tree_is_removed_without_recursion(self):
        deep = self._dir("builds", "deep")
        fd = os.open(deep, os.O_RDONLY)
        for _ in range(1100):
            os.mkdir("d", dir_fd=fd)
            step = os.open("d", os.O_RDONLY, dir_fd=fd)
            os.close(fd)
            fd = step
        os.close(fd)
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(200)
        self.addCleanup(sys.setrecursionlimit, limit)
        refusal, result = self._delete("deep")
        sys.setrecursionlimit(limit)
        self.assertIsNone(refusal)
        self.assertEqual((result["failed"], result["removed"]), ([], [deep]))

    def test_an_unexpected_error_is_reported_after_what_was_removed(self):
        self._file("builds", "one", "f")
        self._file("builds", "two", "f")
        real = builds._remove

        def boom(parent, name, *args):
            if name == "two":
                raise RuntimeError("boom")
            return real(parent, name, *args)

        with mock.patch.object(builds, "_remove", boom):
            result = self._delete("one", "two")[1]
        self.assertEqual(result["removed"], [os.path.join(self.builds, "one")])
        self.assertEqual(result["failed"][0]["path"], os.path.join(self.builds, "two"))
        self.assertIn("boom", result["failed"][0]["error"])

    def test_a_partial_removal_is_named(self):
        self._file("builds", "one", "gone")
        locked = self._dir("builds", "one", "locked")
        self._file("builds", "one", "locked", "f")
        os.chmod(locked, 0o500)
        self.addCleanup(os.chmod, locked, 0o700)
        result = self._delete("one")[1]
        self.assertEqual(result["partial"], [os.path.join(self.builds, "one")])


if __name__ == "__main__":
    unittest.main()
