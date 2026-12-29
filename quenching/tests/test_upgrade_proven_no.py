"""The shipped upgrade actions asked in every shape of clone seen so far: one table of shape, action
and answer. A no takes the action off the list of every clone, so it is given only on one of the
proofs of `specs/proven_no.py`; any other shape, an invented one included, is unknown. The real `cq`
runs over the stores of `_legacy_store`."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from _legacy_store import CQ, DOCS, AzureStore, GitHubStore
from quenching.common import remote as remotes
from quenching.common import upgrade
from quenching.deploy import upgrade as deploy_upgrade

SOURCE = pathlib.Path(__file__).resolve().parents[1]
MOVE, IMPORT, CARDS, LOG = ALL = ("3119-specs-to-git", "3127-extract-old-findings", "3131-keep-the-cards",
                                  "3289-findings-log")
KEYS = {"3177-guidance-develop": {"shared": {"guidance": {"develop": "x"}}},
        "3263-host-writes": {"specs": {"hostWrites": True}}}
YES, UNKNOWN, NO = upgrade.YES, upgrade.UNKNOWN, "no"
NAMES_NONE, NAMES_GIT = {"specs": {}}, {"backend": "git"}
NAMES_ALL = {"backend": "git", "specs": {"card": {"provider": "none"}}}
ALIAS, UPSTREAM = "git@work:org/repo.git", "git@github.com:other/repo.git"
OLD = ("- The parser drops the last line of a file, seen in parse.py:10\n"
       "- Another defect: the cache is never cleared after a push\n")


class Shapes:
    """The steps a shape is made of, and the question."""

    def ask(self, *ids):
        """`{id: answer}` of the real checks, as a deploy asks them."""
        actions = deploy_upgrade.load(SOURCE)
        with mock.patch.dict(os.environ, self.env, clear=True):
            said = {ident: deploy_upgrade.answer(actions[ident], self.repo)[0] for ident in ids}
        return {ident: NO if state in (upgrade.DONE, upgrade.NOT_APPLICABLE) else state
                for ident, state in said.items()}

    def ok(self, *argv, stdin=""):
        done = subprocess.run([sys.executable, CQ, *argv], input=stdin, cwd=self.repo, env=self.env,
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def file(self, document):
        self.configure(document)

    def tracker(self):
        self.hold(DOCS)

    def origin(self, url):
        self.git("config", "remote.origin.url", url)

    def second(self, url=UPSTREAM):
        self.git("remote", "add", "upstream", url)

    def store(self, *, card=False, old=False, then=NAMES_NONE):
        """A pushed store with one spec; the file names `then` afterwards."""
        self.configure(NAMES_GIT)
        self.ok("specs", "new", "One")
        if card:
            self.ok("specs", "record", "1", "card", "--set", "number=9", "--set", "provider=github")
        if old:
            self.ok("specs", "section", "1", "Discoveries", "--write", stdin=OLD)
        self.ok("specs", "push")
        self.configure(then)

    def unsent(self):
        self.ok("specs", "new", "Another")

    def judge(self):
        """Mark every old line, without sending the marks."""
        lines = self.cq("specs", "findings-backlog", "--batch", "9")[1]["lines"]
        self.ok("specs", "findings-mark", *(word for one in lines for word in ("--mark", f"1:{one['hash']}=noise")))

    def stale(self):
        """The ref of a store branch the remote no longer has."""
        self.git("update-ref", "refs/remotes/origin/quenching", "HEAD")

    def offline(self):
        self.git("config", "core.sshCommand", "false")

    def ignored(self):
        """The configuration file as one git ignores and does not track."""
        self.git("rm", "-q", "--cached", str(self.config))
        (self.repo / ".gitignore").write_text(".*\n", encoding="utf-8")

    def flagged(self):
        """The declaration behind a flag that hides it from every commit."""
        self.git("commit", "-qm", "File")
        self.git("update-index", "--skip-worktree", str(self.config))
        self.config.write_text(json.dumps(NAMES_ALL), encoding="utf-8")

    def cloned(self):
        """From here on, a clone whose `origin` is the path of the first one."""
        self.git("commit", "-qm", "File")
        self.git("clone", "-q", str(self.repo), str(self.base / "second"), cwd=self.base)
        self.repo = self.base / "second"

    def no_git(self):
        (self.repo / ".git").rename(self.base / "elsewhere")


def every(answer, *ids):
    return dict.fromkeys(ids or ALL, answer)


#: `name: (the steps, {action: answer})`; a step is a method of `Shapes`, its arguments after it.
ROWS = {
    # No proof: repair 3324 as reported, then its siblings.
    "alias_host": ([("tracker",), ("file", NAMES_NONE), ("origin", ALIAS)], every(UNKNOWN)),
    "alias_with_a_dot": ([("file", NAMES_NONE), ("origin", "git@github.com-work:org/repo.git")], every(UNKNOWN)),
    "alias_as_a_url": ([("file", NAMES_NONE), ("origin", "ssh://git@work/org/repo.git")], every(UNKNOWN)),
    "alias_no_user": ([("file", NAMES_NONE), ("origin", "work:org/repo.git")], every(UNKNOWN)),
    "alias_one_letter": ([("file", NAMES_NONE), ("origin", "w:org/repo.git")], every(UNKNOWN)),
    "alias_git_ssh": ([("file", NAMES_NONE), ("origin", "git+ssh://work/org/repo.git")], every(UNKNOWN)),
    "alias_ssh_git": ([("file", NAMES_NONE), ("origin", "ssh+git://git@work/org/repo.git")], every(UNKNOWN)),
    "alias_with_a_port": ([("file", NAMES_NONE), ("origin", "ssh://git@work:22/org/repo.git")], every(UNKNOWN)),
    "alias_before_a_carded_store": ([("store", dict(card=True)), ("origin", ALIAS)], every(UNKNOWN, MOVE, CARDS)),
    "remote_of_another_name": ([("tracker",), ("file", NAMES_NONE), ("git", "remote", "rename", "origin", "upstream")],
                               every(UNKNOWN)),
    "second_remote": ([("file", NAMES_NONE), ("second",)], every(UNKNOWN)),
    "second_remote_beside_a_store": ([("store",), ("second",)], every(UNKNOWN)),
    "second_remote_beside_a_known_forge": (
        [("file", NAMES_NONE), ("origin", "git@gitlab.com:org/repo.git"), ("second",)], every(UNKNOWN)),
    "no_login_on_the_tracker": ([("tracker",), ("file", NAMES_NONE), ("no_login",)], every(UNKNOWN)),
    "offline_after_a_fetch": ([("store",), ("offline",)], every(UNKNOWN)),
    "ignored_file": ([("store", dict(card=True, then=NAMES_ALL)), ("ignored",)], every(UNKNOWN, MOVE, CARDS)),
    # Review 1.
    "checkout_of_another_owner": ([("tracker",), ("file", NAMES_NONE), ("other_owner",)], every(UNKNOWN)),
    "self_hosted_forge": ([("file", NAMES_NONE), ("origin", "https://git.example.test/org/repo.git")], every(UNKNOWN)),
    "self_hosted_gitlab": ([("file", NAMES_NONE), ("origin", "git@gitlab.example.test:org/repo.git")], every(UNKNOWN)),
    "stale_ref_and_a_second_remote": ([("file", NAMES_NONE), ("second",), ("stale",)], every(UNKNOWN)),
    "stale_ref_over_a_full_tracker_3119": ([("tracker",), ("file", NAMES_NONE), ("stale",)], every(YES, MOVE)),
    "stale_ref_over_a_full_tracker_3127": ([("tracker",), ("file", NAMES_NONE), ("stale",)], every(UNKNOWN, IMPORT)),
    "stale_ref_over_a_full_tracker_3131": ([("tracker",), ("file", NAMES_NONE), ("stale",)], every(UNKNOWN, CARDS)),
    "stale_ref_over_a_full_tracker_3289": ([("tracker",), ("file", NAMES_NONE), ("stale",)], every(UNKNOWN, LOG)),
    "marks_not_sent": ([("store", dict(old=True)), ("judge",)], every(UNKNOWN, IMPORT)),
    "marks_sent": ([("store", dict(old=True)), ("judge",), ("ok", "specs", "push")], every(NO)),
    "a_spec_being_built": ([("store", dict(old=True)), ("ok", "specs", "claim", "acquire", "1")], every(UNKNOWN, IMPORT)),
    "a_write_not_sent": ([("store", dict(old=True)), ("unsent",)], {**every(UNKNOWN), IMPORT: YES}),
    "broken_git_configuration": ([("file", NAMES_NONE), ("break_git",)], every(UNKNOWN)),
    "no_git": ([("file", NAMES_NONE), ("no_git",)], every(UNKNOWN)),
    # Review 2.
    "path_of_another_clone": ([("tracker",), ("file", NAMES_NONE), ("cloned",)], every(UNKNOWN)),
    "path_of_another_clone_with_a_carded_store": ([("store", dict(card=True)), ("cloned",)], every(UNKNOWN)),
    "ignored_file_over_a_full_tracker": ([("tracker",), ("file", NAMES_GIT), ("ignored",)], every(UNKNOWN)),
    # Found while refining.
    "path_of_another_clone_that_declares_git": (
        [("store", dict(old=True, then=NAMES_GIT)), ("cloned",)], {**every(UNKNOWN), MOVE: NO}),
    "declaration_behind_skip_worktree": ([("store", dict(card=True)), ("second",), ("flagged",)], every(UNKNOWN, MOVE, CARDS)),
    # Proof 1, the tracked file.
    "declared_beside_a_second_remote": ([("file", NAMES_ALL), ("second",)],
                                        {**every(UNKNOWN), MOVE: NO, CARDS: NO}),
    "declared_with_no_origin": ([("file", NAMES_ALL), ("git", "remote", "rename", "origin", "upstream")],
                                {**every(UNKNOWN), MOVE: NO, CARDS: NO}),
    # Proof 4, alone.
    "no_remote": ([("file", NAMES_NONE), ("git", "remote", "remove", "origin")], every(NO)),
    # Proof 2, the store.
    "store": ([("store",)], every(NO)),
    "store_behind_an_alias": ([("store",), ("origin", ALIAS)], {**every(NO), MOVE: UNKNOWN}),
    "migration_behind_an_alias": (
        [("tracker",), ("ok", "specs", "migrate", "--to", "git", "--write"), ("file", NAMES_NONE), ("origin", ALIAS)],
        every(NO)),
    # Proof 3, an empty host.
    "github": ([("file", NAMES_NONE)], every(NO)),
    "gitlab_com": ([("file", NAMES_NONE), ("origin", "git@gitlab.com:org/repo.git")], every(NO)),
    "bitbucket_org": ([("file", NAMES_NONE), ("origin", "git@bitbucket.org:org/repo.git")], every(NO)),
    "azure": ([("file", NAMES_NONE), ("origin", "git@ssh.dev.azure.com:v3/org/Proj/repo")], every(NO)),
    "no_file": ([("file", NAMES_NONE), ("git", "rm", "-qf", ".agents/quenching.json")], every(NO)),
    "declared_git_behind_an_alias": ([("file", NAMES_GIT), ("origin", ALIAS)], every(NO)),
    # A yes needs no proof.
    "specs_in_the_tracker": ([("tracker",), ("file", NAMES_NONE)], every(YES, MOVE)),
    "specs_in_the_tracker_and_a_second_remote": ([("tracker",), ("file", NAMES_NONE), ("second",)], every(YES, MOVE)),
    "carded_store": ([("store", dict(card=True))], every(YES, CARDS)),
    "carded_store_and_a_second_remote": ([("store", dict(card=True)), ("second",)], every(YES, CARDS)),
}


class OnGitHub(Shapes, GitHubStore):
    def no_login(self):
        self.change(lambda state: state.update(faults={"index": "HTTP 401: Bad credentials"}))

    def other_owner(self):
        self.env["GIT_TEST_ASSUME_DIFFERENT_OWNER"] = "1"

    def break_git(self):
        (self.repo / ".git/config").write_text("[cut", encoding="utf-8")

    def shape(self, steps):
        for name, *args in steps:
            named = args.pop() if args and isinstance(args[-1], dict) and name == "store" else {}
            getattr(self, name)(*args, **named)

    def test_a_shape_nobody_listed_is_unknown(self):
        for url in ("vault::org/repo", "rsync://mirror.example.test/repo.git", "git@forge.invalid:org/repo.git"):
            with self.subTest(url):
                self.file(NAMES_NONE)
                self.origin(url)
                self.assertEqual(every(UNKNOWN), self.ask(*ALL))

    def test_the_refusal_names_the_key_and_the_key_ends_it(self):
        self.store(card=True)
        self.origin(ALIAS)
        for verb, key in (("card-choice", "specs.card.provider"), ("tracker-store", '"backend": "git"')):
            with self.subTest(verb):
                code, said = self.cq("specs", verb)
                self.assertEqual((2, False, "sp-clone-unsure"), (code, said["ok"], said["code"]))
                self.assertIn(key, said["remedy"])
        self.file(NAMES_ALL)
        self.assertEqual(every(NO), self.ask(*ALL))

    def test_a_backlog_with_nothing_to_judge_keeps_its_counts_beside_the_refusal(self):
        self.store(old=True)
        self.ok("specs", "claim", "acquire", "1")
        code, said = self.cq("specs", "findings-backlog")
        self.assertEqual((2, "sp-import-deferred", 0, 2), (code, said["code"], said["remaining"], said["deferred"]))
        self.ok("specs", "claim", "release", "1")
        self.assertEqual(every(YES, IMPORT), self.ask(IMPORT))
        self.judge()
        code, said = self.cq("specs", "findings-backlog")
        self.assertEqual((2, "sp-clone-unsure", 0, 2), (code, said["code"], said["remaining"], said["judged"]))

    def test_the_deploy_keeps_an_action_it_could_not_answer(self):
        self.store(card=True)
        self.origin(ALIAS)
        (self.repo / upgrade.PENDING_LIST).write_text(
            json.dumps({"schemaVersion": 1, "pending": [CARDS]}), encoding="utf-8")
        code, said = self.cq("deploy", "--target", str(self.repo), "--settle-actions")
        (action,) = said["upgrade"]["actions"]
        self.assertEqual((1, [], "unknown", 2), (code, said["settled"], action["status"], action["exit"]))

    def test_the_actions_about_one_key_read_the_file_alone(self):
        self.git("remote", "rename", "origin", "upstream")
        for ident, document in KEYS.items():
            with self.subTest(ident):
                for held, answer in ((document, YES), ({}, NO)):
                    self.file(held)
                    self.assertEqual({ident: answer}, self.ask(ident))
                self.config.write_text("{cut", encoding="utf-8")
                self.assertEqual({ident: UNKNOWN}, self.ask(ident))

    def test_every_shipped_action_is_in_the_table(self):
        self.assertEqual({*ALL, *KEYS}, set(deploy_upgrade.load(SOURCE)))


def _row(steps, answers):
    def test(self):
        self.shape(steps)
        self.assertEqual(answers, self.ask(*answers))
    return test


for _name, _held in ROWS.items():
    setattr(OnGitHub, f"test_shape_{_name}", _row(*_held))


class OnAzure(Shapes, AzureStore):
    def test_a_plain_repository_owes_nothing(self):
        self.file(NAMES_NONE)
        self.assertEqual(every(NO), self.ask(*ALL))

    def test_a_placement_only_another_clone_has_is_unknown(self):
        self.tracker()
        self.file(NAMES_NONE)
        self.ignored()
        self.assertEqual(every(UNKNOWN), self.ask(*ALL))
        self.config.unlink()
        self.assertEqual(every(UNKNOWN), self.ask(*ALL))


class Addresses(unittest.TestCase):
    def test_what_is_a_network_address(self):
        for url in ("git@github.com:org/repo.git", "work:org/repo.git", "ssh://git@h:22/o/r", "https://h/o/r",
                    "http://u:p@h/o/r", "git+ssh://h/o/r", "ssh+git://h/o/r"):
            self.assertTrue(remotes.is_network(url), url)
        for url in ("", "/srv/repo.git", "../repo", "./a:b", "file:///srv/repo.git", "C:/repo", "C:\\repo",
                    "vault::org/repo", "ext::sh -c x", "git://h/o/r", "rsync://h/o/r"):
            self.assertFalse(remotes.is_network(url), url)

    def test_what_names_its_forge(self):
        for host in ("github.com", "ssh.github.com", "dev.azure.com", "org.visualstudio.com", "gitlab.com",
                     "bitbucket.org"):
            self.assertTrue(remotes.names_its_forge(f"https://{host}/o/r"), host)
        for host in ("work.github.com", "github.com-work", "gitlab.example.org", "notgithub.com", "work"):
            self.assertFalse(remotes.names_its_forge(f"git@{host}:o/r"), host)


if __name__ == "__main__":
    unittest.main()
