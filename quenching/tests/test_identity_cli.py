"""Executable proofs for `cq git identity` and the identity findings `cq security leak` adds."""
from __future__ import annotations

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


def clear(repo: pathlib.Path) -> None:
    """Remove whatever a case put where the configuration goes."""
    for name in (".agents", ".claude"):
        path = repo / name
        if path.is_dir() and not path.is_symlink():
            path.chmod(0o755)
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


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

    def test_a_broken_user_file_refuses_only_where_the_repository_has_no_list(self):
        own = pathlib.Path(os.environ["QUENCHING_USER_CONFIG"])
        own.write_text("{", encoding="utf-8")
        code, out = run(["identity", "--staged", "--root", self.repo])
        self.assertEqual((2, "identity-config-unreadable"), (code, out["code"]), out)
        self.assertTrue(out["message"].startswith(f"{own} cannot be checked"), out)
        self.assertIn("a commit in a repository with its own list still passes", out["message"])
        self.assertEqual(1, len(out["message"].splitlines()))
        declare(self.repo, {"allowedEmails": ALLOWED})
        self.assertEqual(0, run(["identity", "--staged", "--root", self.repo])[0])

    def test_an_unreadable_legacy_file_beside_the_current_one_refuses(self):
        repo = pathlib.Path(self.repo)
        declare(self.repo, {"allowedEmails": ALLOWED})
        legacy = repo / ".claude" / "quenching.json"
        legacy.mkdir(parents=True)
        code, out = run(["identity", "--staged", "--root", self.repo])
        self.assertEqual((2, "identity-config-unreadable"), (code, out.get("code")), out)
        self.assertTrue(out["message"].startswith(".claude/quenching.json cannot be checked"), out)
        shutil.rmtree(repo / ".claude")
        try:
            (repo / ".claude").symlink_to("nowhere")
        except OSError:
            self.skipTest("this system creates no symbolic link")
        self.assertEqual(0, run(["identity", "--staged", "--root", self.repo])[0])

    def test_a_linked_worktree_with_an_unreadable_file_of_its_own_refuses_there(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        inside = pathlib.Path(self.repo, ".worktrees", "wt")
        git(self.repo, "worktree", "add", "-q", str(inside))
        self.assertEqual(0, run(["identity", "--staged", "--root", str(inside)])[0])
        own = inside / ".agents" / "quenching.json"
        own.mkdir(parents=True)
        code, out = run(["identity", "--staged", "--root", str(inside)])
        self.assertEqual((2, "identity-config-unreadable"), (code, out.get("code")), out)
        self.assertTrue(out["message"].startswith(f"{own} cannot be checked"), out)
        self.assertEqual(0, run(["identity", "--staged", "--root", self.repo])[0])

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

    def test_a_configuration_that_cannot_be_read_refuses_both_hook_modes(self):
        """One case per refusing row of the spec's table."""
        repo = pathlib.Path(self.repo)
        agents, listed = repo / ".agents", '{"shared": {"gitIdentity": {"allowedEmails": ["a@b.c"]}}}'
        home = agents / "quenching.json"

        def written(data: bytes):
            return lambda: (agents.mkdir(), home.write_bytes(data))

        def legacy():
            written(listed.encode())()
            (repo / ".claude").mkdir()
            (repo / ".claude" / "quenching.json").write_text("{", encoding="utf-8")

        cases = {
            "malformed": written(b"{"), "empty": written(b""),
            "bom": written(b"\xef\xbb\xbf" + listed.encode()), "not utf-8": written(b"\xff\xfe{}"),
            "top level": written(b"[]"), "shared list": written(b'{"shared": []}'),
            "shared null": written(b'{"shared": null}'),
            "gitIdentity null": written(b'{"shared": {"gitIdentity": null}}'),
            "shared twice": written(listed[:-1].encode() + b', "shared": {}}'),
            "directory": lambda: home.mkdir(parents=True), "broken legacy": legacy,
        }
        if os.name != "nt":
            cases["fifo"] = lambda: (agents.mkdir(), os.mkfifo(home))
            cases["dangling link"] = lambda: (agents.mkdir(), home.symlink_to("nowhere"))
            cases["dangling folder"] = lambda: agents.symlink_to("nowhere")
            if os.geteuid() != 0:
                cases["file unreadable"] = lambda: (written(listed.encode())(), home.chmod(0))
                cases["folder unreadable"] = lambda: (written(listed.encode())(), agents.chmod(0))
        line = f"refs/heads/main {self.base} refs/heads/main {'0' * 40}\n"
        for name, make in cases.items():
            make()
            for argv, stdin in ((["identity", "--staged"], ""), (["identity", "--pre-push"], line)):
                with self.subTest(case=name, mode=argv[1]):
                    code, out = run([*argv, "--root", self.repo], stdin)
                    self.assertEqual((2, "identity-config-unreadable"), (code, out["code"]))
                    code, text = run([*argv, "--root", self.repo], stdin, as_json=False)
                    self.assertEqual((2, 1), (code, len(text.splitlines())), text)
                    self.assertIn("quenching.json", text)
            clear(repo)

    def test_an_absent_configuration_still_judges_nothing(self):
        repo = pathlib.Path(self.repo)
        cases = {"no file": lambda: None,
                 "folder is a file": lambda: (repo / ".agents").write_text("", encoding="utf-8")}
        if os.name != "nt":
            cases["null device"] = lambda: ((repo / ".agents").mkdir(),
                                            (repo / ".agents" / "quenching.json").symlink_to(os.devnull))
        for name, make in cases.items():
            make()
            with self.subTest(case=name):
                code, out = run(["identity", "--staged", "--root", self.repo])
                self.assertEqual((0, False), (code, out["declared"]))
            clear(repo)

    def test_leak_refuses_over_a_configuration_that_cannot_be_read(self):
        declare(self.repo, {"allowedEmails": ALLOWED})
        pathlib.Path(self.repo, ".agents", "quenching.json").write_text("{", encoding="utf-8")
        code, out = run(["leak", "--staged", "--generic-only", "--root", self.repo])
        self.assertEqual((2, "identity-config-unreadable"), (code, out["code"]))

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
