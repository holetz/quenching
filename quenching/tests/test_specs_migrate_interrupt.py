"""A tracker move that stops part-way still says what it created, counts only that and prints no
backend change (spec 2939): SIGINT and SIGTERM before, during and after the creations, and a
failure on the creation, the body, the dependency link and the read-back."""

import argparse
import contextlib
import io
import json
import os
import signal
import unittest
from unittest import mock

import _paths  # noqa: F401
from test_specs_migrate_azure import front
from test_specs_migrate_github import GitHubDouble
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.github import GitHubBackend
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter

DOWN = {"code": "sp-gh-api-error", "exit": 2, "message": "HTTP 502"}


class Stopping(GitHubDouble):
    """Runs `act` at the `at`-th call of `method`, before the call or (`after`) once it worked."""

    def __init__(self, method=None, at=1, act=None, after=False, finish=False):
        super().__init__()
        self.method, self.at, self.act, self.after = method, at, act, after
        self.finish, self.calls = finish, 0

    def _run(self, method, call):
        if method != self.method:
            return call()
        self.calls += 1
        if self.calls != self.at:
            return call()
        if not self.after:
            self.act()
        out = call()
        if self.after:
            if self.finish:                 # what a real backend keeps once the item exists
                self.created_item = int(out.rsplit("/", 1)[1])
            self.act()
        return out

    def list_specs(self, *args, **kwargs):
        return self._run("list_specs", lambda: super(Stopping, self).list_specs(*args, **kwargs))

    def create_spec(self, phase, text):
        return self._run("create_spec", lambda: super(Stopping, self).create_spec(phase, text))

    def write_spec(self, info, text):
        return self._run("write_spec", lambda: super(Stopping, self).write_spec(info, text))

    def read_spec(self, spec_id):
        return self._run("read_spec", lambda: super(Stopping, self).read_spec(spec_id))


def refuse():
    raise BackendRefusal(dict(DOWN))


def send(number):
    return lambda: os.kill(os.getpid(), number)


class Stopped(unittest.TestCase):
    def run_migrate(self, target, as_json=True):
        args = argparse.Namespace(json=as_json, to="github", write=True, thin_open_cards=False,
                                  accept_loss=False)
        out, err = io.StringIO(), io.StringIO()
        held = [signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM)]
        with mock.patch.object(migrate_mod, "load_config", lambda _r: {"backend": "git"}), \
                mock.patch.object(migrate_mod, "open_git_backend", lambda _r: (front(), {})), \
                mock.patch.object(migrate_mod, "open_github_backend", lambda _r: (target, {})), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = migrate_mod.cmd_migrate(args, ".", Emitter())
        self.assertEqual(held, [signal.getsignal(n) for n in (signal.SIGINT, signal.SIGTERM)])
        self.err = err.getvalue()
        return code, json.loads(out.getvalue()) if as_json else out.getvalue()

    def assert_partial(self, payload, made):
        self.assertFalse(payload["ok"])
        self.assertEqual(made, payload["created"])
        self.assertEqual(made, len(payload["idMap"]))
        self.assertNotIn("set", payload["configChange"])
        for old, new in payload["idMap"].items():
            self.assertIn(f"created: {old} -> {new}\n", self.err)

    def test_a_whole_move_prints_each_pair_and_the_change(self):
        code, payload = self.run_migrate(GitHubDouble())
        self.assertEqual((0, 4), (code, payload["created"]), payload)
        self.assertEqual({"backend": "github"}, payload["configChange"]["set"])
        self.assertEqual(4, self.err.count("created: "))

    def test_a_stop_before_the_first_creation_says_nothing_was_created(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            target = Stopping("list_specs", act=send(number))
            code, payload = self.run_migrate(target)
            self.assertEqual((1, "sp-migrate-interrupted", 0),
                             (code, payload["code"], target.created), payload)
            self.assertIn(number.name, payload["message"])

    def test_a_stop_in_the_middle_keeps_the_pairs_and_names_the_one_in_flight(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            code, payload = self.run_migrate(Stopping("create_spec", 3, send(number)))
            self.assert_partial(payload, 2)
            self.assertEqual((1, "sp-migrate-interrupted", 30),
                             (code, payload["failed"]["code"], payload["uncertain"]["spec"]))

    def test_a_stop_once_the_item_exists_lists_it(self):
        target = Stopping("create_spec", 3, send(signal.SIGINT), after=True, finish=True)
        _, payload = self.run_migrate(target)
        self.assert_partial(payload, 3)
        self.assertNotIn("uncertain", payload)

    def test_a_stop_after_the_last_creation_keeps_every_pair(self):
        # The first read is the epic's rewrite, the second the first read-back.
        for at, number in ((1, signal.SIGINT), (3, signal.SIGTERM)):
            code, payload = self.run_migrate(Stopping("read_spec", at, send(number)))
            self.assert_partial(payload, 4)
            self.assertEqual((1, "sp-migrate-interrupted"), (code, payload["failed"]["code"]))

    def test_a_failed_creation_body_or_read_back_counts_what_exists(self):
        for method, at, made in (("create_spec", 3, 2), ("write_spec", 1, 4),
                                 ("read_spec", 3, 4)):
            code, payload = self.run_migrate(Stopping(method, at, refuse))
            self.assert_partial(payload, made)
            self.assertEqual((1, "sp-gh-api-error"), (code, payload["failed"]["code"]), method)

    def test_a_failed_dependency_link_keeps_the_created_item_in_the_table(self):
        target = Stopping("create_spec", 2, refuse, after=True, finish=True)
        _, payload = self.run_migrate(target)
        self.assert_partial(payload, 2)
        self.assertEqual(payload["idMap"]["10"], payload["failed"]["incomplete"])
        self.assertIn("run the migration again", payload["failed"]["message"])
        self.assertNotIn("`new`", payload["failed"]["message"])

    def test_the_text_answer_gives_the_incomplete_item_a_line(self):
        target = Stopping("create_spec", 2, refuse, after=True, finish=True)
        _, said = self.run_migrate(target, as_json=False)
        self.assertIn("\n  incomplete: spec 10 -> 701 exists in the destination", said)

    def test_the_text_answer_counts_and_prints_no_change(self):
        code, said = self.run_migrate(Stopping("create_spec", 3, refuse), as_json=False)
        self.assertEqual(1, code)
        self.assertIn("migrated 2 of 4 specs", said)
        self.assertIn("20 -> 700", said)
        self.assertNotIn("apply in", said)


class Backend(unittest.TestCase):
    def test_github_keeps_the_number_of_an_issue_it_could_not_finish(self):
        backend = GitHubBackend("owner/repo", os.getcwd(), types={}, open_issues=0)
        with mock.patch.object(backend, "_write_api", return_value={"number": 12}), \
                mock.patch.object(backend, "_finish_create",
                                  side_effect=BackendRefusal(dict(DOWN))):
            with self.assertRaises(BackendRefusal):
                backend.create_spec("plans", "---\ntitle: T\n---\n\n## Problem\n\np\n")
        self.assertEqual(12, backend.created_item)


if __name__ == "__main__":
    unittest.main()
