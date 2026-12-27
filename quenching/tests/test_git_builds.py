"""`cq git builds` — only temporary directories: HOME is one too, so nothing of the machine's is
ever listed or removed."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.git import builds
from quenching.specs.backends.memory import MemoryBackend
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

    def _git_config(self, path, key, value):
        self._git(path, "config", "--local", key, value)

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

    def _snapshot(self, root):
        found = {}
        for where, dirs, files in os.walk(root):
            for name in dirs + files:
                path = os.path.join(where, name)
                info = os.lstat(path)
                data = None
                if name in files and not os.path.islink(path):
                    data = pathlib.Path(path).read_bytes()
                found[path] = (info.st_mtime_ns, info.st_mode, data)
        return found

    def test_a_tag_on_a_pushed_commit_does_not_block(self):
        path = self._clone("slot")
        self._git(path, "tag", "light")
        self._git(path, "tag", "-a", "v1", "-m", "v1")
        self.assertEqual(self._entries()["slot"]["blockers"], [])

    def test_a_commit_only_a_tag_reaches_stays(self):
        for name, args in (("light", ()), ("annotated", ("-a", "-m", "t"))):
            path, lib = self._super(name)
            self._git(lib, "commit", "-qm", "work", "--allow-empty")
            self._git(lib, "tag", *args, "only-here")
            self._git(lib, "checkout", "-q", "--detach", "HEAD~1")
            self._git(path, "submodule", "deinit", "-q", "-f", "lib")
            self._assert_kept(name, "unpushed-commits")
            clone = self._clone("plain-" + name)
            self._git(clone, "commit", "-qm", "work", "--allow-empty")
            self._git(clone, "tag", *args, "only-here")
            self._git(clone, "reset", "-q", "--hard", "HEAD~1")
            self._assert_kept("plain-" + name, "unpushed-commits")

    def test_no_git_call_of_this_verb_can_reach_a_remote(self):
        path, _lib = self._super()
        self._git(path, "tag", "v1")
        ran = os.path.join(self.tmp, "ran")
        self._git(path, "remote", "set-url", "origin", "ssh://example.invalid/x")
        real, seen = subprocess.run, []

        def run(argv, *args, **kwargs):
            if argv[0] == "git":
                seen.append((argv, kwargs.get("env"), kwargs.get("cwd")))
            return real(argv, *args, **kwargs)

        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": f"touch {ran}; false"}), \
                mock.patch.object(subprocess, "run", run):
            self._entries()
            self._delete("slot")
        self.assertFalse(os.path.exists(ran))
        self.assertTrue(seen)
        for argv, env, cwd in seen:
            rest = argv[1:]
            while rest[0].startswith("-"):
                rest = rest[2:] if rest[0] == "-c" else rest[1:]
            if rest[:2] == ["remote", "get-url"]:
                # the config loader reading this project's own remote address, never a found one
                self.assertFalse(cwd.startswith(self.builds), argv)
                continue
            self.assertIn(rest[0], {"rev-parse", "config", "status", "ls-files", "rev-list",
                                    "diff-index", "worktree"}, argv)
            if rest[0] == "worktree":
                self.assertEqual(rest[1], "list")
            elif cwd.startswith(self.builds):
                self.assertEqual((env["GIT_ALLOW_PROTOCOL"], env["GIT_NO_LAZY_FETCH"]),
                                 ("", "1"), argv)

    def test_the_listing_changes_no_byte_and_runs_nothing_the_repository_names(self):
        path, lib = self._super()
        ran = os.path.join(self.tmp, "ran")
        hooks = self._dir("builds", "slot", ".git", "my-hooks")
        for name in ("post-index-change", "fsmonitor"):
            hook = self._file("builds", "slot", ".git", "my-hooks", name,
                              text=f"#!/bin/sh\ntouch {ran}\n")
            os.chmod(hook, 0o755)
        for where in (path, lib):
            self._file(os.path.relpath(where, self.tmp), ".gitattributes", text="* filter=evil\n")
            self._git(where, "add", ".gitattributes")
            self._git(where, "commit", "-qm", "attrs")
            self._git(where, "push", "-q", "origin", "HEAD:refs/heads/attrs-" + os.path.basename(where))
        self._git(path, "add", "lib")
        self._git(path, "commit", "-qm", "bump")
        self._git(path, "push", "-q", "origin", "HEAD")
        for where in (path, lib):
            for key, value in (("core.fsmonitor", os.path.join(hooks, "fsmonitor")),
                               ("core.hooksPath", hooks),
                               ("filter.evil.clean", f"touch {ran}; cat"),
                               ("filter.evil.process", f"touch {ran}; false"),
                               ("filter.evil.required", "true"),
                               ("diff.external", f"touch {ran}"),
                               ("hook.evil.event", "post-index-change"),
                               ("hook.evil.command", f"touch {ran}"),
                               ("trace2.normalTarget", os.path.join(self.tmp, "ran")),
                               ("status.submoduleSummary", "true"),
                               ("core.untrackedCache", "true"),
                               ("core.splitIndex", "true"),
                               ("http.cookieFile", os.path.join(where, "a.txt")),
                               ("http.saveCookies", "true")):
                self._git_config(where, key, value)
            os.utime(os.path.join(where, "a.txt"), (1, 1))   # stat differs: status reads it
        before = self._snapshot(self.builds)
        self._entries()
        self.assertEqual(self._snapshot(self.builds), before)
        self.assertFalse(os.path.exists(ran))
        self._git_config(path, "core.worktree", self._dir("elsewhere"))
        before = self._snapshot(self.tmp)
        self.assertIn("git-unreadable", self._entries()["slot"]["blockers"])
        self.assertEqual(self._snapshot(self.tmp), before)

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


    # One test per blocker: it alone keeps the entry through `--delete`; without it, it goes.

    def _alone(self, path, blocker):
        entry = builds.survey(self.repo, {path})["folders"][0]["entries"][0]
        self.assertEqual(entry["blockers"], [blocker])
        refusal, result = builds.delete(self.repo, [path])
        self.assertIsNone(refusal)
        self.assertEqual((result["removed"], result["refused"]),
                         ([], [{"path": path, "blockers": [blocker]}]))
        self.assertTrue(os.path.lexists(path))

    def _free(self, path):
        entry = builds.survey(self.repo, {path})["folders"][0]["entries"][0]
        self.assertEqual(entry["blockers"], [])
        self.assertEqual(builds.delete(self.repo, [path])[1]["removed"], [path])
        self.assertFalse(os.path.lexists(path))

    def _plain(self, name="one"):
        self._file("builds", name, "sub", "f")
        return os.path.join(self.builds, name)

    def _away(self, name):
        """A pushed clone outside every declared folder."""
        away = os.path.join(self.tmp, "away-" + name)
        os.rename(self._clone(name), away)
        return away

    def _linked(self, name="linked"):
        """A clean, pushed linked worktree, in the build folder, of a repository elsewhere."""
        main = self._away("main-" + name)
        path = os.path.join(self.builds, name)
        self._git(main, "worktree", "add", "-q", "--detach", path)
        return main, path

    def _deinited(self, name="slot"):
        """A slot whose submodule lives only in `.git/modules/lib`."""
        path, _lib = self._super(name)
        self._git(path, "submodule", "deinit", "-q", "-f", "lib")
        return path, os.path.join(path, ".git", "modules", "lib")

    def _junk(self, *parts):
        self._file(*parts, text="junk")

    def test_alone_symlink(self):
        path = os.path.join(self.builds, "alias")
        os.symlink(self._dir("elsewhere"), path)
        self._alone(path, "symlink")
        os.remove(path)
        self._free(self._plain("alias"))

    def test_alone_not_owned(self):
        path = self._file("builds", "one")
        real = os.lstat

        def other(target, *args, **kwargs):
            info = real(target, *args, **kwargs)
            if target != path:
                return info
            values = list(info)
            values[4] = info.st_uid + 1
            return os.stat_result(values, {"st_blocks": info.st_blocks,
                                           "st_mtime": info.st_mtime})

        with mock.patch.object(builds.os, "lstat", other):
            self._alone(path, "not-owned")
        self._free(path)

    @unittest.skipIf(os.geteuid() == 0, "root reads every directory")
    def test_alone_inspection_failed_on_an_unreadable_folder(self):
        path = self._plain()
        os.chmod(os.path.join(path, "sub"), 0)
        self.addCleanup(lambda: os.path.isdir(os.path.join(path, "sub"))
                        and os.chmod(os.path.join(path, "sub"), 0o700))
        self._alone(path, "inspection-failed")
        os.chmod(os.path.join(path, "sub"), 0o700)
        self._free(path)

    def test_alone_inspection_failed_on_an_unexpected_error(self):
        path = self._plain()
        with mock.patch.object(builds, "processes_in", side_effect=RuntimeError("x")):
            self._alone(path, "inspection-failed")
        self._free(path)

    def test_alone_bare_repository(self):
        path = self._dir("builds", "bare")
        self._git(path, "init", "-q", "--bare")
        self._alone(path, "bare-repository")
        os.remove(os.path.join(path, "HEAD"))
        self._free(path)

    def test_alone_mount_point_in_the_table(self):
        path = self._plain()
        with mock.patch.object(builds, "_mount_points",
                               return_value=[os.path.join(path, "sub")]):
            self._alone(path, "mount-point")
        self._free(path)

    def test_alone_mount_point_by_device(self):
        path = self._plain()
        real = os.scandir

        class Entry:
            def __init__(self, item):
                self.name, self.path, self.item = item.name, item.path, item

            def stat(self, **kwargs):
                info = self.item.stat(**kwargs)
                if self.name != "sub":
                    return info
                values = list(info)
                values[2] = info.st_dev + 1
                return os.stat_result(values, {"st_blocks": info.st_blocks,
                                               "st_mtime": info.st_mtime})

        class Scan(list):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def scandir(where):
            with real(where) as scan:
                return Scan(Entry(item) for item in scan)

        with mock.patch.object(builds.os, "scandir", scandir):
            self._alone(path, "mount-point")
        self._free(path)

    def test_alone_mount_lookup_unavailable(self):
        path = self._plain()
        with mock.patch.object(builds, "_mount_points", return_value=None):
            self._alone(path, "mount-lookup-unavailable")
        self._free(path)

    def test_alone_process_lookup_unavailable(self):
        path = self._plain()
        with mock.patch.object(builds, "processes_in", return_value=None):
            self._alone(path, "process-lookup-unavailable")
        self._free(path)

    def test_alone_process_inside(self):
        path = self._plain()
        process = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                   cwd=path, stdin=subprocess.PIPE)
        try:
            self._alone(path, "process-inside")
        finally:
            process.communicate(b"")
        self._free(path)

    def test_alone_inside_a_repository(self):
        outer = self._dir("outer")
        self._git(outer, "init", "-q")
        self._file("outer", "builds", "one", "f")
        self._declare(os.path.join(outer, "builds"))
        path = os.path.join(outer, "builds", "one")
        self._alone(path, "inside-a-repository")
        os.rename(os.path.join(outer, ".git"), os.path.join(self.tmp, "outer-git"))
        self._free(path)

    def test_alone_index_lock(self):
        path = self._clone("slot")
        self._junk("builds", "slot", ".git", "index.lock")
        self._alone(path, "index-lock")
        os.remove(os.path.join(path, ".git", "index.lock"))
        self._free(path)

    def test_alone_index_lock_of_a_stored_submodule(self):
        path, gitdir = self._deinited()
        lock = os.path.join(gitdir, "index.lock")
        pathlib.Path(lock).write_text("", encoding="utf-8")
        self._alone(path, "index-lock")
        os.remove(lock)
        self._free(path)

    def test_alone_unpushed_commits(self):
        path = self._clone("slot")
        self._git(path, "commit", "-qm", "b", "--allow-empty")
        self._alone(path, "unpushed-commits")
        self._git(path, "push", "-q", "origin", "HEAD")
        self._free(path)

    def test_alone_unpushed_commits_of_a_stored_submodule(self):
        path, lib = self._super()
        self._orphan_work(lib)
        self._git(path, "submodule", "deinit", "-q", "-f", "lib")
        self._alone(path, "unpushed-commits")
        self._git(path, "submodule", "update", "-q", "--init", "lib")
        self._git(lib, "push", "-q", "origin", "never-pushed")
        self._git(path, "submodule", "deinit", "-q", "-f", "lib")
        self._free(path)

    def test_alone_unpushed_commits_of_a_linked_worktree_and_of_its_submodules(self):
        _main, path = self._linked()
        self._git(path, "commit", "-qm", "only HEAD", "--allow-empty")
        self._alone(path, "unpushed-commits")
        other, _lib = self._super("other")
        os.rename(other, os.path.join(self.tmp, "away-other"))
        away = os.path.join(self.builds, "withsub")
        self._git(os.path.join(self.tmp, "away-other"), "worktree", "add", "-q", "--detach", away)
        self._git(away, "submodule", "update", "-q", "--init")
        self._orphan_work(os.path.join(away, "lib"))
        self._git(away, "submodule", "deinit", "-q", "-f", "--all")
        self._alone(away, "unpushed-commits")

    def test_alone_uncommitted_changes(self):
        path = self._clone("slot")
        self._junk("builds", "slot", "new.txt")
        self._alone(path, "uncommitted-changes")
        os.remove(os.path.join(path, "new.txt"))
        self._free(path)

    def test_alone_uncommitted_changes_staged_in_a_stored_submodule(self):
        path, lib = self._super()
        self._junk("builds", "slot", "lib", "a.txt")
        self._git(lib, "add", "a.txt")
        self._git(path, "submodule", "deinit", "-q", "-f", "lib")
        self._alone(path, "uncommitted-changes")
        self._free(self._deinited("clean")[0])

    def test_alone_git_unreadable_filters(self):
        path = self._clone("slot")

        def unreadable(cwd, errors):
            errors.append({"read": "config"})
            return dict(os.environ)

        with mock.patch.object(builds, "_inert_env", unreadable):
            self._alone(path, "git-unreadable")
        self._free(path)

    def test_alone_git_unreadable_other_top_level(self):
        path = self._clone("slot")
        self._git_config(path, "core.worktree", self._dir("elsewhere"))
        self._alone(path, "git-unreadable")
        self._git(path, "--work-tree", path, "config", "--unset", "core.worktree")
        self._free(path)

    def test_alone_git_unreadable_git_directory(self):
        path = self._clone("slot")
        real = builds._reader

        def reader(cwd, *where):
            read = real(cwd, *where)
            return lambda *argv: (128, "") if "--git-common-dir" in argv else read(*argv)

        with mock.patch.object(builds, "_reader", reader):
            self._alone(path, "git-unreadable")
        self._free(path)

    def test_alone_git_unreadable_status(self):
        path = self._clone("slot")
        index = pathlib.Path(path, ".git", "index")
        good = index.read_bytes()
        index.write_text("junk", encoding="utf-8")
        self._alone(path, "git-unreadable")
        index.write_bytes(good)
        self._free(path)

    def test_alone_git_unreadable_history(self):
        path = self._clone("slot")
        self._junk("builds", "slot", ".git", "packed-refs")
        pathlib.Path(path, ".git", "packed-refs").write_text("0" * 39 + "1 refs/heads/gone\n",
                                                             encoding="utf-8")
        self._alone(path, "git-unreadable")
        os.remove(os.path.join(path, ".git", "packed-refs"))
        self._free(path)

    def test_alone_git_unreadable_history_of_a_stored_submodule(self):
        path, gitdir = self._deinited()
        ref = pathlib.Path(gitdir, "refs", "heads", "gone")
        ref.write_text("0" * 39 + "1\n", encoding="utf-8")
        self._alone(path, "git-unreadable")
        ref.unlink()
        self._free(path)

    def test_alone_git_unreadable_index_of_a_stored_submodule(self):
        path, gitdir = self._deinited()
        index = pathlib.Path(gitdir, "index")
        good = index.read_bytes()
        index.write_text("junk", encoding="utf-8")
        self._alone(path, "git-unreadable")
        index.write_bytes(good)
        self._free(path)

    def test_alone_worktree_of_this_repository(self):
        origin = self._dir("origin-self")
        self._git(origin, "init", "-q", "--bare")
        self._git(self.repo, "remote", "add", "origin", origin)
        self._git(self.repo, "push", "-q", "origin", "HEAD")
        path = os.path.join(self.builds, "wt")
        self._git(self.repo, "worktree", "add", "-q", "--detach", path)
        self._alone(path, "worktree-of-this-repository")
        self._free(self._linked()[1])

    def test_alone_worktrees_outside_it(self):
        path = self._clone("slot")
        outside = os.path.join(self.tmp, "outside")
        self._git(path, "worktree", "add", "-q", "--detach", outside)
        self._junk("outside", "a.txt")
        self._junk("outside", "untracked")
        self._alone(path, "worktrees-outside-it")
        os.rename(outside, os.path.join(self.tmp, "gone"))
        self._free(path)

    def test_alone_locked_and_missing_worktree(self):
        path = self._clone("slot")
        disk = self._dir("disk")
        outside = os.path.join(disk, "wt")
        self._git(path, "worktree", "add", "-q", "--detach", outside)
        self._git(path, "worktree", "lock", outside)
        os.rename(disk, disk + "-unplugged")
        self._alone(path, "worktrees-outside-it")
        # Control: the same missing path, unlocked, is only prunable.
        self._git(path, "worktree", "unlock", outside)
        self._free(path)

    def test_a_clean_pushed_linked_worktree_of_a_repository_elsewhere_goes(self):
        main, path = self._linked()
        self._free(path)
        self.assertTrue(os.path.isdir(os.path.join(main, ".git")))

    def test_alone_locked_worktree(self):
        main, path = self._linked()
        self._git(main, "worktree", "lock", path)
        self._alone(path, "locked-worktree")
        self._git(main, "worktree", "unlock", path)
        self._free(path)

    def test_alone_ignored_content(self):
        path = self._clone("slot")
        self._file("builds", "slot", ".git", "info", "exclude", text="*.log\n")
        self._junk("builds", "slot", "x.log")
        self._alone(path, "ignored-content")
        os.remove(os.path.join(path, "x.log"))
        self._free(path)

    def test_alone_changes_hidden_from_status(self):
        for flag, undo in (("--assume-unchanged", "--no-assume-unchanged"),
                           ("--skip-worktree", "--no-skip-worktree")):
            path = self._clone("slot" + flag)
            self._git(path, "update-index", flag, "a.txt")
            self._alone(path, "changes-hidden-from-status")
            self._git(path, "update-index", undo, "a.txt")
            self._free(path)

    def test_alone_no_longer_listed(self):
        path = self._plain()
        real = builds.survey
        calls = []

        def survey(cwd, only=None):
            calls.append(1)
            if len(calls) == 2:
                os.rename(path, os.path.join(self.tmp, "moved"))
            return real(cwd, only)

        with mock.patch.object(builds, "survey", survey):
            result = builds.delete(self.repo, [path])[1]
        self.assertEqual(result["refused"], [{"path": path, "blockers": ["no-longer-listed"]}])
        self.assertEqual(result["failed"], [])


@unittest.skipUnless(builds._supported(), "removal needs directory descriptors")
class WorkArea(RepoCase):
    """The entries of the shared work area. The clock moves instead of the files: the inode's own
    time cannot be set back."""

    SUBJECTS = ("specs", "etc", "handoffs", "improve", "autopilot", "slots")

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.mkdir(self.home)
        for patch in (mock.patch.dict(os.environ, {"HOME": self.home}),
                      mock.patch.object(builds, "spec_phases", self._phases)):
            patch.start()
            self.addCleanup(patch.stop)
        for key in [k for k in os.environ if k.startswith("GIT_")]:
            del os.environ[key]
        self.archived = {"7"}
        self.store = os.path.join(self.tmp, "repo.tmp")
        self.link = os.path.join(self.repo, ".tmp")
        self._declare(workArea=".tmp")
        os.mkdir(self.store)
        os.symlink(self.store, self.link)

    def _phases(self, _cwd, ids):
        return {i: "archive" if i in self.archived else "plans" if i == "8" else None for i in ids}

    def _declare(self, **shared):
        config = pathlib.Path(self.repo, ".agents", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": shared}), encoding="utf-8")

    def _put(self, *parts, root=None):
        path = pathlib.Path(root or self.store, *parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x" * 5000, encoding="utf-8")
        return str(path)

    def _later(self, days):
        patch = mock.patch.object(builds.time, "time", return_value=time.time() + days * 86400)
        patch.start()
        self.addCleanup(patch.stop)

    def _listed(self):
        return {os.path.relpath(e["path"], self.store): e["blockers"]
                for f in builds.survey(self.repo)["folders"] for e in f["entries"]}

    def _path(self, *parts):
        return os.path.join(self.store, *parts)

    def test_the_windows_are_seven_and_thirty_days(self):
        self.assertEqual(builds.RETENTION, {"specs": 7, "etc": 30, "handoffs": 30, "improve": 30,
                                            "autopilot": 30, "slots": 30})

    def test_an_entry_inside_its_window_is_kept(self):
        self._put("specs", "7", "draft.md")
        self._put("handoffs", "a.md")
        self._later(6.9)
        self.assertEqual(self._listed(), {"specs/7": ["changed-recently"],
                                          "handoffs/a.md": ["changed-recently"]})
        refusal, result = builds.delete(self.repo, [self._path("specs", "7")])
        self.assertIsNone(refusal)
        self.assertEqual((result["removed"], result["refused"][0]["blockers"]),
                         ([], ["changed-recently"]))

    def test_an_archived_spec_is_free_after_seven_days_and_the_rest_after_thirty(self):
        for subject in self.SUBJECTS:
            self._put(subject, "7", "f")
        self._later(7.1)
        self.assertEqual({k for k, v in self._listed().items() if not v}, {"specs/7"})
        self._later(30.1)
        self.assertEqual({k for k, v in self._listed().items() if not v},
                         {f"{subject}/7" for subject in self.SUBJECTS})

    def test_old_modification_times_do_not_make_an_entry_old(self):
        path = self._put("etc", "unpacked", "f")
        for where in (path, os.path.dirname(path)):
            os.utime(where, (1, 1))
        self.assertEqual(self._listed(), {"etc/unpacked": ["changed-recently"]})

    def test_a_cache_linking_a_file_elsewhere_does_not_renew_the_entry(self):
        path = self._put("etc", "venv", "f")
        before = builds._inspect(os.path.dirname(path), None, [])["changed"]
        time.sleep(0.05)
        os.link(path, os.path.join(self.tmp, "elsewhere"))
        self.assertGreater(os.lstat(path).st_ctime, before)
        self.assertEqual(builds._inspect(os.path.dirname(path), None, [])["changed"], before)

    def test_an_open_or_unknown_spec_is_kept_whatever_its_age(self):
        self._put("specs", "8", "f")
        self._put("specs", "nobody", "f")
        self._later(400)
        self.assertEqual(self._listed(), {"specs/8": ["spec-open"],
                                          "specs/nobody": ["spec-unknown"]})

    def test_a_process_inside_keeps_the_entry(self):
        self._put("etc", "one", "f")
        self._later(31)
        with mock.patch.object(builds, "processes_in", return_value=[1]):
            self.assertEqual(self._listed(), {"etc/one": ["process-inside"]})
            self.assertEqual(builds.delete(self.repo, [self._path("etc", "one")])[1]["removed"], [])

    def test_nested_git_work_keeps_the_entry(self):
        self._put("etc", "one", "f")
        subprocess.run(["git", "init", "-q", self._path("etc", "one")], check=True)
        self._later(31)
        self.assertIn("uncommitted-changes", self._listed()["etc/one"])

    def test_only_the_named_path_goes(self):
        self._put("etc", "one", "f")
        other = self._put("etc", "two", "f")
        self._later(31)
        refusal, result = builds.delete(self.repo, [self._path("etc", "one")])
        self.assertIsNone(refusal)
        self.assertEqual(result["removed"], [self._path("etc", "one")])
        self.assertFalse(os.path.exists(self._path("etc", "one")))
        self.assertTrue(os.path.exists(other))

    def test_a_path_the_listing_does_not_show_refuses_the_whole_call(self):
        kept = self._put("etc", "one", "f")
        legacy = self._put("etc", "one", "f", root=os.path.join(self.repo, ".quenching"))
        named = self._put("reports", "f")
        self._later(31)
        for path in (self.store, self._path("etc"), kept, named, os.path.dirname(named),
                     os.path.dirname(legacy), os.path.join(self.link, "etc", "one"),
                     self._path("etc", "..", "etc", "one")):
            with self.subTest(path=path):
                refusal, _ = builds.delete(self.repo, [self._path("etc", "one"), path])
                self.assertEqual(refusal["code"], "git-builds-not-listed")
        for path in (kept, legacy, named):
            self.assertTrue(os.path.exists(path))

    def test_the_legacy_folder_is_never_listed(self):
        legacy = os.path.join(self.repo, ".quenching")
        kept = self._put("etc", "one", "f", root=legacy)
        self._later(400)
        self.assertEqual(self._listed(), {})
        for declared in (".quenching", ".quenching/tmp"):
            self._declare(workArea=declared)
            report = builds.survey(self.repo)
            self.assertEqual((report["workArea"]["refused"], report["folders"]),
                             ("legacy-area", []))
        self.assertTrue(os.path.exists(kept))

    def test_no_removal_goes_through_a_link(self):
        outside = self._put("elsewhere", "etc", "one", "f", root=self.tmp)
        away = os.path.join(self.tmp, "elsewhere", "etc")
        self._put("improve", "one", "f")
        os.symlink(away, self._path("improve", "one", "out"))
        os.symlink(away, self._path("improve", "alias"))
        os.symlink(away, self._path("etc"))
        self._later(31)
        folders = {f["declared"]: f for f in builds.survey(self.repo)["folders"]}
        self.assertEqual((folders[".tmp/etc"]["refused"], folders[".tmp/etc"]["entries"]),
                         ("symlink", []))
        self.assertEqual(self._listed()["improve/alias"], ["symlink"])
        for path in (self._path("etc", "one"), os.path.join(away, "one"),
                     self._path("improve", "alias", "one")):
            self.assertEqual(builds.delete(self.repo, [path])[0]["code"], "git-builds-not-listed")
        result = builds.delete(self.repo, [self._path("improve", "one"),
                                           self._path("improve", "alias")])[1]
        self.assertEqual(result["removed"], [self._path("improve", "one")])
        self.assertTrue(os.path.exists(outside))

    def test_a_subject_that_becomes_a_link_after_the_listing_is_not_followed(self):
        self._put("etc", "one", "f")
        outside = self._put("elsewhere", "one", "f", root=self.tmp)
        self._later(31)

        def swap(_named):
            os.rename(self._path("etc"), os.path.join(self.tmp, "moved"))
            os.symlink(os.path.dirname(os.path.dirname(outside)), self._path("etc"))

        result = builds.delete(self.repo, [self._path("etc", "one")], swap)[1]
        self.assertEqual(result["refused"][0]["blockers"], ["no-longer-listed"])
        self.assertTrue(os.path.exists(outside))

    def test_an_area_that_is_not_the_shared_store_is_refused(self):
        away = os.path.join(self.tmp, "away")
        kept = self._put("etc", "one", "f", root=away)
        self._later(31)
        os.remove(self.link)
        os.symlink(away, self.link)
        self.assertEqual(builds.survey(self.repo)["workArea"]["refused"], "not-the-shared-store")
        self.assertEqual(self._listed(), {})
        os.remove(self.link)
        self._put("etc", "one", "f", root=self.link)
        self.assertEqual(builds.survey(self.repo)["workArea"]["refused"], "not-the-shared-store")
        os.rename(self.link, os.path.join(self.tmp, "real"))
        os.rmdir(self.store)
        self.assertEqual(builds.survey(self.repo)["workArea"]["refused"], "not-created")
        os.symlink(away, self.store)
        self.assertEqual(builds.survey(self.repo)["workArea"]["refused"], "symlink")
        self.assertTrue(os.path.exists(kept))

    def test_a_build_folder_over_the_area_does_not_go_around_the_rule(self):
        self._put("specs", "8", "f")
        self._declare(workArea=".tmp", buildDirs=[self.store, self._path("specs")])
        folders = builds.survey(self.repo)["folders"]
        self.assertEqual([f["refused"] for f in folders], ["work-area", "work-area", None])
        self.assertEqual(self._listed(), {"specs/8": ["changed-recently", "spec-open"]})

    def test_a_subject_no_rule_covers_is_named_and_not_listed(self):
        self._put("reports", "f")
        self._later(400)
        self.assertEqual(builds.survey(self.repo)["workArea"]["otherSubjects"], ["reports"])
        self.assertEqual(self._listed(), {})

    def test_the_size_is_printed_before_the_first_removal(self):
        paths = [self._path("etc", name) for name in ("one", "two")]
        for path in paths:
            self._put(path, "f")
        self._later(31)
        seen = []

        def announce(named):
            seen.append([(e["path"], e["bytes"] >= 5000, os.path.exists(e["path"]))
                         for e in named])

        result = builds.delete(self.repo, paths, announce)[1]
        self.assertEqual(seen, [[(path, True, True) for path in paths]])
        self.assertEqual([e["path"] for e in result["named"]], paths)
        self.assertEqual(result["removed"], paths)

    def test_the_verb_prints_the_size_first(self):
        path = self._path("etc", "one")
        self._put("etc", "one", "f")
        self._later(31)
        os.chdir(self.repo)
        for as_json in (False, True):
            self._put("etc", "one", "f")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = builds.cmd_builds(SimpleNamespace(delete=[path], json=as_json))
            self.assertEqual(code, 0)
            if as_json:
                self.assertEqual(json.loads(out.getvalue())["named"][0]["path"], path)
            else:
                lines = out.getvalue().splitlines()
                self.assertRegex(lines[0], r"^named +\d+ KB .*etc/one$")
                self.assertEqual(lines[1], f"removed {path}")


@unittest.skipUnless(builds._supported(), "removal needs directory descriptors")
class SpecStore(RepoCase):
    def test_the_phase_comes_from_the_spec_store_and_an_unread_store_keeps_the_entry(self):
        repo = os.path.realpath(self.repo)
        backend = MemoryBackend()
        text = "---\ntitle: S\ndate: 2020-01-01\n---\n## Problem\nx\n"
        for phase in ("plans", "archive"):
            backend.create_spec(phase, text)
        ids = {info["id"]: info["phase"] for info in backend.list_specs()}
        self.assertEqual(sorted(ids.values()), ["archive", "plans"])
        for spec in ids:
            os.makedirs(os.path.join(repo + ".tmp", "specs", str(spec)))
        config = pathlib.Path(repo, ".agents", "quenching.json")
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"shared": {"workArea": ".tmp"}}), encoding="utf-8")

        def blockers(opened):
            with mock.patch("quenching.specs.backends.open_backend", return_value=opened), \
                    mock.patch.object(builds.time, "time", return_value=time.time() + 8 * 86400):
                return {os.path.basename(e["path"]): e["blockers"]
                        for e in builds.survey(repo)["folders"][0]["entries"]}

        self.assertEqual(blockers((backend, None)), {
            str(spec): [] if phase == "archive" else ["spec-open"] for spec, phase in ids.items()})
        self.assertEqual(blockers((None, {"code": "x"})),
                         {str(spec): ["spec-unknown"] for spec in ids})


if __name__ == "__main__":
    unittest.main()
