"""The `git` store backend, offline: a temporary bare repository is the remote and temporary
clones are the writers. Nothing here reaches a network or the repository under test.

The canonical sequence the external providers share runs against `GitBackend` too, and its
observations must equal both the memory fake's and the GitHub transport fixture's."""

import contextlib
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_backends as canonical
from quenching.specs import backends as backends_mod
from quenching.common.output import shell_line
from quenching.specs import config as config_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends import tree as tree_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import COUNTER_PATH, GitBackend
from quenching.specs.backends.memory import MemoryBackend


def _sh(cwd: str, *argv: str) -> str:
    run = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True)
    if run.returncode != 0:
        raise AssertionError(f"git {' '.join(argv)} failed: {run.stderr}")
    return run.stdout


_SPAWNS: list | None = None


def _count_git(event: str, args: tuple) -> None:
    if event == "subprocess.Popen" and _SPAWNS is not None:
        # Windows audits the command line already joined into one string.
        argv = ([str(a) for a in args[1]] if isinstance(args[1], (list, tuple))
                else [a.strip('"') for a in shlex.split(str(args[1]), posix=False)])
        if argv and os.path.basename(argv[0]).lower().startswith("git"):
            rest = argv[1:]
            while rest and rest[0] in ("-C", "--git-dir"):
                rest = rest[2:]
            _SPAWNS.append(rest[0] if rest else "")


sys.addaudithook(_count_git)   # an audit hook cannot be removed; it counts only inside _git_spawns


@contextlib.contextmanager
def _git_spawns():
    """The git subcommands spawned inside the block, in order."""
    global _SPAWNS
    _SPAWNS = []
    try:
        yield _SPAWNS
    finally:
        _SPAWNS = None


class GitStoreFixture(unittest.TestCase):
    """A bare remote plus clones, an isolated cache home and a committer identity."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-git-store-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
               "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.test",
               "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.test"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.remote = os.path.join(self.tmp, "remote.git")
        _sh(self.tmp, "init", "--quiet", "--bare", self.remote)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(git_mod._STORES.clear)
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)

    def clone(self, name: str) -> str:
        path = os.path.join(self.tmp, name)
        _sh(self.tmp, "clone", "--quiet", self.remote, path)
        return path

    def remote_log(self) -> list[str]:
        return _sh(self.remote, "log", "--format=%s", "quenching").splitlines()

    def remote_tip(self) -> str:
        run = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "quenching"],
                             cwd=self.remote, capture_output=True, text=True)
        return run.stdout.strip()

    def remote_file(self, path: str) -> str:
        run = subprocess.run(["git", "cat-file", "blob", f"quenching:{path}"], cwd=self.remote,
                             capture_output=True, check=True)
        return run.stdout.decode("utf-8")

    @staticmethod
    def unsent(backend) -> tuple:
        """The pending commit's base and files, without what a push notes in it of what it sent."""
        pending = backend._pending()
        return backend._parent(pending), {path: blob for path, blob in backend._snapshot(
            pending).blobs.items() if not path.startswith(git_mod.SENT_DIR)}


class CanonicalEquivalence(GitStoreFixture):
    """The shared five-primitive sequence observes the same thing through the store and the fake."""

    def test_git_agrees_with_the_memory_fake(self):
        git_result = canonical._external_sequence(GitBackend(self.clone("a")))
        memory_result = canonical._external_sequence(MemoryBackend())
        self.assertEqual(set(git_result), set(memory_result))
        for step in git_result:
            if step == "allocatedId":
                continue
            with self.subTest(step=step):
                self.assertEqual(json.dumps(git_result[step], sort_keys=True, default=str),
                                 json.dumps(memory_result[step], sort_keys=True, default=str))
        self.assertEqual(git_result["allocatedId"], 1)

    def test_the_document_round_trips_byte_for_byte(self):
        backend = GitBackend(self.clone("a"))
        text = "---\ntitle: Ação\n---\r\n\n## Problem\r\n\ntrailing   \n\tno final newline"
        backend.create_spec("plans", text)
        fresh = GitBackend(self.clone("b"))
        info, err = fresh.read_spec(1)
        self.assertEqual({}, err)
        self.assertEqual(text, info["text"])
        self.assertEqual(text, self.remote_file("specs/1.md"))


