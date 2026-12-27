"""`cq specs claim` — a spec's reservation on the origin, compared and swapped by the server.

Every case runs over a temporary bare remote and its clones; nothing reaches a network."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.specs import claims
from quenching.specs.commands import claim as claim_cmd
from quenching.specs.commands import reconcile as reconcile_cmd
from quenching.specs.commands.cli import build_parser
from quenching.specs.commands.output import Emitter

CQ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                  "assets", "bin", "cq")


def _sh(cwd: str, *argv: str) -> str:
    run = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True)
    if run.returncode != 0:
        raise AssertionError(f"git {' '.join(argv)} failed: {run.stderr}")
    return run.stdout


class ClaimFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-claims-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.test",
               "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.test",
               "XDG_CACHE_HOME": os.path.join(self.tmp, "cache")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.remote = os.path.join(self.tmp, "remote.git")
        _sh(self.tmp, "init", "--quiet", "--bare", self.remote)
        terminal = mock.patch.object(claim_cmd, "_terminal",
                                     side_effect=lambda root, ids: {i: i in self.terminal
                                                                    for i in ids})
        terminal.start()
        self.addCleanup(terminal.stop)
        self.terminal: set[str] = set()

    def clone(self, name: str) -> str:
        path = os.path.join(self.tmp, name)
        _sh(self.tmp, "clone", "--quiet", self.remote, path)
        return path

    def claim(self, root: str, *argv: str, at: datetime.datetime | None = None):
        parser, _ = build_parser()
        args = parser.parse_args(["claim", *argv, "--json"])
        buf = io.StringIO()
        clock = mock.patch.object(claims, "now", return_value=at) if at else contextlib.nullcontext()
        with clock, contextlib.redirect_stdout(buf):
            code = claim_cmd.cmd_claim(args, root, Emitter())
        return code, json.loads(buf.getvalue())

    def remote_lease(self, spec_id: str) -> dict:
        blob = _sh(self.remote, "cat-file", "blob", f"refs/quenching/claims/{spec_id}:lease.json")
        return json.loads(blob)


class AcquireRenewRelease(ClaimFixture):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.clone("a"), self.clone("b")

    def test_acquire_writes_the_lease_on_the_remote_without_personal_identity(self):
        code, got = self.claim(self.a, "acquire", "7", "--session", "s1", "--label", "laptop")
        self.assertEqual((0, "remote"), (code, got["scope"]))
        lease = self.remote_lease("7")
        machine = _sh(self.a, "config", "--local", "--get", "quenching.machineId").strip()
        self.assertEqual(f"{machine}:s1", lease["holder"])
        self.assertEqual(("execute", "laptop", "7"), (lease["stage"], lease["label"], lease["spec"]))
        expires = claims._parse(lease["expires"]) - claims._parse(lease["acquired"])
        self.assertEqual(datetime.timedelta(minutes=45), expires)
        author = _sh(self.remote, "log", "-1", "--format=%an <%ae> %cn <%ce>",
                     "refs/quenching/claims/7")
        self.assertNotIn("fixture", author)
        self.assertNotIn(os.uname().nodename, json.dumps(lease) + author)

    def test_a_label_with_a_listed_term_is_refused_and_writes_no_ref(self):
        denylist = os.path.join(self.tmp, "denylist.txt")
        with open(denylist, "w", encoding="utf-8") as handle:
            handle.write("acme-corp\n")
        with mock.patch.dict(os.environ, {"QUENCHING_DENYLIST_FILE": denylist}):
            code, got = self.claim(self.a, "acquire", "7", "--session", "s1", "--label",
                                   "for acme-corp")
        self.assertEqual((2, "sp-leak"), (code, got["code"]))
        self.assertNotIn("acme-corp", json.dumps(got))
        self.assertEqual("", _sh(self.remote, "for-each-ref", "refs/quenching/claims/"))

    def test_a_live_lease_of_another_machine_is_exit_1_with_the_holder(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        code, got = self.claim(self.b, "acquire", "7", "--session", "s2")
        self.assertEqual((1, "held"), (code, got["reason"]))
        self.assertTrue(got["heldBy"]["holder"].endswith(":s1"))
        self.assertTrue(got["heldBy"]["live"])

    def test_the_same_machine_in_another_session_reacquires_its_own_lease(self):
        _, first = self.claim(self.a, "acquire", "7", "--session", "s1")
        code, got = self.claim(self.a, "acquire", "7", "--session", "s2")
        self.assertEqual(0, code)
        self.assertEqual(first["lease"]["acquired"], got["lease"]["acquired"])
        self.assertTrue(self.remote_lease("7")["holder"].endswith(":s2"))

    def test_renew_by_another_machine_is_exit_1_and_by_the_holder_moves_the_expiry(self):
        at = claims.now()
        self.claim(self.a, "acquire", "7", "--session", "s1", at=at)
        code, got = self.claim(self.b, "renew", "7", "--session", "s2")
        self.assertEqual((1, "not-holder"), (code, got["reason"]))
        later = at + datetime.timedelta(minutes=30)
        code, got = self.claim(self.a, "renew", "7", "--session", "s1", at=later)
        self.assertEqual(0, code)
        self.assertEqual(claims._stamp(later + datetime.timedelta(minutes=45)),
                         self.remote_lease("7")["expires"])
        code, got = self.claim(self.a, "renew", "8", "--session", "s1")
        self.assertEqual((1, "absent"), (code, got["reason"]))

    def test_release_only_by_the_holder_and_absent_is_ok(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        code, got = self.claim(self.b, "release", "7")
        self.assertEqual((1, "not-holder"), (code, got["reason"]))
        code, got = self.claim(self.a, "release", "7")
        self.assertEqual((0, True), (code, got["released"]))
        self.assertEqual("", _sh(self.remote, "for-each-ref", "refs/quenching/claims/"))
        code, got = self.claim(self.a, "release", "7")
        self.assertEqual((0, False), (code, got["released"]))

    def test_release_with_a_stale_sha_loses_the_compare_and_swap(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        store = claims.Store(self.a)
        sha, _ = store.read("7")
        self.claim(self.a, "renew", "7", "--session", "s1",
                   at=claims.now() + datetime.timedelta(minutes=1))
        self.assertFalse(store.swap("7", None, sha))
        self.assertIn("refs/quenching/claims/7", _sh(self.remote, "for-each-ref"))

    def test_an_expired_lease_is_taken_by_another_machine(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        late = claims.now() + datetime.timedelta(minutes=45 + 3)
        code, got = self.claim(self.b, "acquire", "7", "--session", "s2", at=late)
        self.assertEqual(0, code)
        self.assertTrue(got["replaced"]["expired"])
        self.assertTrue(self.remote_lease("7")["holder"].endswith(":s2"))

    def test_the_clock_skew_keeps_a_just_expired_lease_live(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        soon = claims.now() + datetime.timedelta(minutes=45 + 1)
        code, _ = self.claim(self.b, "acquire", "7", "--session", "s2", at=soon)
        self.assertEqual(1, code)

    def test_a_terminal_spec_has_its_lease_ignored(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        self.terminal.add("7")
        code, got = self.claim(self.b, "acquire", "7", "--session", "s2")
        self.assertEqual(0, code)
        self.assertTrue(got["replaced"]["terminal"])
        _, listed = self.claim(self.b, "list")
        self.assertFalse(listed["claims"][0]["live"])

    def test_take_replaces_a_live_lease_and_names_who_was_taken(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        code, got = self.claim(self.b, "take", "7", "--session", "s2")
        self.assertEqual(0, code)
        self.assertTrue(got["taken"]["holder"].endswith(":s1"))
        self.assertTrue(got["taken"]["live"])

    def test_list_reads_every_lease_with_mine_and_live(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        self.claim(self.b, "acquire", "9", "--session", "s2")
        code, got = self.claim(self.a, "list")
        self.assertEqual(0, code)
        rows = {r["spec"]: r for r in got["claims"]}
        self.assertEqual({"7", "9"}, set(rows))
        self.assertEqual((True, False), (rows["7"]["mine"], rows["9"]["mine"]))
        self.assertTrue(all(r["live"] for r in rows.values()))

    def test_list_on_a_clone_without_an_id_writes_no_git_config(self):
        self.claim(self.b, "acquire", "9", "--session", "s2")
        fresh = self.clone("fresh")
        before = _sh(fresh, "config", "--local", "--list")
        code, got = self.claim(fresh, "list")
        self.assertEqual(0, code)
        self.assertEqual(before, _sh(fresh, "config", "--local", "--list"))
        self.assertNotIn("machineid", before.lower())
        self.assertIsNone(got["holder"])
        self.assertEqual([False], [r["mine"] for r in got["claims"]])

    def test_a_bad_id_is_a_refusal(self):
        code, got = self.claim(self.a, "acquire", "../x")
        self.assertEqual((2, "sp-claim-id"), (code, got["code"]))


class WindowsPipe(ClaimFixture):
    """A text-mode pipe on Windows writes `\\n` as `\\r\\n`; `git mktree` then named the entry
    `lease.json\\r` and nothing could read the lease back (bricksmith #227)."""

    def test_a_lease_written_through_a_windows_text_pipe_reads_back(self):
        real = subprocess.run

        def windows_run(*args, **kwargs):
            text = kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding")
            if text and isinstance(kwargs.get("input"), str):
                kwargs["input"] = kwargs["input"].replace("\n", "\r\n")
            return real(*args, **kwargs)

        a = self.clone("a")
        with mock.patch("subprocess.run", side_effect=windows_run):
            self.claim(a, "acquire", "7", "--session", "s1")
            code, got = self.claim(a, "renew", "7", "--session", "s1")
            _, listed = self.claim(a, "list")
        self.assertEqual(0, code, got)
        self.assertEqual("lease.json\n", _sh(self.remote, "ls-tree", "--name-only",
                                             "refs/quenching/claims/7"))
        self.assertTrue(listed["claims"][0]["holder"].endswith(":s1"))


class RenewRetry(ClaimFixture):
    def setUp(self):
        super().setUp()
        self.a = self.clone("a")
        self.claim(self.a, "acquire", "7", "--session", "s1")

    def renew_against(self, *holders: str | None):
        """`renew` with another write landing before each of the first swaps: the lease of
        `holder`, or its removal when `None`."""
        real, pending = claims.Store.swap, list(holders)

        def swap(store, spec_id, new, expected):
            if pending:
                holder = pending.pop(0)
                other = None if holder is None else store.make(claims.new_lease(
                    spec_id, holder, None, 45, claims.now() - datetime.timedelta(seconds=len(pending) + 1)))
                self.assertTrue(real(store, spec_id, other, store.heads(spec_id)[spec_id]))
            return real(store, spec_id, new, expected)

        with mock.patch.object(claims.Store, "swap", swap):
            return self.claim(self.a, "renew", "7", "--session", "s1")

    def machine(self) -> str:
        return claims.machine_of(self.remote_lease("7")["holder"])

    def test_one_lost_swap_to_the_same_machine_is_tried_again(self):
        code, got = self.renew_against(f"{self.machine()}:s2")
        self.assertEqual((0, True), (code, got["ok"]))
        self.assertTrue(self.remote_lease("7")["holder"].endswith(":s1"))

    def test_a_second_lost_swap_is_lost(self):
        sibling = f"{self.machine()}:s2"
        code, got = self.renew_against(sibling, sibling)
        self.assertEqual((1, "lost"), (code, got["reason"]))

    def test_a_lease_that_is_no_longer_mine_or_is_gone_is_lost(self):
        code, got = self.renew_against("other:s2")
        self.assertEqual((1, "lost"), (code, got["reason"]))
        self.assertEqual("other:s2", self.remote_lease("7")["holder"])
        self.claim(self.a, "take", "7", "--session", "s1")
        code, got = self.renew_against(None)
        self.assertEqual((1, "lost", None), (code, got["reason"], got["heldBy"]))


class ExpiredRace(ClaimFixture):
    def test_two_takers_of_the_same_expired_lease_one_wins(self):
        a, b, c = self.clone("a"), self.clone("b"), self.clone("c")
        self.claim(a, "acquire", "7", "--session", "s1")
        late = claims.now() + datetime.timedelta(hours=1)
        store_b, store_c = claims.Store(b), claims.Store(c)
        sha, _ = store_b.read("7")
        lease_b = claims.new_lease("7", "mb:s", None, 45, late)
        lease_c = claims.new_lease("7", "mc:s", None, 45, late)
        results = [store_b.swap("7", store_b.make(lease_b), sha),
                   store_c.swap("7", store_c.make(lease_c), sha)]
        self.assertEqual([True, False], results)
        self.assertEqual("mb:s", self.remote_lease("7")["holder"])


class ParallelAcquire(ClaimFixture):
    def test_two_clones_racing_in_processes_exactly_one_wins(self):
        a, b = self.clone("a"), self.clone("b")
        for path in (a, b):        # each clone gets its machine id before the race
            claims.machine_id(path)
        procs = [subprocess.Popen([sys.executable, CQ, "specs", "claim", "acquire", "5",
                                   "--session", name, "--json"], cwd=path,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for name, path in (("sa", a), ("sb", b))]
        outs = [(p.wait(timeout=60), json.loads(p.stdout.read())) for p in procs]
        for p in procs:
            p.stdout.close()
            p.stderr.close()
        codes = sorted(code for code, _ in outs)
        self.assertEqual([0, 1], codes)
        winner = next(got for code, got in outs if code == 0)
        loser = next(got for code, got in outs if code == 1)
        self.assertEqual(winner["lease"]["holder"], loser["heldBy"]["holder"])
        self.assertEqual(winner["lease"]["holder"], self.remote_lease("5")["holder"])


class NoRemote(ClaimFixture):
    def test_without_a_remote_the_ref_is_local_and_still_compared(self):
        repo = os.path.join(self.tmp, "solo")
        _sh(self.tmp, "init", "--quiet", repo)
        code, got = self.claim(repo, "acquire", "3", "--session", "s1")
        self.assertEqual((0, "local"), (code, got["scope"]))
        self.assertIn("refs/quenching/claims/3", _sh(repo, "for-each-ref"))
        store = claims.Store(repo)
        sha, _ = store.read("3")
        other = store.make(claims.new_lease("3", "x:y", None, 45, claims.now()))
        self.assertFalse(store.swap("3", other, None))
        self.assertTrue(store.swap("3", other, sha))
        code, got = self.claim(repo, "list")
        self.assertEqual(("local", "x:y"), (got["scope"], got["claims"][0]["holder"]))


class Snapshot(ClaimFixture):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.clone("a"), self.clone("b")
        claims._SNAPSHOTS.clear()
        self.addCleanup(claims._SNAPSHOTS.clear)

    def test_reading_carries_the_shape_and_mine_follows_the_machine(self):
        self.claim(self.a, "acquire", "7", "--session", "s1", "--label", "laptop")
        claims._SNAPSHOTS.clear()
        theirs = claims.reading(claims.snapshot(self.b), "7")
        self.assertEqual({"holder", "label", "expires", "mine", "live"}, set(theirs))
        self.assertEqual((False, True, "laptop"), (theirs["mine"], theirs["live"], theirs["label"]))
        claims._SNAPSHOTS.clear()
        mine = claims.reading(claims.snapshot(self.a), "7")
        self.assertTrue(mine["mine"] and mine["live"])
        self.assertIsNone(claims.reading(claims.snapshot(self.a), "8"))

    def test_an_expired_or_terminal_lease_is_not_live_and_the_read_is_cached(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        claims._SNAPSHOTS.clear()
        snap = claims.snapshot(self.b)
        self.assertFalse(claims.reading(snap, "7", terminal=True)["live"])
        late = {**snap, "at": snap["at"] + datetime.timedelta(minutes=48)}
        self.assertFalse(claims.reading(late, "7")["live"])
        self.release_elsewhere("7")
        self.assertIs(snap, claims.snapshot(self.b))

    def release_elsewhere(self, spec_id: str) -> None:
        """Another process's release: the ref leaves the remote and this process's cache stays."""
        _sh(self.remote, "update-ref", "-d", f"refs/quenching/claims/{spec_id}")

    def test_the_cache_expires_so_a_long_lived_process_sees_fresh_leases(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        snap = claims.snapshot(self.b)
        self.assertIs(snap, claims.snapshot(self.b))
        self.release_elsewhere("7")
        with mock.patch.object(claims.time, "monotonic", return_value=claims._TAKEN[(os.path.abspath(self.b), "origin")] + claims.SNAPSHOT_TTL + 1):
            fresh = claims.snapshot(self.b)
        self.assertIsNot(snap, fresh)
        self.assertIsNone(claims.reading(fresh, "7"))

    def test_every_claim_write_of_this_process_invalidates_the_cached_snapshot(self):
        before = claims.snapshot(self.a)
        self.assertIsNone(claims.reading(before, "7"))
        self.assertEqual(0, self.claim(self.a, "acquire", "7", "--session", "s1")[0])
        after = claims.snapshot(self.a)
        self.assertIsNot(before, after)
        self.assertTrue(claims.reading(after, "7")["live"])
        other = claims.snapshot(self.b)           # every root reads the same remote
        self.assertTrue(claims.reading(other, "7")["live"])
        self.assertEqual(0, self.claim(self.a, "renew", "7", "--session", "s1")[0])
        self.assertIsNot(after, claims.snapshot(self.a))
        self.assertIsNot(other, claims.snapshot(self.b))
        self.assertEqual(0, self.claim(self.b, "take", "7", "--session", "s2")[0])
        taken = claims.snapshot(self.a)
        self.assertFalse(claims.reading(taken, "7")["mine"])
        self.assertEqual(0, self.claim(self.b, "release", "7", "--session", "s2")[0])
        self.assertIsNone(claims.reading(claims.snapshot(self.a), "7"))

    def test_a_lost_swap_invalidates_too(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        snap = claims.snapshot(self.a)
        store = claims.Store(self.a)
        lease = store.make(claims.new_lease("7", "x:y", None, 45, claims.now()))
        self.assertFalse(store.swap("7", lease, None))
        self.assertIsNot(snap, claims.snapshot(self.a))

    def test_a_released_lease_leaves_the_mirror_on_the_next_read(self):
        self.claim(self.a, "acquire", "7", "--session", "s1")
        claims.snapshot(self.b)
        self.claim(self.a, "release", "7")
        claims._SNAPSHOTS.clear()
        self.assertIsNone(claims.reading(claims.snapshot(self.b), "7"))

    def test_the_read_never_writes_the_machine_id_and_never_raises(self):
        self.assertEqual("", claims.snapshot(self.b)["me"])
        broken = os.path.join(self.tmp, "not-a-repo")
        os.makedirs(broken)
        snap = claims.snapshot(broken)
        self.assertFalse(snap["available"])
        self.assertIsNone(claims.reading(snap, "7"))

    def test_without_a_remote_the_local_refs_are_read(self):
        repo = os.path.join(self.tmp, "solo")
        _sh(self.tmp, "init", "--quiet", repo)
        self.claim(repo, "acquire", "3", "--session", "s1")
        claims._SNAPSHOTS.clear()
        snap = claims.snapshot(repo)
        self.assertEqual("local", snap["scope"])
        self.assertTrue(claims.reading(snap, "3")["mine"])


# Assembled at run time: the literal would be a finding of the leak gate in this very file.
TOKEN = "ghp_" + "a1B2" * 9
ADDRESS = "someone" + "@" + "private.example.org"


@unittest.skipIf(os.name == "nt", "the fixture hooks are sh scripts")
class RefusedByAHook(ClaimFixture):
    def setUp(self):
        super().setUp()
        self.a = self.clone("a")

    def hook(self, repo_hooks: str, name: str, body: str) -> None:
        path = os.path.join(repo_hooks, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)

    def pre_push(self, body: str) -> None:
        self.hook(os.path.join(self.a, ".git", "hooks"), "pre-push", body)

    def server_refuses(self) -> None:
        self.hook(os.path.join(self.remote, "hooks"), "pre-receive", "exit 1")

    def refused(self) -> dict:
        code, got = self.claim(self.a, "acquire", "7", "--session", "s1")
        self.assertEqual((2, "sp-claim-git"), (code, got["code"]))
        return got

    def test_a_refusal_of_pre_push_gives_its_exit_and_none_of_its_text(self):
        self.pre_push(f"echo 'SyntaxError {TOKEN} {ADDRESS}'\necho 'password is hunter2' >&2\nexit 3")
        got = self.refused()
        self.assertIn("the pre-push hook refused the push (exit 3)", got["message"])
        self.assertEqual({"name": "pre-push", "exit": 3, "codes": []}, got["hook"])
        for text in ("SyntaxError", TOKEN, ADDRESS, "hunter2", "rules:", "--no-verify", "\n"):
            self.assertNotIn(text, got["message"])

    def test_only_the_rules_the_gates_define_are_named(self):
        lines = (f"commit 0a1b:1: [email-not-allowed] {ADDRESS}", f"x.py:2: [github-token] {TOKEN}",
                 "x.py:3: [home-path] y", "x.py:4: [denylist:3] y", "x.py:5: [made-up-rule] y")
        self.pre_push("".join(f"echo '{line}' >&2\n" for line in lines) + "exit 1")
        got = self.refused()
        rules = ["denylist:3", "email-not-allowed", "github-token", "home-path"]
        self.assertEqual(rules, got["hook"]["codes"])
        self.assertIn("rules: " + ", ".join(rules), got["message"])
        for text in ("made-up-rule", "x.py", ADDRESS, TOKEN):
            self.assertNotIn(text, got["message"])

    def test_a_rule_name_with_a_digit_is_named(self):
        from quenching.common import leak
        self.pre_push("echo 'x:1: [new-s3-key] y' >&2\nexit 1")
        with mock.patch.dict(leak.GENERIC_PATTERNS, {"new-s3-key": None}):
            self.assertEqual(["new-s3-key"], self.refused()["hook"]["codes"])

    def test_a_hook_whose_interpreter_is_missing_is_said_not_to_have_run(self):
        self.pre_push("exit 0")
        with open(os.path.join(self.a, ".git", "hooks", "pre-push"), "w", encoding="utf-8") as fh:
            fh.write("#!/no/such/interpreter\n")
        message = self.refused()["message"]
        self.assertIn("the pre-push hook did not run", message)
        self.assertNotIn("exit -1", message)

    def test_the_command_it_names_runs_the_hook_again_and_publishes_nothing(self):
        self.pre_push("echo WHOLE-OUTPUT >&2\nexit 1")
        command = shlex.split(self.refused()["message"].split("(it publishes nothing): ")[1])
        self.assertEqual(["git", "push", "--dry-run"], command[:3])
        run = subprocess.run(command, cwd=self.a, capture_output=True, text=True)
        self.assertIn("WHOLE-OUTPUT", run.stderr)
        self.assertEqual("", _sh(self.remote, "for-each-ref", "refs/quenching/"))

    def test_a_refusal_of_the_server_blames_no_hook_and_shows_no_text_of_a_passing_one(self):
        self.server_refuses()
        self.pre_push(f"echo 'error: {TOKEN}' >&2\necho 'fatal: hunter2'\nexit 0")
        got = self.refused()
        self.assertIn("[remote rejected]", got["message"])
        self.assertNotIn("hook refused", got["message"])
        self.assertNotIn("hook", got)
        self.assertNotIn(TOKEN, got["message"])
        self.assertNotIn("hunter2", got["message"])

    def test_with_no_pre_push_the_message_is_what_git_said(self):
        self.server_refuses()
        got = self.refused()
        self.assertIn("[remote rejected]", got["message"])
        self.assertIn("failed to push some refs", got["message"])
        self.assertNotIn("hook", got)

    def test_success_says_nothing_of_the_hook(self):
        self.pre_push("echo NOISE\necho NOISE >&2\nexit 0")
        code, got = self.claim(self.a, "acquire", "7", "--session", "s1")
        self.assertEqual(0, code)
        self.assertNotIn("hook", got)
        self.assertNotIn("NOISE", json.dumps(got))

    def test_a_lost_race_keeps_its_own_answer_when_the_hook_fails_too(self):
        b = self.clone("b")
        # The other machine takes the claim while this push sits in its hook, which then fails.
        self.claim(b, "acquire", "8", "--session", "s2")
        _sh(self.remote, "update-ref", "refs/other", "refs/quenching/claims/8")
        self.pre_push(f"git --git-dir='{self.remote}' update-ref refs/quenching/claims/7 "
                      "refs/other\nexit 1")
        code, got = self.claim(self.a, "acquire", "7", "--session", "s1")
        self.assertEqual((1, "lost"), (code, got["reason"]))


class PaddedIds(ClaimFixture):
    """`0042` and `42` are one lease, the refs an older version wrote under a padded id included."""

    def setUp(self):
        super().setUp()
        self.a, self.b = self.clone("a"), self.clone("b")

    def padded(self, root: str, spec_id: str = "0042", session: str = "s1", at=None) -> None:
        store = claims.Store(root)
        holder = claims.holder_of(claims.machine_id(root), session)
        lease = claims.new_lease(spec_id, holder, None, 45, at or claims.now())
        _sh(root, "push", "--quiet", "origin", f"{store.make(lease)}:refs/quenching/claims/{spec_id}")

    def refs(self) -> list[str]:
        return sorted(claims.Store(self.a).heads())

    def test_a_padded_id_and_the_plain_one_are_one_lease(self):
        code, got = self.claim(self.a, "acquire", "0042", "--session", "s1")
        self.assertEqual((0, "42", ["42"]), (code, got["spec"], self.refs()), got)
        code, got = self.claim(self.b, "acquire", "42", "--session", "s2")
        self.assertEqual((1, "held"), (code, got["reason"]), got)

    def test_a_lease_under_a_padded_ref_is_seen_renewed_and_released_in_place(self):
        self.padded(self.a)
        self.claim(self.a, "acquire", "142", "--session", "s1")   # another spec ending alike
        for spec_id in ("42", "0042"):
            code, got = self.claim(self.b, "acquire", spec_id, "--session", "s2")
            self.assertEqual((1, "held"), (code, got["reason"]), got)
        self.assertTrue(claims.reading(claims.snapshot(self.b, max_age=0), "42")["live"])
        for action in ("renew", "acquire"):
            code, got = self.claim(self.a, action, "42", "--session", "s1")
            self.assertEqual((0, ["0042", "142"]), (code, self.refs()), got)
        code, got = self.claim(self.a, "release", "42", "--session", "s1")
        self.assertEqual((0, ["142"]), (code, self.refs()), got)

    def test_the_two_leases_the_defect_left_are_both_released_and_a_take_leaves_one(self):
        self.padded(self.a, "42")
        self.padded(self.a, "0042")
        self.assertEqual(0, self.claim(self.a, "release", "42", "--session", "s1")[0])
        self.assertEqual([], self.refs())
        self.padded(self.a, "42")
        self.padded(self.b, "0042", "s2")
        self.assertEqual(0, self.claim(self.a, "renew", "0042", "--session", "s1")[0])
        self.assertEqual(0, self.claim(self.b, "renew", "42", "--session", "s2")[0])
        self.assertEqual(0, self.claim(self.a, "release", "42", "--session", "s1")[0])
        self.assertEqual(["0042"], self.refs())
        self.padded(self.a, "42")
        self.assertEqual(0, self.claim(self.a, "take", "42", "--session", "s1")[0])
        self.assertEqual(1, len(self.refs()), self.refs())

    def test_the_reconcile_deletes_a_padded_lease_and_a_reader_finds_it_by_the_id(self):
        self.padded(self.a, "0042")
        self.assertEqual(["42"], sorted(claims.snapshot(self.a, max_age=0)["leases"]))
        backend = mock.Mock()
        backend.read_specs.side_effect = lambda ids: {i: {"id": 42} for i in ids}
        for unproven, left, action in (({"42"}, ["0042"], "kept"), (set(), [], "released")):
            with mock.patch.object(reconcile_cmd, "terminal", return_value=True):
                got = reconcile_cmd._release_terminal_claims(backend, self.a, "origin", True, unproven)
            self.assertEqual((action, left), (got["released"][0]["action"], self.refs()), got)

    def test_a_lapsed_padded_lease_does_not_hold_the_spec(self):
        self.padded(self.a, at=claims.now() - datetime.timedelta(hours=3))
        code, got = self.claim(self.b, "acquire", "42", "--session", "s2")
        self.assertEqual((0, ["0042"]), (code, self.refs()), got)


if __name__ == "__main__":
    unittest.main()
