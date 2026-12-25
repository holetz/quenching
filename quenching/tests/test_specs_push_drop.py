"""`--drop` says what it deletes: the conflict refusal and the answer name every unsent write of
the spec, each with a command that still gives its text back after the drop. Two clones of a
local bare remote."""

import argparse
import contextlib
import io
import json
import shlex
import subprocess
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture
from quenching.specs import notes
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend, blocked_write_refusal
from quenching.specs.commands import push as push_mod
from quenching.specs.commands.output import Emitter


class DropSaysWhatItDeletes(GitStoreFixture):
    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        self.backend = GitBackend(self.path)
        self.backend.create_spec("plans", canonical._case_doc("One"))
        self.backend.write_artifact(1, "handoff.md", "sent\n")
        self.backend.write_artifact(1, "gone.md", "sent\n")
        self.backend.push()

        info, _ = self.backend.read_spec(1)
        self.backend.write_spec(info, info["text"] + "\nlocal document\n")
        self.backend.write_artifact(1, "handoff.md", "local handoff\n")
        self.backend.remove_artifact(1, "gone.md")
        self.backend.append_log("notes", "2026-01-02T03:04:05Z", lambda writer: [
            {"id": "n1", "at": "2026-01-02T03:04:05Z", "author": None, "agent": True,
             "subject": "risk", "target": {"kind": "spec", "id": 1}, "refs": [],
             "text": "local note", "replyTo": None}])

        other = GitBackend(self.clone("b"))
        info, _ = other.read_spec(1)
        other.write_spec(info, info["text"] + "\nremote document\n")
        other.push()
        fetch = mock.patch("quenching.specs.backends.git.FETCH_TTL_S", 0)
        fetch.start()
        self.addCleanup(fetch.stop)

    def run_push(self, drop, as_json=True):
        out = io.StringIO()
        with mock.patch.object(push_mod, "_git_store", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(out):
            code = push_mod.cmd_push(argparse.Namespace(json=as_json, drop=drop), self.path,
                                     Emitter())
        self.assertEqual(0, code, out.getvalue())
        return json.loads(out.getvalue()) if as_json else out.getvalue()

    def run_shown(self, command: str) -> str:
        return subprocess.run(shlex.split(command), cwd=self.path, check=True,
                              capture_output=True, text=True).stdout

    def assert_recovers(self, entries):
        texts = {e["path"]: self.run_shown(e["read"]) for e in entries if e["read"]}
        self.assertEqual("local handoff\n", texts["specs/artifacts/1/handoff.md"])
        self.assertIn("local document", texts["specs/1.md"])
        self.assertIn("local note", next(t for p, t in texts.items() if "/_notes/" in p))
        self.assertEqual(3, len(texts))

    def refusal(self) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            self.backend.push()
        return caught.exception.err

    def test_the_refusal_lists_every_write_drop_deletes(self):
        err = self.refusal()
        entries = err["conflicts"][0]["discards"]
        self.assertEqual(["specs/1.md", "specs/artifacts/1/gone.md",
                          "specs/artifacts/1/handoff.md"], [e["path"] for e in entries[:3]])
        self.assertEqual([["n1"]], [e["notes"] for e in entries[3:]])
        for entry in entries:
            self.assertIn(entry["path"], err["message"])
            if entry["read"]:
                self.assertIn(f"`{entry['read']}`", err["message"])
        self.assertIsNone(entries[1]["blob"])
        self.assert_recovers(entries)

    def test_a_blocked_write_lists_them_too(self):
        err = blocked_write_refusal([2], self.refusal()["conflicts"]).err
        self.assertIn("specs/artifacts/1/handoff.md", err["message"])

    def test_the_commands_still_work_after_the_drop_and_the_answer_repeats_them(self):
        shown = self.refusal()["conflicts"][0]["discards"]
        got = self.run_push([1])
        self.assertEqual([{"spec": 1, **e} for e in shown], got["discarded"])
        self.assertEqual("sent\n", self.backend.read_artifact(1, "handoff.md"))
        self.assert_recovers(shown)
        self.assert_recovers(got["discarded"])
        self.assertEqual([], notes.parse_notes(self.backend.read_log("notes")))

    def test_the_human_answer_lists_them(self):
        said = self.run_push([1], as_json=False)
        self.assertIn("discarded", said)
        self.assertIn("specs/artifacts/1/handoff.md", said)
        self.assertIn("(notes n1)", said)
        self.assertIn("git cat-file -p ", said)


if __name__ == "__main__":
    unittest.main()
