"""The credential embedded in a remote's URL never reaches a message, a payload or a file.

Every URL is text with a fictitious secret: no protocol but `file` is allowed, `gh` and `az` are fakes,
and each case runs in a throwaway repository with a throwaway HOME."""
from __future__ import annotations

import json
import pathlib
import random
import re
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import git
from quenching.common import remote as remotes
from quenching.git import preflight, pull
from quenching.specs import claims
from quenching.specs.backends import azure, github
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import delegate
from test_ssh_alias_provider import AliasCase as _Machine

SECRET = "s3gr3d0"
USER = "usuario"
HTTPS = f"https://{USER}:{SECRET}@ghe.example.test:8443/org/repo.git"
HTTPS_SHOWN = "https://ghe.example.test:8443/org/repo.git"
GITHUB = f"https://{USER}:{SECRET}@github.com/org/repo.git"


class TheFunction(unittest.TestCase):
    def shown(self, url, want):
        self.assertEqual(want, remotes.without_credentials(url))
        # The same answer inside git's own quoting, and next to prose.
        self.assertEqual(f"fatal: unable to access '{want}/': 401",
                         remotes.without_credentials(f"fatal: unable to access '{url}/': 401"))
        self.assertEqual(want, remotes.without_credentials(want))

    def test_every_form_loses_the_credential_and_keeps_the_repository(self):
        for url, want in (
                (HTTPS, HTTPS_SHOWN),
                (f"https://{SECRET}@example.test/o/r", "https://example.test/o/r"),
                (f"https://{USER}%40org.test:{SECRET}%40x@example.test/o/r", "https://example.test/o/r"),
                (f"https://{USER}:{SECRET}@x@example.test/o/r", "https://example.test/o/r"),
                (f"https://{USER}:{SECRET}/y@example.test/o/r", "https://example.test/o/r"),
                (f"https://{USER}:{SECRET}#?y@example.test/o/r", "https://example.test/o/r"),
                (f"HTTPS://{USER}:{SECRET}@example.test/o/r", "HTTPS://example.test/o/r"),
                (f"ssh://{USER}:{SECRET}@example.test:2222/o/r", "ssh://example.test:2222/o/r"),
                (f"ssh://{USER}%3A{SECRET}@example.test/o/r", "ssh://example.test/o/r"),
                (f"ssh://git:{SECRET}@example.test/o/r", "ssh://git@example.test/o/r")):
            with self.subTest(url=url):
                self.shown(url, want)

    def test_a_url_with_no_credential_stays_byte_for_byte(self):
        for url in ("git@github.com:org/repo.git", "ssh://git@example.test:2222/org/repo",
                    "ssh://org@vs-ssh.visualstudio.com/v3/org/p/r", "https://example.test/o/r",
                    "https://example.test:8443/o/r@v2", "https://[::1]:8443/o/r@v2", "/srv/git/r@x",
                    "file:///srv/r", "C:\\git\\r", ""):
            with self.subTest(url=url):
                self.shown(url, url)

    def test_the_login_ssh_names_in_its_own_error(self):
        self.assertEqual("example.test: Permission denied (publickey).", remotes.without_credentials(
            f"{USER}:{SECRET}@example.test: Permission denied (publickey)."))
        said = "git@example.test: Permission denied (publickey)."
        self.assertEqual(said, remotes.without_credentials(said))

    def test_two_urls_in_one_text(self):
        self.assertEqual(f"{HTTPS_SHOWN} and {HTTPS_SHOWN}, x@y.test",
                         remotes.without_credentials(f"{HTTPS} and {HTTPS}, x@y.test"))


# The two patterns the scan replaced, kept as the oracle: same answer on every input.
_OLD_USERINFO = re.compile(
    r"\b([A-Za-z][A-Za-z0-9+.-]{0,30})://"
    r"([^\s/]*|[^\s/@:\[]*:(?!\d+(?:[/\s]|$))[^\s@]*)@")
_OLD_SSH = re.compile(r"(?<![^\s'\"(])([^\s/:@'\"(]+:[^\s/]+)@(?=[\w.-]+:)")


def _old(text):
    if "@" not in text:
        return text

    def shown(match):
        scheme, userinfo = match.groups()
        if scheme.lower() not in remotes._SSH_SCHEMES:
            return f"{scheme}://"
        if ":" not in userinfo and "%3a" not in userinfo.lower():
            return match.group(0)
        return f"{scheme}://{remotes._shown_login(userinfo)}"

    text = _OLD_USERINFO.sub(shown, text)
    return _OLD_SSH.sub(lambda match: remotes._shown_login(match.group(1)), text)


