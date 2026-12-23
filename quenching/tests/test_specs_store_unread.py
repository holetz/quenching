"""git not answering the `git` store: no write the role policy refuses goes through, reads keep
answering from the pushed tip and say what they could not read, and a handoff says why it stayed."""

import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture, _sh
from test_specs_roles import DOC, PEOPLE
from quenching.specs import backends as backends_mod
from quenching.specs import roles, store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

NO_ANSWER = (git_mod.GIT_NO_ANSWER, b"", "injected: no answer")


class Unread(GitStoreFixture):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0", "QUENCHING_ACTOR": "bruno",
                                           git_mod.NO_FETCH_ENV: "1"})
        env.start()
        self.addCleanup(env.stop)
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".agents"))
        with open(os.path.join(self.path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        store = GitBackend(self.path)
        store.create_spec("plans", DOC)
        store.write_config({"people": PEOPLE, "rolePolicy": {"mode": "enforce"}})
        store.push()
        self.addCleanup(mock.patch.stopall)

    def run_cli(self, *argv):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--root", self.path, *argv])
        return code, out.getvalue(), err.getvalue()

    def silent(self, matches):
        """git gives no answer to the calls `matches(argv)` picks, in every backend."""
        real = GitBackend._git

        def git(backend, *argv, **kw):
            return NO_ANSWER if matches(argv) else real(backend, *argv, **kw)
        return mock.patch.object(GitBackend, "_git", git)

    FAILURES = {
        "pending": lambda argv: argv[0] in ("for-each-ref", "rev-parse")
        and any(git_mod.PENDING_PREFIX in a for a in argv),
        "config blob": lambda argv: argv[0] == "cat-file",
        "every read": lambda argv: argv[0] in ("for-each-ref", "rev-parse", "ls-tree",
                                               "cat-file", "show", "fetch"),
    }

    def approve(self):
        return self.run_cli("record", "1", "approved", "--by", "session", "--json")

    def test_a_forbidden_write_never_goes_through_while_git_is_silent(self):
        code, out, _ = self.approve()
        self.assertEqual((2, "sp-role-forbidden"), (code, json.loads(out)["code"]), out)
        for name, matches in self.FAILURES.items():
            with self.subTest(name), self.silent(matches):
                code, out, _ = self.approve()
                self.assertEqual(2, code, out)
                self.assertIn(json.loads(out)["code"],
                              ("sp-role-forbidden", "sp-role-policy-unread"), out)
        self.assertNotIn("approved:", GitBackend(self.path).read_spec(1)[0]["text"])

    @contextlib.contextmanager
    def only_while_reading_config(self, matches):
        """The failure hits the config read alone: every call after it is answered."""
        real = GitBackend.read_config

        def read_config(backend):
            with self.silent(matches):
                return real(backend)
        with mock.patch.object(GitBackend, "read_config", read_config):
            yield

    def test_a_failure_of_the_config_read_alone_keeps_the_policy(self):
        for name, matches in self.FAILURES.items():
            with self.subTest(name), self.only_while_reading_config(matches):
                code, out, _ = self.approve()
                self.assertEqual((2, "sp-role-forbidden"), (code, json.loads(out).get("code")), out)

    def test_a_missing_config_blob_refuses_the_write_and_lets_the_reads_say_so(self):
        store = GitBackend(self.path)
        blob = _sh(self.path, "rev-parse", f"{store.tracking_ref}:quenching.json").strip()
        os.remove(os.path.join(self.path, ".git", "objects", blob[:2], blob[2:]))
        code, out, _ = self.approve()
        self.assertEqual((2, "sp-role-policy-unread"), (code, json.loads(out)["code"]), out)
        for argv in (("status", "1", "--json"), ("config", "--json"), ("list", "--json")):
            with self.subTest(argv[0]):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(0, code, out + err)
                self.assertIn("quenching.json could not be read", err)
                self.assertEqual(1, err.count("quenching.json could not be read"), err)

    def test_reads_answer_from_the_pushed_tip_and_say_pending_is_unknown(self):
        with self.silent(self.FAILURES["pending"]):
            code, out, err = self.run_cli("status", "1", "--json")
            obj = json.loads(out)
            self.assertEqual((0, "unknown"), (code, obj["pending"]), out)
            self.assertIn("injected: no answer", obj["pendingReason"])
            for argv in (("list", "--json"), ("config", "--json"), ("status", "1")):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(0, code, out + err)
            self.assertIn("pending: unknown", out)
            code, out, _ = self.run_cli("push", "--json")
            self.assertEqual((2, "sp-git-pending-unread"), (code, json.loads(out)["code"]), out)

    def test_a_handoff_says_why_it_stayed_and_that_the_spec_is_unknown(self):
        body = os.path.join(self.tmp, "h.md")
        with open(body, "w", encoding="utf-8") as fh:
            fh.write("## Objetivo\nx\n## Estado\nx\n## Próximos passos\nx\n")
        from quenching.specs.commands import find, handoff
        refusal = git_mod._refusal("sp-git-pending-unread", "git did not say; run the push")
        with mock.patch.object(handoff, "missing_sections", return_value=[]), \
                mock.patch.object(GitBackend, "push", side_effect=refusal), \
                mock.patch.object(find, "find_match", side_effect=refusal):
            code, out, err = self.run_cli("handoff", "write", "--from", body, "--focus", "x",
                                          "--push", "--json")
        obj = json.loads(out)
        self.assertEqual((0, False), (code, obj["sent"]), out)
        self.assertIn("git did not say", obj["message"])
        self.assertIn("cq specs push", obj["message"])
        self.assertIn("cq specs push", obj["block"])
        self.assertIsNone(obj["spec"])
        self.assertIn("git did not say", obj["specUnread"])

    def test_an_unread_ref_reaches_the_json_and_never_reads_as_an_empty_store(self):
        tip = GitBackend(self.path).tracking_ref
        unread = {
            "pending": self.FAILURES["pending"],
            "tip": lambda argv: argv[0] == "for-each-ref"
            or (argv[0] == "rev-parse" and any(tip in a for a in argv)),
        }
        for name, matches in unread.items():
            for argv in (("list", "--json"), ("status", "1", "--json"), ("status", "9", "--json")):
                with self.subTest(name, argv=argv), self.silent(matches):
                    _, out, _ = self.run_cli(*argv)
                    notice = json.loads(out)["storeRead"]
                    self.assertEqual("sp-git-ref-unread", notice["refusal"], out)
        self.assertNotIn("storeRead", json.loads(self.run_cli("list", "--json")[1]))

    def test_the_portal_asks_again_after_a_read_that_failed(self):
        with self.silent(self.FAILURES["pending"]):
            self.assertIn("storeRead", store_loan.verb(self.path, ["list"])[1])
        code, payload = store_loan.verb(self.path, ["list"])
        self.assertEqual((0, 1), (code, payload["count"]), payload)
        self.assertNotIn("storeRead", payload)


class NeverRead(GitStoreFixture):
    """A clone with no local ref of the store: only a remote that answered says there is none."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0", "QUENCHING_ACTOR": "bruno",
                                           git_mod.NO_FETCH_ENV: ""})
        env.start()
        self.addCleanup(env.stop)

    def checkout(self, name):
        path = self.clone(name)
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        return path

    def capture(self, path, name):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", path, "new", name, "--json"])
        return code, json.loads(out.getvalue())

    def refuse_fetches(self, path):
        _sh(path, "config", "remote.origin.uploadpack", "false")

    def test_a_refused_fetch_with_no_local_ref_refuses_the_write_and_says_what_was_tried(self):
        seed = self.checkout("seed")
        store = GitBackend(seed)
        store.create_spec("plans", DOC)
        store.write_config({"people": PEOPLE,
                            "rolePolicy": {"mode": "enforce", "actions": {"capture": ["po"]}}})
        store.push()
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        path = os.path.join(self.tmp, "b")
        _sh(self.tmp, "clone", "--quiet", "--single-branch", "--branch", "main", self.remote, path)
        os.makedirs(os.path.join(path, ".agents"))
        shutil.copy(os.path.join(seed, ".agents", "quenching.json"),
                    os.path.join(path, ".agents"))
        self.refuse_fetches(path)
        code, payload = self.capture(path, "x")
        self.assertEqual((2, "sp-role-policy-unread"), (code, payload["code"]), payload)
        for said in ("holds no copy", "restore access", "could not fetch"):
            self.assertIn(said, payload["message"])
        self.assertEqual("", _sh(path, "for-each-ref", "refs/quenching").strip())

    def unreachable(self, path):
        _sh(path, "config", "remote.origin.url", os.path.join(self.tmp, "not-created.git"))

    def started(self, name, commit):
        path = os.path.join(self.tmp, name)
        _sh(self.tmp, "init", "--quiet", "-b", "main", path)
        _sh(path, "remote", "add", "origin", os.path.join(self.tmp, "not-created.git"))
        if commit:
            _sh(path, "commit", "--quiet", "--allow-empty", "-m", "start")
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git"}, fh)
        return path

    def test_a_repository_started_here_goes_on_and_says_the_policy_was_not_read(self):
        for name, commit in (("unborn", False), ("committed", True)):
            with self.subTest(name):
                path = self.started(name, commit)
                for spec in ("first", "second"):
                    code, payload = self.capture(path, spec)
                    self.assertEqual(0, code, payload)
                    for said in ("policy could not be read", "never reached"):
                        self.assertIn(said, payload["storeRead"]["message"])
                    self.assertNotIn("QUENCHING_SPECS_NO_FETCH", json.dumps(payload))

    def test_whatever_may_have_come_from_the_remote_refuses(self):
        seed = self.checkout("seed")
        _sh(seed, "commit", "--quiet", "--allow-empty", "-m", "seed")
        _sh(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        sha = _sh(seed, "rev-parse", "HEAD").strip()
        empty = os.path.join(self.tmp, "empty.git")
        _sh(self.tmp, "init", "--quiet", "--bare", empty)

        def clone(*argv, source=self.remote):
            def make(path):
                _sh(self.tmp, "clone", "--quiet", *argv, source, path)
            return make

        def ci(*fetch, detach=True):
            def make(path):
                _sh(self.tmp, "init", "--quiet", "-b", "main", path)
                _sh(path, "remote", "add", "origin", self.remote)
                _sh(path, "fetch", "--quiet", *fetch)
                if detach:
                    _sh(path, "checkout", "--quiet", "--detach", sha)
            return make

        def renamed(path):
            clone()(path)
            _sh(path, "remote", "rename", "origin", "upstream")
            _sh(path, "remote", "add", "origin", self.remote)

        def packed(path):
            clone("--single-branch", "--branch", "main")(path)
            _sh(path, "pack-refs", "--all")

        def bare_worktree(path):
            clone("--bare")(path + ".git")
            _sh(path + ".git", "worktree", "add", "--quiet", path, "main")

        shapes = {
            "single-branch": clone("--single-branch", "--branch", "main"),
            "shallow": clone("--depth", "1", "--no-local"),
            "empty-repository": clone(source=empty),
            "other-remote-name": clone("-o", "upstream"),
            "renamed": renamed,
            "packed": packed,
            "mirror": clone("--mirror"),
            "bare-worktree": bare_worktree,
            "ci-pull-ref": ci("origin", f"{sha}:refs/remotes/pull/1/merge"),
            "ci-detached": ci("origin", sha),
            "ci-no-fetch-head": ci("--no-write-fetch-head", "origin", sha),
            "ci-into-a-branch": ci("--no-write-fetch-head", "origin", f"{sha}:refs/heads/ci",
                                   detach=False),
        }
        for name, make in shapes.items():
            with self.subTest(name):
                path = os.path.join(self.tmp, name)
                make(path)
                if name == "other-remote-name":
                    _sh(path, "remote", "add", "origin", self.remote)
                os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
                with open(os.path.join(path, ".agents", "quenching.json"), "w") as fh:
                    json.dump({"backend": "git"}, fh)
                self.unreachable(path)
                code, payload = self.capture(path, "x")
                self.assertEqual((2, "sp-role-policy-unread"), (code, payload.get("code")), payload)
                self.assertNotIn("QUENCHING_SPECS_NO_FETCH", json.dumps(payload))

    def test_a_new_repository_and_offline_work_with_a_local_ref_go_on(self):
        path = self.checkout("a")
        code, payload = self.capture(path, "first")          # the remote answers: no store yet
        self.assertEqual(0, code, payload)
        self.refuse_fetches(path)
        code, payload = self.capture(path, "pending-only")   # offline, the pending ref is there
        self.assertEqual(0, code, payload)
        _sh(path, "config", "--unset", "remote.origin.uploadpack")
        GitBackend(path).push()
        self.refuse_fetches(path)
        shutil.rmtree(os.environ["XDG_CACHE_HOME"], True)    # past the fetch window
        code, payload = self.capture(path, "pushed")         # offline, the tracking ref is there
        self.assertEqual(0, code, payload)


if __name__ == "__main__":
    unittest.main()
