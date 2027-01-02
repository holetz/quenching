"""The configuration file goes missing (spec 3105): the store the process opened keeps the policy of
its file, what only loosened the policy goes with it, and no write ever reaches the code host.

A fake `gh` and `az` record every call, `origin` is reached by a fake ssh over a bare folder, and
HOME is a throwaway: no real store or tracker is ever asked."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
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
from quenching.common import git as common_git
from quenching.common import lent
from quenching.common.config import load_config as load_envelope
from quenching.config.effective import effective
from quenching import git as git_pillar
from quenching.git import window
from quenching.portal import server as srv
from quenching.specs import backends as backends_mod
from quenching.specs import config as config_mod
from quenching.specs import mcp as specs_mcp
from quenching.specs import roles, store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from _environment import end_senders, environment, hold_environment
from _legacy_hybrid import hybrid_wrap
from quenching.specs.commands import cli, fields
# Both take `_spec_vs_*` by name: imported here, before `pull` is patched.
from quenching.git import azure_pull as _azure_pull, worktree as _worktree  # noqa: F401

GITHUB = "git@github.com:org/repo.git"
AZURE = "git@ssh.dev.azure.com:v3/org/proj/repo"
FAKE_SSH = """import subprocess, sys
service = "receive-pack" if "receive-pack" in sys.argv[-1] else "upload-pack"
sys.exit(subprocess.call(["git", service, {bare!r}]))
"""
#: A policy that refuses the three surfaces' writes to `bruno`, a dev, an agent's included.
STRICT = {"people": PEOPLE, "rolePolicy": {"agents": "enforce", "actions": {"capture": ["po"]}}}


class Hosted(GitStoreFixture):
    """A clone whose `origin` is a code host, and what the fake `gh` and `az` were asked."""

    ORIGIN = GITHUB

    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        ssh = os.path.join(self.tmp, "ssh.py")
        with open(ssh, "w", encoding="utf-8") as handle:
            handle.write(FAKE_SSH.format(bare=self.remote))
        self.ssh = " ".join(f'"{pathlib.Path(p).as_posix()}"' for p in (sys.executable, ssh))
        for key, value in (("remote.origin.url", self.ORIGIN), ("core.sshCommand", self.ssh),
                           ("ssh.variant", "simple")):
            _sh(self.path, "config", key, value)
        os.makedirs(os.path.join(self.path, ".agents"))
        hold_environment(self, {
            roles.AGENT_ENV: "0", "QUENCHING_ACTOR": "bruno", "HOME": self.tmp, "USERPROFILE": self.tmp})
        self.asked = []
        self.real_run = subprocess.run
        run = mock.patch.object(subprocess, "run", self.run_tool)
        run.start()
        self.addCleanup(run.stop)
        self.addCleanup(self.new_process)
        self.new_process()

    def run_tool(self, argv, *args, **kw):
        """`subprocess.run`, with `gh` and `az` answered here and every call to them kept."""
        words = [str(word) for word in argv] if isinstance(argv, (list, tuple)) else []
        stems = [pathlib.PureWindowsPath(word).stem.lower() for word in words]
        at = next((i for i, stem in enumerate(stems[:4]) if stem in ("gh", "az")), None)
        if at is None:
            return self.real_run(argv, *args, **kw)
        tool, said = stems[at], tuple(w for w in words[at + 1:] if w != "--only-show-errors")
        self.asked.append((tool, *said))
        if tool == "gh" and said[:2] == ("repo", "view"):
            out = json.dumps({"nameWithOwner": "org/repo", "url": "https://github.com/org/repo",
                              "issues": {"totalCount": 0}})
        elif said[:2] == ("devops", "configure"):
            out = "organization = org\nproject = proj"
        elif said[:3] == ("devops", "project", "show"):
            out = json.dumps({"name": "proj"})
        elif tool == "gh":
            made = {"number": 5, "title": "t", "body": "", "state": "open", "html_url": "https://x.test/5"}
            out = json.dumps(made if {"POST", "PATCH"} & set(said) else [[]])
        else:
            out = "[]" if said[:2] == ("boards", "query") else json.dumps({"id": 5, "rev": 1, "fields": {}})
        return subprocess.CompletedProcess(argv, 0, out, "")

    def writes(self):
        """The calls that would have changed the tracker."""
        from quenching.specs.backends.azure import _az_is_read
        from quenching.specs.backends.github import _gh_is_read
        return [c for c in self.asked if not (_gh_is_read if c[0] == "gh" else _az_is_read)(c[1:])]

    def new_process(self):
        """Forget what this process holds, as one that starts now."""
        for held in (git_mod._STORES, backends_mod._BACKEND_CACHE, backends_mod._ANSWERS,
                     config_mod._FILE_ROLES, config_mod._FILE_STORE, config_mod._FILE_UNREAD, common_git._REMOTE_URLS,
                     git_mod._BRANCH_ANSWERS):
            held.clear()

    def file(self, document):
        """Write the configuration file: an object, a text as it is, or None for no file."""
        path = os.path.join(self.path, ".agents", "quenching.json")
        if document is None:
            with contextlib.suppress(FileNotFoundError):
                os.remove(path)
            return
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(document if isinstance(document, str) else json.dumps(document))

    def cli(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def open_portal(self):
        """`post(write, body)` of a portal that opens the store now."""
        lent_store = mock.patch.dict(lent._LENT, {"portal.store": "quenching.specs.store_loan"})
        lent_store.start()
        self.addCleanup(lent_store.stop)
        backend, refusal = store_loan.open_store(self.path)
        self.assertEqual({}, refusal)
        portal = srv.Portal(self.path, "t0ken", store=backend, lender=store_loan, read_only=False,
                            port=4321, nonce="n0nce")
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t0ken",
                   "Origin": "http://127.0.0.1:4321", "Content-Type": "application/json"}

        def post(write, body):
            with contextlib.redirect_stderr(None):
                status, _, raw = portal.handle("POST", f"/api/panels/{write}", headers,
                                               json.dumps(body).encode())
            end_senders()       # no test here reads what the send does, and `pending` must stay
            return status, json.loads(raw)
        return post

    def surfaces(self, post):
        """`surface -> (refused, answer)` of one guarded write each."""
        payload, failed = specs_mcp.call_tool("specs_create", {"name": "by-mcp"}, self.path)
        code, answer = self.cli("new", "by-cli")
        status, said = post("tarefas/capture", {"title": "By portal", "problem": "x"})
        return {"mcp": (failed, payload), "command line": (code == 2, answer), "portal": (status != 200, said)}

    def store_branch(self, *refs, remote=True):
        """Give the repository the store branch: on the remote, or in the clone alone under `refs`."""
        tree = _sh(self.path, "write-tree").strip()
        commit = _sh(self.path, "commit-tree", tree, "-m", "store").strip()
        if remote:
            _sh(self.path, "push", "--quiet", self.remote, f"{commit}:refs/heads/quenching")
        for ref in refs:
            _sh(self.path, "update-ref", ref, commit)

    def unanswered(self):
        """The remote stops answering git."""
        _sh(self.path, "config", "core.sshCommand", f'"{pathlib.Path(sys.executable).as_posix()}" -c "raise SystemExit(255)"')

    def pending(self):
        """The unsent commit of the store: it changes with every write."""
        return subprocess.run(["git", "-C", self.path, "rev-parse", "-q", "--verify", "refs/quenching/pending/quenching"],
                              capture_output=True, text=True).stdout.strip()

    def silent_tracker(self):
        """The code host stops answering, and nobody can say whether it still holds specs."""
        patch = mock.patch.object(subprocess, "run", lambda argv, *a, **kw: subprocess.CompletedProcess(
            argv, 1, "", "HTTP 401: Bad credentials") if argv[0] == "gh" else self.run_tool(argv, *a, **kw))
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, post, code, *said):
        """Each surface answers the refusal `code`, and nothing was written, here or on the code host."""
        before = self.pending()
        answers = self.surfaces(post)
        for surface, (refused, answer) in answers.items():
            with self.subTest(surface):
                self.assertEqual((True, code), (refused, answer.get("code")), answer)
                # A `cq specs` refusal reaches a page as the sentence of its cause; the server's own role guard keeps its.
                if surface == "portal" and answer["message"].endswith("o detalhe está no terminal do portal"):
                    continue
                for text in said:
                    self.assertIn(text, answer["message"])
        self.assertEqual(([], before), (self.writes(), self.pending()))
        return answers


class TheStoreKeepsItsPolicy(Hosted):
    #: The file is gone, or is there and names the store no more.
    LEFT = {"gone": None, "names nothing": {}, "nobody in it": {"specs": {"people": [], "rolePolicy": None}},
            "names a tracker": {"backend": "github"}}

    def setUp(self):
        super().setUp()
        self.store_branch()

    def declared(self, specs):
        return {"backend": "git", "specs": specs}

    def test_the_policy_of_the_file_stays_after_the_file_goes_away(self):
        self.file(self.declared(STRICT))
        post = self.open_portal()
        self.refused(post, "sp-role-forbidden")
        for name, text in self.LEFT.items():
            with self.subTest(name):
                self.file(text)
                self.refused(post, "sp-role-forbidden")
        with self.subTest("a file that names the store and declares nobody lifts it"):
            self.file(self.declared({}))
            self.assertEqual(0, self.cli("new", "x")[0])
            self.assertTrue(self.pending())

    def test_a_store_opened_again_with_no_file_keeps_the_policy(self):
        self.file(self.declared(STRICT))
        post = self.open_portal()
        for name, text in self.LEFT.items():
            with self.subTest(name):
                self.file(text)
                backends_mod._BACKEND_CACHE.clear()     # as after a store nobody could choose
                if name != "names a tracker":
                    self.assertEqual({}, backends_mod.open_backend(self.path)[1])
                    self.refused(post, "sp-role-forbidden")

    def test_a_policy_that_was_not_read_refuses_after_its_file_is_gone(self):
        self.file(self.declared({}))
        post = self.open_portal()
        for name, text in {"wrong type": {"backend": "git", "specs": "x"}, "corrupt": "{ruim",
                           "nobody matches": self.declared({"people": [{"id": "bruno"}]})}.items():
            with self.subTest(name):
                self.file(text)
                self.refused(post, "sp-role-policy-unread")
                self.file(None)
                self.refused(post, "sp-role-policy-unread", ".agents/quenching.json", "has gone")
                self.assertEqual(0, self.cli("list")[0])
                self.file(self.declared({}))
                self.assertEqual(0, self.cli("roles")[0])

    def test_who_the_policy_admits_still_writes(self):
        self.file(self.declared(STRICT))
        self.open_portal()
        self.file(None)
        with environment({"QUENCHING_ACTOR": "ana"}):
            code, answer = self.cli("new", "x")
        self.assertEqual((0, True, []), (code, bool(self.pending()), self.writes()), answer)


class WhoGrantsAHostItsWrites(Hosted):
    """`specs.hostWrites` comes from the repository alone, and leaves with the file that named the store."""

    def setUp(self):
        super().setUp()
        self.store_branch()

    def granted(self):
        return config_mod.load_config(self.path)["hostWrites"]

    def test_the_repository_file_grants_and_absent_or_malformed_grants_nothing(self):
        for given, expected in (({}, []), ({"hostWrites": "rank"}, []), ({"hostWrites": ["rank"]}, ["rank"])):
            with self.subTest(given=given):
                self.file({"backend": "git", "specs": given})
                self.assertEqual(expected, self.granted())

    def test_a_persons_own_layer_grants_nothing(self):
        self.file({"backend": "git", "specs": {}})
        own = os.path.join(self.tmp, "own.json")
        with open(own, "w", encoding="utf-8") as handle:
            json.dump({"specs": {"hostWrites": ["rank"]}}, handle)
        with environment({"QUENCHING_USER_CONFIG": own}):
            self.assertEqual([], self.granted())

    def test_nothing_is_granted_once_the_file_is_gone_or_cannot_be_read(self):
        self.file({"backend": "git", "specs": {"hostWrites": ["rank"]}})
        self.assertEqual({}, backends_mod.open_backend(self.path)[1])
        self.assertEqual(["rank"], self.granted())
        for text in (None, "{ruim"):
            with self.subTest(text=text):
                self.file(text)
                self.assertEqual([], self.granted())

    def test_an_id_declared_twice_is_named_even_when_the_entries_agree(self):
        self.file({"backend": "git", "specs": {"people": [PEOPLE[0], PEOPLE[0], PEOPLE[1]]}})
        self.assertEqual(["ana"], config_mod.load_config(self.path)["repeatedPeople"])


class AStoreNobodyDeclared(Hosted):
    """The file is missing, or names no store: the branch is the store, and the host is never written to."""

    def test_beside_the_store_branch_every_write_goes_to_the_branch(self):
        places = {"the remote": ((), True), "a local head": (("refs/heads/quenching",), False),
                  "the tracking ref": (("refs/remotes/origin/quenching",), False),
                  "the pending ref": (("refs/quenching/pending/quenching",), False)}
        for name, (refs, remote) in places.items():
            for document in (None, {"specs": {}}):
                with self.subTest(name, document=document):
                    self.store_branch(*refs, remote=remote)
                    self.new_process()
                    self.file(document)
                    before = self.pending()
                    for surface, (refused, answer) in self.surfaces(self.open_portal()).items():
                        self.assertFalse(refused, (surface, answer))
                    self.assertNotEqual(before, self.pending())
                    self.assertEqual([], self.asked, "the host was asked")
                    for ref in {*refs, "refs/quenching/pending/quenching"}:
                        _sh(self.path, "update-ref", "-d", ref)
                    if remote:
                        _sh(self.path, "push", "--quiet", self.remote, ":refs/heads/quenching")

    def test_the_policy_of_the_branch_is_in_effect_with_no_file(self):
        """The case of spec 3105: the file that named the store is gone when a new process starts."""
        store = GitBackend(self.path)
        store.create_spec("plans", DOC)
        store.write_config(STRICT)
        store.push()
        for document in (None, {}, {"specs": {}}):
            with self.subTest(document=document):
                self.new_process()
                self.file(document)
                for argv in (("new", "x"), ("record", "1", "approved", "--by", "session")):
                    code, answer = self.cli(*argv)
                    self.assertEqual((2, "sp-role-forbidden"), (code, answer.get("code")), answer)
                self.refused(self.open_portal(), "sp-role-forbidden")

    def test_a_file_that_names_no_store_still_declares_the_policy(self):
        self.store_branch()
        self.file({"specs": STRICT})
        self.refused(self.open_portal(), "sp-role-forbidden")
        with environment({"QUENCHING_ACTOR": "ana"}):
            self.assertEqual(0, self.cli("new", "x")[0])

    def test_no_file_can_make_the_host_the_store(self):
        self.store_branch()
        for name in ("github", "azure-boards"):
            with self.subTest(name):
                self.new_process()
                self.file({"backend": name, "specs": {"azureStates": {"plans": "New", "archive": "Done"},
                                                      "azurePlacement": {"areaPath": "proj"}}})
                for argv in (("new", "x"), ("service", "1", "fixed-date"), ("due", "1", "2027-01-01"),
                             ("record", "1", "approved", "--by", "session"), ("list",)):
                    code, answer = self.cli(*argv)
                    self.assertEqual((2, "sp-store-tracker-retired"), (code, answer.get("code")), answer)
                payload, failed = specs_mcp.call_tool("specs_create", {"name": "x"}, self.path)
                self.assertEqual((True, "sp-store-tracker-retired"), (failed, payload["code"]))
                self.assertEqual("sp-store-tracker-retired", store_loan.open_store(self.path)[1]["code"])
                self.assertEqual(([], ""), (self.asked, self.pending()))

    def test_a_host_that_does_not_answer_refuses_every_write_and_no_read(self):
        self.silent_tracker()
        self.file({"specs": {}})
        post = self.open_portal()
        self.refused(post, "sp-store-tracker-unknown", "names no spec store")
        backend = backends_mod.open_backend(self.path)[0]
        self.assertIn("did not say whether it still holds specs", backend.write_blocker() or "")
        with self.assertRaises(BackendRefusal) as caught:       # a write no role guards does not land either
            backend.create_spec("plans", DOC)
        self.assertEqual("sp-store-tracker-unknown", caught.exception.err["code"])
        self.assertEqual(("", 0), (self.pending(), self.cli("list")[0]))

    def test_a_remote_that_gives_no_answer_refuses_every_write(self):
        self.unanswered()
        for document in (None, {"specs": {}}):
            with self.subTest(document=document):
                self.new_process()
                self.file(document)
                code, answer = self.cli("new", "x")
                self.assertEqual((2, "sp-role-policy-unread"), (code, answer.get("code")), answer)
                self.assertEqual(([], ""), (self.writes(), self.pending()))

    def test_doctor_and_roles_read_the_policy_of_the_branch(self):
        self.store_branch()
        self.assertNotIn("sp-role-policy-unread", [f["code"] for f in self.cli("doctor")[1]["findings"]])
        self.assertNotIn("policyUnread", self.cli("roles")[1])

    def test_the_file_that_comes_back_opens_the_store_it_names(self):
        self.silent_tracker()
        self.file({"specs": {}})
        post = self.open_portal()
        self.assertEqual(2, self.cli("new", "x")[0])
        self.file({"backend": "git"})
        backends_mod.reset_listing_cache()
        status, answer = post("tarefas/capture", {"title": "By portal", "problem": "x"})
        self.assertEqual(200, status, answer)
        payload, failed = specs_mcp.call_tool("specs_create", {"name": "y"}, self.path)
        self.assertFalse(failed, payload)


class AnAzureHostNobodyDeclared(AStoreNobodyDeclared):
    ORIGIN = AZURE

    def silent_tracker(self):
        self.skipTest("Azure is asked only where the old store was configured: `test_specs_store_selection`")


class WhatOutlivesTheFile(Hosted):
    """The git store, with its people on the branch and the policy in the file."""

    def setUp(self):
        super().setUp()
        _sh(self.path, "config", "remote.origin.url", self.remote)
        store = GitBackend(self.path)
        store.create_spec("plans", DOC)
        store.write_config({"people": PEOPLE})
        store.push()

    def approve_after_the_file_is_gone(self, policy):
        self.new_process()
        self.file({"backend": "git", "specs": {"rolePolicy": policy}})
        post = self.open_portal()
        name = f"m{len(json.dumps(policy))}"
        with_file = post("portfolio/milestone-new", {"id": name, "name": name, "due": "2027-01-01"})[0]
        self.file(None)
        status, answer = post("portfolio/milestone-new", {"id": "b", "name": "B", "due": "2027-01-01"})
        return with_file, status, answer.get("code"), self.cli("record", "1", "approved", "--by", "session")[0]

    def test_a_policy_that_only_loosens_goes_with_its_file(self):
        for policy in ({"mode": "off"}, {"mode": "warn", "actions": {"approve": []}},
                       {"actions": {"prioritize": ["po", "agilist", "dev"]}}):
            with self.subTest(policy):
                self.assertEqual((200, 403, "sp-role-forbidden", 2),
                                 self.approve_after_the_file_is_gone(policy))

    def test_a_policy_that_restricts_outlives_it(self):
        self.new_process()
        self.file({"backend": "git", "specs": {"rolePolicy": STRICT["rolePolicy"]}})
        post = self.open_portal()
        self.file(None)
        self.refused(post, "sp-role-forbidden")

    def test_a_file_that_was_not_read_goes_on_refusing_with_no_policy_in_the_store(self):
        GitBackend(self.path).write_config({})
        self.new_process()
        self.file({"backend": "git"})
        post = self.open_portal()
        self.file({"backend": "git", "specs": "x"})
        self.refused(post, "sp-role-policy-unread")
        self.file(None)
        self.refused(post, "sp-role-policy-unread", "has gone")
        self.file({"backend": "git"})
        self.assertEqual(0, self.cli("new", "x")[0])

    def test_what_restricts(self):
        for policy, expected in (({}, False), ({"mode": "enforce"}, False), ({"agents": "allow"}, False),
                                 ({"mode": "off", "agents": "enforce"}, False), ({"agents": "enforce"}, True),
                                 ({"actions": {"approve": ["po"]}}, True),
                                 ({"actions": {"approve": ["dev"]}}, True)):
            with self.subTest(policy):
                self.assertEqual(expected, roles.restricts(policy))


class ASpecVerbThatActsFirst(Hosted):
    """A `cq git` verb with `--spec` asks whether its stamp would be refused before it acts."""

    PR = "https://github.com/org/repo/pull/7"

    def setUp(self):
        super().setUp()
        self.base = _sh(self.path, "symbolic-ref", "--short", "HEAD").strip()
        _sh(self.path, "commit", "--quiet", "--allow-empty", "-m", "start")
        _sh(self.path, "push", "--quiet", self.remote, f"HEAD:refs/heads/{self.base}")
        self.silent_tracker()
        self.merged = False
        for target, answer in (("pull._spec_vs_head", None), ("worktree._spec_vs_head", None),
                               ("pull._spec_vs_merge", None), ("pull._head_on_remote", {})):
            patch = mock.patch(f"quenching.git.{target}", return_value=answer)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.path)

    def run_tool(self, argv, *args, **kw):
        words = [str(word) for word in argv] if isinstance(argv, (list, tuple)) else []
        at = next((i for i, w in enumerate(words[:4]) if pathlib.PureWindowsPath(w).stem.lower() == "gh"), None)
        if at is None or words[at + 1:at + 2] != ["pr"]:
            return super().run_tool(argv, *args, **kw)
        said = tuple(words[at + 1:])
        self.asked.append(("gh", *said))
        self.merged |= said[1] == "merge"
        out = {"create": self.PR, "checks": json.dumps([{"name": "ci", "bucket": "pass"}]), "merge": "",
               "view": json.dumps({"state": "MERGED" if self.merged else "OPEN", "url": self.PR, "number": 7,
                                   "headRefOid": "a" * 40, "mergeStateStatus": "CLEAN", "baseRefName": self.base,
                                   "headRefName": "fix/5-x", "isCrossRepository": False})}.get(said[1], "[]")
        return subprocess.CompletedProcess(argv, 0, out, "")

    def git_verb(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = git_pillar.main([*argv, "--json"])
        return code, json.loads(out.getvalue())

    def blocked(self, *argv):
        code, answer = self.git_verb(*argv)
        self.assertEqual((2, "sp-read-only"), (code, answer.get("code")), answer)
        self.assertIn("did not say whether it still holds specs", answer["message"])
        self.assertIn("nothing was done", answer["message"])

    def test_a_pull_request_is_not_opened(self):
        self.blocked("pr", "create", "--base", self.base, "--head", "fix/5-x", "--title", "t", "--body", "b",
                     "--spec", "5")
        self.assertNotIn("create", [c[2] for c in self.asked if c[1] == "pr"])

    def test_a_pull_request_is_not_merged(self):
        self.blocked("pr", "merge", self.PR, "--spec", "5")
        self.assertFalse(self.merged)
        with self.subTest("with no spec there is no stamp to refuse"):
            self.assertEqual(0, self.git_verb("pr", "merge", self.PR)[0])
            self.assertTrue(self.merged)

    def test_no_worktree_is_cut(self):
        cut = os.path.join(self.tmp, "cut")
        for argv in (("add", "--path", cut, "--branch", "fix/5-x"), ("acquire", "--branch", "fix/5-y")):
            with self.subTest(argv[0]):
                self.blocked("worktree", *argv, "--base", self.base, "--spec", "5")
        self.assertFalse(os.path.exists(cut))
        self.assertEqual("", _sh(self.path, "branch", "--list", "fix/*").strip())
        self.assertEqual(1, _sh(self.path, "worktree", "list", "--porcelain").count("worktree "))

    def test_a_release_window_is_not_abandoned(self):
        with mock.patch.object(window, "read", return_value=("a" * 40, {"spec": "5", "members": []})), \
                mock.patch.object(window, "_swap", return_value=True) as swap:
            self.blocked("window", "close", "--abandon", "--reason", "x")
            swap.assert_not_called()


class TheMigrationOfAStoreNobodyDeclared(Hosted):
    """`migrate --to git` creates the store branch and only reads the tracker it was inferred from."""

    def run_tool(self, argv, *args, **kw):
        done = super().run_tool(argv, *args, **kw)
        if done.stdout == "[[]]" and self.asked[-1][:2] == ("gh", "api") \
                and any("/issues?" in word for word in self.asked[-1]):
            issue = {"number": 5, "title": "t", "body": hybrid_wrap(DOC), "state": "open", "labels": [],
                     "assignees": [],
                     "html_url": "https://x.test/5", "updated_at": "2026-12-01T00:00:00Z"}
            done.stdout = json.dumps([[issue]])
        elif done.stdout == "[[]]" and self.asked[-1][:3] == ("gh", "issue", "list"):
            done.stdout = json.dumps([{"number": 5, "state": "OPEN"}])
        return done

    def test_nothing_is_written_to_the_tracker_and_the_rerun_works(self):
        for name, document in (("the first run", None), ("the rerun", None), ("no `backend`", {"specs": {}})):
            with self.subTest(name):
                self.file(document)
                self.new_process()
                self.asked.clear()
                code, report = self.cli("migrate", "--to", "git", "--write")
                self.assertEqual((0, True), (code, report["ok"]), report)
                self.assertEqual([], self.writes())
        with self.subTest("the next command writes to the branch"):
            self.assertEqual(0, self.cli("new", "x")[0])
            self.assertEqual([], self.writes())


class WhoeverHasOnlyAMailAddress(Hosted):
    """A person whose handles are all e-mails stops only the actor who matches nobody."""

    MAIL = "carla@x.test"

    def setUp(self):
        super().setUp()
        carla = {"id": "carla", "name": "Carla", "handles": {"azure": self.MAIL}, "roles": ["dev"]}
        self.document = {"backend": "git", "specs": {"people": [*PEOPLE, carla]}}
        self.file(self.document)

    def acting(self, who):
        return environment({"QUENCHING_ACTOR": who})

    def test_whoever_matches_somebody_writes(self):
        for who in ("bruno", "carla"):
            with self.subTest(who), self.acting(who):
                self.assertEqual(0, self.cli("new", "x")[0])
                self.assertNotIn("policyUnread", self.cli("roles")[1])
                self.assertNotIn("sp-role-policy-unread", [f["code"] for f in self.cli("doctor")[1]["findings"]])

    def test_whoever_matches_nobody_is_refused_on_every_surface(self):
        with self.acting("stranger"):
            answers = self.refused(self.open_portal(), "sp-role-policy-unread", "you match nobody", "people[")
            self.assertNotIn(self.MAIL, json.dumps([a for _, a in answers.values()]))
            self.assertEqual(0, self.cli("list")[0])

    def test_nobody_is_refused_where_no_role_is(self):
        for name, change in (("off", {"rolePolicy": {"mode": "off"}}), ("warn", {"rolePolicy": {"mode": "warn"}}),
                             ("no such person", {"people": PEOPLE})):
            with self.subTest(name), self.acting("stranger"):
                self.file({**self.document, "specs": {**self.document["specs"], **change}})
                self.assertEqual(0, self.cli("new", "x")[0])


class AFileThatHeadStillTracks(Hosted):
    """The file is lost from the working tree while `HEAD` tracks it: its restriction is not dropped."""

    def committed(self, specs):
        self.file({"backend": "git", "specs": specs})
        _sh(self.path, "add", ".agents/quenching.json")
        _sh(self.path, "commit", "--quiet", "--no-verify", "-m", "declare")
        self.file(None)
        self.new_process()

    def test_a_lost_file_that_restricts_in_head_refuses_until_it_is_back_or_its_loss_committed(self):
        self.store_branch()
        self.committed(STRICT)
        self.refused(self.open_portal(), "sp-role-policy-unread",
                     "git restore --ignore-skip-worktree-bits --source=HEAD --staged --worktree -- :/.agents/quenching.json")
        _sh(self.path, "rm", "--quiet", "--cached", ".agents/quenching.json")
        _sh(self.path, "commit", "--quiet", "--no-verify", "-m", "drop it")
        self.new_process()
        self.assertEqual(0, self.cli("new", "x")[0])

    def restore(self, message, folder):
        """Run the command the refusal prints, in `folder`, with real git."""
        command = message.split("`")[1]
        self.real_run(command, shell=True, cwd=folder, check=True, capture_output=True)

    def test_the_printed_command_brings_the_file_back_from_every_lost_state(self):
        self.store_branch()
        below = os.path.join(self.path, "src")
        os.makedirs(below)
        # Restricts `approve` alone, so the write that must pass afterwards is admitted.
        document = json.dumps({"backend": "git", "specs": {"rolePolicy": {"actions": {"approve": ["po"]}}}})
        for name in (".agents/quenching.json", ".claude/quenching.json"):
            path = os.path.join(self.path, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(document)
            _sh(self.path, "add", name)
            _sh(self.path, "commit", "--quiet", "--no-verify", "-m", "declare")
            for staged in (False, True):
                for folder in (self.path, below):
                    with self.subTest(name, staged=staged, below=folder == below):
                        _sh(self.path, "rm", "--quiet", name) if staged else os.remove(path)
                        self.new_process()
                        code, answer = self.cli("new", "x")
                        self.assertEqual((2, "sp-role-policy-unread"), (code, answer.get("code")), answer)
                        self.restore(answer["message"], folder)
                        self.assertTrue(os.path.isfile(path))
                        self.assertEqual("", _sh(self.path, "status", "--porcelain", "--", name))
                        self.new_process()
                        self.assertEqual(0, self.cli("new", "x")[0])
            _sh(self.path, "rm", "--quiet", name)
            _sh(self.path, "commit", "--quiet", "--no-verify", "-m", "drop")

    def test_the_printed_command_names_a_folder_below_the_top_from_the_top(self):
        """The command runs from another folder, so its pathspec starts at the top."""
        app, other = (os.path.join(self.path, name) for name in ("app", "other"))
        path = os.path.join(app, ".agents", "quenching.json")
        os.makedirs(os.path.dirname(path))
        os.makedirs(other)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"specs": STRICT}, handle)
        pathlib.Path(app, "main.py").write_text("", encoding="utf-8")   # `app` outlives the removal
        _sh(self.path, "add", "app")
        _sh(self.path, "commit", "--quiet", "--no-verify", "-m", "declare")
        _sh(self.path, "rm", "--quiet", "app/.agents/quenching.json")
        self.restore(config_mod._lost_restriction(app)["message"], other)
        self.assertTrue(os.path.isfile(path))

    def test_a_lost_file_that_restricted_nothing_refuses_nothing(self):
        self.store_branch()
        self.committed({"rolePolicy": {"mode": "warn"}})
        self.assertEqual(0, self.cli("new", "x")[0])


class APolicyInAPersonsOwnFile(Hosted):
    """`rolePolicy` counts only where the team declares it."""

    def test_it_lifts_nothing_and_is_named_as_ignored(self):
        self.file({"backend": "git", "specs": {"people": PEOPLE}})
        reached = mock.patch.object(fields, "read_one", return_value=(None, {"code": "reached", "message": "x"}))
        reached.start()
        self.addCleanup(reached.stop)
        own = os.path.join(self.tmp, "own.json")
        for space in ("specs", "shared"):
            with self.subTest(space), environment({"QUENCHING_USER_CONFIG": own}):
                with open(own, "w", encoding="utf-8") as handle:
                    json.dump({space: {"rolePolicy": {"mode": "off"}}}, handle)
                code, answer = self.cli("record", "1", "approved", "--by", "session")
                self.assertEqual((2, "sp-role-forbidden"), (code, answer.get("code")), answer)
                self.assertEqual([f"{space}.rolePolicy"], load_envelope(self.path)["userConfig"]["ignoredKeys"])
                self.assertIn(f"user layer: {space}.rolePolicy is a project key (ignored)",
                              effective(self.path)["warnings"])


class TheReadersOfTheConfiguration(Hosted):
    """An undeclared Azure repository whose remote has no store."""
    ORIGIN = AZURE

    def test_they_answer_and_ask_no_tracker(self):
        self.file({})
        self.assertEqual({}, backends_mod.branch_config(self.path))
        self.assertEqual(({}, None), backends_mod.held_config(self.path))
        self.assertEqual(([], []), backends_mod.branch_elements(self.path, "milestone"))
        self.assertEqual([], backends_mod.store_duplicates(self.path))
        self.assertIsNone(backends_mod.refused_read(self.path))
        self.assertEqual(([], {}), (self.asked, backends_mod._ANSWERS))
        backends_mod.open_backend(self.path)        # the one that does ask, so the silence is theirs
        self.assertEqual([self.path], list(backends_mod._ANSWERS))


if __name__ == "__main__":
    unittest.main()