class LongCredentials(unittest.TestCase):
    def test_the_scan_answers_what_the_patterns_answered(self):
        pieces = ("a", "git", "1", "22", ":", "@", "/", "//", "://", "ssh://", "https://", " ", "\n",
                  "\t", "'", '"', "(", ")", "[", "]", ".", "-", "+", "%3A", "é", "٣", "_", "#", "?")
        rng = random.Random(2836)
        for _ in range(40000):
            text = "".join(rng.choices(pieces, k=rng.randint(1, 16)))
            self.assertEqual(_old(text), remotes.without_credentials(text), repr(text))

    def test_a_credential_of_any_length_is_removed(self):
        long = "x9" * 5000
        for text, want in (
                (f"https://{long}@h.test/r", "https://h.test/r"),
                (f"https://u:{long}@h.test/r", "https://h.test/r"),
                (f"https://{long}:p@h.test/r", "https://h.test/r"),
                (f"https://u:p/{long}@h.test/r", "https://h.test/r"),
                (f"ssh://git:{long}@h.test/r", "ssh://git@h.test/r"),
                (f"u:{long}@h.test: denied", "h.test: denied"),
                (f"{long}:p@h.test: denied", "h.test: denied")):
            with self.subTest(text=text[:20]):
                self.assertEqual(want, remotes.without_credentials(text))


class Machine(_Machine):
    def said(self, *argv, text=False, **env):
        """Everything one `cq` run printed, checked for the secret."""
        done = subprocess.run([sys.executable, _cq(), *argv, *(() if text else ("--json",))],
                              cwd=self.repo, env={**self.env, **env}, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL)
        self.assertNotIn(SECRET, done.stdout + done.stderr)
        self.assertNotIn(USER, done.stdout + done.stderr)
        return done

    def both(self, *argv, **env):
        self.said(*argv, text=True, **env)
        return json.loads(self.said(*argv, **env).stdout)


def _cq():
    return str(pathlib.Path(remotes.__file__).resolve().parents[2] / "cq")


class Refusals(Machine):
    ALIAS = f"ssh://{USER}:{SECRET}@github-trabalho/org/repo.git"
    ALIAS_SHOWN = "ssh://github-trabalho/org/repo.git"

    def test_a_host_github_does_not_keep(self):
        self.origin(self.ALIAS, backend="github")
        got = self.both("specs", "migrate", "--to", "git", FAKE_URL="https://ghe.example.test/org/repo")
        self.assertEqual(("sp-gh-host-unsupported", self.ALIAS_SHOWN), (got["code"], got["remote"]))
        self.assertIn(f"origin ({self.ALIAS_SHOWN})", got["message"])

    def test_a_repository_gh_cannot_name(self):
        self.origin(self.ALIAS, backend="github")
        got = self.both("specs", "migrate", "--to", "git", FAKE_VIEW_FAILS="1")
        self.assertEqual(("sp-gh-repo-unresolved", self.ALIAS_SHOWN), (got["code"], got["remote"]))
        self.assertIn(f"origin ({self.ALIAS_SHOWN})", got["message"])

    def test_the_https_form_reaches_the_card_route(self):
        view = json.dumps({"nameWithOwner": "org/repo", "url": "https://ghe.example.test/org/repo"})
        self.origin(HTTPS, backend="git")
        for answer, code in (((0, view, "", 1), "sp-gh-host-unsupported"),
                             ((1, "", f"no known host in {HTTPS}", 1), "sp-gh-repo-unresolved")):
            with mock.patch.object(github, "_gh_run", return_value=answer):
                refusal = github.resolve_github_repo(str(self.repo))[2]
            self.assertEqual((code, HTTPS_SHOWN), (refusal["code"], refusal["remote"]))
            self.assertNotIn(SECRET, json.dumps(refusal))

    def test_an_azure_origin_with_no_project(self):
        self.origin(f"https://{USER}:{SECRET}@dev.azure.com/org", backend="azure-boards",
                    specs={"azureStates": {"plans": "Active", "archive": "Closed"},
                           "azurePlacement": {"areaPath": "p\\\\a"}})
        got = self.both("specs", "migrate", "--to", "git")
        self.assertEqual("sp-az-no-project", got["code"], got)
        self.assertIn("origin (https://dev.azure.com/org)", got["message"])


class State(Machine):
    def test_every_remote_is_shown_without_its_credential(self):
        self.origin(HTTPS)
        self.git("remote", "add", "copia", "git@github.com:org/repo.git")
        self.assertEqual({"origin": HTTPS_SHOWN, "copia": "git@github.com:org/repo.git"},
                         self.both("git", "state")["remotes"])
        self.assertIn(f"remote origin: {HTTPS_SHOWN}", self.said("git", "state", text=True).stdout)


