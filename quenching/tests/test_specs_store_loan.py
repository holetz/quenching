"""What the specs pillar lends the portal (`quenching.specs.store_loan`, specs 2691 and 2692): `verb`
runs `cq specs <verb> --json` in this process and answers what the CLI answers."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _timing import SIGNAL_WAIT_S
from test_specs_git_backend import GitStoreFixture
from quenching.common.config import find_repo_root
from quenching.common.output import say
from quenching.specs import backends as backends_mod
from quenching.specs import claims, forecast, milestone_scope, store_loan
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli
from quenching.specs.commands import epic as epic_mod
# Takes `ScopeIndex` by name: imported here, before `milestone_scope` is patched.
from quenching.specs.commands import forecast as _forecast_verb  # noqa: F401
from quenching.specs.commands.cli import main

SPEC = """---
title: {title}
date: 2026-01-01
tags: ["alpha"]
---

## Problem

Something is wrong.
"""


class StoreCase(unittest.TestCase):
    """A memory store behind `open_backend(root)` for a scratch root."""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-loan-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for title in ("Alpha", "Beta"):
            self.backend.create_spec("plans", SPEC.format(title=title))
        self.ids = [str(s["id"]) for s in self.backend.list_specs("plans")]

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", self.root, *argv, "--json"])
        return json.loads(out.getvalue())


class Verb(StoreCase):
    def test_the_history_and_the_activity_of_the_store_are_reads_whose_answer_may_be_kept(self):
        self.assertLessEqual({"activity", "flow"}, store_loan._READS)

    def test_a_read_answers_the_payload_the_cli_prints(self):
        code, payload = store_loan.verb(self.root, ["rank"])
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in payload["specs"]], [r["id"] for r in self.cli("rank")["specs"]])

    def test_a_write_takes_stdin_and_lands_in_the_store(self):
        code, payload = store_loan.verb(self.root, ["section", self.ids[0], "Proposal", "--write"],
                                        stdin="Do the thing.\n")
        self.assertEqual((code, payload["ok"]), (0, True))
        body = self.cli("section", self.ids[0], "Proposal")["sections"][0]["body"]
        self.assertIn("Do the thing.", body)

    def test_a_refusal_keeps_the_cli_code_and_exit(self):
        code, payload = store_loan.verb(self.root, ["status", "999999"])
        self.assertNotEqual(code, 0)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["code"].startswith("sp-"))

    def test_a_usage_error_is_a_refusal_never_an_exception(self):
        code, payload = store_loan.verb(self.root, ["no-such-verb"])
        self.assertNotEqual(code, 0)
        self.assertEqual((payload["ok"], payload["code"]), (False, "sp-portal-verb"))

    def test_the_process_stdio_is_restored(self):
        held = (sys.stdin, sys.stdout, sys.stderr)
        store_loan.verb(self.root, ["list", "--lean"])
        self.assertEqual((sys.stdin, sys.stdout, sys.stderr), held)


MEMBER = """---
title: Member {n}
date: 2026-01-01
outcome: done
pr: {{number: {n}, url: https://github.com/o/r/pull/{n}}}
{extra}---

## Problem

Something is wrong.
"""


class DeferredPr(StoreCase):
    """The portal answers an epic's status without waiting on the provider."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, epic_mod, "_DEFERRED", None)
        members = []
        for n, extra in ((7, ""), (8, "merge: {strategy: merge, pr: 8}\n")):
            self.backend.create_spec("archive", MEMBER.format(n=n, extra=extra))
            members.append(str(self.backend.list_specs("archive")[-1]["id"]))
        self.backend.create_spec("plans", SPEC.format(title="Epic") + "\n## Tasks\n\n"
                                 f"- [ ] S1 a — spec: #{members[0]}\n"
                                 f"- [ ] S2 b — spec: #{members[1]}\n")
        self.epic = str(self.backend.list_specs("plans")[-1]["id"])

    def _states(self):
        code, payload = store_loan.verb(self.root, ["status", self.epic])
        self.assertEqual(code, 0)
        return [i["status"] for i in payload["composition"]["items"]]

    def test_the_read_does_not_wait_and_each_pr_is_asked_once(self):
        release, asked = threading.Event(), []

        def provider(member, *_):
            asked.append(member["frontmatter"]["pr"]["number"])
            release.wait(10)
            return "MERGED", "", ""

        with mock.patch.object(epic_mod, "_pr_view", provider):
            epic_mod.defer_lookups()
            self.assertEqual(self._states(), ["unverified", "done"])
            self.assertEqual(self._states(), ["unverified", "done"])
            self.assertEqual(epic_mod.deferred_lookups().unanswered(), 1)
            release.set()
            deadline = time.monotonic() + 10
            while epic_mod.deferred_lookups().answers < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(self._states(), ["done", "done"])
        self.assertEqual([str(n) for n in asked], ["7"])

    def _settle(self, answer):
        """The states once the provider gave `answer` in the background, by a new process."""
        asked = []
        with mock.patch.object(epic_mod, "_pr_view", lambda m, *_: asked.append(m) or answer), \
                mock.patch.object(epic_mod, "_DEFERRED", None):
            lookups = epic_mod.defer_lookups()
            self._states()
            deadline = time.monotonic() + 10
            while lookups.unanswered() and time.monotonic() < deadline:
                time.sleep(0.01)
            return self._states(), len(asked)

    def test_a_merged_pr_is_not_asked_again_by_the_next_run_and_an_open_one_is(self):
        cache = tempfile.mkdtemp(prefix="quenching-pr-")
        self.addCleanup(shutil.rmtree, cache, True)
        subprocess.run(["git", "-C", self.root, "remote", "add", "origin", "https://github.com/o/r"], check=True)
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": cache}):
            for _ in range(2):
                self.assertEqual((["unverified", "done"], 1), self._settle(None))
            self.assertEqual((["unmerged", "done"], 1), self._settle(("OPEN", "", "")))
            self.assertEqual((["done", "done"], 1), self._settle(("MERGED", "", "")))
            self.assertEqual((["done", "done"], 0), self._settle(None))
            for name in os.listdir(os.path.join(cache, "quenching", "pr")):
                with open(os.path.join(cache, "quenching", "pr", name), "w", encoding="utf-8") as fh:
                    fh.write("[1]")
            self.assertEqual((["unverified", "done"], 1), self._settle(None))


class Signed(StoreCase):
    """A memory store that can tell when it changed, as the git store does."""

    def setUp(self):
        super().setUp()
        self.backend.index_signature = lambda: repr(self.backend.docs)
        self.leases = {}
        self.snap = lambda *a, **k: {"available": True, "scope": "local", "me": "m", "at": claims.now(),
                                     "leases": dict(self.leases), "unreadable": []}
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)


class OpenPrBehindAKeptRead(Signed):
    """A kept read that saw an open PR is asked again after the retry interval (spec 3039).
    `RETRY_S = 0` stands for an interval that passed, so no test waits on the clock."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(claims, "snapshot", self.snap),
                      mock.patch.object(epic_mod, "_DEFERRED", None),
                      mock.patch.object(epic_mod, "_pr_view", self._provider)):
            patch.start()
            self.addCleanup(patch.stop)
        self.lookups = epic_mod.defer_lookups()
        self.answer, self.asked = ("OPEN", "", ""), 0

    def _provider(self, *_):
        self.asked += 1
        return self.answer

    def _state(self):
        code, payload = store_loan.verb(self.root, ["status", self.epic])
        self.assertEqual(code, 0)
        return payload["composition"]["items"][0]["status"]

    def _idle(self):
        deadline = time.monotonic() + 10
        while self.lookups._asking and time.monotonic() < deadline:
            time.sleep(0.01)

    def _first_answer(self):
        """The state once the background answered the first question, the read kept."""
        self.backend.create_spec("archive", MEMBER.format(n=7, extra=""))
        member = self.backend.list_specs("archive")[-1]["id"]
        self.backend.create_spec("plans", SPEC.format(title="Epic")
                                 + f"\n## Tasks\n\n- [ ] S1 a — spec: #{member}\n")
        self.epic = str(self.backend.list_specs("plans")[-1]["id"])
        self._state()
        self._idle()
        return self._state()

    def _merged_after_the_interval(self, before):
        self.answer = ("MERGED", "", "")
        self.lookups.RETRY_S = 0
        self.assertEqual(before, self._state())     # the held answer, while asked in the background
        self._idle()
        self.assertEqual(("done", 2), (self._state(), self.asked))

    def test_an_open_pr_is_asked_again_after_the_interval_and_the_next_read_shows_the_merge(self):
        self.assertEqual("unmerged", self._first_answer())
        self._merged_after_the_interval("unmerged")

    def test_a_failed_lookup_is_asked_again_after_the_interval(self):
        self.answer = None
        self.assertEqual("unverified", self._first_answer())
        self._merged_after_the_interval("unverified")

    def test_nothing_is_asked_before_the_interval(self):
        self._first_answer()
        self.answer = ("MERGED", "", "")
        self.assertEqual(("unmerged", 1), (self._state(), self.asked))

    def test_the_same_open_answer_is_kept_until_the_next_interval(self):
        from quenching.specs.commands import cli
        self._first_answer()
        self.lookups.RETRY_S = 0
        self._state()
        self._idle()
        self.lookups.RETRY_S = 600.0
        self._state()
        with mock.patch.object(cli, "main", wraps=cli.main) as ran:
            self._state()
        self.assertEqual((0, 2), (ran.call_count, self.asked))

    def _stands(self, answer, state):
        from quenching.specs.commands import cli
        self.answer = answer
        self.assertEqual(state, self._first_answer())
        self.lookups.RETRY_S = 0
        with mock.patch.object(cli, "main", wraps=cli.main) as ran:
            self.assertEqual(state, self._state())
        self.assertEqual((0, 1), (ran.call_count, self.asked))

    def test_a_read_of_a_merged_pr_does_not_fall_by_time(self):
        self._stands(("MERGED", "", ""), "done")

    def test_a_read_of_a_closed_pr_does_not_fall_by_time(self):
        self._stands(("CLOSED", "", ""), "unmerged")


class ReadCache(Signed):
    def setUp(self):
        super().setUp()
        from quenching.specs.commands import cli
        patches = (mock.patch.object(claims, "snapshot", self.snap),
                   mock.patch.object(cli, "main", wraps=cli.main))
        _, self.main = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def _read(self):
        return store_loan.verb(self.root, ["rank"])

    def test_a_repeated_read_runs_the_verb_once(self):
        first, second = self._read(), self._read()
        self.assertEqual(first, second)
        self.assertEqual(self.main.call_count, 1)

    def test_the_objectives_read_is_kept_too(self):
        first, second = (store_loan.verb(self.root, ["okrs"]) for _ in range(2))
        self.assertEqual((first, 1), (second, self.main.call_count))

    def test_a_write_a_new_reservation_or_another_day_run_it_again(self):
        self._read()
        store_loan.verb(self.root, ["section", self.ids[0], "Proposal", "--write"], stdin="x\n")
        self._read()
        self.assertEqual(self.main.call_count, 3)
        self.leases[self.ids[0]] = {"spec": self.ids[0], "holder": "other:s", "expires": "2999-01-01T00:00:00Z"}
        self._read()
        self.assertEqual(self.main.call_count, 4)
        with mock.patch.object(store_loan, "today", lambda: "2999-01-01"):
            self._read()
        self.assertEqual(self.main.call_count, 5)

    def test_a_pr_answer_runs_again_only_the_read_that_asked_for_one(self):
        self.addCleanup(setattr, epic_mod, "_DEFERRED", None)
        lookups = epic_mod.defer_lookups()
        real = self.main.side_effect or self.main._mock_wraps

        def main(argv):
            if "status" in argv:
                lookups.reads += 1
            return real(argv)

        self.main.side_effect = main
        ask = lambda: (self._read(), store_loan.verb(self.root, ["status", self.ids[0]]))  # noqa: E731
        ask(), ask()
        self.assertEqual(self.main.call_count, 2)
        lookups.answers += 1
        ask(), ask()
        self.assertEqual(self.main.call_count, 3)

    def test_one_page_asks_the_store_and_the_remote_once_and_the_next_page_again(self):
        with mock.patch.object(store_loan, "_signature", side_effect=store_loan._signature) as signed:
            with store_loan.one_read(self.root):
                self._read()
                store_loan.verb(self.root, ["okrs"])
            self.assertEqual((1, 2), (signed.call_count, self.main.call_count))
            with store_loan.one_read(self.root):
                self._read()
            self.assertEqual((2, 2), (signed.call_count, self.main.call_count))

    def test_a_write_is_never_answered_from_memory(self):
        argv = ["discover", self.ids[0], "--", "a line"]
        store_loan.verb(self.root, argv)
        store_loan.verb(self.root, argv)
        self.assertEqual(self.main.call_count, 2)

    def test_a_backend_that_cannot_sign_is_not_cached(self):
        del self.backend.index_signature
        self._read()
        self._read()
        self.assertEqual(self.main.call_count, 2)


class KeptBytes(Signed):
    """Second review of spec 3078, L6: the kept answers were capped by their number alone."""

    def setUp(self):
        super().setUp()
        snapshot = mock.patch.object(claims, "snapshot", self.snap)
        snapshot.start()
        self.addCleanup(snapshot.stop)
        self.runs = []

    def read(self, caller, size=1000):
        def answer(argv):
            self.runs.append(caller)
            say(json.dumps({"ok": True, "text": "x" * size}))
            return 0
        with mock.patch.object(cli, "main", answer), store_loan.acting(caller):
            self.assertEqual(size, len(store_loan.verb(self.root, ["list"])[1]["text"]))

    def test_the_oldest_answer_leaves_when_the_bytes_or_the_number_run_out(self):
        for limits in ({"MAX_ANSWERS_BYTES": 4000}, {"MAX_ANSWERS": 3}):
            with self.subTest(limits=limits), mock.patch.multiple(store_loan, **limits):
                store_loan._ANSWERS.clear()
                self.runs.clear()
                for caller in "abcd":
                    self.read(caller)
                self.assertEqual(3, len(store_loan._ANSWERS))
                for caller in "bcd":
                    self.read(caller)
                self.assertEqual(list("abcd"), self.runs, "the newest three are still answered from memory")
                self.read("a")
                self.assertEqual(list("abcda"), self.runs)

    def test_an_answer_made_again_is_the_newest(self):
        with mock.patch.object(store_loan, "MAX_ANSWERS", 2):
            for key in ("a", "b", "a", "c"):
                store_loan._keep((key,), (None, {}, key, None))
        self.assertEqual([("a",), ("c",)], list(store_loan._ANSWERS))

    def test_one_answer_over_the_ceiling_pushes_nobody_out(self):
        with mock.patch.object(store_loan, "MAX_ANSWERS_BYTES", 4000):
            self.read("a")
            self.read("b", 5000)
            self.read("a")
        self.assertEqual(["a", "b"], self.runs)


class EffortCache(Signed):
    def test_a_read_of_the_effort_is_kept_and_a_write_of_it_never(self):
        read = ["effort", self.ids[0]]
        write = [*read, "--agent=5", "--why=seen"]
        with mock.patch.object(store_loan, "_signature", return_value=("same",)) as signed:
            store_loan.verb(self.root, write)
            store_loan.verb(self.root, write)
            self.assertEqual(signed.call_count, 0)
            store_loan.verb(self.root, read)
            self.assertEqual(signed.call_count, 1)


class SlowRemote(Signed):
    def setUp(self):
        super().setUp()
        self.release, self.fetched, self.laps = threading.Event(), threading.Event(), []

        def slow():
            self.laps.append(1)
            self.fetched.set()
            self.release.wait(SIGNAL_WAIT_S)

        self.backend.fetch_on_read = True
        self.backend.has_local_ref = lambda: True
        self.backend.refresh_remote = slow
        store_loan.hold(self.root, self.backend)
        self.addCleanup(claims.release, self.root)
        self.addCleanup(self.release.set)
        for held in (store_loan._REFRESHES, store_loan._REFRESHED):
            self.addCleanup(held.clear)

    def test_nothing_is_fetched_until_somebody_asks(self):
        self.assertFalse(self.backend.fetch_on_read)
        store_loan.verb(self.root, ["rank"])
        self.assertEqual([], self.laps)
        self.assertEqual({"refreshing": False, "refreshedAt": None}, store_loan.refresh_state(self.root))

    def test_no_read_waits_for_the_fetch(self):
        asking = threading.Thread(target=store_loan.refresh, args=(self.root,), daemon=True)
        asking.start()
        self.assertTrue(self.fetched.wait(SIGNAL_WAIT_S))
        code, _ = store_loan.verb(self.root, ["rank"])
        self.assertEqual(code, 0)
        self.assertTrue(asking.is_alive(), "the refresh waits for the network, the read does not")
        self.assertTrue(store_loan.refresh_state(self.root)["refreshing"])
        self.release.set()
        asking.join(10)
        self.assertFalse(asking.is_alive())
        self.assertIsNotNone(store_loan.refresh_state(self.root)["refreshedAt"])

    def test_who_asks_while_one_runs_waits_for_that_one(self):
        asking = [threading.Thread(target=store_loan.refresh, args=(self.root,), daemon=True) for _ in range(3)]
        for thread in asking:
            thread.start()
        self.assertTrue(self.fetched.wait(SIGNAL_WAIT_S))
        time.sleep(0.2)
        self.release.set()
        for thread in asking:
            thread.join(10)
        self.assertEqual([1], self.laps)


class DerivedOnce(GitStoreFixture):
    """A change of one spec derives that spec alone, whatever the store holds beside it."""

    def setUp(self):
        super().setUp()
        self.root = find_repo_root(self.clone("a"))
        self.backend = git_mod.GitBackend(self.root)
        for n in range(4):
            self.backend.create_spec("plans", SPEC.format(title=f"S{n}"))
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        store_loan._ANSWERS.clear()
        self.addCleanup(store_loan._ANSWERS.clear)
        counted = mock.patch("quenching.specs.backends.tree.derive_info", side_effect=git_mod.derive_info)
        self.derived = counted.start()
        self.addCleanup(counted.stop)

    def full(self):
        self.derived.reset_mock()
        code, payload = store_loan.verb(self.root, ["list", "--full"])
        self.assertEqual(0, code, payload)
        return [s["title"] for s in payload["specs"]]

    def test_only_the_changed_document_is_derived_again(self):
        self.assertEqual(["S0", "S1", "S2", "S3"], self.full())
        self.assertEqual(4, self.derived.call_count)
        info, _ = self.backend.read_spec(2)
        self.backend.write_spec(info, info["text"].replace("title: S1", "title: Moved"))
        self.assertEqual(["S0", "Moved", "S2", "S3"], self.full())
        self.assertEqual(1, self.derived.call_count)

    def test_a_reader_that_edits_its_answer_changes_nobody_elses(self):
        self.backend.keep_derived = True
        self.addCleanup(setattr, self.backend, "keep_derived", False)
        first = self.backend.read_specs(["1"])["1"]
        first["frontmatter"]["title"], first["stage"] = "edited", "edited"
        again = self.backend.read_specs(["1"])["1"]
        self.assertEqual("S0", again["frontmatter"]["title"])
        self.assertNotEqual("edited", again["stage"])

    def test_a_write_and_the_cli_derive_every_document_they_read(self):
        self.full()
        self.derived.reset_mock()
        self.backend.read_specs(["1", "2"])
        self.assertEqual(2, self.derived.call_count)

    def test_the_scope_and_the_departures_are_made_once_per_content(self):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": "git"}, fh)
        self.backend.write_config({"milestones": [{"id": "m1", "due": "2099-01-01"},
                                                  {"id": "m2", "due": "2099-02-01"}]})
        asks = [["milestones", "m1"], ["milestones", "m2"], ["forecast", "--milestone", "m1", "--seed", "1"],
                ["forecast", "--milestone", "m2", "--seed", "1"]]

        def ask():
            store_loan._ANSWERS.clear()
            return [store_loan.verb(self.root, argv) for argv in asks]

        with mock.patch.object(milestone_scope, "ScopeIndex", side_effect=milestone_scope.ScopeIndex) as scope, \
                mock.patch.object(forecast, "departures", side_effect=forecast.departures) as left, \
                mock.patch.object(forecast, "events_by_spec", side_effect=forecast.events_by_spec) as feed:
            first = ask()
            self.assertEqual([0] * 4, [code for code, _ in first], first)
            self.assertEqual(first, ask())
            self.assertEqual((1, 1, 1), (scope.call_count, left.call_count, feed.call_count))
            info, _ = self.backend.read_spec(1)
            self.backend.write_spec(info, info["text"].replace("title: S0", "title: S0\nmilestones: m1"))
            changed = ask()
            self.assertEqual(["1"], [str(r["id"]) for r in changed[0][1]["specs"]])
            self.assertEqual(2, scope.call_count)

    def test_a_page_reads_one_tip_and_the_next_page_the_new_one(self):
        other = git_mod.GitBackend(self.root)
        with store_loan.one_read(self.root):
            self.assertEqual(4, len(self.full()))
            other.create_spec("plans", SPEC.format(title="Late"))
            with mock.patch.object(git_mod, "TIP_MEMO_S", 0.0):
                self.assertEqual(4, len(self.full()))
        with store_loan.one_read(self.root):
            self.assertIn("Late", self.full())
        self.assertFalse(self.backend.hold_heads)

    def test_nothing_is_kept_for_a_write_or_the_cli(self):
        made = []
        for _ in range(2):
            self.backend.kept("x", "same", lambda: made.append(1))
        self.assertEqual(2, len(made))
        self.backend.keep_derived = True
        self.addCleanup(setattr, self.backend, "keep_derived", False)
        for key in ("same", "same", "other", None, None):
            self.backend.kept("x", key, lambda: made.append(1))
        self.assertEqual(6, len(made))

    def test_the_pending_writes_are_replayed_once_per_change(self):
        self.backend.create_spec("plans", SPEC.format(title="Pending"), push=False)
        with mock.patch.object(self.backend, "_replay", side_effect=self.backend._replay) as replay:
            for _ in range(3):
                self.backend._tip_memo = None
                self.assertEqual(5, len(self.backend.list_specs()))
            self.assertEqual(1, replay.call_count)
            info, _ = self.backend.read_spec(5)
            self.backend.write_spec(info, info["text"].replace("title: Pending", "title: Again"))
            self.assertIn("title: Again", self.backend.read_spec(5)[0]["text"])


class KeptReservations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="quenching-kept-")
        self.addCleanup(shutil.rmtree, tmp, True)
        remote, self.root = os.path.join(tmp, "remote.git"), os.path.join(tmp, "work")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        subprocess.run(["git", "-C", self.root, "remote", "add", "origin", remote], check=True)
        claims.invalidate()
        self.addCleanup(claims.invalidate)
        claims.keep(self.root)
        self.addCleanup(claims.release, self.root)

    def test_a_kept_root_never_fetches_on_a_read_and_refresh_swaps_the_snapshot(self):
        calls, real = [], claims.Store._git

        def spy(store, *argv):
            calls.append(argv[0])
            return real(store, *argv)

        with mock.patch.object(claims.Store, "_git", spy):
            claims.snapshot(self.root)
            with mock.patch.object(claims, "SNAPSHOT_TTL", 0.0):
                claims.snapshot(self.root)
            self.assertNotIn("fetch", calls)
            claims.refresh(self.root)
            self.assertIn("fetch", calls)
            claims.invalidate()
            calls.clear()
            claims.snapshot(self.root)
            self.assertIn("fetch", calls)


if __name__ == "__main__":
    unittest.main()
