"""A push the remote turns down because another writer holds the ref is tried again; a hook or a
branch that refuses is answered as before, with no extra attempt."""
import os
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as fixture
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import MAX_ATTEMPTS, GitBackend

canonical = fixture.canonical


class RefContention(fixture.GitStoreFixture):
    def _pending(self) -> GitBackend:
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", canonical._case_doc("Seed"))
        backend.create_spec("plans", canonical._case_doc("Held"), push=False)
        return backend

    def _lock(self) -> str:
        path = os.path.join(self.remote, "refs", "heads", "quenching.lock")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8"):
            pass
        return path

    def _hook(self, name: str, body: str) -> None:
        path = os.path.join(self.remote, "hooks", name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)

    def _pushes(self, backend: GitBackend) -> list[tuple]:
        """Every `(lease, said)` the backend pushes."""
        seen, real = [], backend._push

        def counted(lease, commit, **kwargs):
            code, said = real(lease, commit, **kwargs)
            seen.append((lease, said))
            return code, said

        patcher = mock.patch.object(backend, "_push", counted)
        patcher.start()
        self.addCleanup(patcher.stop)
        return seen

    def _lock_for_one_attempt(self, backend: GitBackend, seen: list) -> None:
        """Held through the whole first attempt: it goes away when the next one reads the remote."""
        path, real = self._lock(), backend._fetch

        def released(*args, **kwargs):
            if seen and os.path.exists(path):
                os.remove(path)
            return real(*args, **kwargs)

        patcher = mock.patch.object(backend, "_fetch", released)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_lock_gone_after_the_first_attempt_lets_the_push_through(self):
        backend = self._pending()
        seen = self._pushes(backend)
        self._lock_for_one_attempt(backend, seen)
        result = backend.push()
        self.assertEqual(("collapsed", 2), (result["history"], result["attempts"]))
        self.assertEqual(2, len(seen))
        self.assertTrue(all(lease for lease, _ in seen), "a lock never takes the append path")
        self.assertIsNone(backend.pending_state())

    def test_a_creation_that_meets_the_lock_once_is_not_provisional(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", canonical._case_doc("Seed"))
        self._lock_for_one_attempt(backend, self._pushes(backend))
        backend.provisional = None
        backend.create_spec("plans", canonical._case_doc("Racing"), push="alone")
        self.assertIsNone(backend.provisional)

    def test_a_lock_that_stays_is_refused_with_what_git_said(self):
        backend = self._pending()
        self._lock()
        seen = self._pushes(backend)
        with self.assertRaises(git_mod.BackendRefusal) as caught:
            backend.push()
        self.assertEqual("sp-git-push-failed", caught.exception.err["code"])
        self.assertIn("cannot lock ref", caught.exception.err["message"])
        self.assertEqual(MAX_ATTEMPTS, len(seen))
        self.assertIsNotNone(backend.pending_state())

    def test_a_lock_that_stays_past_the_time_limit_names_what_git_said(self):
        backend = self._pending()
        self._lock()
        seen = self._pushes(backend)
        # No time left is read once the first attempt was refused.
        with mock.patch.object(git_mod, "time_left", lambda: 0 if seen else None), \
                self.assertRaises(git_mod.BackendRefusal) as caught:
            backend.push()
        self.assertEqual("sp-git-deadline", caught.exception.err["code"])
        self.assertIn("cannot lock ref", caught.exception.err["message"])
        self.assertEqual(1, len(seen))

    def test_a_refusing_hook_gets_no_extra_attempt_whatever_it_prints(self):
        for name in ("pre-receive", "update"):
            with self.subTest(hook=name):
                self.setUp()
                backend = self._pending()
                self._hook(name, "echo 'cannot lock ref: failed to update ref' >&2\nexit 1")
                seen = self._pushes(backend)
                with self.assertRaises(git_mod.BackendRefusal) as caught:
                    backend.push()
                self.assertEqual("sp-git-push-failed", caught.exception.err["code"])
                self.assertEqual([True, False], [bool(lease) for lease, _ in seen])
                self.assertIsNotNone(backend.pending_state())

    def test_a_branch_that_refuses_the_rewrite_is_appended_on_the_second_push(self):
        backend = self._pending()
        fixture._sh(self.remote, "config", "receive.denyNonFastForwards", "true")
        seen = self._pushes(backend)
        self.assertEqual("appended", backend.push()["history"])
        self.assertEqual([True, False], [bool(lease) for lease, _ in seen])


class RefusalReason(unittest.TestCase):
    def test_only_the_status_line_of_a_ref_dispute_counts(self):
        for reason in ("failed to update ref", "cannot lock ref 'refs/heads/q': is at a but expected b",
                       "incorrect old value provided", "reference already exists"):
            self.assertTrue(git_mod._ref_disputed(f"!\tx:y\t[remote rejected] ({reason})\nDone\n"), reason)
        for reason in ("pre-receive hook declined", "hook declined", "non-fast-forward",
                       "protected branch hook declined"):
            self.assertFalse(git_mod._ref_disputed(f"!\tx:y\t[remote rejected] ({reason})\n"), reason)
        self.assertFalse(git_mod._ref_disputed(
            "remote: !\tx:y\t[remote rejected] (failed to update ref)\n"))


if __name__ == "__main__":
    unittest.main()
