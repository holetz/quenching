"""`cq specs push`, the pending line of `cq specs status` and the code-side sync points, over
a temporary bare remote: nothing here reaches a network or the repository under test."""

import argparse
import contextlib
import io
import json
import os
import pathlib
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_cards import FakeCard
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.git import push as git_push
from quenching.git import pull
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import push as push_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands.output import Emitter


class PushVerb(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".claude"))
        with open(os.path.join(self.path, ".claude", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)
        self.backend = GitBackend(self.path)
        for title in ("One", "Two"):
            self.backend.create_spec("plans", canonical._case_doc(title))
        self.store = mock.patch.object(push_mod, "open_git_backend",
                                       return_value=(self.backend, {}))
        self.store.start()
        self.addCleanup(self.store.stop)

    def write(self, spec_id: int, line: str) -> None:
        info, _ = self.backend.read_spec(spec_id)
        self.backend.write_spec(info, info["text"] + f"\n{line}\n")

    def run_push(self, drop=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = push_mod.cmd_push(argparse.Namespace(json=True, drop=drop), self.path,
                                     Emitter())
        return code, json.loads(buf.getvalue())

    def test_push_sends_every_pending_spec_in_one_parentless_commit(self):
        self.write(1, "one")
        self.write(2, "two")
        before = self.remote_tip()
        code, got = self.run_push()
        self.assertEqual(0, code, got)
        self.assertEqual(([1, 2], "collapsed"), (got["sent"], got["history"]))
        self.assertNotEqual(before, self.remote_tip())
        self.assertEqual(["[skip ci] specs: write 1; write 2"], self.remote_log())
        self.assertIsNone(self.backend._pending())

    def test_drop_discards_the_named_spec_and_sends_the_rest(self):
        self.write(1, "kept")
        self.write(2, "dropped")
        code, got = self.run_push(drop=[2])
        self.assertEqual(0, code, got)
        self.assertEqual(([1], [2]), (got["sent"], got["dropped"]))
        self.assertTrue(self.remote_file("specs/1.md").endswith("kept\n"))
        self.assertNotIn("dropped", self.remote_file("specs/2.md"))
        self.assertIsNone(self.backend._pending())

    def test_nothing_pending_on_a_single_commit_branch_pushes_nothing(self):
        before = self.remote_tip()
        code, got = self.run_push()
        self.assertEqual(0, code, got)
        self.assertIsNone(got["commit"])
        self.assertEqual(before, self.remote_tip())

    def test_a_conflict_refuses_and_keeps_the_pending_ref(self):
        self.write(1, "local")
        other = GitBackend(self.clone("b"))
        info, _ = other.read_spec(1)
        other.write_spec(info, info["text"] + "\nremote\n")
        other.push()
        pending = self.unsent(self.backend)
        with mock.patch("quenching.specs.backends.git.FETCH_TTL_S", 0):
            from quenching.specs.backends.base import BackendRefusal
            with self.assertRaises(BackendRefusal) as caught:
                self.run_push()
        self.assertEqual("sp-git-stale-write", caught.exception.err["code"])
        self.assertEqual(pending, self.unsent(self.backend))

    def test_a_repository_that_names_another_store_refuses(self):
        plain = pathlib.Path(self.clone("plain"))
        (plain / ".agents").mkdir()
        for named, code in (("github", "sp-store-tracker-retired"), ("files", "sp-backend-removed"),
                            ("nowhere", "sp-config-unknown-backend")):
            (plain / ".agents" / "quenching.json").write_text(json.dumps({"backend": named}), encoding="utf-8")
            with self.subTest(named), contextlib.redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(2, push_mod.cmd_push(argparse.Namespace(json=True, drop=None),
                                                      str(plain), Emitter()))
                self.assertEqual(code, json.loads(buf.getvalue())["code"])
                self.assertEqual((False, code), tuple(push_mod.sync_store(str(plain)).get(k) for k in ("ok", "code")))

    def test_status_reports_the_pending_specs_and_since_when(self):
        self.write(2, "pending")
        buf = io.StringIO()
        with mock.patch.object(read_mod, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            read_mod.cmd_status(argparse.Namespace(json=True, spec="1", epic=None,
                                                   no_fetch=False), self.path, Emitter())
        pending = json.loads(buf.getvalue())["pending"]
        self.assertEqual([2], pending["specs"])
        self.assertRegex(pending["since"], r"^\d{4}-\d{2}-\d{2}T")
        self.run_push()
        buf = io.StringIO()
        with mock.patch.object(read_mod, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            read_mod.cmd_status(argparse.Namespace(json=True, spec="1", epic=None,
                                                   no_fetch=False), self.path, Emitter())
        self.assertIsNone(json.loads(buf.getvalue())["pending"])

    def test_the_code_side_sync_sends_what_is_pending_and_nothing_else(self):
        self.assertEqual("nothing pending", push_mod.sync_store(self.path)["skipped"])
        self.write(1, "synced")
        got = push_mod.sync_store(self.path)
        self.assertEqual(([1], "collapsed"), (got["sent"], got["history"]))
        self.assertTrue(self.remote_file("specs/1.md").endswith("synced\n"))

    def _failing_card(self) -> FakeCard:
        """Spec 1's title changes locally while its tracker refuses every update."""
        fake = FakeCard()
        fake.fail_updates = True
        self.backend._card_client = fake
        info, _ = self.backend.read_spec(1)
        self.backend.write_spec(info, info["text"].replace("title: One", "title: Renamed"))
        return fake

    def test_a_card_failure_after_the_code_side_sync_is_a_warning_not_a_failed_sync(self):
        fake = self._failing_card()
        got = push_mod.sync_store(self.path)
        self.assertTrue(got["ok"], got)
        self.assertEqual([1], got["sent"])
        self.assertEqual([1], [f["id"] for f in got["cardFailures"]])
        self.assertEqual(["update"], fake.verbs())
        note = git_push._specs_note(got)
        self.assertIn("spec store synced (1 spec(s) sent)", note)
        self.assertIn("warning: spec 1 is written, but its card could not be updated", note)
        self.assertNotIn("not synced", note)

    def test_the_push_verb_reports_a_card_failure_beside_the_push(self):
        self._failing_card()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = push_mod.cmd_push(argparse.Namespace(json=False, drop=None), self.path,
                                     Emitter())
        self.assertEqual(0, code, buf.getvalue())
        self.assertIn("pushed 1 spec(s)", buf.getvalue())
        self.assertIn("warning: spec 1 is written, but its card could not be updated",
                      buf.getvalue())
        self.assertIsNone(self.backend._pending())

    def test_a_sync_point_under_no_fetch_still_reaches_the_remote(self):
        other = GitBackend(self.clone("b"))
        info, _ = other.read_spec(2)
        other.write_spec(info, info["text"] + "\nfrom b\n")
        other.push()
        with mock.patch.dict(os.environ, {git_mod.NO_FETCH_ENV: "1"}), \
                mock.patch.object(git_mod, "FETCH_TTL_S", 0):
            self.write(1, "offline read, online sync")
            got = push_mod.sync_store(self.path)
        self.assertTrue(got["ok"], got)
        self.assertEqual(([1], 2), (got["sent"], got["attempts"]))   # stale lease, then fetch
        self.assertTrue(self.remote_file("specs/1.md").endswith("offline read, online sync\n"))
        self.assertTrue(self.remote_file("specs/2.md").endswith("from b\n"))
        self.assertIsNone(self.backend._pending())

    def test_a_pr_create_syncs_the_store_after_opening_the_pr(self):
        self.write(2, "with the pr")
        _sh(self.path, "checkout", "--quiet", "-b", "plan/2-x")
        _sh(self.path, "-c", "user.name=f", "-c", "user.email=f@example.test", "commit",
            "--quiet", "--allow-empty", "-m", "work")
        _sh(self.path, "push", "--quiet", "origin", "plan/2-x")

        def gh(*argv, stdin=None):
            return 0, "https://github.com/o/r/pull/7\n", ""
        with mock.patch("os.getcwd", return_value=self.path), \
                mock.patch.object(pull, "_provider", return_value="github"), \
                mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_branch_ok", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(SimpleNamespace(
                action="create", base="main", head="plan/2-x", title="t", body="b", spec=None,
                json=True, work_item=None, transition_work_items=False,
                delete_source_branch=False))
        payload = json.loads(out.getvalue())
        self.assertEqual(0, code, payload)
        self.assertEqual((7, [2]), (payload["number"], payload["specs"]["sent"]))
        self.assertTrue(self.remote_file("specs/2.md").endswith("with the pr\n"))
        self.assertIsNone(self.backend._pending())

    def test_a_code_push_syncs_the_store_after_the_branch(self):
        self.write(2, "with the code")
        _sh(self.path, "checkout", "--quiet", "-b", "plan/2-x")
        _sh(self.path, "-c", "user.name=f", "-c", "user.email=f@example.test", "commit",
            "--quiet", "--allow-empty", "-m", "work")
        with mock.patch("os.getcwd", return_value=self.path), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = git_push.cmd_push(SimpleNamespace(branch="plan/2-x", remote="origin",
                                                     json=True))
        payload = json.loads(out.getvalue())
        self.assertEqual(0, code, payload)
        self.assertEqual([2], payload["specs"]["sent"])
        self.assertTrue(self.remote_file("specs/2.md").endswith("with the code\n"))

    def _code_push(self, branch):
        with mock.patch("os.getcwd", return_value=self.path), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = git_push.cmd_push(SimpleNamespace(branch=branch, remote="origin", json=True))
        return code, json.loads(out.getvalue())

    def _remote_ref(self, ref):
        return _sh(self.path, "ls-remote", "origin", ref).split()[:1]

    def test_a_code_push_of_another_branch_publishes_that_branch_not_head(self):
        self.write(2, "pushed from elsewhere")
        _sh(self.path, "checkout", "--quiet", "-b", "plan/2-x")
        _sh(self.path, "-c", "user.name=f", "-c", "user.email=f@example.test", "commit",
            "--quiet", "--allow-empty", "-m", "work")
        wanted = _sh(self.path, "rev-parse", "HEAD").strip()
        _sh(self.path, "checkout", "--quiet", "-b", "plan/other")
        _sh(self.path, "-c", "user.name=f", "-c", "user.email=f@example.test", "commit",
            "--quiet", "--allow-empty", "-m", "head work")
        head = _sh(self.path, "rev-parse", "HEAD").strip()
        self.assertNotEqual(wanted, head)
        code, payload = self._code_push("plan/2-x")
        self.assertEqual(0, code, payload)
        self.assertEqual([wanted], self._remote_ref("refs/heads/plan/2-x"))
        self.assertEqual([], self._remote_ref("refs/heads/plan/other"))
        self.assertEqual([2], payload["specs"]["sent"])   # the store still syncs
        self.assertTrue(self.remote_file("specs/2.md").endswith("pushed from elsewhere\n"))

    def test_a_code_push_of_a_branch_absent_locally_is_refused_and_publishes_nothing(self):
        self.write(2, "must stay pending")
        code, payload = self._code_push("plan/ghost")
        self.assertEqual(2, code, payload)
        self.assertEqual("git-push-ref-invalid", payload["code"])
        self.assertEqual([], self._remote_ref("refs/heads/plan/ghost"))
        self.assertIsNotNone(self.backend._pending())   # the store was not synced either

    def test_a_merge_syncs_after_its_stamp(self):
        def gh(*argv):
            if argv[-1] == "state,url":
                return 0, json.dumps({"state": "MERGED",
                                      "url": "https://github.com/o/r/pull/7"}), ""
            return 0, json.dumps({"number": 7, "headRefName": "plan/1-x"}), ""
        order = []
        real_sync = push_mod.sync_store

        def sync(root):
            order.append("sync")
            return real_sync(self.path)
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_provider", return_value="github"), \
                mock.patch.object(pull, "open_backend", return_value=(self.backend, {})), \
                mock.patch("quenching.specs.commands.fields.open_backend",
                           return_value=(self.backend, {})), \
                mock.patch.object(pull, "sync_store", side_effect=sync), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(SimpleNamespace(action="merge", url="https://github.com/o/r/pull/7",
                                               wait=0, json=True, spec="1"))
        payload = json.loads(out.getvalue())
        self.assertEqual(0, code, payload)
        self.assertEqual(["sync"], order)
        self.assertEqual([1], payload["specs"]["sent"])
        self.assertIn("merge:", self.remote_file("specs/1.md"))
        self.assertIsNone(self.backend._pending())


class ArtifactOnlyPending(PushVerb):
    """A handoff with no spec of its own is the one pending write that names no spec, and it
    must survive the three surfaces that decide whether anything is waiting."""

    def test_push_sends_a_standalone_artifact(self):
        self.backend.write_artifact(None, "handoff-2026-11-01-x.md", "the handoff\n")
        before = self.remote_tip()
        code, got = self.run_push()
        self.assertEqual(0, code, got)
        self.assertEqual(([], 1), (got["sent"], got["artifacts"]))
        self.assertNotEqual(before, self.remote_tip())
        self.assertEqual("the handoff\n",
                         self.remote_file("specs/artifacts/_handoffs/handoff-2026-11-01-x.md"))
        self.assertIsNone(self.backend._pending())

    def test_the_human_line_counts_the_artifact(self):
        self.backend.write_artifact(None, "h.md", "text\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = push_mod.cmd_push(argparse.Namespace(json=False, drop=None), self.path,
                                     Emitter())
        self.assertEqual(0, code, buf.getvalue())
        self.assertIn("pushed 0 spec(s) and 1 artifact(s)", buf.getvalue())

    def test_nothing_pending_says_the_writes_are_on_the_remote(self):
        self.run_push()
        code, got = self.run_push()
        self.assertEqual((0, True, 0), (code, got["onRemote"], got["artifacts"]), got)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            push_mod.cmd_push(argparse.Namespace(json=False, drop=None), self.path, Emitter())
        self.assertIn("every write is already on the remote", buf.getvalue())

    def _push_while_writing(self, step):
        """`cq specs push` while another session writes spec 1 during `GitBackend.<step>`."""
        real, late = getattr(GitBackend, step), []

        def writing(this, *args, **kwargs):
            out = real(this, *args, **kwargs)
            if this is self.backend and not late:
                late.append(True)
                other = GitBackend(self.path)
                info, _ = other.read_spec(1)
                other.write_spec(info, info["text"] + "\nin flight\n")
            return out

        with mock.patch.object(GitBackend, step, writing):
            code, got = self.run_push()
        self.assertEqual((0, [True]), (code, late), got)
        self.assertEqual([1], self.backend.pending_state()["specs"])
        return got

    def _refuse_the_rewrite(self):
        """A branch of more than one commit whose remote refuses to rewrite it."""
        _sh(self.remote, "config", "receive.denyNonFastForwards", "true")
        self.write(2, "history")
        self.assertEqual("appended", self.run_push()[1]["history"])

    def _human_push(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            push_mod.cmd_push(argparse.Namespace(json=False, drop=None), self.path, Emitter())
        return buf.getvalue()

    def test_a_refused_rewrite_with_nothing_pending_says_the_writes_are_on_the_remote(self):
        self._refuse_the_rewrite()
        code, got = self.run_push()
        self.assertEqual((0, True, True), (code, got["collapseRefused"], got["onRemote"]), got)
        self.assertIn("every write is already on the remote", self._human_push())

    def test_a_write_in_flight_during_a_refused_rewrite_is_not_claimed_as_sent(self):
        self._refuse_the_rewrite()
        got = self._push_while_writing("_push")
        self.assertTrue(got["collapseRefused"], got)
        self.assertNotIn("onRemote", got)

    def test_a_write_in_flight_on_a_one_commit_branch_is_not_claimed_as_sent(self):
        self.run_push()
        self.assertNotIn("onRemote", self._push_while_writing("_close"))

    def test_the_human_line_names_what_a_write_in_flight_left_pending(self):
        self._refuse_the_rewrite()
        left = {"specs": [1], "artifacts": ["h.md"]}
        refused = {"commit": None, "history": "unchanged", "collapseRefused": True}
        with mock.patch.object(self.backend, "pending_state", side_effect=[None, left]), \
                mock.patch.object(self.backend, "push", return_value=refused):
            said = self._human_push()
        self.assertNotIn("already on the remote", said)
        self.assertIn("still pending: spec 1, h.md; another `cq specs push` sends it", said)

    def test_an_unclosed_push_claims_nothing(self):
        unclosed = {"code": "sp-git-pending-unclosed", "message": "kept"}
        for extra in ({"collapseRefused": True}, {}):
            result = {"commit": None, "history": "unchanged", "unclosed": unclosed, **extra}
            with self.subTest(extra), mock.patch.object(self.backend, "push", return_value=result):
                self.assertNotIn("onRemote", self.run_push()[1])
                self.assertNotIn("already on the remote", self._human_push())

    def test_status_reports_the_artifact_beside_the_empty_spec_list(self):
        self.backend.write_artifact(1, "h.md", "attached\n")
        buf = io.StringIO()
        with mock.patch.object(read_mod, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            read_mod.cmd_status(argparse.Namespace(json=True, spec="1", epic=None,
                                                   no_fetch=False), self.path, Emitter())
        pending = json.loads(buf.getvalue())["pending"]
        self.assertEqual(([1], []), (pending["specs"], pending["artifacts"]))
        self.run_push()
        self.backend.write_artifact(None, "h.md", "standalone\n")
        buf = io.StringIO()
        with mock.patch.object(read_mod, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            read_mod.cmd_status(argparse.Namespace(json=True, spec="1", epic=None,
                                                   no_fetch=False), self.path, Emitter())
        pending = json.loads(buf.getvalue())["pending"]
        self.assertEqual(([], ["_handoffs/h.md"]), (pending["specs"], pending["artifacts"]))

    def test_the_code_side_sync_sends_an_artifact_only_pending(self):
        self.backend.write_artifact(None, "h.md", "text\n")
        got = push_mod.sync_store(self.path)
        self.assertTrue(got["ok"], got)
        self.assertEqual(([], 1), (got["sent"], got["artifacts"]))
        self.assertEqual("text\n", self.remote_file("specs/artifacts/_handoffs/h.md"))

    def test_both_answers_count_the_artifacts_with_one_pending_and_with_none(self):
        answers = (lambda: self.run_push()[1], lambda: push_mod.sync_store(self.path))
        for number, answer in enumerate(answers):
            self.backend.write_artifact(None, f"h{number}.md", "text\n")
            one = answer()["artifacts"]
            self.write(1, f"no artifact {number}")
            none = answer()["artifacts"]
            self.assertEqual([(int, 1), (int, 0)], [(type(n), n) for n in (one, none)])

    def test_the_human_status_says_what_is_waiting_without_naming_a_spec(self):
        self.backend.write_artifact(None, "h.md", "text\n")
        buf = io.StringIO()
        with mock.patch.object(read_mod, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            read_mod.cmd_status(argparse.Namespace(json=False, spec="1", epic=None,
                                                   no_fetch=False), self.path, Emitter())
        self.assertIn("pending: 0 spec(s) and 1 artifact(s)", buf.getvalue())

    def test_an_empty_pending_commit_is_still_nothing_pending(self):
        self.backend.write_artifact(None, "h.md", "text\n")
        self.backend.remove_artifact(None, "h.md")
        self.assertEqual("nothing pending", push_mod.sync_store(self.path)["skipped"])


if __name__ == "__main__":
    unittest.main()
