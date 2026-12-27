"""`cq git preflight` against a throwaway repo with a bare origin and a fake `gh` on PATH."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _tools import fake_tool

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CQ = str(PLUGIN_ROOT / "assets" / "bin" / "cq")
AUTOPILOT = PLUGIN_ROOT / "skills" / "quenching-specs" / "references" / "autopilot.md"

FAKE_GH = """import os, sys
verb = " ".join(sys.argv[1:3])
if verb == "auth status":
    sys.exit(int(os.environ.get("FAKE_GH_AUTH", "0")))
if os.environ.get("FAKE_GH_LOG"):
    open(os.environ["FAKE_GH_LOG"], "a").write(verb + "\\n")
if verb == "run list":
    if os.environ.get("FAKE_GH_AUTH", "0") != "0":
        sys.exit(1)
    print('[{"databaseId": 7, "status": "completed", "conclusion": "failure"}]')
elif verb == "run view":
    steps = '[{"name": "build"}]' if os.environ.get("FAKE_GH_STEPS") == "1" else "[]"
    print('{"jobs": [{"steps": %s}]}' % steps)
else:
    sys.exit(1)
"""


def _git(cwd, *argv):
    subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True, text=True)


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.repo = str(root / "repo")
        bare = str(root / "origin.git")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "T")
        (root / "repo" / "a.txt").write_text("x\n")
        _git(self.repo, "add", "a.txt")
        _git(self.repo, "commit", "-q", "-m", "init")
        _git(str(root), "init", "-q", "--bare", bare)
        _git(self.repo, "remote", "add", "origin", bare)
        _git(self.repo, "push", "-q", "origin", "main:quenching")
        gh_dir = root / "bin"
        self.gh = fake_tool(gh_dir, "gh", FAKE_GH)
        self.path = f"{gh_dir}{os.pathsep}{os.environ['PATH']}"

    def run_cq(self, *argv, **env):
        proc = subprocess.run([sys.executable, CQ, "git", "preflight", *argv, "--json"],
                              cwd=self.repo, capture_output=True, text=True,
                              env={**os.environ, "PATH": self.path, **env})
        return proc.returncode, json.loads(proc.stdout)

    def test_green_when_ci_ran_steps(self):
        code, out = self.run_cq(FAKE_GH_STEPS="1")
        self.assertEqual(code, 0, out)
        ids = {c["id"]: c["status"] for c in out["checks"]}
        self.assertEqual(ids, {"store": "ok", "types": "skipped", "push": "ok",
                               "ghAuth": "ok", "ci": "ok", "claims": "skipped"})
        self.assertTrue(out["mergesAllowed"])
        self.assertIs(out["checks"][2]["noVerify"], False)

    def test_ci_without_steps_is_unavailable_and_blocks_merges(self):
        code, out = self.run_cq(FAKE_GH_STEPS="0")
        self.assertEqual(code, 1)
        self.assertEqual(out["failed"], ["ci"])
        self.assertFalse(out["mergesAllowed"])
        self.assertFalse(out["plannedMerges"])

    def test_gh_not_authenticated_fails(self):
        code, out = self.run_cq(FAKE_GH_STEPS="1", FAKE_GH_AUTH="1")
        self.assertEqual(code, 1)
        self.assertEqual(out["failed"], ["ghAuth"])

    def test_an_origin_on_another_host_is_skipped_not_unauthenticated(self):
        from quenching.git import preflight
        for url, status in (("git@gitlab.com:o/r.git", "skipped"),
                            ("https://gitlab.com/o/r.git", "skipped"),
                            ("git@github-work:o/r.git", "fail"),          # SSH alias
                            ("ssh://git@work.gh/o/r", "fail"),            # SSH form
                            ("https://ghe.example.com/o/r.git", "fail"),  # Enterprise
                            ("/tmp/bare.git", "fail")):
            _git(self.repo, "remote", "set-url", "origin", url)
            with unittest.mock.patch.object(preflight, "_tool", return_value=(1, "", "not logged in")):
                self.assertEqual(status, preflight._gh_auth(self.repo, None)["status"], url)

    def _gh_calls(self, **env):
        log = os.path.join(os.path.dirname(self.repo), "gh.log")
        code, out = self.run_cq(FAKE_GH_LOG=log, **env)
        calls = pathlib.Path(log).read_text().split("\n") if os.path.exists(log) else []
        return code, out, [c for c in calls if c]

    def test_ghauth_is_derived_from_run_list_without_auth_status_or_repo_view(self):
        code, out, calls = self._gh_calls(FAKE_GH_STEPS="1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("auth status", calls)
        self.assertNotIn("repo view", calls)
        self.assertEqual("ok", {c["id"]: c["status"] for c in out["checks"]}["ghAuth"])

    def test_ci_verdict_is_cached_by_run_id_and_run_view_is_skipped(self):
        _code, _out, first = self._gh_calls(FAKE_GH_STEPS="1")
        code, out, second = self._gh_calls(FAKE_GH_STEPS="1")
        self.assertIn("run view", first)
        self.assertEqual(0, code, out)
        self.assertEqual(1, second.count("run view"))  # the log is cumulative: no second view
        self.assertEqual("ok", {c["id"]: c["status"] for c in out["checks"]}["ci"])

    def test_an_unavailable_ci_verdict_is_cached_too(self):
        self._gh_calls(FAKE_GH_STEPS="0")
        code, out, calls = self._gh_calls(FAKE_GH_STEPS="1")  # steps flag ignored on a hit
        self.assertEqual(1, code)
        self.assertEqual(["ci"], out["failed"])
        self.assertEqual(1, calls.count("run view"))

    def test_checks_keep_their_order_when_run_concurrently(self):
        _code, out = self.run_cq(FAKE_GH_STEPS="1")
        self.assertEqual(["store", "types", "push", "ghAuth", "ci", "claims"],
                         [c["id"] for c in out["checks"]])

    def _advance_origin(self, branch):
        other = os.path.join(os.path.dirname(self.repo), "other")
        _git(os.path.dirname(self.repo), "clone", "-q", "-b", branch,
             os.path.join(os.path.dirname(self.repo), "origin.git"), other)
        _git(other, "config", "user.email", "t@example.com")
        _git(other, "config", "user.name", "T")
        pathlib.Path(other, "b.txt").write_text("y\n")
        _git(other, "add", "b.txt")
        _git(other, "commit", "-q", "-m", "ahead")
        _git(other, "push", "-q", "origin", branch)

    def test_a_branch_behind_its_remote_still_reaches_it(self):
        _git(self.repo, "push", "-q", "origin", "main")
        self._advance_origin("main")
        code, out = self.run_cq(FAKE_GH_STEPS="1")
        checks = {c["id"]: c for c in out["checks"]}
        self.assertEqual(code, 0, out)
        self.assertEqual(("ok", None), (checks["push"]["status"], checks["push"]["reason"]))

    def test_a_store_behind_its_remote_still_reaches_it(self):
        _git(self.repo, "branch", "quenching", "main")
        self._advance_origin("quenching")
        code, out = self.run_cq(FAKE_GH_STEPS="1")
        checks = {c["id"]: c for c in out["checks"]}
        self.assertEqual(code, 0, out)
        self.assertEqual("ok", checks["store"]["status"])

    def _origin(self):
        return os.path.join(os.path.dirname(self.repo), "origin.git")

    def _claim_refs(self):
        return subprocess.run(["git", "for-each-ref", "refs/quenching/claims/"], cwd=self._origin(),
                              capture_output=True, text=True, check=True).stdout

    def test_the_default_preflight_writes_nothing_to_the_origin(self):
        def refs():
            return subprocess.run(["git", "for-each-ref"], cwd=self._origin(),
                                  capture_output=True, text=True, check=True).stdout
        before = refs()
        code, out = self.run_cq(FAKE_GH_STEPS="1")
        checks = {c["id"]: c for c in out["checks"]}
        self.assertEqual((0, "skipped"), (code, checks["claims"]["status"]), out)
        self.assertEqual(before, refs())

    def test_claims_proves_the_origin_takes_reservation_refs_and_leaves_none(self):
        code, out = self.run_cq("--probe-claims", FAKE_GH_STEPS="1")
        checks = {c["id"]: c for c in out["checks"]}
        self.assertEqual((0, "ok"), (code, checks["claims"]["status"]), out)
        self.assertEqual("", self._claim_refs())

    def test_claims_fails_when_the_origin_refuses_refs_outside_heads(self):
        hook = pathlib.Path(self._origin(), "hooks", "update")
        hook.write_text("#!/bin/sh\ncase \"$1\" in refs/quenching/*) echo refused >&2; exit 1;; esac\n")
        hook.chmod(0o755)
        code, out = self.run_cq("--probe-claims", FAKE_GH_STEPS="1")
        checks = {c["id"]: c for c in out["checks"]}
        self.assertEqual((1, "fail"), (code, checks["claims"]["status"]), out)
        self.assertIn("claims", out["failed"])
        self.assertEqual("", self._claim_refs())

    def test_the_probe_never_creates_its_ref(self):
        self.run_cq("--probe-claims", FAKE_GH_STEPS="1")
        listed = subprocess.run(["git", "ls-remote", "origin", "quenching-preflight-probe"],
                                cwd=self.repo, capture_output=True, text=True, check=True)
        self.assertEqual("", listed.stdout)

    def test_gh_is_the_one_which_resolves_so_a_shim_is_reached(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import preflight
        with unittest.mock.patch.dict(os.environ, {"PATH": self.path}):
            self.assertEqual(os.path.normcase(str(self.gh)), os.path.normcase(preflight._gh()))
        with unittest.mock.patch.object(preflight.shutil, "which", return_value=None):
            self.assertEqual("gh", preflight._gh())

    def test_unknown_remote_is_a_refusal(self):
        code, out = self.run_cq("--remote", "nowhere")
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-preflight-remote-unknown")


class AutopilotContract(unittest.TestCase):
    def test_step_one_calls_preflight_and_gates_merges(self):
        body = AUTOPILOT.read_text(encoding="utf-8")
        self.assertIn("`git_read(verb=\"preflight\")`", body)
        self.assertIn("mergesAllowed", body)
        self.assertIn("no merges", body)
        self.assertIn("`warnings`", body)
        self.assertIn("Bash(cq:*)", body)


class PushReason(unittest.TestCase):
    """A failed probe names why: only a refusal or missing credentials is a `fail`."""

    def setUp(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import preflight
        self.preflight = preflight

    def probe(self, code, err):
        with unittest.mock.patch.object(self.preflight, "_tool", return_value=(code, "", err)):
            return self.preflight._dry_push("/r", "origin", "refs/heads/main")

    def test_each_stderr_lands_on_its_reason(self):
        cases = {
            "remote: Permission to o/r.git denied to u.\nfatal: unable to access "
            "'https://github.com/o/r/': The requested URL returned error: 403": ("fail", "read-only"),
            "fatal: could not read Username for 'https://github.com': terminal prompts disabled":
                ("fail", "no-credentials"),
            "git@github.com: Permission denied (publickey).": ("fail", "no-credentials"),
            "fatal: unable to access 'https://x/': Could not resolve host: x": ("unknown", "unreachable"),
            "error: something nobody anticipated": ("unknown", "probe-failed"),
        }
        for err, expected in cases.items():
            with self.subTest(err=err):
                status, _why, reason = self.probe(128, err)
                self.assertEqual(expected, (status, reason))

    def test_a_timeout_is_unreachable_not_a_refusal(self):
        self.assertEqual(("unknown", "unreachable"), self.probe(124, "timed out")[::2])

    def test_the_probe_targets_a_ref_the_remote_lacks_with_force(self):
        with unittest.mock.patch.object(self.preflight, "_tool", return_value=(0, "", "")) as tool:
            self.preflight._dry_push("/r", "origin", "refs/heads/main")
        argv = tool.call_args.args[1:]
        self.assertIn("--force", argv)
        self.assertEqual(f"refs/heads/main:{self.preflight.PROBE_REF}", argv[-1])


class AzurePreflight(unittest.TestCase):
    """On an Azure DevOps origin `ghAuth` probes the `az` PR route and `ci` is not read."""

    def setUp(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import preflight
        self.preflight = preflight

    def test_the_auth_check_reads_az_on_azure(self):
        with unittest.mock.patch.object(self.preflight, "_tool",
                                        return_value=(0, "[]", "")) as tool:
            got = self.preflight._gh_auth("/r", "azure-boards")
        self.assertEqual((got["id"], got["status"]), ("ghAuth", "ok"))
        self.assertEqual(tool.call_args.args[1:5], ("az", "repos", "pr", "list"))

    def test_an_unreachable_az_route_fails(self):
        with unittest.mock.patch.object(self.preflight, "_tool",
                                        return_value=(1, "", "please run az login")):
            self.assertEqual(self.preflight._gh_auth("/r", "azure-boards")["status"], "fail")

    def test_ci_is_unknown_on_azure_and_runs_nothing(self):
        with unittest.mock.patch.object(self.preflight, "_tool") as tool:
            got = self.preflight._ci("/r", "main", "azure-boards")
        tool.assert_not_called()
        self.assertEqual(got["status"], "unknown")


REPO_ID = "11111111-2222-3333-4444-555555555555"


def _scope(ref="refs/heads/develop", kind="Exact", repository=REPO_ID):
    return {"repositoryId": repository, "refName": ref, "matchKind": kind}


def _policy(enabled=True, blocking=True, paths=None, deleted=False, kind=None, scope=None):
    """One configuration in the shape Policy Configurations returns; every name is synthetic."""
    settings = {"displayName": "PR validation", "buildDefinitionId": 1,
                "scope": [_scope()] if scope is None else scope}
    if paths:
        settings["filenamePatterns"] = paths
    return {"id": 3, "isEnabled": enabled, "isBlocking": blocking, "isDeleted": deleted,
            "type": {"id": kind or "0609b952-1397-4640-95ec-e00a01b2c241"}, "settings": settings}


class AzureBuildPolicy(unittest.TestCase):
    """The integration branch's build policy: present, weak, absent and unreadable stay apart."""

    URL = "https://dev.azure.com/acme-org/Widget%20Project/_git/widget-repo"

    def setUp(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import preflight
        self.preflight = preflight
        self.calls = []

    def check(self, configs=None, *, integration="develop", listing=None, url=URL):
        def tool(_cwd, *argv):
            self.calls.append(argv)
            if argv[0] == "git":
                return 0, url + "\n", ""
            if "/policy/configurations?" in argv[3]:
                return listing or (0, json.dumps({"count": len(configs), "value": configs}), "")
            return 0, json.dumps({"id": REPO_ID, "defaultBranch": "refs/heads/main"}), ""

        with unittest.mock.patch.object(self.preflight, "_tool", side_effect=tool):
            return self.preflight._ci_probe("/r", "develop", "azure-boards", integration)[0]

    def test_a_blocking_policy_is_present_and_warns_nothing(self):
        got = self.check([_policy(paths=["/docs/*"]), _policy()])
        self.assertEqual(("unknown", "present"), (got["status"], got["buildPolicy"]["state"]))
        self.assertNotIn("warning", got)

    def test_the_read_asks_what_applies_to_the_integration_branch_and_only_gets(self):
        self.check([])
        az = [c for c in self.calls if c[0] == "az"]
        self.assertEqual(2, len(az))
        self.assertTrue(all(c[1:3] == ("rest", "--method=get") for c in az))
        self.assertIn("/Widget%20Project/_apis/git/policy/configurations?", az[1][3])
        self.assertIn("refName=refs/heads/develop", az[1][3])

    def test_no_policy_warns_with_the_remedy(self):
        for configs in ([], [_policy(deleted=True)], [_policy(kind="another-policy-type")]):
            got = self.check(configs)
            self.assertEqual("absent", got["buildPolicy"]["state"])
            self.assertIn("az repos policy build create", got["warning"])

    def test_a_policy_that_does_not_hold_every_pr_is_unenforced(self):
        cases = {"disabled": _policy(enabled=False), "not blocking": _policy(blocking=False),
                 "limited to paths /src/*": _policy(paths=["/src/*"])}
        for why, config in cases.items():
            with self.subTest(why=why):
                got = self.check([config])
                self.assertEqual("unenforced", got["buildPolicy"]["state"])
                self.assertIn(why, got["warning"])

    def test_an_unreadable_answer_is_neither_absent_nor_present(self):
        cases = {"refused": (1, "", "TF401027: no permission"), "not json": (0, "<html>", ""),
                 "no value": (0, "{}", ""), "malformed entry": (0, '{"value": [{}]}', "")}
        for name, listing in cases.items():
            with self.subTest(name=name):
                got = self.check(listing=listing)
                self.assertEqual("unreadable", got["buildPolicy"]["state"])
                self.assertIn("unknown", got["warning"])
                self.assertNotIn("create", got["warning"])

    def test_a_remote_that_names_no_repository_is_unreadable(self):
        got = self.check([], url="/tmp/bare.git")
        self.assertEqual("unreadable", got["buildPolicy"]["state"])

    def test_a_list_that_may_be_cut_is_never_absent_or_unenforced(self):
        weak = _policy(enabled=False)
        cases = {"full page": {"count": 100, "value": [weak] * 100},
                 "count disagrees": {"count": 3, "value": [weak]},
                 "no count": {"value": []}}
        for name, body in cases.items():
            with self.subTest(name=name):
                got = self.check(listing=(0, json.dumps(body), ""))
                self.assertEqual("unreadable", got["buildPolicy"]["state"])
        held = {"count": 100, "value": [_policy()] * 100}
        self.assertEqual("present", self.check(listing=(0, json.dumps(held), ""))["buildPolicy"]["state"])
        self.assertIn("&$top=100&", self.calls[-1][3])

    def test_a_scope_that_reaches_the_branch_counts(self):
        cases = {"exact": _scope(), "every repository": _scope(repository=None),
                 "bare guid": _scope(repository=REPO_ID.replace("-", "")),
                 "every branch": _scope(ref="refs/heads/", kind="Prefix"),
                 "no ref": _scope(ref=None)}
        for name, scope in cases.items():
            with self.subTest(name=name):
                got = self.check([_policy(scope=[scope])])
                self.assertEqual("present", got["buildPolicy"]["state"])
        nested = self.check([_policy(scope=[_scope("refs/heads/feature", "Prefix")])],
                            integration="feature/next")
        self.assertEqual("present", nested["buildPolicy"]["state"])

    def test_a_policy_of_another_branch_or_repository_is_no_protection(self):
        other = "99999999-2222-3333-4444-555555555555"
        cases = {"branch": _scope("refs/heads/main"), "repository": _scope(repository=other),
                 "sibling prefix": _scope("refs/heads/dev", "Prefix"),
                 "default branch": _scope(None, "DefaultBranch", None)}
        for name, scope in cases.items():
            with self.subTest(name=name):
                got = self.check([_policy(scope=[scope])])
                self.assertEqual("absent", got["buildPolicy"]["state"])
        default = self.check([_policy(scope=[_scope(None, "DefaultBranch", None)])],
                             integration="main")
        self.assertEqual("present", default["buildPolicy"]["state"])

    def test_an_unreadable_scope_is_unreadable(self):
        for scope in ([], "develop", [_scope(kind="Regex")]):
            with self.subTest(scope=scope):
                got = self.check([_policy(scope=scope)])
                self.assertEqual("unreadable", got["buildPolicy"]["state"])

    def test_what_az_says_is_cleaned_and_cut_before_it_is_quoted(self):
        token = "A1b2" * 30
        page = ("<html><head><title>Sign in</title><script>var t='" + token + "';</script></head>"
                "\n## Heading\n<body>" + "please sign in " * 100 + token + "</body></html>")
        for name, listing in {"sign-in page": (0, page, ""), "error": (1, "", page)}.items():
            with self.subTest(name=name):
                warning = self.check(listing=listing)["warning"]
                self.assertIn("Sign in", warning)
                for leak in ("<", "\n", token):
                    self.assertNotIn(leak, warning)
                self.assertLess(len(warning), 500)

    def _through_az(self, outcome):
        """The real `_tool` with only the process faked: `git` answers, `az` does `outcome`."""
        def run(argv, **_kwargs):
            if argv[0] == "git":
                return subprocess.CompletedProcess(argv, 0, self.URL + "\n", "")
            return outcome(argv)

        with unittest.mock.patch.object(self.preflight.subprocess, "run", side_effect=run):
            return self.preflight._ci_probe("/r", "develop", "azure-boards", "develop")[0]

    def test_missing_az_no_login_and_timeout_are_unreadable(self):
        def missing(_argv):
            raise FileNotFoundError("No such file or directory: 'az'")

        def no_login(argv):
            return subprocess.CompletedProcess(argv, 1, "",
                                               "ERROR: Please run 'az login' to setup account.")

        def hangs(argv):
            raise subprocess.TimeoutExpired(argv, 1)

        for outcome, said in ((missing, "'az'"), (no_login, "az login"), (hangs, "timed out")):
            with self.subTest(said=said):
                got = self._through_az(outcome)
                self.assertEqual("unreadable", got["buildPolicy"]["state"])
                self.assertIn(said, got["warning"])
                self.assertNotIn("create", got["warning"])

    def test_without_an_integration_branch_or_on_github_no_az_runs(self):
        self.check([], integration=None)
        self.assertEqual([], self.calls)
        with unittest.mock.patch.object(self.preflight, "_tool",
                                        return_value=(1, "", "no")) as tool:
            self.preflight._ci_probe("/r", "develop", None, "develop")
        self.assertNotIn("az", [c.args[1] for c in tool.call_args_list])


class AzureDeclaredBranchOnDisk(unittest.TestCase):
    """The branch comes from the repository's configuration file, not from a hand-made dict."""

    URL = "https://dev.azure.com/acme-org/widget/_git/widget-repo"

    def setUp(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import preflight
        self.preflight = preflight
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "T")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "init")
        _git(self.repo, "remote", "add", "origin", self.URL)
        _git(self.repo, "update-ref", "refs/remotes/origin/develop", "HEAD")
        config = pathlib.Path(self.repo, ".agents", "quenching.json")
        config.parent.mkdir()
        config.write_text(json.dumps({"shared": {"git": {"integrationBranch": "develop"}},
                                      "specs": {"backend": "git"}}), encoding="utf-8")

    def ci(self, listing):
        def tool(_cwd, *argv):
            if argv[0] == "git":
                return 0, self.URL + "\n", ""
            if argv[1] != "rest":
                return 0, "[]", ""
            if "/policy/configurations?" in argv[3]:
                return listing
            return 0, json.dumps({"id": REPO_ID, "defaultBranch": "refs/heads/main"}), ""

        out = io.StringIO()
        args = argparse.Namespace(remote="origin", probe_claims=False, json=True)
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            # only `file` transport: a git command that reached for the host fails at once
            with unittest.mock.patch.object(self.preflight, "_tool", side_effect=tool), \
                    unittest.mock.patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file"}), \
                    contextlib.redirect_stdout(out):
                self.preflight.cmd_preflight(args)
        finally:
            os.chdir(before)
        payload = json.loads(out.getvalue())
        return next(c for c in payload["checks"] if c["id"] == "ci"), payload["warnings"]

    def test_the_declared_integration_branch_has_its_policy_read(self):
        got, warnings = self.ci((0, json.dumps({"count": 0, "value": []}), ""))
        self.assertEqual("absent", got.get("buildPolicy", {}).get("state"))
        self.assertIn("no build policy applies to develop", warnings[0])

    def test_an_unreadable_policy_is_unknown_and_never_absent(self):
        got, warnings = self.ci((1, "", "TF401027: no permission"))
        self.assertEqual(("unknown", "unreadable"),
                         (got["status"], got.get("buildPolicy", {}).get("state")))
        self.assertIn("unknown", warnings[0])



