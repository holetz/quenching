"""An SSH alias in `origin`: the declared provider stands in for a host nobody recognizes.

Every case runs the real `cq` in a throwaway repository with a throwaway HOME, a fake `gh`, `az` and
`ssh` first on PATH, and no protocol but `file`: `origin` is text, and nothing connects to it."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import remote as remotes

CQ = str(pathlib.Path(remotes.__file__).resolve().parents[2] / "cq")
GH_ALIAS = "git@github-trabalho:org/repo.git"
AZ_ALIAS = "git@azure-trabalho:v3/org/Proj%20X/repo"
AZ_TARGET = ["--detect=false", "--organization=https://dev.azure.com/org"]
AZ_REPO = [*AZ_TARGET, "--project=Proj X", "--repository=repo"]

FAKE = """#!{python}
import json, os, sys
tool, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps([tool, *argv]) + "\\n")
if tool == "ssh":
    sys.exit(255)
if argv[:2] == ["repo", "view"]:
    if "-q" in argv:
        print("main")
    else:
        print(json.dumps({{"nameWithOwner": "org/repo", "issues": {{"totalCount": 0}},
                          "url": os.environ.get("FAKE_URL", "https://github.com/org/repo")}}))
elif argv[:1] == ["api"]:
    print("[[]]")
elif argv[:2] == ["pr", "create"]:
    print("https://github.com/org/repo/pull/42")
elif argv[:2] == ["pr", "view"]:
    print(json.dumps({{"number": 7, "state": "OPEN", "baseRefName": "main", "headRefName": "x",
                      "url": "https://github.com/org/repo/pull/7"}}))
elif argv[:3] == ["repos", "pr", "create"]:
    print(json.dumps({{"pullRequestId": 7, "repository": {{
        "id": "r", "project": {{"name": "p"}}, "webUrl": "https://dev.azure.com/org/p/_git/repo"}}}}))
elif argv[:3] == ["repos", "pr", "show"]:
    print(json.dumps({{"pullRequestId": 7, "status": "active", "targetRefName": "refs/heads/main",
                      "sourceRefName": "refs/heads/x"}}))
elif argv[:2] == ["devops", "configure"]:
    print("organization = https://dev.azure.com/org\\nproject = p")
elif argv[:1] in (["pr"], ["repos"], ["run"], ["issue"]):
    print("[]")
else:
    print("{{}}")