class LeanListCache(GitStoreFixture):
    """`list --lean` derives each blob once; a warm listing derives nothing and reads no text."""

    def test_a_warm_listing_matches_the_cold_one_and_derives_nothing(self):
        clone = self.clone("a")
        backend = GitBackend(clone)
        for _ in range(3):
            backend.create_spec("plans", canonical._case_doc())
        cold = backend.list_specs(lean=True)
        with mock.patch.object(tree_mod, "derive_info",
                               side_effect=AssertionError("derived on a warm listing")), \
                mock.patch.object(GitBackend, "_texts",
                                  side_effect=AssertionError("read text on a warm listing")):
            warm = GitBackend(clone).list_specs(lean=True)
        self.assertEqual(cold, warm)

    def test_a_cached_row_missing_a_field_is_derived_again(self):
        # A process still running older code writes rows without a newer field, under this print.
        clone = self.clone("a")
        backend = GitBackend(clone)
        backend.create_spec("plans", canonical._case_doc())
        cold = backend.list_specs(lean=True)
        path = os.path.join(backend._lean_cache_dir(), "quenching-specs-lean-cache.json")
        for name in tree_mod.LEAN_FIELDS:
            with self.subTest(missing=name):
                data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
                for row in data["rows"].values():
                    del row[name]
                pathlib.Path(path).write_text(json.dumps(data), encoding="utf-8")
                self.assertEqual(cold, GitBackend(clone).list_specs(lean=True))
                saved = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))["rows"]
                self.assertTrue(all(name in row for row in saved.values()), saved)

    def test_an_edited_document_is_derived_again(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", canonical._case_doc())
        backend.list_specs(lean=True)
        info, _ = backend.read_spec(1)
        backend.write_spec(info, info["text"].replace("title:", "title: New ", 1))
        titles = [r["title"] for r in backend.list_specs(lean=True)]
        self.assertTrue(titles[0].startswith("New "), titles)


    def test_an_archived_spec_does_not_keep_the_open_phase_records(self):
        clone = self.clone("a")
        backend = GitBackend(clone)
        doc = canonical._case_doc() + "\n## Tasks\n\n### 1. One\n\n- [x] 1.1 Done\n"
        backend.create_spec("plans", doc)
        self.assertIn("spec:built", backend.list_specs(lean=True)[0]["records"])
        info, _ = backend.read_spec(1)
        backend.move_spec(info, "archive")  # same blob, other phase
        archived = GitBackend(clone).list_specs(lean=True)[0]
        self.assertEqual("archive", archived["phase"])
        self.assertNotIn("spec:built", archived["records"])

class Layout(GitStoreFixture):
    def test_the_first_write_bootstraps_an_orphan_branch(self):
        backend = GitBackend(self.clone("a"))
        self.assertEqual([], backend.list_specs())
        locator = backend.create_spec("plans", canonical._case_doc())
        self.assertEqual("quenching:specs/1.md", locator)
        self.assertEqual(["[skip ci] specs: create 1"], self.remote_log())
        self.assertEqual("", _sh(self.remote, "log", "--format=%P", "quenching").strip())
        self.assertEqual("2\n", self.remote_file(COUNTER_PATH))

    def test_the_counter_allocates_under_cas_and_honours_an_explicit_id(self):
        backend = GitBackend(self.clone("a"))
        for _ in range(3):
            backend.create_spec("plans", canonical._case_doc())
        self.assertEqual("quenching:specs/101.md",
                         backend.create_spec("plans", canonical._case_doc(), spec_id=101))
        self.assertEqual("quenching:specs/102.md",
                         backend.create_spec("plans", canonical._case_doc()))
        with self.assertRaises(BackendRefusal) as caught:
            backend.create_spec("plans", canonical._case_doc(), spec_id=2)
        self.assertEqual("sp-git-id-taken", caught.exception.err["code"])
        self.assertEqual([1, 2, 3, 101, 102], [r["id"] for r in backend.list_specs()])

    def test_archive_is_a_directory_and_leaves_the_document_untouched(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", canonical._case_doc())
        info, _ = backend.read_spec(1)
        self.assertEqual("quenching:specs/archive/1.md", backend.move_spec(info, "archive"))
        self.assertEqual(canonical._case_doc(), self.remote_file("specs/archive/1.md"))
        self.assertEqual([("archive", "closed")],
                         [(r["phase"], r["state"]) for r in backend.list_specs(lean=True)])
        self.assertEqual(["[skip ci] specs: archive 1"], self.remote_log())

    def test_a_batch_writes_n_specs_in_one_pending_commit_sent_by_one_push(self):
        backend = GitBackend(self.clone("a"))
        for _ in range(3):
            backend.create_spec("plans", canonical._case_doc())
        infos = [backend.read_spec(n)[0] for n in (1, 2, 3)]
        backend.write_specs([(info, info["text"] + f"\n<!-- {info['id']} -->\n")
                             for info in infos])
        self.assertEqual(["[skip ci] specs: create 3"], self.remote_log())
        self.assertEqual("collapsed", backend.push()["history"])
        self.assertEqual(["[skip ci] specs: write 1 2 3"], self.remote_log())
        self.assertTrue(self.remote_file("specs/3.md").endswith("<!-- 3 -->\n"))

    def test_an_unchanged_write_leaves_no_pending_commit(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", canonical._case_doc())
        info, _ = backend.read_spec(1)
        backend.write_spec(info, info["text"])
        self.assertIsNone(backend._pending())
        self.assertEqual(1, len(self.remote_log()))


class PushTransportRetry(GitStoreFixture):
    """A large repository drops the single RPC post: the push retries once with a bigger buffer."""

    def _backend(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", canonical._case_doc())
        return backend

    def _calls(self, backend, results):
        calls, queue = [], list(results)
        real = backend._git

        def fake(*argv, **kw):
            if "push" in argv:
                calls.append(argv)
                return queue.pop(0)
            return real(*argv, **kw)
        return calls, mock.patch.object(backend, "_git", side_effect=fake)

    def test_a_postbuffer_failure_is_retried_once_with_the_bigger_buffer(self):
        backend = self._backend()
        failure = (128, b"", "error: unable to rewind rpc post data - try increasing http.postBuffer")
        calls, patch = self._calls(backend, [failure, (0, b"", "")])
        with patch:
            code, said = backend._push(None, "0" * 40)
        self.assertEqual(0, code)
        self.assertNotIn("-c", calls[0])
        self.assertIn("http.postBuffer=1048576000", calls[1])
        self.assertIn("http.version=HTTP/1.1", calls[1])

    def test_a_localized_git_is_still_retried(self):
        backend = self._backend()
        real, pushes = git_mod.common_git.run_network, []

        def run(argv, **kw):
            if "push" not in argv:
                return real(argv, **kw)
            pushes.append(argv)
            if len(pushes) > 1:
                return subprocess.CompletedProcess(argv, 0, b"", b"")
            english = (kw.get("env") or os.environ).get("LC_ALL") == "C"
            said = "the remote end hung up unexpectedly" if english else "a conexao caiu"
            return subprocess.CompletedProcess(argv, 128, b"", f"fatal: {said}".encode())

        with mock.patch.dict(os.environ, {"LC_ALL": "pt_BR.UTF-8"}), \
                mock.patch.object(git_mod.common_git, "run_network", side_effect=run):
            code, _said = backend._push(None, "0" * 40)
        self.assertEqual((0, 2), (code, len(pushes)))

    def test_a_second_transport_failure_names_the_retry(self):
        backend = self._backend()
        failure = (128, b"", "fatal: the remote end hung up unexpectedly")
        calls, patch = self._calls(backend, [failure, failure])
        with patch:
            code, said = backend._push(None, "0" * 40)
        self.assertNotEqual(0, code)
        self.assertEqual(2, len(calls))
        self.assertIn("retried once with http.postBuffer", said)

    def test_a_failure_that_is_not_transport_is_not_retried(self):
        backend = self._backend()
        calls, patch = self._calls(backend, [(128, b"", "fatal: Authentication failed")])
        with patch:
            code, said = backend._push(None, "0" * 40)
        self.assertNotEqual(0, code)
        self.assertEqual(1, len(calls))

    def test_the_refusal_after_a_retry_has_its_own_code(self):
        backend = self._backend()
        failure = (128, b"", "fatal: the remote end hung up unexpectedly")
        _, patch = self._calls(backend, [failure, failure])
        info, _ = backend.read_spec(1)
        with patch, mock.patch.object(GitBackend, "_fetch", return_value=None):
            with self.assertRaises(BackendRefusal) as caught:
                backend.write_spec(info, info["text"] + "\nx\n")
                backend.push()
        self.assertEqual("sp-git-push-transport-retried", caught.exception.err["code"])


class CompareAndSwap(GitStoreFixture):
    def _two_writers(self):
        seed = GitBackend(self.clone("seed"))
        seed.create_spec("plans", canonical._case_doc("One"))
        seed.create_spec("plans", canonical._case_doc("Two"))
        return GitBackend(self.clone("a")), GitBackend(self.clone("b"))

    def test_two_clones_writing_different_specs_both_land(self):
        a, b = self._two_writers()
        info_a, _ = a.read_spec(1)
        info_b, _ = b.read_spec(2)
        a.write_spec(info_a, info_a["text"] + "\nfrom a\n")
        b.write_spec(info_b, info_b["text"] + "\nfrom b\n")
        a.push()
        self.assertEqual(2, b.push()["attempts"])   # stale lease: fetched, replayed, retried
        self.assertTrue(self.remote_file("specs/1.md").endswith("from a\n"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("from b\n"))
        self.assertEqual(["[skip ci] specs: write 2"], self.remote_log())

    def test_the_same_spec_written_concurrently_refuses_at_the_sync(self):
        a, b = self._two_writers()
        info_a, _ = a.read_spec(1)
        info_b, _ = b.read_spec(1)
        a.write_spec(info_a, info_a["text"] + "\nfrom a\n")
        b.write_spec(info_b, info_b["text"] + "\nfrom b\n")   # local: nothing to collide with
        a.push()
        pending = self.unsent(b)
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            with self.assertRaises(BackendRefusal) as caught:
                b.push()
        err = caught.exception.err
        self.assertEqual("sp-git-stale-write", err["code"])
        self.assertEqual([1], err["ids"])
        local_blob, remote_blob = err["conflicts"][0]["localBlob"], err["conflicts"][0]["remoteBlob"]
        self.assertIn(local_blob[:12], err["message"])
        self.assertIn(remote_blob[:12], err["message"])
        self.assertEqual(pending, self.unsent(b))    # the local side is kept for recovery
        self.assertTrue(_sh(self.tmp, "--git-dir", os.path.join(b.repo_root, ".git"), "cat-file",
                            "-p", local_blob).endswith("from b\n"))
        self.assertTrue(b.read_spec(1)[0]["text"].endswith("from b\n"))   # reads keep local
        b.push(drop=(1,))
        self.assertIsNone(b._pending())
        self.assertTrue(self.remote_file("specs/1.md").endswith("from a\n"))

    def test_a_writer_that_rereads_after_its_own_write_is_not_stale(self):
        a, _ = self._two_writers()
        info, _ = a.read_spec(1)
        a.write_spec(info, info["text"] + "\nfirst\n")
        a.write_spec(info, info["text"] + "\nfirst\nsecond\n")
        a.push()
        self.assertTrue(self.remote_file("specs/1.md").endswith("second\n"))

    def test_concurrent_creates_from_two_clones_never_share_an_id(self):
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        self.assertEqual("quenching:specs/1.md", a.create_spec("plans", canonical._case_doc()))
        self.assertEqual("quenching:specs/2.md", b.create_spec("plans", canonical._case_doc()))
        self.assertEqual("3\n", self.remote_file(COUNTER_PATH))


class Reading(GitStoreFixture):
    def test_a_document_that_is_not_utf8_is_refused_by_name(self):
        path = self.clone("a")
        for _ in (1, 2):
            GitBackend(path).create_spec("plans", canonical._case_doc())
        index = {"GIT_INDEX_FILE": os.path.join(self.tmp, "index")}
        with mock.patch.dict(os.environ, index):
            _sh(self.remote, "read-tree", "quenching")
            bad = os.path.join(self.tmp, "bad.md")
            with open(bad, "wb") as fh:
                fh.write(b"---\ntitle: Alpha\n---\n\xff\n")
            blob = _sh(self.remote, "hash-object", "-w", bad).strip()
            _sh(self.remote, "update-index", "--add", "--cacheinfo", f"100644,{blob},specs/1.md")
            tree = _sh(self.remote, "write-tree").strip()
        commit = _sh(self.remote, "commit-tree", tree, "-m", "quenching: by hand").strip()
        _sh(self.remote, "update-ref", "refs/heads/quenching", commit)
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            for read in (lambda b: b.read_spec(1), lambda b: b.read_specs([1, 2]),
                         lambda b: b.list_specs(lean=True)):
                with self.assertRaises(git_mod.BackendRefusal) as refused:
                    read(GitBackend(path))
                self.assertEqual(("sp-spec-unreadable", 1),
                                 (refused.exception.err["code"], refused.exception.err["id"]))
                self.assertIn("specs/1.md", str(refused.exception))

    def test_a_fresh_fetch_cache_skips_the_fetch_and_an_expired_one_does_not(self):
        a_path = self.clone("a")
        other = GitBackend(self.clone("b"))
        other.create_spec("plans", canonical._case_doc())
        GitBackend(a_path).list_specs()
        other.create_spec("plans", canonical._case_doc())
        self.assertEqual([1], [r["id"] for r in GitBackend(a_path).list_specs()])
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            self.assertEqual([1, 2], [r["id"] for r in GitBackend(a_path).list_specs()])

    def _fetch_with_failures(self, errors):
        """`_fetch` on a clone whose fetch spawns fail with `errors` in order, then pass. The remote
        has the store branch; one that could not be reached does not answer `ls-remote` either."""
        GitBackend(self.clone("seed")).create_spec("plans", canonical._case_doc())
        backend = GitBackend(self.clone("a"))
        real, queue, calls = backend._git, list(errors), []
        unreachable = any("unable to access" in error for error in errors)

        def flaky(*argv, **kw):
            if argv and argv[0] == "ls-remote" and unreachable:
                return 128, b"", errors[0]
            if argv and argv[0] == "fetch":
                calls.append(argv)
                if queue:
                    return 1, b"", queue.pop(0)
            return real(*argv, **kw)

        with mock.patch.object(backend, "_git", side_effect=flaky):
            try:
                return backend._fetch(), calls, None
            except BackendRefusal as exc:
                return None, calls, exc

    def test_a_fetch_that_loses_the_ref_race_is_repeated_once(self):
        lock = ("error: cannot lock ref 'refs/remotes/origin/quenching': "
                "is at 99d57d9 but expected 1a3a9cc")
        tip, calls, refusal = self._fetch_with_failures([lock])
        self.assertIsNone(refusal)
        self.assertEqual(2, len(calls))

    def test_a_race_lost_again_and_again_is_still_repeated(self):
        lock = "error: cannot lock ref 'refs/remotes/origin/quenching': is at 9 but expected 1"
        with mock.patch.object(git_mod, "time", self._clock(lambda _seconds: None)):
            _, calls, refusal = self._fetch_with_failures([lock] * 6)
        self.assertIsNone(refusal)
        self.assertEqual(7, len(calls))

    def test_a_fetch_that_never_takes_the_ref_stops_at_the_bound(self):
        lock = "error: cannot lock ref 'refs/remotes/origin/quenching': File exists"
        with mock.patch.object(git_mod, "LOCK_RETRY_S", 0):
            _, calls, refusal = self._fetch_with_failures([lock] * 9)
        self.assertEqual(2, len(calls))
        self.assertEqual("sp-git-fetch-failed", refusal.err["code"])
        self.assertIn("File exists", refusal.err["message"])

    @staticmethod
    def _clock(sleep) -> SimpleNamespace:
        """The store's `time` with its own `sleep`: patching the module's would also count, and
        cut short, the sleeps of threads other tests left running."""
        return SimpleNamespace(monotonic=time.monotonic, time=time.time, sleep=sleep)

    def _held_lock(self) -> tuple[GitBackend, str]:
        """A clone behind the remote, with the lock file of its tracking ref taken."""
        root = self.clone("a")
        backend = GitBackend(root)
        backend.create_spec("plans", canonical._case_doc("Seed"))
        GitBackend(self.clone("b")).create_spec("plans", canonical._case_doc("Moved"))
        lock = os.path.join(root, ".git", "refs", "remotes", "origin", "quenching.lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        with open(lock, "w"):
            pass
        return backend, lock

    def test_a_held_ref_lock_is_waited_out(self):
        backend, lock = self._held_lock()
        waits = []

        def wait(_seconds):
            waits.append(_seconds)
            if len(waits) == 4:
                os.remove(lock)

        with mock.patch.object(git_mod, "time", self._clock(wait)):
            self.assertEqual(self.remote_tip(), backend._fetch())
        self.assertEqual(4, len(waits))

    def test_a_stale_ref_lock_ends_at_the_bound_with_gits_reason(self):
        backend, _ = self._held_lock()
        now = [time.monotonic()]
        start = now[0]

        def wait(seconds):
            now[0] += seconds

        clock = SimpleNamespace(monotonic=lambda: now[0], time=time.time, sleep=wait)
        with mock.patch.object(git_mod, "time", clock), \
                mock.patch.object(git_mod, "LOCK_RETRY_S", 0.3), \
                self.assertRaises(BackendRefusal) as refused:
            backend._fetch()
        # The waits add up to the bound, on the store's own clock.
        self.assertGreaterEqual(now[0] - start, 0.3)
        self.assertLess(now[0] - start, 1)
        # The reason is git's own, whatever words this release gives a taken lock.
        self.assertIn("refs/remotes/origin/quenching", refused.exception.err["message"])

    def _assert_names_the_lock(self, refusal, lock: str):
        err = refusal.err
        self.assertEqual(os.path.realpath(lock), os.path.realpath(err["lock"]))
        self.assertGreaterEqual(err["ageSeconds"], 3600)
        self.assertEqual(shell_line(["del" if os.name == "nt" else "rm", err["lock"]]), err["remove"])
        self.assertIn(err["remove"], err["message"])
        self.assertIn(f"{err['ageSeconds']}s", err["message"])
        self.assertTrue(os.path.exists(lock), "the lock is named, never removed")

    def test_an_orphan_tracking_lock_is_named_with_its_age_and_removal(self):
        backend, lock = self._held_lock()
        os.utime(lock, (time.time() - 3600,) * 2)
        with mock.patch.object(git_mod, "LOCK_RETRY_S", 0), \
                self.assertRaises(BackendRefusal) as refused:
            backend._fetch()
        self.assertEqual("sp-git-fetch-failed", refused.exception.err["code"])
        self._assert_names_the_lock(refused.exception, lock)
        os.remove(refused.exception.err["lock"])
        self.assertEqual(self.remote_tip(), backend._fetch())

    def test_an_unreachable_remote_is_not_blamed_on_a_lock(self):
        backend, _ = self._held_lock()
        shutil.rmtree(self.remote)
        with self.assertRaises(BackendRefusal) as refused:
            backend._fetch()
        self.assertNotIn("lock", refused.exception.err)

    def test_an_orphan_pending_lock_is_named_with_its_age_and_removal(self):
        root = self.clone("a")
        backend = GitBackend(root)
        backend.create_spec("plans", canonical._case_doc("Seed"))
        info, _ = backend.read_spec(1)
        lock = os.path.join(root, ".git", *backend.pending_ref.split("/")) + ".lock"
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        with open(lock, "w"):
            pass
        os.utime(lock, (time.time() - 3600,) * 2)
        with self.assertRaises(BackendRefusal) as refused:
            backend.write_spec(info, info["text"] + "\nmine\n")
        self.assertEqual("sp-git-cas-exhausted", refused.exception.err["code"])
        self._assert_names_the_lock(refused.exception, lock)
        self.assertNotIn("kept moving", refused.exception.err["message"])
        os.remove(refused.exception.err["lock"])
        backend.write_spec(info, info["text"] + "\nmine\n")
        self.assertTrue(GitBackend(root).read_spec(1)[0]["text"].endswith("mine\n"))

    def test_a_real_fetch_error_is_not_repeated(self):
        _, calls, refusal = self._fetch_with_failures(["fatal: unable to access remote"])
        self.assertEqual(1, len(calls))
        self.assertEqual("sp-git-fetch-failed", refusal.err["code"])

    def test_no_fetch_reads_the_local_ref_even_when_the_cache_expired(self):
        a_path = self.clone("a")
        GitBackend(a_path).list_specs()
        GitBackend(self.clone("b")).create_spec("plans", canonical._case_doc())
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0), \
                mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            self.assertEqual([], GitBackend(a_path).list_specs())
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            self.assertEqual([1], [r["id"] for r in GitBackend(a_path).list_specs()])

    def test_an_external_commit_after_the_ttl_is_seen_by_the_same_instance(self):
        a_path = self.clone("a")
        b = GitBackend(self.clone("b"))
        b.create_spec("plans", canonical._case_doc())
        backend = GitBackend(a_path)
        now = [1000.0]    # injected clock: no real sleep, no dependence on how fast the test runs
        with mock.patch.object(git_mod.time, "monotonic", lambda: now[0]):
            self.assertEqual([1], [r["id"] for r in backend.list_specs()])   # memoizes a non-null tip
            b.create_spec("plans", canonical._case_doc())
            _sh(a_path, "fetch", "--quiet", "origin", "+quenching:refs/remotes/origin/quenching")
            with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
                now[0] += 0.5
                self.assertEqual([1], [r["id"] for r in backend.list_specs()])   # inside the memo window
                now[0] += 2.0   # past the window, still far inside FETCH_TTL_S
                self.assertEqual([1, 2], sorted(r["id"] for r in backend.list_specs()))

    def test_the_portal_etag_moves_after_an_external_commit_to_the_store_ref(self):
        from quenching.portal import server as srv
        from quenching.portal.panels import tarefas
        from quenching.specs import store_loan
        a_path = self.clone("a")
        writer = self.clone("w")
        GitBackend(writer).create_spec("plans", canonical._case_doc())
        _sh(a_path, "fetch", "--quiet", "origin", "+quenching:refs/remotes/origin/quenching")
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t"}
        board = "/api/panels/tarefas/board"
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}), \
                mock.patch.object(git_mod, "TIP_MEMO_S", 0):
            backends_mod._BACKEND_CACHE[a_path] = GitBackend(a_path)
            portal = srv.Portal(a_path, "t", read_only=True, port=4321,
                                panels=[tarefas.Tarefas(loan=store_loan)])
            status, hdrs, body = portal.handle("GET", board, headers)
            self.assertEqual(200, status, body)
            etag = hdrs["ETag"]
            self.assertEqual(304, portal.handle("GET", board, {**headers, "If-None-Match": etag})[0])
            outside = GitBackend(writer)
            info, _ = outside.read_spec(1)
            outside.write_spec(info, info["text"].replace(
                "title: Alpha", "title: Renamed outside the portal", 1))
            sent = outside.push()
            self.assertIsNotNone(sent["commit"], sent)    # the writer's side: the edit left
            _sh(a_path, "fetch", "--quiet", "origin", "+quenching:refs/remotes/origin/quenching")
            self.assertEqual(sent["commit"],              # and reached the portal's clone
                             _sh(a_path, "rev-parse", "refs/remotes/origin/quenching").strip())
            status, hdrs, _ = portal.handle("GET", board, {**headers, "If-None-Match": etag})
            self.assertEqual(200, status)
            self.assertNotEqual(etag, hdrs["ETag"])

    def test_a_read_only_mirror_never_touches_the_target_and_refuses_writes(self):
        target = self.clone("target")    # before the branch exists: no tracking ref yet
        GitBackend(self.clone("writer")).create_spec("plans", canonical._case_doc())
        mirror = GitBackend(target, mirror_dir=os.path.join(self.tmp, "data", "mirror.git"))
        self.assertEqual([1], [r["id"] for r in mirror.list_specs()])
        self.assertEqual("", _sh(target, "for-each-ref", "refs/remotes/origin/quenching"))
        info, _ = mirror.read_spec(1)
        for call in (lambda: mirror.write_spec(info, "x"),
                     lambda: mirror.create_spec("plans", "x"),
                     lambda: mirror.move_spec(info, "archive")):
            with self.assertRaises(BackendRefusal) as caught:
                call()
            self.assertEqual("sp-git-read-only", caught.exception.err["code"])

    def test_an_unknown_id_is_the_shared_refusal(self):
        backend = GitBackend(self.clone("a"))
        info, err = backend.read_spec(7)
        self.assertIsNone(info)
        self.assertEqual("sp-unknown-id", err["code"])


class PendingWrites(GitStoreFixture):
    """Writes accumulate in one local pending commit; only a sync reaches the remote, and the
    branch it leaves always holds one parentless commit."""

    def _seeded(self, count: int = 2) -> tuple[str, GitBackend]:
        path = self.clone("a")
        backend = GitBackend(path)
        for n in range(count):
            backend.create_spec("plans", canonical._case_doc(f"Spec {n + 1}"))
        return path, backend

    def _append(self, backend: GitBackend, spec_id: int, line: str) -> None:
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + f"\n{line}\n")

    def test_list_reads_the_front_in_one_batch_not_one_read_per_spec(self):
        from quenching.specs.commands import read as read_mod
        _, backend = self._seeded(3)
        emitter = mock.Mock()
        args = mock.Mock(json=True, lean=False, full=True, limit=None, offset=None, phase=None, sections=None)
        with mock.patch.object(read_mod, "open_backend", return_value=(backend, None)), \
                mock.patch.object(GitBackend, "read_spec", side_effect=AssertionError("per-spec read")), \
                mock.patch.object(read_mod, "front_fields", return_value={}), \
                contextlib.redirect_stdout(__import__("io").StringIO()) as buf:
            self.assertEqual(0, read_mod.cmd_list(args, backend.repo_root, emitter))
        self.assertEqual([1, 2, 3], [r["id"] for r in json.loads(buf.getvalue())["specs"]])

    def test_a_local_creation_pushes_nothing_and_the_sync_sends_it(self):
        path, backend = self._seeded(1)
        before = self.remote_tip()
        with _git_spawns() as spawns:
            first = backend.create_spec("plans", canonical._case_doc("Two"), push=False)
            second = backend.create_spec("plans", canonical._case_doc("Three"), push=False)
        self.assertEqual(("quenching:specs/2.md", "quenching:specs/3.md"), (first, second))
        self.assertNotIn("push", spawns)
        self.assertNotIn("fetch", spawns)
        self.assertEqual(before, self.remote_tip())
        self.assertEqual([2, 3], backend.pending_state()["specs"])
        backend.push()
        self.assertEqual("4\n", self.remote_file(COUNTER_PATH))
        self.assertTrue(self.remote_file("specs/3.md"))
        self.assertIsNone(backend._pending())

    def test_a_local_creation_allocates_over_the_remote_counter(self):
        _, mine = self._seeded(1)
        other = GitBackend(self.clone("b"))
        other.create_spec("plans", canonical._case_doc("Elsewhere"))      # id 2, pushed
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            self.assertEqual("quenching:specs/3.md",
                             mine.create_spec("plans", canonical._case_doc("Mine"), push=False))

    def test_two_clones_creating_locally_collide_at_the_push_and_never_overwrite(self):
        _, one = self._seeded(1)
        two = GitBackend(self.clone("b"))
        self.assertEqual("quenching:specs/2.md",
                         one.create_spec("plans", canonical._case_doc("One"), push=False))
        self.assertEqual("quenching:specs/2.md",
                         two.create_spec("plans", canonical._case_doc("Two"), push=False))
        one.push()
        with self.assertRaises(BackendRefusal):
            two.push()
        self.assertIn("One", self.remote_file("specs/2.md"))
        self.assertIsNotNone(two._pending())

    @staticmethod
    def _unanswered(backend: GitBackend, *commands: str):
        """`backend._git` where git gives no answer to `commands` on the pending ref."""
        real = backend._git

        def git(*argv, **kw):
            if argv[0] in commands and any(backend.pending_ref in a for a in argv):
                return git_mod.GIT_NO_ANSWER, b"", "injected: no answer"
            return real(*argv, **kw)
        return mock.patch.object(backend, "_git", side_effect=git)

    def test_a_push_that_cannot_read_the_pending_ref_refuses_and_keeps_the_write(self):
        _, backend = self._seeded(1)
        backend.push()
        sent = self.remote_tip()
        self._append(backend, 1, "unsent")
        with mock.patch.object(git_mod, "TIP_MEMO_S", -1), self._unanswered(backend, "rev-parse"), \
                self.assertRaises(BackendRefusal) as caught:
            backend.push()
        self.assertEqual("sp-git-pending-unread", caught.exception.err["code"])
        self.assertIn("cq specs push", caught.exception.err["message"])
        self.assertEqual(sent, self.remote_tip())
        self.assertEqual([1], backend.pending_state()["specs"])
        self.assertEqual(backend.push()["commit"], self.remote_tip())
        self.assertIn("unsent", GitBackend(self.clone("reader")).read_spec(1)[0]["text"])

    def test_an_unanswered_cleanup_after_a_landed_push_is_not_a_refusal(self):
        _, backend = self._seeded(1)
        self._append(backend, 1, "sent")
        real, pushed = backend._git, []

        def git(*argv, **kw):
            if argv[0] == "push":
                pushed.append(True)
            elif pushed and backend.pending_ref in " ".join(argv):
                return git_mod.GIT_NO_ANSWER, b"", "injected: no answer"
            return real(*argv, **kw)
        with mock.patch.object(backend, "_git", side_effect=git):
            commit = backend.push()["commit"]
        self.assertEqual(commit, self.remote_tip())
        self.assertEqual("unchanged", backend.push()["history"])   # the next sync retires the ref
        self.assertIsNone(backend.pending_state())

    def test_an_unreachable_or_absent_remote_still_takes_local_writes(self):
        path = self.clone("a")
        _sh(path, "remote", "set-url", "origin", os.path.join(self.tmp, "gone.git"))
        for name in ("unreachable", "absent"):
            if name == "absent":
                _sh(path, "remote", "remove", "origin")
            with self.subTest(name), mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
                backend = GitBackend(path)
                before = len(backend.list_specs())     # nothing pending is still no refusal
                backend.create_spec("plans", canonical._case_doc(name), push=False)
                self.assertEqual(before + 1, len(backend.list_specs()))
                self.assertIsNotNone(backend.pending_state())
                with self.assertRaises(BackendRefusal) as caught:
                    backend.push()
                self.assertNotEqual("sp-git-pending-unread", caught.exception.err["code"])
                self.assertIsNotNone(backend.pending_state())

    def test_a_deferred_write_leaves_the_remote_untouched(self):
        _, backend = self._seeded()
        before = self.remote_tip()
        self._append(backend, 1, "local")
        self._append(backend, 2, "local too")
        self.assertEqual(before, self.remote_tip())
        pending = backend._pending()
        self.assertEqual(before, backend._parent(pending))   # one commit on the remote tip
        self.assertEqual("[skip ci] specs: write 1; write 2",
                         _sh(backend.repo_root, "log", "-1", "--format=%s", pending).strip())

    def test_the_pending_state_dates_the_first_unsent_write(self):
        _, backend = self._seeded()
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2026-01-02T03:04:05+00:00",
                                          "GIT_COMMITTER_DATE": "2026-01-02T03:04:05+00:00"}):
            self._append(backend, 1, "first")
        self._append(backend, 2, "later")
        self.assertEqual({"specs": [1, 2], "artifacts": [], "since": "2026-01-02T03:04:05+00:00"},
                         {k: v for k, v in backend.pending_state().items() if k != "commit"})

    def test_reads_see_their_own_writes_across_instances_and_without_a_fetch(self):
        path, backend = self._seeded()
        self._append(backend, 1, "local")
        self.assertTrue(GitBackend(path).read_spec(1)[0]["text"].endswith("local\n"))
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}):
            self.assertTrue(GitBackend(path).read_spec(1)[0]["text"].endswith("local\n"))
            self.assertTrue(GitBackend(path).has_local_ref())

    def test_a_read_over_a_pending_write_spawns_each_git_question_once(self):
        path, backend = self._seeded()
        self._append(backend, 1, "local")
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}), _git_spawns() as spawns:
            self.assertTrue(GitBackend(path).read_spec(1)[0]["text"].endswith("local\n"))
        self.assertEqual(["for-each-ref", "ls-tree", "ls-tree", "cat-file"], spawns)

    def test_the_origin_url_is_read_once_per_process(self):
        from quenching.common import config as common_config
        from quenching.specs import members as members_mod
        path = self.clone("a")
        with _git_spawns() as spawns:
            common_config.detect_provider(path)
            backend, err = git_mod.open_git_backend(path)
            url = members_mod.origin_url(path)
        self.assertEqual({}, err)
        self.assertEqual(self.remote, backend.remote_url)
        self.assertEqual(self.remote, url)
        self.assertEqual(1, spawns.count("remote"), spawns)

    def test_a_read_after_a_remote_move_replays_in_memory_and_never_moves_the_pending_ref(self):
        path, backend = self._seeded()
        self._append(backend, 1, "local")
        pending = backend._pending()
        other = GitBackend(self.clone("b"))
        self._append(other, 2, "remote")
        other.push()
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            fresh = GitBackend(path)
            self.assertTrue(fresh.read_spec(1)[0]["text"].endswith("local\n"))
            self.assertTrue(fresh.read_spec(2)[0]["text"].endswith("remote\n"))
        self.assertEqual(pending, backend._pending())

    def test_a_write_after_a_fetch_persists_the_replay_on_the_new_tip(self):
        path, backend = self._seeded()
        self._append(backend, 1, "local")
        other = GitBackend(self.clone("b"))
        self._append(other, 2, "remote")
        other.push()
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            fresh = GitBackend(path)
            self._append(fresh, 1, "again")
        self.assertEqual(self.remote_tip(), fresh._parent(fresh._pending()))
        self.assertEqual({"specs": [1], "artifacts": [], "commit": fresh._pending()},
                         {k: v for k, v in fresh.pending_state().items() if k != "since"})

    def test_a_sync_is_one_parentless_commit_with_every_pending_change(self):
        _, backend = self._seeded()
        self._append(backend, 1, "one")
        self._append(backend, 2, "two")
        backend.create_spec("plans", canonical._case_doc("Three"))
        self.assertEqual(["[skip ci] specs: write 1; write 2; create 3"], self.remote_log())
        self.assertEqual("", _sh(self.remote, "log", "--format=%P", "quenching").strip())
        self.assertTrue(self.remote_file("specs/1.md").endswith("one\n"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("two\n"))
        self.assertIsNone(backend._pending())
        self.assertIsNone(backend.pending_state())

    def test_archive_syncs_and_carries_the_pending_writes(self):
        _, backend = self._seeded()
        self._append(backend, 2, "pending")
        info, _ = backend.read_spec(1)
        backend.move_spec(info, "archive")
        self.assertEqual(["[skip ci] specs: write 2; archive 1"], self.remote_log())
        self.assertTrue(self.remote_file("specs/2.md").endswith("pending\n"))

    def test_a_write_landing_between_the_push_and_the_close_survives(self):
        path, backend = self._seeded()
        self._append(backend, 1, "sent")
        late = GitBackend(path)
        real_push = GitBackend._push

        def push_then_write(this, lease, commit):
            result = real_push(this, lease, commit)
            self._append(late, 2, "late-write")
            return result
        with mock.patch.object(GitBackend, "_push", push_then_write):
            backend.push()
        self.assertTrue(self.remote_file("specs/1.md").endswith("sent\n"))
        self.assertNotIn("late-write", self.remote_file("specs/2.md"))
        pending = backend._pending()
        self.assertEqual(self.remote_tip(), backend._parent(pending))
        self.assertTrue(GitBackend(path).read_spec(2)[0]["text"].endswith("late-write\n"))
        backend.push()
        self.assertTrue(self.remote_file("specs/2.md").endswith("late-write\n"))
        self.assertEqual(1, len(self.remote_log()))

    def _sync_with_a_late_revert(self, *others: int) -> tuple[GitBackend, str]:
        """Spec 1 (and `others`) pending, then `push()`, with a second instance of the same clone
        writing spec 1 back to its remote text after the sync read the pending ref and before
        its push and close, while the tracking ref still holds the sync's base."""
        path, backend = self._seeded()
        original = backend.read_spec(1)[0]["text"]
        self._append(backend, 1, "sent")
        for spec_id in others:
            self._append(backend, spec_id, "sent too")
        late = GitBackend(path)
        real_push = GitBackend._push
        done = []

        def revert_then_push(this, lease, commit):
            if this is backend and not done:
                done.append(True)
                info, _ = late.read_spec(1)
                late.write_spec(info, original)
            return real_push(this, lease, commit)
        with mock.patch.object(GitBackend, "_push", revert_then_push):
            backend.push()
        return backend, original

    def test_a_late_write_back_to_the_base_of_the_only_sent_spec_survives(self):
        backend, original = self._sync_with_a_late_revert()
        self.assertTrue(self.remote_file("specs/1.md").endswith("sent\n"))
        self.assertEqual([1], backend.pending_state()["specs"])
        self.assertEqual(original, GitBackend(backend.repo_root).read_spec(1)[0]["text"])
        backend.push()
        self.assertEqual(original, self.remote_file("specs/1.md"))

    def test_a_late_write_back_to_the_base_of_one_of_several_sent_specs_survives(self):
        backend, original = self._sync_with_a_late_revert(2)
        self.assertEqual([1], backend.pending_state()["specs"])   # spec 2 left with the sync
        backend.push()
        self.assertEqual(original, self.remote_file("specs/1.md"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("sent too\n"))

    def _drifted(self) -> tuple[str, GitBackend, GitBackend, str]:
        """Clone `a` holds a pending write on spec 1 based on T0; another clone then moves the
        remote twice (T1, T2). Returns the path, the syncing instance, the other clone and T1,
        the tip a late writer in clone `a` read before the sync fetched T2."""
        path, backend = self._seeded(3)
        self._append(backend, 1, "sent")
        other = GitBackend(self.clone("b"))
        self._append(other, 3, "x1")
        other.push()
        _sh(path, "fetch", "--quiet", "origin", "+quenching:refs/remotes/origin/quenching")
        return path, backend, other, self.remote_tip()

    def _sync_with_late_write(self, backend: GitBackend, path: str, late_tip: str,
                              spec_id: int, line: str) -> None:
        """`backend.push()`, with a second instance of the same clone writing `spec_id` between
        the push and the close, on the tracking tip it read before the sync's fetch."""
        late = GitBackend(path)
        real_push = GitBackend._push

        def push_then_write(this, lease, commit):
            result = real_push(this, lease, commit)
            if result[0] == 0 and this is backend:
                with mock.patch.object(late, "_local_tip", return_value=late_tip):
                    self._append(late, spec_id, line)
            return result
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0), \
                mock.patch.object(GitBackend, "_push", push_then_write):
            backend.push()

    def test_a_late_write_on_an_older_tip_never_reverts_the_remote(self):
        path, backend, other, t1 = self._drifted()
        self._append(other, 3, "x2")
        other.push()
        self._sync_with_late_write(backend, path, t1, 2, "late-2")
        self.assertTrue(self.remote_file("specs/3.md").endswith("x2\n"))
        self.assertEqual([2], backend.pending_state()["specs"])   # only the late write's intent
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            GitBackend(path).push()
        self.assertTrue(self.remote_file("specs/3.md").endswith("x2\n"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("late-2\n"))
        self.assertTrue(self.remote_file("specs/1.md").endswith("sent\n"))

    def test_a_late_write_on_an_older_tip_never_resurrects_an_archived_spec(self):
        path, backend, other, t1 = self._drifted()
        info, _ = other.read_spec(3)
        other.move_spec(info, "archive")
        self._sync_with_late_write(backend, path, t1, 2, "late-2")
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            GitBackend(path).push()
        names = _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").split()
        self.assertIn("specs/archive/3.md", names)
        self.assertNotIn("specs/3.md", names)
        self.assertTrue(self.remote_file("specs/2.md").endswith("late-2\n"))

    def test_a_late_write_to_a_spec_the_sync_moved_refuses_at_the_next_sync(self):
        path, backend, other, t1 = self._drifted()
        self._append(other, 3, "x2")
        other.push()
        self._sync_with_late_write(backend, path, t1, 3, "late-3")
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            with self.assertRaises(BackendRefusal) as caught:
                GitBackend(path).push()
        self.assertEqual([3], caught.exception.err["ids"])
        self.assertTrue(self.remote_file("specs/3.md").endswith("x2\n"))

    def test_the_close_never_moves_the_tracking_ref_backward(self):
        path, backend = self._seeded()
        self._append(backend, 1, "sent")
        other = GitBackend(self.clone("b"))
        real_push = GitBackend._push

        def push_then_newer_tip(this, lease, commit):
            result = real_push(this, lease, commit)
            if result[0] == 0 and this is backend:
                with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
                    self._append(other, 2, "newer")
                    other.push()
                _sh(path, "fetch", "--quiet", "origin",
                    "+quenching:refs/remotes/origin/quenching")
            return result
        with mock.patch.object(GitBackend, "_push", push_then_newer_tip):
            backend.push()
        self.assertEqual(self.remote_tip(), backend._local_tip())

    def test_a_conflict_on_a_stale_cached_tip_is_judged_again_on_a_fresh_fetch(self):
        path, backend = self._seeded()
        t0 = self.remote_tip()
        other = GitBackend(self.clone("b"))
        self._append(other, 1, "remote")
        other.push()
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            self._append(GitBackend(path), 1, "local on the new tip")
        _sh(path, "update-ref", "refs/remotes/origin/quenching", t0)   # a stale tracking ref
        result = GitBackend(path).push()                               # the cache is fresh
        self.assertEqual("collapsed", result["history"])
        self.assertTrue(self.remote_file("specs/1.md").endswith("local on the new tip\n"))

    def test_a_write_blocked_by_another_conflict_names_the_written_spec(self):
        path, backend = self._seeded()
        self._append(backend, 1, "local")
        other = GitBackend(self.clone("b"))
        self._append(other, 1, "remote")
        self._append(other, 2, "remote")
        other.push()
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            fresh = GitBackend(path)
            info, _ = fresh.read_spec(2)
        with self.assertRaises(BackendRefusal) as caught:
            fresh.write_spec(info, info["text"] + "\nmine\n")
        err = caught.exception.err
        self.assertEqual(([2], [1]), (err["ids"], err["blockedBy"]))
        self.assertIn("spec(s) 2 changed", err["message"])

    def test_a_local_write_never_fetches(self):
        _, backend = self._seeded()
        info, _ = backend.read_spec(1)
        calls = []
        real = GitBackend._git

        def spy(this, *argv, **kwargs):
            if this is backend:  # a portal thread left by another test fetches for its own
                calls.append(argv[0])
            return real(this, *argv, **kwargs)
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0), \
                mock.patch.object(GitBackend, "_git", spy):
            backend.write_spec(info, info["text"] + "\noffline\n")
        self.assertNotIn("fetch", calls)
        self.assertEqual([1], backend.pending_state()["specs"])

    def test_writing_a_spec_back_to_its_remote_text_leaves_nothing_to_send(self):
        _, backend = self._seeded()
        info, _ = backend.read_spec(1)
        original = info["text"]
        backend.write_spec(info, original + "\nedit\n")
        info, _ = backend.read_spec(1)
        backend.write_spec(info, original)
        self.assertIsNone(backend.pending_state())          # `status`: nothing pending
        before = self.remote_tip()
        self.assertIsNone(backend.push()["commit"])         # the sync pushes nothing
        self.assertEqual(before, self.remote_tip())
        self.assertIsNone(backend._pending())               # and retires the empty commit

    def test_a_write_after_every_change_went_back_starts_its_own_operations_and_date(self):
        _, backend = self._seeded()
        info, _ = backend.read_spec(1)
        original = info["text"]
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": "2026-01-02T03:04:05+00:00",
                                          "GIT_COMMITTER_DATE": "2026-01-02T03:04:05+00:00"}):
            backend.write_spec(info, original + "\nedit\n")
            info, _ = backend.read_spec(1)
            backend.write_spec(info, original)
        self._append(backend, 2, "next")
        state = backend.pending_state()
        self.assertEqual([2], state["specs"])
        self.assertNotEqual("2026-01-02T03:04:05+00:00", state["since"])
        self.assertEqual("[skip ci] specs: write 2",
                         _sh(backend.repo_root, "log", "-1", "--format=%s", state["commit"]).strip())

    def _race(self, backend: GitBackend, rival: GitBackend, times: int):
        """Patch `backend._commit` so `rival` (another process of the same clone) moves the
        pending ref between `backend`'s read of it and its compare-and-swap, `times` times."""
        lost = [0]
        real = GitBackend._commit

        def commit_then_rival_writes(*args, **kwargs):
            result = real(backend, *args, **kwargs)
            if lost[0] < times:
                lost[0] += 1
                self._append(rival, 2, f"rival {lost[0]}")
            return result
        return mock.patch.object(backend, "_commit", side_effect=commit_then_rival_writes), lost

    def test_two_processes_racing_the_pending_ref_retry_and_both_land(self):
        path, backend = self._seeded()
        rival = GitBackend(path)
        info, _ = backend.read_spec(1)
        patcher, lost = self._race(backend, rival, 1)
        with patcher:
            backend.write_spec(info, info["text"] + "\nmine\n")
        self.assertEqual(1, lost[0])
        self.assertEqual([1, 2], backend.pending_state()["specs"])
        fresh = GitBackend(path)
        self.assertTrue(fresh.read_spec(1)[0]["text"].endswith("mine\n"))
        self.assertTrue(fresh.read_spec(2)[0]["text"].endswith("rival 1\n"))

    def test_a_pending_ref_that_keeps_moving_refuses_and_writes_nothing(self):
        path, backend = self._seeded()
        rival = GitBackend(path)
        info, _ = backend.read_spec(1)
        patcher, lost = self._race(backend, rival, git_mod.MAX_ATTEMPTS)
        with patcher, self.assertRaises(BackendRefusal) as caught:
            backend.write_spec(info, info["text"] + "\nmine\n")
        self.assertEqual("sp-git-cas-exhausted", caught.exception.err["code"])
        self.assertEqual(git_mod.MAX_ATTEMPTS, lost[0])
        self.assertEqual([2], backend.pending_state()["specs"])
        self.assertNotIn("mine", GitBackend(path).read_spec(1)[0]["text"])

    def test_a_refused_collapse_with_nothing_pending_appends_nothing(self):
        _, backend = self._seeded()
        _sh(self.remote, "config", "receive.denyNonFastForwards", "true")
        self._append(backend, 1, "appended")
        self.assertEqual("appended", backend.push()["history"])
        tip = self.remote_tip()
        for _ in range(2):
            result = backend.push()
            self.assertEqual((None, True), (result["commit"], result["collapseRefused"]))
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual(2, len(self.remote_log()))

    def test_a_plain_fast_forward_from_an_old_runtime_is_collapsed_by_the_next_sync(self):
        _, backend = self._seeded()
        old = self.clone("old")
        _sh(old, "fetch", "--quiet", "origin", "quenching")
        tree = _sh(old, "rev-parse", "FETCH_HEAD^{tree}").strip()
        child = _sh(old, "commit-tree", tree, "-p", "FETCH_HEAD", "-m", "old runtime").strip()
        _sh(old, "push", "--quiet", "origin", f"{child}:refs/heads/quenching")
        self.assertEqual(2, len(self.remote_log()))
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            self.assertEqual("collapsed", GitBackend(backend.repo_root).push()["history"])
        self.assertEqual(1, len(self.remote_log()))

    def test_a_remote_that_refuses_the_rewrite_receives_a_fast_forward(self):
        _, backend = self._seeded()
        _sh(self.remote, "config", "receive.denyNonFastForwards", "true")
        self._append(backend, 1, "appended")
        result = backend.push()
        self.assertEqual("appended", result["history"])
        self.assertEqual(2, len(self.remote_log()))
        self.assertTrue(self.remote_file("specs/1.md").endswith("appended\n"))
        self.assertIsNone(backend._pending())
        _sh(self.remote, "config", "receive.denyNonFastForwards", "false")
        self.assertEqual("collapsed", backend.push()["history"])
        self.assertEqual(1, len(self.remote_log()))

    def test_a_mirror_ignores_the_pending_ref(self):
        path, backend = self._seeded(1)
        self._append(backend, 1, "local")
        mirror = GitBackend(path, mirror_dir=os.path.join(self.tmp, "data", "mirror.git"))
        self.assertNotIn("local", mirror.read_spec(1)[0]["text"])


