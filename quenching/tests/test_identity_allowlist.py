"""Executable proofs for the identity allowlist (`quenching.common.identity`)."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import identity
from test_leak_scan import git, init_repo

ALLOWED = ["dev@example.org", "*@users.noreply.github.com"]
OUTSIDE = "someone@corp.example"


def declare(root: str, value) -> None:
    path = pathlib.Path(root, ".agents", "quenching.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"backend": "git", "shared": {}}
    if value is not ...:
        document["shared"]["gitIdentity"] = value
    path.write_text(json.dumps(document), encoding="utf-8")


class IdentityRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        clean_env = {k: v for k, v in os.environ.items()
                     if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}
        clean_env["QUENCHING_USER_CONFIG"] = os.path.join(self._tmp.name, "no-user-layer.json")
        patcher = mock.patch.dict(os.environ, clean_env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = str(pathlib.Path(self._tmp.name, "repo"))
        os.mkdir(self.repo)
        init_repo(self.repo)


class Declaration(IdentityRepo):
    def test_absent_declares_nothing(self):
        self.assertIsNone(identity.load_allowlist(self.repo))
        declare(self.repo, ...)
        self.assertIsNone(identity.load_allowlist(self.repo))
        declare(self.repo, {})
        self.assertIsNone(identity.load_allowlist(self.repo))

    def test_a_list_is_read_and_trimmed(self):
        declare(self.repo, {"allowedEmails": [" dev@example.org ", "*@x.org"]})
        self.assertEqual(identity.load_allowlist(self.repo), ["dev@example.org", "*@x.org"])

    def test_malformed_shapes_fail_closed(self):
        for value in ([], "dev@example.org", ["ok@x.org", ""], ["ok@x.org", 3], None):
            declare(self.repo, {"allowedEmails": value})
            with self.subTest(value=value), self.assertRaises(identity.AllowlistInvalid):
                identity.load_allowlist(self.repo)
        declare(self.repo, ["dev@example.org"])
        with self.assertRaises(identity.AllowlistInvalid):
            identity.load_allowlist(self.repo)


    def test_an_unreadable_shape_says_in_one_line_the_file_and_what_to_fix(self):
        path = pathlib.Path(self.repo, ".agents", "quenching.json")
        path.parent.mkdir(exist_ok=True)
        listed = '{"allowedEmails": ["a@b.c"]}'
        for text, fix in (
                ("{", "repair the JSON"),
                ('{"shared": []}', "make it an object"),
                ('{"shared": {"gitIdentity": null}}', "make it an object"),
                ('{"shared": {"gitIdentity": %s}, "shared": {}}' % listed, "join the declarations")):
            path.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaises(identity.ConfigUnreadable) as caught:
                identity.load_allowlist(self.repo)
            message = str(caught.exception)
            self.assertEqual(1, len(message.splitlines()))
            self.assertTrue(message.startswith(".agents/quenching.json cannot be checked"), message)
            self.assertIn(fix, message)


class Matching(unittest.TestCase):
    def test_exact_glob_and_case(self):
        self.assertTrue(identity.allowed("dev@example.org", ALLOWED))
        self.assertTrue(identity.allowed("Dev@Example.ORG", ALLOWED))
        self.assertTrue(identity.allowed("1+bot@users.noreply.github.com", ALLOWED))
        self.assertFalse(identity.allowed(OUTSIDE, ALLOWED))
        self.assertFalse(identity.allowed("dev@example.org.evil", ALLOWED))
        self.assertFalse(identity.allowed("", ALLOWED))


class Staged(IdentityRepo):
    def test_the_configured_identity_inside_the_list_is_clean(self):
        self.assertEqual(identity.staged_findings(self.repo, ALLOWED), [])

    def test_an_identity_outside_the_list_is_found_and_named(self):
        git(self.repo, "config", "user.email", OUTSIDE)
        found = identity.staged_findings(self.repo, ALLOWED)
        self.assertEqual([(f.where, f.label, f.excerpt) for f in found], [
            ("git var GIT_AUTHOR_IDENT", "email-not-allowed", OUTSIDE),
            ("git var GIT_COMMITTER_IDENT", "email-not-allowed", OUTSIDE)])

    def test_the_author_override_git_exports_is_judged(self):
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_EMAIL": OUTSIDE}):
            found = identity.staged_findings(self.repo, ALLOWED)
        self.assertEqual([f.where for f in found], ["git var GIT_AUTHOR_IDENT"])


class Push(IdentityRepo):
    def commit(self, name: str, **env: str) -> str:
        pathlib.Path(self.repo, name).write_text(name + "\n", encoding="utf-8")
        git(self.repo, "add", name)
        with mock.patch.dict(os.environ, env):
            git(self.repo, "commit", "-q", "-m", name)
        return git(self.repo, "rev-parse", "HEAD").strip()

    def test_author_and_committer_of_each_published_commit_are_judged(self):
        base = self.commit("a.txt")
        self.commit("b.txt", GIT_AUTHOR_EMAIL=OUTSIDE)
        head = self.commit("c.txt", GIT_COMMITTER_EMAIL=OUTSIDE)
        line = f"refs/heads/main {head} refs/heads/main {base}\n"
        found = identity.push_findings(self.repo, line, ALLOWED)
        self.assertEqual(sorted(f.where.split(" (")[1] for f in found), ["author)", "committer)"])
        self.assertTrue(all(f.excerpt == OUTSIDE for f in found))

    def lease(self, email: str = identity.LEASE_EMAIL) -> str:
        """A parentless lease commit, built as `specs/claims.py` builds it."""
        tree = git(self.repo, "write-tree").strip()
        env = {"GIT_AUTHOR_NAME": "quenching", "GIT_AUTHOR_EMAIL": email,
               "GIT_COMMITTER_NAME": "quenching", "GIT_COMMITTER_EMAIL": email}
        with mock.patch.dict(os.environ, env):
            return git(self.repo, "commit-tree", tree, "-m", "lease").strip()

    def test_the_lease_identity_is_exempt_only_on_the_claims_namespace(self):
        self.commit("a.txt")
        sha = self.lease()
        null = "0" * 40
        self.assertEqual(identity.push_findings(
            self.repo, f"{sha} {sha} refs/quenching/claims/477 {null}\n", ALLOWED), [])
        found = identity.push_findings(
            self.repo, f"{sha} {sha} refs/heads/lease {null}\n", ALLOWED)
        self.assertEqual([(f.label, f.excerpt) for f in found],
                         [("email-not-allowed", identity.LEASE_EMAIL)] * 2)

    def test_the_release_window_ref_gets_no_exemption(self):
        """Spec 2698: `cq git window` signs with the configured identity, so the synthetic one on
        its ref is judged like any other address."""
        self.commit("a.txt")
        sha = self.lease()
        found = identity.push_findings(
            self.repo, f"{sha} {sha} refs/quenching/release-window {'0' * 40}\n", ALLOWED)
        self.assertEqual([f.excerpt for f in found], [identity.LEASE_EMAIL] * 2)

    def test_the_same_lease_on_a_branch_line_is_still_judged(self):
        self.commit("a.txt")
        sha = self.lease()
        null = "0" * 40
        found = identity.push_findings(self.repo, (
            f"{sha} {sha} refs/quenching/claims/477 {null}\n"
            f"{sha} {sha} refs/heads/lease {null}\n"), ALLOWED)
        self.assertEqual(len(found), 2)

    def test_another_email_on_the_claims_namespace_is_still_found(self):
        self.commit("a.txt")
        sha = self.lease(OUTSIDE)
        found = identity.push_findings(
            self.repo, f"{sha} {sha} refs/quenching/claims/477 {'0' * 40}\n", ALLOWED)
        self.assertEqual([f.excerpt for f in found], [OUTSIDE, OUTSIDE])

    def test_the_lease_module_signs_with_the_exempt_identity(self):
        from quenching.specs import claims
        self.assertEqual({claims.IDENTITY["GIT_AUTHOR_EMAIL"],
                          claims.IDENTITY["GIT_COMMITTER_EMAIL"]}, {identity.LEASE_EMAIL})

    def test_a_clean_push_and_a_deletion_have_no_findings(self):
        base = self.commit("a.txt")
        head = self.commit("b.txt")
        self.assertEqual(identity.push_findings(
            self.repo, f"refs/heads/main {head} refs/heads/main {base}\n", ALLOWED), [])
        self.assertEqual(identity.push_findings(
            self.repo, f"(delete) {'0' * 40} refs/heads/x {base}\n", ALLOWED), [])


if __name__ == "__main__":
    unittest.main()
