"""An SSH alias in `origin`: the declared provider stands in for a host nobody recognizes.

Every case runs the real `cq` in a throwaway repository with a throwaway HOME, a fake `gh`, `az` and
`ssh` first on PATH, and no protocol but `file`: `origin` is text, and nothing connects to it."""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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

ORIGINS = (AZ_ALIAS, "git@ssh.dev.azure.com:v3/org/Proj%20X/repo",
           "https://org.visualstudio.com/Proj%20X/_git/repo")
OTHER = "https://dev.azure.com/OUTRA-ORG"
GUID = "0f8fad5b-d9cb-469f-a165-70867728950e"


def machine(org="", project=""):
    """What `az devops configure --list` prints: only the defaults that are set."""
    return "\n".join(f"{k} = {v}" for k, v in (("organization", org), ("project", project)) if v)


FAKE = """#!{python}
import json, os, sys
tool, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps([tool, *argv]) + "\\n")
if tool == "ssh":
    sys.exit(255)
if argv[:2] == ["repo", "view"]:
    if os.environ.get("FAKE_VIEW_FAILS"):
        sys.exit("none of the git remotes point to a known GitHub host")
    if "-q" in argv:
        print("main")
    else:
        print(json.dumps({{"nameWithOwner": "org/repo", "issues": {{"totalCount": 0}},
                          "url": os.environ.get("FAKE_URL", "https://github.com/org/repo")}}))
elif argv[:1] == ["api"]:
    print(json.dumps({{"number": 5, "title": "t", "body": "", "state": "open"}}) if "POST" in argv or
          "PATCH" in argv or "issues/5" in " ".join(argv) else "[[]]")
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
    print(os.environ.get("FAKE_DEFAULTS", ""))
elif argv[:3] == ["devops", "project", "show"]:
    asked = argv[argv.index("--project") + 1]
    print(json.dumps({{"name": os.environ.get("FAKE_PROJECT_NAME", "") or asked}}))
elif argv[:1] == ["boards"]:
    print(json.dumps({{"id": 5, "rev": 1, "fields": {{}}}}))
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

    def known_store(self):
        """A local copy of the store branch: the fake remotes answer no fetch, and a clone that
        never read the store refuses the write before the destination is judged."""
        def git(*argv):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test",
                                   *argv], cwd=self.repo, check=True, env=self.env, text=True,
                                  input="", capture_output=True).stdout.strip()
        commit = git("commit-tree", git("mktree"), "-m", "store")
        git("update-ref", "refs/remotes/origin/quenching", commit)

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


class WriteDestination(AliasCase):
    """Every item is created where `origin` says, or not at all."""
    AZURE = {"azureStates": {"plans": "Active", "archive": "Closed"},
             "azurePlacement": {"areaPath": "Proj X"}}

    def setUp(self):
        super().setUp()
        self.bare = self.repo.parent / "store.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.bare)], check=True, env=self.env)
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        self.known_store()

    def new(self, **env):
        return self.cq("specs", "new", "Uma spec", **env)

    def writes(self):
        return [c for c in self.calls() if "POST" in c or "PATCH" in c or "create" in c]

    def gh_configs(self):
        yield {"backend": "github"}
        yield {"backend": "git", "specs": {"card": {"provider": "github"}}}

    def test_an_unconfirmed_host_writes_no_issue(self):
        for url in ("git@work-github.com:org/repo.git", "git@notgithub.com:org/repo.git",
                    "git@work.github.com:org/repo.git", GH_ALIAS):
            for config in self.gh_configs():
                with self.subTest(url=url, config=config):
                    self.origin(url, **config)
                    code, got = self.new(FAKE_VIEW_FAILS="1")
                    self.assertEqual((code, got["code"]), (2, "sp-gh-repo-unresolved"), got)
                    self.assertIn("specs.store.github.repository", got["message"])
                    self.assertFalse([c for c in self.calls() if c[1] == "api"])

    def test_an_enterprise_behind_an_alias_gets_no_card_on_github_com(self):
        for url in (GH_ALIAS, "git@work.github.com:org/repo.git",
                    "https://ghe.example.test/org/repo.git"):
            with self.subTest(url=url):
                self.origin(url, backend="git", specs={"card": {"provider": "github"}})
                code, got = self.new(FAKE_URL="https://ghe.example.test/org/repo")
                self.assertEqual((code, got["code"]), (2, "sp-gh-host-unsupported"), got)
                self.assertFalse([c for c in self.calls() if c[1] == "api"])

    def test_a_cached_name_is_no_proof(self):
        self.origin(GH_ALIAS, backend="git", specs={"card": {"provider": "github"}})
        self.assertEqual(self.card_repo(), "org/repo")
        with self.assertRaises(Exception) as refused:
            self.card_repo(FAKE_VIEW_FAILS="1")
        self.assertEqual(refused.exception.err["code"], "sp-gh-repo-unresolved")

    def card_repo(self, **env):
        from quenching.specs.cards import resolve_card_client
        with mock.patch.dict(os.environ, {**self.env, **env}):
            return resolve_card_client(str(self.repo)).repo

    def test_github_itself_keeps_the_fallback_to_the_remote(self):
        for url in ("git@github.com:org/repo.git", "https://github.com/org/repo"):
            with self.subTest(url=url):
                self.origin(url, backend="git", specs={"card": {"provider": "github"}})
                self.assertEqual(self.card_repo(FAKE_VIEW_FAILS="1"), "org/repo")

    def test_a_confirmed_alias_creates_the_issue_in_the_repository_gh_named(self):
        self.origin(GH_ALIAS, backend="github")
        self.new()
        self.assertEqual([c[:5] for c in self.writes()][:1],
                         [["gh", "api", "-X", "POST", "repos/org/repo/issues"]])

    def test_boards_and_card_use_the_organization_of_origin(self):
        urls = (AZ_ALIAS, "git@ssh.dev.azure.com:v3/org/Proj%20X/repo",
                "https://org@dev.azure.com/org/Proj%20X/_git/repo",
                "https://org.visualstudio.com/DefaultCollection/Proj%20X/_git/repo")
        for url in urls:
            for config in ({"backend": "azure-boards", "specs": self.AZURE},
                           {"backend": "git", "specs": {
                               **self.AZURE, "card": {"provider": "azure-boards"}}}):
                with self.subTest(url=url, config=config["backend"]):
                    self.origin(url, **config)
                    self.card_or_store(config)
                    self.assertNotIn("OUTRA-ORG", self.log.read_text(encoding="utf-8"))
                    made = [c for c in self.calls() if c[1:4] == ["boards", "work-item", "create"]]
                    self.assertTrue(made, self.calls())
                    for call in made:
                        self.assertEqual(call[call.index("--org") + 1], "https://dev.azure.com/org")
                        self.assertEqual(call[call.index("--project") + 1], "Proj X")

    def card_or_store(self, config):
        if config["backend"] == "azure-boards":
            self.new()
            return
        from quenching.specs.cards import card_state, resolve_card_client
        info = {"id": None, "phase": "plans", "stage": "captured", "frontmatter": {"title": "t"}, "sections": {},
                "tasks": []}
        with mock.patch.dict(os.environ, self.env):
            resolve_card_client(str(self.repo)).create(card_state(info))

    def test_push_and_pull_request_read_the_boards_of_origin(self):
        for url in (AZ_ALIAS, "git@ssh.dev.azure.com:v3/org/Proj%20X/repo"):
            with self.subTest(url=url):
                self.origin(url, backend="azure-boards", specs=self.AZURE)
                self.git("config", "remote.origin.pushurl", str(self.bare))
                self.create()
                self.cq("git", "push", "--branch", "x")
                read = [c[c.index("--uri") + 1] for c in self.calls() if "--uri" in c]
                self.assertTrue(read)
                for uri in read:
                    self.assertTrue(uri.startswith("https://dev.azure.com/org/Proj%20X/"), uri)
                self.assertNotIn("OUTRA-ORG", self.log.read_text(encoding="utf-8"))

    def resolved(self, url, defaults="", **config):
        from quenching.specs.backends.azure import resolve_azure_project
        self.origin(url, **config)
        with mock.patch.dict(os.environ, {**self.env, "FAKE_DEFAULTS": defaults}):
            return resolve_azure_project(str(self.repo))

    def test_a_declared_organization_wins_and_the_machine_serves_only_other_hosts(self):
        declared = {"store": {"azure": {"organization": "minha", "project": "q"}}}
        other = machine(OTHER, "outro")
        for url in (AZ_ALIAS, "git@ssh.dev.azure.com:v3/org/p/repo"):
            self.assertEqual(self.resolved(url, other, backend="azure-boards", specs=declared),
                             (("https://dev.azure.com/minha", "q"), {}))
            self.assertEqual(self.calls(), [])
        self.assertEqual(self.resolved("git@github.com:org/repo.git", other, backend="git"),
                         (("https://dev.azure.com/OUTRA-ORG", "outro"), {}))

    def test_an_azure_origin_without_a_project_refuses(self):
        got, refusal = self.resolved("https://dev.azure.com/org", backend="azure-boards")
        self.assertEqual((got, refusal["code"]), (("", ""), "sp-az-no-project"))
        self.assertIn("specs.store.azure", refusal["message"])
        self.assertEqual(self.calls(), [])

    def test_base_asks_the_repository_of_origin(self):
        for url in (AZ_ALIAS, "git@ssh.dev.azure.com:v3/org/Proj%20X/repo"):
            with self.subTest(url=url):
                self.origin(url, backend="azure-boards")
                self.cq("git", "base")
                shows = [c for c in self.calls() if c[1:3] == ["repos", "show"]]
                self.assertEqual([c[3:6] for c in shows], [[
                    "--organization=https://dev.azure.com/org", "--project=Proj X",
                    "--repository=repo"]])


class MachineDefault(AliasCase):
    """A default of `az devops configure` that contradicts an Azure `origin` is settled by the
    person: following either one in silence writes to Boards the other one never meant."""
    AZURE = WriteDestination.AZURE
    resolved = WriteDestination.resolved
    CONFLICTS = ((OTHER, "outro"), (OTHER, "Proj X"), ("https://dev.azure.com/org", "outro"),
                 (OTHER, ""), ("", "outro"), ("https://OUTRA-ORG.visualstudio.com/", ""))

    def setUp(self):
        super().setUp()
        self.known_store()

    def boards(self):
        return [c for c in self.calls() if c[0] == "az" and c[1:3] != ["devops", "configure"]]

    def configs(self):
        yield {"backend": "azure-boards", "specs": self.AZURE}
        yield {"backend": "git", "specs": {**self.AZURE, "card": {"provider": "azure-boards"}}}

    def test_store_and_card_refuse_before_any_boards_call(self):
        for url in ORIGINS:
            for config in self.configs():
                for default in self.CONFLICTS:
                    with self.subTest(url=url, backend=config["backend"], default=default):
                        self.origin(url, **config)
                        code, got = self.cq("specs", "new", "Uma spec",
                                            FAKE_DEFAULTS=machine(*default))
                        self.assertEqual((code, got["code"]), (2, "sp-az-destination-conflict"))
                        self.assertEqual(self.boards(), [])

    def test_a_listing_is_refused_instead_of_empty(self):
        for verb in (("list",), ("title", "--spec", "9", "Outro")):
            self.origin(AZ_ALIAS, backend="azure-boards", specs=self.AZURE)
            code, got = self.cq("specs", *verb, FAKE_DEFAULTS=machine(OTHER, "outro"))
            self.assertEqual((code, got["code"]), (2, "sp-az-destination-conflict"), verb)
            self.assertEqual(self.boards(), [])

    def test_each_choice_the_message_prints_resolves_as_written(self):
        for default in self.CONFLICTS:
            message = self.resolved(AZ_ALIAS, machine(*default))[1]["message"]
            self.assertIn(".agents/quenching.json", message)
            pairs = re.findall(r'`specs\.store\.azure\.organization`: (".*?") and '
                               r'`specs\.store\.azure\.project`: (".*?")', message)
            pairs = [tuple(json.loads(value) for value in pair) for pair in pairs]
            org = OTHER if "OUTRA" in default[0] else "https://dev.azure.com/org"
            self.assertEqual(pairs, [("https://dev.azure.com/org", "Proj X"),
                                     (org, default[1] or "Proj X")])
            for org, project in pairs:
                with self.subTest(default=default, org=org):
                    store = {"store": {"azure": {"organization": org, "project": project}}}
                    self.assertEqual(self.resolved(AZ_ALIAS, machine(*default), specs=store),
                                     ((org, project), {}))
                    self.assertEqual(self.calls(), [])

    def test_an_empty_or_equal_default_uses_origin(self):
        for default in (("", ""), ("https://dev.azure.com/org", ""), ("", "Proj X"),
                        ("https://dev.azure.com/ORG/", "proj%20x"), ("org", "PROJ X"),
                        ("https://Org.visualstudio.com", "Proj X"),
                        ("https://org.visualstudio.com/DefaultCollection", "")):
            for url in ORIGINS:
                with self.subTest(default=default, url=url):
                    self.assertEqual(self.resolved(url, machine(*default)),
                                     (("https://dev.azure.com/org", "Proj X"), {}))

    def test_a_default_held_as_an_id_is_compared_by_its_name_in_one_request(self):
        for default, name, code in ((("", GUID), "Proj X", None),
                                    (("https://dev.azure.com/org", GUID), "Outro", "conflict"),
                                    ((OTHER, GUID), "Proj X", "conflict")):
            shutil.rmtree(self.env["XDG_CACHE_HOME"], ignore_errors=True)
            self.env["FAKE_PROJECT_NAME"] = name
            with self.subTest(default=default, name=name):
                got, refusal = self.resolved(AZ_ALIAS, machine(*default))
                self.assertEqual(len(self.boards()), 1)
                if code:
                    self.assertEqual(refusal["code"], "sp-az-destination-conflict")
                    self.assertIn(f'`specs.store.azure.project`: "{name}"', refusal["message"])
                    self.assertNotIn(GUID, refusal["message"])
                else:
                    self.assertEqual(got, ("https://dev.azure.com/org", "Proj X"))

    def test_half_a_declaration_is_refused_and_never_completed(self):
        for half, missing in (({"organization": "minha"}, "project"),
                              ({"project": "q"}, "organization")):
            got, refusal = self.resolved(AZ_ALIAS, machine(OTHER, "outro"),
                                         specs={"store": {"azure": half}})
            self.assertEqual((got, refusal["code"]), (("", ""), "sp-store-invalid"))
            self.assertIn(f"`specs.store.azure.{missing}`", refusal["message"])
            self.assertEqual(self.calls(), [])

    def local_remote(self):
        """`origin` keeps its Azure URL while git's own transport lands in a local bare repository."""
        bare, shim = self.repo.parent / "remote.git", self.repo.parent / "transport"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, env=self.env)
        shim.write_text(f"#!{sys.executable}\nimport os, sys\nverb = sys.argv[-1].split()[0]\n"
                        f"os.execvp('git', ['git', verb[4:], {str(bare)!r}])\n", encoding="utf-8")
        shim.chmod(0o755)
        self.env.update(GIT_ALLOW_PROTOCOL="file:ssh", GIT_SSH_VARIANT="ssh",
                        GIT_SSH_COMMAND=str(shim))
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        return bare

    def published(self, bare, ref):
        return subprocess.run(["git", "rev-parse", "-q", "--verify", ref], cwd=bare, env=self.env,
                              capture_output=True, text=True).stdout.strip()

    def test_the_push_lands_whole_and_shows_the_refusal(self):
        bare = self.local_remote()
        for config in self.configs():
            with self.subTest(backend=config["backend"]):
                self.origin(AZ_ALIAS, **config)
                if config["backend"] == "git":
                    self.assertEqual(self.cq("specs", "new", "Uma spec")[0], 0)
                    self.assertEqual(self.cq("git", "push", "--branch", "main")[0], 0)
                    code, got = self.cq("specs", "title", "--spec", "5", "Outro nome")
                    self.assertEqual(code, 0, got)
                self.git("branch", "-f", "x", "main")
                self.git("push", "-q", "origin", ":refs/heads/x")
                self.log.write_text("", encoding="utf-8")
                code, got = self.cq("git", "push", "--branch", "x",
                                    FAKE_DEFAULTS=machine(OTHER, "outro"))
                self.assertEqual((code, got["ok"], got["specs"]["ok"]), (0, True, True), got)
                self.assertEqual(self.published(bare, "refs/heads/x"), got["sha"])
                self.assertEqual(got["boards"]["code"], "sp-az-destination-conflict")
                self.assertEqual(self.boards(), [])
                if config["backend"] == "git":
                    self.assertEqual(got["specs"]["sent"], [5])
                    self.assertEqual(self.published(bare, "refs/heads/quenching"),
                                     got["specs"]["commit"])

    def test_the_pull_request_opens_and_shows_the_refusal(self):
        self.local_remote()
        for config in self.configs():
            with self.subTest(backend=config["backend"]):
                self.origin("git@ssh.dev.azure.com:v3/org/Proj%20X/repo", **config)
                code, got = self.cq("git", "pr", "create", "--base", "main", "--head", "x",
                                    "--title", "t", "--body", "text",
                                    FAKE_DEFAULTS=machine(OTHER, "outro"))
                self.assertEqual((code, got["number"]), (0, 7), got)
                self.assertEqual(got["boards"]["code"], "sp-az-destination-conflict")
                self.assertFalse([c for c in self.calls() if c[1] in ("boards", "rest")])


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
    def test_the_target_of_every_azure_url(self):
        want = ("https://dev.azure.com/org", "Proj X", "repo")
        for url in ("git@ssh.dev.azure.com:v3/org/Proj%20X/repo", AZ_ALIAS,
                    "ssh://git@ssh.dev.azure.com:22/v3/org/Proj%20X/repo",
                    "https://dev.azure.com/org/Proj%20X/_git/repo",
                    "https://org@dev.azure.com/org/Proj%20X/_git/_optimized/repo",
                    "https://org.visualstudio.com/Proj%20X/_git/repo",
                    "org@vs-ssh.visualstudio.com:v3/org/Proj%20X/repo",
                    "ssh://org@vs-ssh.visualstudio.com:22/DefaultCollection/Proj%20X/_ssh/repo"):
            with self.subTest(url=url):
                self.assertEqual(remotes.azure_target(url), want)
        self.assertEqual(remotes.azure_target("https://dev.azure.com/org/_git/p"),
                         ("https://dev.azure.com/org", "p", "p"))
        for url in ("git@github.com:org/repo.git", "https://work/org/p/_git/r", GH_ALIAS,
                    "https://dev.azure.com/org", "git@ssh.dev.azure.com:v3/org/p", ""):
            with self.subTest(url=url):
                self.assertIsNone(remotes.azure_target(url))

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