class ArtifactOwnership(GitStoreFixture):
    """The six places a write can be dropped, exercised on an artifact instead of a document.

    `docs/standards/architecture/spec-backend.md` names the spec as the unit of ownership and
    the union of its paths as what every judge looks at. These cases are the proof: each one
    fails if a judge falls back to the two document paths."""

    def _seeded(self) -> tuple[str, GitBackend]:
        path = self.clone("a")
        backend = GitBackend(path)
        backend.create_spec("plans", canonical._case_doc("Spec 1"))
        backend.create_spec("plans", canonical._case_doc("Spec 2"))
        backend.push()
        return path, GitBackend(path)

    def _append(self, backend: GitBackend, spec_id: int, line: str) -> None:
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + f"\n{line}\n")

    def _move_remotely(self, spec_id: int, line: str) -> None:
        other = GitBackend(self.clone(f"other-{spec_id}-{line.replace(' ', '-')}"))
        self._append(other, spec_id, line)
        other.push()

    def test_replay_keeps_a_pending_artifact_and_reads_the_newer_document(self):
        path, backend = self._seeded()
        backend.write_artifact(1, "h.md", "pending\n")
        self._move_remotely(2, "remote")
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            fresh = GitBackend(path)
            self.assertTrue(fresh.read_spec(2)[0]["text"].endswith("remote\n"))
            self.assertEqual("pending\n", fresh.read_artifact(1, "h.md"))
        backend.push()
        self.assertEqual("pending\n", self.remote_file("specs/artifacts/1/h.md"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("remote\n"))

    def test_the_pending_merge_keeps_an_artifact_while_the_documents_move(self):
        path, backend = self._seeded()
        backend.write_artifact(None, "h.md", "standalone\n")
        self._move_remotely(2, "remote")
        with mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            fresh = GitBackend(path)
            self._append(fresh, 1, "local")          # a local write after the fetch
        self.assertEqual("standalone\n", GitBackend(path).read_artifact(None, "h.md"))
        fresh.push()
        self.assertEqual("standalone\n", self.remote_file("specs/artifacts/_handoffs/h.md"))
        self.assertTrue(self.remote_file("specs/1.md").endswith("local\n"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("remote\n"))

    def test_a_sync_operation_carries_the_pending_artifact(self):
        _, backend = self._seeded()
        backend.write_artifact(1, "h.md", "pending\n")
        backend.create_spec("plans", canonical._case_doc("Spec 3"))
        self.assertEqual("pending\n", self.remote_file("specs/artifacts/1/h.md"))
        self.assertIn("specs/3.md", _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching"))
        self.assertIsNone(backend.pending_state())

    def test_an_artifact_written_between_the_push_and_the_close_survives(self):
        path, backend = self._seeded()
        self._append(backend, 1, "sent")
        late = GitBackend(path)
        real_push = GitBackend._push

        def push_then_write(this, lease, commit):
            result = real_push(this, lease, commit)
            late.write_artifact(2, "h.md", "late\n")
            return result
        with mock.patch.object(GitBackend, "_push", push_then_write):
            backend.push()
        missing = subprocess.run(["git", "cat-file", "-e", "quenching:specs/artifacts/2/h.md"],
                                 cwd=self.remote, capture_output=True)
        self.assertNotEqual(0, missing.returncode)                 # not in the pushed commit
        self.assertEqual([2], backend.pending_state()["specs"])
        self.assertEqual("late\n", GitBackend(path).read_artifact(2, "h.md"))
        backend.push()
        self.assertEqual("late\n", self.remote_file("specs/artifacts/2/h.md"))

    def test_a_late_artifact_on_the_sent_spec_survives_the_close(self):
        path, backend = self._seeded()
        self._append(backend, 1, "sent")
        late = GitBackend(path)
        real_push = GitBackend._push

        def push_then_write(this, lease, commit):
            result = real_push(this, lease, commit)
            late.write_artifact(1, "h.md", "late on the sent spec\n")
            return result
        with mock.patch.object(GitBackend, "_push", push_then_write):
            backend.push()
        self.assertEqual([1], backend.pending_state()["specs"])
        self.assertEqual("late on the sent spec\n", GitBackend(path).read_artifact(1, "h.md"))
        backend.push()
        self.assertEqual("late on the sent spec\n",
                         self.remote_file("specs/artifacts/1/h.md"))

    def test_pending_state_reports_an_artifact_only_write(self):
        _, backend = self._seeded()
        backend.write_artifact(None, "h.md", "no spec\n")
        state = backend.pending_state()
        self.assertEqual([], state["specs"])
        self.assertEqual(["_handoffs/h.md"], state["artifacts"])
        self.assertEqual(backend._pending(), state["commit"])
        backend.remove_artifact(None, "h.md")
        self.assertIsNone(backend.pending_state())


class Configuration(GitStoreFixture):
    def _declare(self, path: str, specs: dict | None = None) -> None:
        os.makedirs(os.path.join(path, ".claude"), exist_ok=True)
        document = {"backend": "git", **({"specs": specs} if specs else {})}
        with open(os.path.join(path, ".claude", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump(document, fh)

    def test_the_factory_opens_the_git_store_when_declared(self):
        path = self.clone("a")
        self._declare(path)
        backend, err = backends_mod.open_backend(path)
        self.assertEqual({}, err)
        self.assertIsInstance(backend, GitBackend)
        self.assertEqual("git", config_mod.load_config(path)["backend"])
        self.assertIsNone(config_mod.load_config(path)["unknownBackend"])

    def test_the_branch_config_wins_over_the_local_one_for_specs_axis_keys(self):
        path = self.clone("a")
        self._declare(path, {"tagCatalog": {"local": "from .claude"},
                             "subjects": {"s": {"name": "S", "description": "local"}}})
        GitBackend(self.clone("b")).write_config(
            {"tagCatalog": {"branch": "from the branch"}, "artifactLanguage": "pt-BR"})
        cfg = config_mod.load_config(path)
        self.assertEqual({"branch": "from the branch"}, cfg["tagCatalog"])
        self.assertEqual("local", cfg["subjects"]["s"]["description"])
        self.assertEqual("pt-BR", cfg["artifactLanguage"])

    def test_a_config_edit_is_sent_at_once_over_a_remote_one(self):
        a, b = self.clone("a"), self.clone("b")
        for path in (a, b):
            self._declare(path, {})
        GitBackend(a).write_config({"milestones": [{"id": "r1", "due": "2027-01-01"}]})
        backend = GitBackend(a)
        backend.read_config()
        GitBackend(b).write_config({"milestones": [{"id": "r1", "due": "2027-02-02"}]})
        backend.update_config(lambda s: {**s, "milestones": [*s["milestones"], {"id": "mine"}]})

        self.assertIsNone(backend.pending_state())
        self.assertEqual([("r1", "2027-02-02"), ("mine", None)],
                         [(m["id"], m.get("due")) for m in
                          json.loads(self.remote_file("quenching.json"))["specs"]["milestones"]])

    def test_a_config_edit_with_the_remote_unreachable_refuses_and_keeps_nothing(self):
        a = self.clone("a")
        self._declare(a, {})
        GitBackend(a).write_config({"milestones": [{"id": "r1"}]})
        subprocess.run(["git", "-C", a, "remote", "set-url", "origin", a + "-gone"], check=True)
        backend = GitBackend(a)
        with self.assertRaises(BackendRefusal) as caught:
            backend.update_config(lambda s: {**s, "milestones": [{"id": "mine"}]})

        self.assertIn("nothing was saved", caught.exception.err["message"])
        self.assertIsNone(backend.pending_state())
        self.assertEqual([{"id": "r1"}], backend.read_config()["milestones"])

if __name__ == "__main__":
    unittest.main()
