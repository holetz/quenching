"""The configuration file goes missing (spec 3105): a tracker the process opened keeps the policy of
its file, and what only loosened the policy goes with it.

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
from quenching.portal import server as srv
from quenching.specs import backends as backends_mod
from quenching.specs import config as config_mod
from quenching.specs import mcp as specs_mcp
from quenching.specs import roles, store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

GITHUB = "git@github.com:org/repo.git"
AZURE = "git@ssh.dev.azure.com:v3/org/proj/repo"
FAKE_SSH = """import subprocess, sys
sys.exit(subprocess.call(["git", "upload-pack", {bare!r}]))
"""
#: A policy that refuses the three surfaces' writes to `bruno`, a dev, an agent's included.
STRICT = {"people": PEOPLE, "rolePolicy": {"agents": "enforce", "actions": {"capture": ["po"]}}}
AZURE_KEYS = {"azureStates": {"plans": "New", "archive": "Done"},
              "azurePlacement": {"areaPath": "proj\\area"}}


class Tracker(GitStoreFixture):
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
        env = mock.patch.dict(os.environ, {
            roles.AGENT_ENV: "0", "QUENCHING_ACTOR": "bruno", "HOME": self.tmp, "USERPROFILE": self.tmp})
        env.start()
        self.addCleanup(env.stop)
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
        for held in (git_mod._STORES, backends_mod._BACKEND_CACHE, backends_mod._TRACKERS,
                     config_mod._FILE_ROLES, config_mod._FILE_UNREAD, common_git._REMOTE_URLS):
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
            return status, json.loads(raw)
        return post

    def surfaces(self, post):
        """`surface -> (refused, answer)` of one guarded write each."""
        payload, failed = specs_mcp.call_tool("specs_create", {"name": "by-mcp"}, self.path)
        code, answer = self.cli("new", "by-cli")
        status, said = post("tarefas/capture", {"title": "By portal", "problem": "x"})
        return {"mcp": (failed, payload), "command line": (code == 2, answer), "portal": (status == 403, said)}

    def refused(self, post, code, *said):
        """Each surface answers the refusal `code`, and no write call left for the tracker."""
        self.asked.clear()
        answers = self.surfaces(post)
        for surface, (refused, answer) in answers.items():
            with self.subTest(surface):
                self.assertEqual((True, code), (refused, answer.get("code")), answer)
                for text in said:
                    self.assertIn(text, answer["message"])
        self.assertEqual([], self.writes())
        return answers


class TheTrackerKeepsItsPolicy(Tracker):
    #: The file is gone, or is there and names no tracker any more.
    LEFT = {"gone": None, "names nothing": {}, "nobody in it": {"specs": {"people": [], "rolePolicy": None}}}
    DECLARED = {"backend": "github"}

    def declared(self, specs):
        return {**self.DECLARED, "specs": {**({} if self.ORIGIN == GITHUB else AZURE_KEYS), **specs}}

    def test_the_policy_of_the_file_stays_after_the_file_goes_away(self):
        self.file(self.declared(STRICT))
        post = self.open_portal()
        self.refused(post, "sp-role-forbidden")
        for name, text in self.LEFT.items():
            with self.subTest(name):
                self.file(text)
                self.refused(post, "sp-role-forbidden")
        with self.subTest("a file that names the tracker and declares nobody lifts it"):
            self.file(self.declared({}))
            self.assertEqual(0, self.cli("new", "x")[0])
            self.assertTrue(self.writes())

    def test_a_tracker_opened_again_with_no_file_keeps_the_policy(self):
        self.file(self.declared(STRICT))
        post = self.open_portal()
        self.file(None)
        backends_mod._BACKEND_CACHE[self.path]._forget_on_reset = True    # as after a short listing
        backends_mod.reset_listing_cache()
        self.assertNotIn(self.path, backends_mod._BACKEND_CACHE)
        self.refused(post, "sp-role-forbidden")

    def test_a_policy_that_was_not_read_refuses_after_its_file_is_gone(self):
        self.file(self.declared({}))
        post = self.open_portal()
        for name, text in {"wrong type": {**self.DECLARED, "specs": "x"}, "corrupt": "{ruim",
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
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, answer = self.cli("new", "x")
        self.assertEqual((0, True), (code, bool(self.writes())), answer)


class TheAzureTrackerKeepsItsPolicy(TheTrackerKeepsItsPolicy):
    ORIGIN = AZURE
    DECLARED = {"backend": "azure-boards"}


class WhatOutlivesTheFile(Tracker):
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


if __name__ == "__main__":
    unittest.main()