class BaseCache(Machine):
    def setUp(self):
        super().setUp()
        self.file = self.repo / ".quenching" / "git-base-cache.json"

    def test_the_file_holds_no_url_and_still_answers(self):
        self.origin(GITHUB, backend="github")
        self.assertIs(True, self.both("git", "base")["isDefault"])
        self.assertNotIn("github.com", self.file.read_text(encoding="utf-8"))
        asked = len(self.calls())
        self.assertIs(True, self.both("git", "base")["isDefault"])
        self.assertEqual(asked, len(self.calls()))          # answered from the file

    def test_another_credential_is_another_entry(self):
        for secret in (SECRET, SECRET + "2"):
            self.origin(GITHUB.replace(SECRET, secret), backend="github")
            self.both("git", "base")
            self.assertTrue(self.calls())                   # compared by the real URL
        self.assertEqual(2, len(json.loads(self.file.read_text(encoding="utf-8"))))

    def test_an_entry_an_older_version_wrote_is_erased(self):
        self.origin(GITHUB, backend="github")
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text(json.dumps({f"{GITHUB}|main": {"isDefault": True, "at": 9e12}}),
                             encoding="utf-8")
        self.both("git", "base")
        self.assertNotIn(SECRET, self.file.read_text(encoding="utf-8"))


class ErrorText(Machine):
    """A hook of the repository prints the URL git handed it, the way an old git prints its own."""

    def setUp(self):
        super().setUp()
        self.origin(HTTPS, backend="git")

    def hook(self, name, line):
        path = self.repo / ".git" / "hooks" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"#!/bin/sh\n{line}\nexit 1\n", encoding="utf-8")
        path.chmod(0o755)

    def test_a_commit_the_repository_refuses(self):
        self.hook("pre-commit", "git remote get-url origin >&2")
        (self.repo / "f").write_text("x", encoding="utf-8")
        self.git("add", "f")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        self.assertIn(HTTPS_SHOWN, self.both("git", "commit", "--subject", "t")["message"])

    def test_every_runner_returns_a_clean_error_and_receives_the_real_url(self):
        failed = subprocess.CompletedProcess([], 1, "", f"fatal: unable to access '{HTTPS}/': 403")
        raw = subprocess.CompletedProcess([], 1, b"", failed.stderr.encode())
        root = str(self.repo)
        for name, run, answer in (
                ("common", lambda: git._git_run(root, "fetch", HTTPS), raw),
                ("store", lambda: GitBackend(root)._git("fetch", HTTPS), raw),
                ("preflight", lambda: preflight._tool(root, "git", "fetch", HTTPS), failed),
                ("pull", lambda: pull._tool("gh", "view", HTTPS), failed),
                ("delegate", lambda: delegate._gh_agent_task(root, HTTPS, "a", "b"), failed)):
            with self.subTest(runner=name), \
                    mock.patch.object(subprocess, "run", return_value=answer) as ran, \
                    mock.patch.object(git, "run_network", ran):
                self.assertEqual(f"fatal: unable to access '{HTTPS_SHOWN}/': 403", run()[2])
                self.assertIn(HTTPS, ran.call_args.args[0])

    def test_what_gh_and_az_said(self):
        for said in (github._gh_said("", f"gh: {HTTPS} 404"), azure._az_said("", f"ERROR: {HTTPS} 404"),
                     azure._az_said(f"{HTTPS} 404", "")):
            self.assertEqual(f"{HTTPS_SHOWN} 404", said)
        self.assertEqual(f"x — {HTTPS_SHOWN}", github._gh_said(json.dumps({"message": HTTPS}), "x"))

    def test_a_mirror_that_times_out_names_its_source_clean(self):
        mirror = self.repo.parent / "mirror.git"
        mirror.mkdir()
        store = GitBackend(str(self.repo), mirror_dir=str(mirror), remote_url=HTTPS)

        def late(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 1)

        with mock.patch.object(git, "run_network", side_effect=late) as ran, \
                self.assertRaises(BackendRefusal) as refused:
            store._fetch()
        self.assertIn(HTTPS, ran.call_args.args[0])
        self.assertIn(HTTPS_SHOWN, refused.exception.err["message"])
        self.assertNotIn(SECRET, json.dumps(refused.exception.err))

    def test_a_url_given_as_the_remote_is_not_echoed(self):
        for verb in (("push", "--branch", "x"), ("prune", "--remote-branch", "x"), ("preflight",), ("refresh",),
                     ("stale",), ("worktree", "add", "--branch", "y", "--base", "main", "--path", "p")):
            with self.subTest(verb=verb):
                self.both("git", *verb, "--remote", HTTPS)
        with self.assertRaises(claims.ClaimError) as failed, \
                mock.patch.object(claims, "_git_run", return_value=(128, "", "")):
            claims.Store(str(self.repo), HTTPS)
        self.assertNotIn(SECRET, str(failed.exception))


if __name__ == "__main__":
    unittest.main()
