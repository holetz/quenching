"""Executable proofs for `cq git identity` and the identity findings `cq security leak` adds."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.git import main as git_main
from quenching.security import main as security_main
from test_identity_allowlist import ALLOWED, OUTSIDE, IdentityRepo, declare
from test_leak_scan import HOME, git


def run(argv: list[str], stdin: str = "", as_json: bool = True) -> tuple[int, object]:
    """`identity …` runs `cq git identity`; `leak …` runs `cq security leak`."""
    main = git_main if argv[0] == "identity" else security_main
    out, err = io.StringIO(), io.StringIO()
    cwd = os.getcwd()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            code = main([*argv, "--json"] if as_json else argv)
    finally:
        os.chdir(cwd)
    text = out.getvalue() or err.getvalue()
    return code, json.loads(text) if as_json else text


class IdentityVerb(IdentityRepo):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"HOME": HOME})
        patcher.start()
        self.addCleanup(patcher.stop)
        pathlib.Path(self.repo, "a.txt").write_text("clean\n", encoding="utf-8")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD").strip()

    def test_undeclared_judges_nothing(self):
        git(self.repo, "config", "user.email", OUTSIDE)
        code, out = run(["identity", "--staged", "--root", self.repo])
        self.assertEqual((code, out["declared"], out["findings"]), (0, False, []))
        code, text = run(["identity", "--staged", "--root", self.repo], as_json=False)
        self.assertEqual(code, 0)
        self.assertIn("nothing judged", text)

    def test_staged_outside_the_list_exits_one_naming_the_email_and_remedy(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        self.assertEqual(run(["identity", "--staged", "--root", self.repo])[0], 0)
        git(self.repo, "config", "user.email", OUTSIDE)
        code, out = run(["identity", "--staged", "--root", self.repo])
        self.assertEqual(code, 1)
        self.assertEqual({f["excerpt"] for f in out["findings"]}, {OUTSIDE})
        code, text = run(["identity", "--staged", "--root", self.repo], as_json=False)
        self.assertIn(OUTSIDE, text)
        self.assertIn("git config user.email", text)

    def test_pre_push_judges_the_published_commits(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        pathlib.Path(self.repo, "b.txt").write_text("b\n", encoding="utf-8")
        git(self.repo, "add", "b.txt")
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_EMAIL": OUTSIDE}):
            git(self.repo, "commit", "-q", "-m", "b")
        head = git(self.repo, "rev-parse", "HEAD").strip()
        line = f"refs/heads/main {head} refs/heads/main {self.base}\n"
        code, text = run(["identity", "--pre-push", "--root", self.repo], line, as_json=False)
        self.assertEqual(code, 1)
        self.assertIn("--reset-author", text)
        self.assertIn(f"commit {head[:12]} (author)", text)

    def test_pre_push_of_a_build_lease_to_the_claims_namespace_is_clean(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        from quenching.specs import claims
        tree = git(self.repo, "write-tree").strip()
        with mock.patch.dict(os.environ, claims.IDENTITY):
            sha = git(self.repo, "commit-tree", tree, "-m", "lease").strip()
        line = f"{sha} {sha} refs/quenching/claims/477 {'0' * 40}\n"
        for argv in (["identity", "--pre-push", "--root", self.repo],
                     ["leak", "--pre-push", "--generic-only", "--root", self.repo]):
            with self.subTest(argv=argv[0]):
                code, out = run(argv, line)
                self.assertEqual((code, out["findings"]), (0, []))
        code, out = run(["identity", "--pre-push", "--root", self.repo],
                        f"{sha} {sha} refs/heads/lease {'0' * 40}\n")
        self.assertEqual((code, {f["excerpt"] for f in out["findings"]}),
                         (1, {claims.IDENTITY["GIT_AUTHOR_EMAIL"]}))

    def test_pre_push_over_an_old_tip_this_clone_lacks_judges_instead_of_refusing(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        pathlib.Path(self.repo, "b.txt").write_text("b\n", encoding="utf-8")
        git(self.repo, "add", "b.txt")
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_EMAIL": OUTSIDE}):
            git(self.repo, "commit", "-q", "-m", "b")
        head = git(self.repo, "rev-parse", "HEAD").strip()
        line = f"refs/heads/main {head} refs/heads/main {'8921fe5' + '0' * 32 + '1'}\n"
        code, out = run(["identity", "--pre-push", "--remote", "origin", "--root", self.repo], line)
        self.assertEqual(code, 1)
        self.assertIn(f"commit {head[:12]} (author)", {f["where"] for f in out["findings"]})

    def test_pre_push_with_a_forged_local_sha_refuses_with_exit_two(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        line = f"refs/heads/main --all refs/heads/main {self.base}\n"
        code, out = run(["identity", "--pre-push", "--remote", "origin", "--root", self.repo], line)
        self.assertEqual((code, out["code"]), (2, "identity-git-failed"))
        self.assertIn("'--all'", out["message"])
        code, out = run(["leak", "--pre-push", "--generic-only", "--remote", "origin",
                         "--root", self.repo], line)
        self.assertEqual((code, out["code"]), (2, "leak-git-failed"))
        self.assertIn("'--all'", out["message"])

    def test_pre_push_deleting_with_a_sha256_null_name_is_clean(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        line = f"(delete) {'0' * 64} refs/heads/main {self.base}\n"
        for argv in (["identity", "--pre-push", "--remote", "origin", "--root", self.repo],
                     ["leak", "--pre-push", "--generic-only", "--remote", "origin",
                      "--root", self.repo]):
            code, out = run(argv, line)
            self.assertEqual((code, out["findings"]), (0, []))

    def test_a_malformed_list_refuses_with_exit_two(self):
        declare(self.repo, {"allowedEmails": []})
        code, out = run(["identity", "--staged", "--root", self.repo])
        self.assertEqual((code, out["code"]), (2, "identity-allowlist-invalid"))
        code, out = run(["leak", "--staged", "--generic-only", "--root", self.repo])
        self.assertEqual((code, out["code"]), (2, "identity-allowlist-invalid"))

    def test_identity_needs_exactly_one_hook_mode(self):
        for argv in (["identity", "--root", self.repo],
                     ["identity", "--staged", "--pre-push", "--root", self.repo]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as caught:
                run(argv)
            self.assertEqual(caught.exception.code, 2)

    def test_leak_adds_the_identity_findings(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        git(self.repo, "config", "user.email", OUTSIDE)
        code, out = run(["leak", "--staged", "--generic-only", "--root", self.repo])
        self.assertEqual(code, 1)
        self.assertEqual({f["label"] for f in out["findings"]}, {"email-not-allowed"})


if __name__ == "__main__":
    unittest.main()