def _rule(*contexts, kind="required_status_checks"):
    return {"type": kind, "parameters": {"required_status_checks": [{"context": c} for c in contexts]}}


def _classic(*contexts, level="everyone"):
    return {"protected": True, "protection": {"enabled": True, "required_status_checks": {
        "enforcement_level": level, "contexts": list(contexts), "checks": []}}}


class GitHubRequiredChecks(unittest.TestCase):
    """A check required by a ruleset or by the classic protection is named; what GitHub does not
    answer is `unreadable`, never `absent`."""

    OPEN = {"protected": False, "protection": {"enabled": False, "required_status_checks": {
        "enforcement_level": "off", "contexts": [], "checks": []}}}

    def setUp(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import preflight, required_checks
        self.preflight, self.required = preflight, required_checks
        self.calls = []

    def read(self, rules, summary, branch="develop"):
        def tool(_cwd, *argv):
            self.calls.append(argv)
            answer = rules if "/rules/" in argv[2] else summary
            return answer if isinstance(answer, tuple) else (0, json.dumps(answer), "")
        return self.required.read(tool, "/r", "gh", branch)

    def test_a_ruleset_or_the_classic_protection_is_enough(self):
        cases = {"ruleset": ([_rule("Gate")], self.OPEN), "classic": ([], _classic("Gate")),
                 "both": ([_rule("Gate")], _classic("Gate")),
                 "ruleset, protection refused": ([_rule("Gate")], (1, "", "HTTP 403"))}
        for name, answers in cases.items():
            with self.subTest(name=name):
                self.assertEqual({"branch": "develop", "state": "present", "contexts": ["Gate"]},
                                 self.read(*answers))

    def test_no_required_check_is_absent_even_on_a_protected_branch(self):
        for rules, summary in (([], self.OPEN), ([_rule(kind="pull_request")], _classic()),
                               ([], _classic("Old", level="off"))):
            self.assertEqual("absent", self.read(rules, summary)["state"])

    def test_what_github_does_not_answer_is_unreadable_with_its_words(self):
        refused = (1, "", "gh: Upgrade to a paid plan (HTTP 403)")
        cases = {"rules refused": (refused, self.OPEN), "branch refused": ([], refused),
                 "not json": ((0, "<html>", ""), self.OPEN), "wrong shape": ({}, self.OPEN),
                 "protection left out": ([], {"protected": True}),
                 "a full page": ([_rule(kind="deletion")] * 100, self.OPEN)}
        for name, answers in cases.items():
            with self.subTest(name=name):
                got = self.read(*answers)
                self.assertEqual("unreadable", got["state"])
                self.assertTrue(got["why"])
        self.assertIn("paid plan", self.read(refused, refused)["why"])

    def test_the_branch_is_one_path_segment(self):
        self.read([], self.OPEN, branch="release/1.x")
        self.assertTrue(all("release%2F1.x" in c[2] for c in self.calls))

    def test_only_a_github_origin_is_asked(self):
        with unittest.mock.patch.object(self.preflight, "_tool") as tool:
            for provider in ("azure-boards", None):
                self.assertEqual([], self.preflight._required("/r", provider, ["main"]))
        tool.assert_not_called()


class RequiredChecksInTheAnswer(unittest.TestCase):
    """The rows cover the base and the primary, and change no status, warning or exit."""

    setUp = Preflight.setUp

    def test_a_refused_read_leaves_the_verdict_as_it_was(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.git import main as git_main, preflight
        _git(self.repo, "push", "-q", "origin", "main", "main:develop")
        pathlib.Path(self.repo, ".agents").mkdir()
        pathlib.Path(self.repo, ".agents", "quenching.json").write_text(json.dumps(
            {"shared": {"git": {"integrationBranch": "develop", "releaseBranch": "main"}}}))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        with unittest.mock.patch.dict(os.environ, {"PATH": self.path, "FAKE_GH_STEPS": "1"}), \
                unittest.mock.patch.object(preflight, "load_config",
                                           return_value={"backend": "git", "provider": "github"}), \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            code = git_main(["preflight", "--json"])
        out = json.loads(shown.getvalue())
        ci = next(c for c in out["checks"] if c["id"] == "ci")
        self.assertEqual((0, "ok", []), (code, ci["status"], out["warnings"]), out)
        self.assertEqual([("develop", "unreadable"), ("main", "unreadable")],
                         [(r["branch"], r["state"]) for r in ci["requiredChecks"]])


if __name__ == "__main__":
    unittest.main()