"""


class AliasCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name)
        self.repo, home, tools = base / "repo", base / "home", base / "tools"
        for folder in (self.repo, home, tools):
            folder.mkdir()
        for name in ("gh", "az", "ssh"):
            (tools / name).write_text(FAKE.format(python=sys.executable), encoding="utf-8")
            (tools / name).chmod(0o755)
        self.log = base / "calls.jsonl"
        self.env = {**os.environ, "HOME": str(home), "XDG_CACHE_HOME": str(base / "cache"),
                    "XDG_CONFIG_HOME": str(home / "config"), "FAKE_LOG": str(self.log),
                    "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                    "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
                    "QUENCHING_USER_CONFIG": str(home / "none.json")}
        self.env.pop("QUENCHING_CONFIG_PROVIDER", None)
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q",
                 "--allow-empty", "-m", "Start")
        self.git("branch", "x")

    def tearDown(self):
        self.assertFalse([c for c in self.calls() if c[0] == "ssh"], "ssh was run")

    def git(self, *argv):
        subprocess.run(["git", *argv], cwd=self.repo, env=self.env, check=True,
                       capture_output=True)

    def origin(self, url, **config):
        self.git("config", "remote.origin.url", url)
        folder = self.repo / ".agents"
        folder.mkdir(exist_ok=True)
        (folder / "quenching.json").write_text(json.dumps(config), encoding="utf-8")
        self.log.write_text("", encoding="utf-8")

    def calls(self):
        text = self.log.read_text(encoding="utf-8") if self.log.exists() else ""
        return [json.loads(line) for line in text.splitlines()]

    def cq(self, *argv, **env):
        done = subprocess.run([sys.executable, CQ, *argv, "--json"], cwd=self.repo,
                              env={**self.env, **env}, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL)
        self.assertTrue(done.stdout, done.stderr)
        return done.returncode, json.loads(done.stdout)

    def create(self):
        return self.cq("git", "pr", "create", "--base", "main", "--head", "x", "--title", "t",
                       "--body", "text")


class GitHubAlias(AliasCase):
    def test_config_names_the_declared_provider(self):
        self.origin(GH_ALIAS, backend="github")
        got = self.cq("specs", "config")[1]
        self.assertEqual((got["provider"], got["backend"], got["unknownProvider"]),
                         ("github", "github", None))

    def test_the_store_opens_on_the_repository_gh_names(self):
        self.origin(GH_ALIAS, backend="github")
        code, got = self.cq("specs", "list")
        self.assertEqual(code, 0, got)
        self.assertEqual(self.calls()[0],
                         ["gh", "repo", "view", "--json", "nameWithOwner,issues,url"])

    def test_the_store_refuses_an_alias_of_another_host_before_any_api_call(self):
        self.origin(GH_ALIAS, backend="github")
        code, got = self.cq("specs", "list", FAKE_URL="https://ghe.example.test/org/repo")
        self.assertEqual((code, got["code"], got["host"]),
                         (2, "sp-gh-host-unsupported", "ghe.example.test"))
        self.assertEqual([c[:2] for c in self.calls()], [["gh", "repo"]])

    def test_the_probe_finds_the_route_on_both_stores(self):
        for config in ({"backend": "github"},
                       {"backend": "git", "specs": {"card": {"provider": "github"}}}):
            with self.subTest(config=config):
                self.origin(GH_ALIAS, **config)
                code, got = self.cq("git", "pr", "probe")
                self.assertEqual((code, got["provider"]), (0, "github"))
                self.assertEqual(self.calls(), [["gh", "repo", "view", "--json", "nameWithOwner"]])

    def test_base_learns_the_default_branch(self):
        self.origin(GH_ALIAS, backend="github")
        self.assertIs(self.cq("git", "base")[1]["isDefault"], True)

    def test_create_and_view_call_gh_as_for_a_github_host(self):
        for action in (self.create, lambda: self.cq("git", "pr", "view", "--number", "7")):
            seen = []
            for url in ("git@github.com:org/repo.git", GH_ALIAS):
                self.origin(url, backend="git", specs={"card": {"provider": "github"}})
                code, got = action()
                self.assertEqual((code, got["provider"]), (0, "github"), got)
                seen.append(self.calls())
            self.assertEqual(*seen)

    def test_an_undeclared_card_stays_off(self):
        from quenching.specs.cards import card_settings
        self.origin(GH_ALIAS, backend="git")
        self.assertEqual(card_settings({}, str(self.repo))["provider"], "none")


class AzureAlias(AliasCase):
    def test_every_pull_request_verb_gets_its_target_from_origin(self):
        self.origin(AZ_ALIAS, backend="azure-boards")
        self.assertEqual(self.cq("specs", "config")[1]["provider"], "azure-boards")
        self.assertEqual(self.cq("git", "pr", "probe")[0], 0)
        self.assertEqual(self.cq("git", "pr", "view", "--number", "7")[1]["state"], "OPEN")
        self.create()
        self.cq("git", "stale")
        self.cq("git", "preflight")
        found = {}
        for call in self.calls():
            if call[:3] == ["az", "repos", "pr"]:
                found.setdefault(call[3], []).append([a for a in call if a.startswith(
                    ("--detect", "--organization", "--project", "--repository"))])
        self.assertEqual(sorted(found), ["create", "list", "show"])
        self.assertEqual(found["show"], [AZ_TARGET])
        self.assertEqual(found["create"], [AZ_REPO])
        self.assertEqual(found["list"], [AZ_REPO] * 3)
        self.assertFalse([c for c in self.calls() if c[:2] == ["gh", "pr"]])

    def test_the_epic_reads_the_pull_request_in_the_organization_of_origin(self):
        from unittest import mock

        from quenching.specs.commands import epic
        self.origin(AZ_ALIAS, backend="azure-boards")
        member = {"frontmatter": {"pr": {"number": 7}}}
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(epic._provider(str(self.repo)), "azure-boards")
            self.assertEqual(epic._pr_view(member, "azure-boards", str(self.repo), 15)[0], "OPEN")
        self.assertEqual(self.calls(), [["az", "repos", "pr", "show", "--id=7", *AZ_TARGET,
                                         "--output=json"]])

    def test_the_comment_of_a_cut_description_goes_to_the_organization_of_origin(self):
        self.origin(AZ_ALIAS, backend="azure-boards")
        self.cq("git", "pr", "create", "--base", "main", "--head", "x", "--title", "t",
                "--body", "text " * 1200)
        found = [c for c in self.calls() if c[:3] == ["az", "devops", "invoke"]]
        self.assertEqual([c[3:5] for c in found], [AZ_TARGET])

    def test_a_github_path_never_goes_to_az(self):
        self.origin(GH_ALIAS, backend="azure-boards")
        self.create()
        self.assertEqual({c[0] for c in self.calls()}, {"gh"})
        self.assertEqual(self.cq("specs", "list")[1]["code"], "sp-provider-unknown")


class Refusals(AliasCase):
    def test_an_undeclared_alias_names_the_key(self):
        for url, shape in ((GH_ALIAS, "github"), (AZ_ALIAS, "azure-boards")):
            with self.subTest(url=url):
                self.origin(url)
                key = f'"backend": "{shape}"'
                code, got = self.cq("specs", "list")
                self.assertEqual((code, got["code"]), (2, "sp-provider-unknown"))
                self.assertIn(key, got["remedy"])
                self.assertIn(key, got["message"])
                code, got = self.cq("git", "pr", "probe")
                self.assertEqual((code, got["reason"]), (1, "no-route"))
                self.assertIn(key, got["message"])
        self.assertEqual(self.calls(), [])

    def test_the_git_store_names_the_card_or_the_azure_host(self):
        for url, key in ((GH_ALIAS, '"card": {"provider": "github"}'),
                         (AZ_ALIAS, "ssh.dev.azure.com")):
            self.origin(url, backend="git")
            self.assertIn(key, self.cq("git", "pr", "probe")[1]["message"])

    def test_the_setup_names_the_key(self):
        from quenching.common.config import prepare_minimal_config
        self.origin(GH_ALIAS)
        (self.repo / ".agents" / "quenching.json").unlink()
        self.assertIn('"backend": "github"', prepare_minimal_config(str(self.repo))[1]["remedy"])


class WithoutAnAlias(AliasCase):
    """What the base answers today, pinned: none of these may change."""

    def test_an_unrecognized_host_that_is_no_alias_refuses_as_before(self):
        for url, host in (("https://ghe.example.test/org/repo.git", "ghe.example.test"),
                          ("git@gitlab.com:org/repo.git", "gitlab.com"),
                          ("ssh://server.example.test:22/Collection/p/_git/r",
                           "server.example.test")):
            with self.subTest(url=url):
                self.origin(url, backend="github")
                self.assertEqual(self.cq("specs", "list"), (2, {
                    "ok": False, "code": "sp-provider-unknown", "provider": host,
                    "message": f"repository provider '{host}' is not recognized; supported "
                               "providers are GitHub and Azure DevOps — no spec was read or "
                               "written"}))
                self.assertEqual(self.cq("git", "pr", "probe")[1]["message"],
                                 "origin names neither github nor azure-boards")

    def test_recognized_hosts_send_the_same_arguments(self):
        self.origin("git@github.com:org/repo.git", backend="github")
        code, got = self.cq("specs", "list")
        self.assertEqual(code, 0, got)
        self.assertEqual(self.calls()[0], ["gh", "repo", "view", "--json", "nameWithOwner,issues"])
        self.origin("git@ssh.dev.azure.com:v3/org/p/repo")
        self.cq("git", "pr", "probe")
        self.create()
        self.assertEqual([[a for a in c if a.startswith(("--detect", "--org", "--repo"))]
                          for c in self.calls() if c[1:3] == ["repos", "pr"]],
                         [["--detect=true"], ["--detect=true"]])

    def test_a_recognized_host_wins_over_the_declaration(self):
        self.origin("git@github.com:org/repo.git", backend="azure-boards")
        self.assertEqual(self.cq("specs", "config")[1]["provider"], "github")


class HostIndependent(AliasCase):
    """`push` and the claims name a remote, never a host: an alias reaches the same one."""

    def test_push_and_claims_use_the_remote_by_name(self):
        bare = self.repo.parent / "bare.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, env=self.env)
        self.origin(GH_ALIAS, backend="git", specs={"card": {"provider": "none"}})
        # The alias stays the URL read by `cq`'s provider rule; git itself is sent to a local bare.
        self.git("config", "remote.origin.pushurl", str(bare))
        code, got = self.cq("git", "push", "--branch", "x")
        self.assertEqual((code, got["ok"], got["remote"]), (0, True, "origin"), got)
        heads = subprocess.run(["git", "-C", str(bare), "branch"], capture_output=True, text=True,
                               check=True).stdout
        self.assertIn("x", heads)


class Shapes(unittest.TestCase):
    def test_which_remotes_may_hide_behind_an_alias(self):
        for url, want in ((GH_ALIAS, "github"), ("ssh://git@work/org/repo.git", "github"),
                          ("git@github.com-work:org/repo.git", "github"),
                          (AZ_ALIAS, "azure-boards"),
                          ("git@github.com:org/repo.git", None),
                          ("git@gitlab.com:org/repo.git", None),
                          ("https://work/org/repo.git", None), ("git@work:repo.git", None),
                          ("C:/org/repo", None), ("C:\\org\\repo", None), ("/srv/a:b/c", None),
                          ("file:///org/repo", None), ("", None)):
            with self.subTest(url=url):
                self.assertEqual(remotes.alias_provider(url), want)


if __name__ == "__main__":
    unittest.main()
