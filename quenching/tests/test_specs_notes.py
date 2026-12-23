"""Notes between agents and managers (spec 2792): the model, the store's line-by-line union at
every point of the sync, and the three verbs. Temporary bare remotes only."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import contract, notes as model
from quenching.specs.activity import now_utc, stamp
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli

PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po"]},
          {"id": "bruno", "name": "Bruno", "roles": ["dev"]}]
MILESTONES = [{"id": "m1", "name": "One"}]


class Store(GitStoreFixture):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana", "QUENCHING_AGENT": "0"})
        env.start()
        self.addCleanup(env.stop)
        ttl = mock.patch.object(git_mod, "FETCH_TTL_S", 0)
        ttl.start()
        self.addCleanup(ttl.stop)
        self.a = self.repo("a", PEOPLE)
        backend = GitBackend(self.a)
        backend.create_spec("plans", canonical._case_doc("One"))
        backend.create_spec("plans", canonical._case_doc("Two"))
        backend.push()
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()

    def repo(self, name, people):
        path = self.clone(name)
        self.configure(path, people)
        return path

    def configure(self, path, people):
        os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
        with open(os.path.join(path, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git",
                       "specs": {"people": people, "milestones": MILESTONES}}, handle)
        git_mod._STORES.clear()

    def run_cli(self, path, *argv, actor=None, agent=False):
        env = {"QUENCHING_AGENT": "1" if agent else "0"}
        if actor:
            env["QUENCHING_ACTOR"] = actor
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            # A verb is its own process: no store, and no tip memo, outlives it.
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
            code = cli.main(["--root", path, *argv])
        try:
            return code, json.loads(out.getvalue())
        except ValueError:
            return code, out.getvalue() + err.getvalue()

    def note(self, path, target, text, subject="risk", *extra, **kw):
        code, got = self.run_cli(path, "note", target, "--subject", subject, *extra, "--json",
                                 "--", text, **kw)
        self.assertEqual(0, code, got)
        return got["note"]

    def texts(self, path, *flags, **kw):
        code, got = self.run_cli(path, "notes", *flags, "--json", **kw)
        self.assertEqual(0, code, got)
        return [n["text"] for n in got["notes"]]

    def push(self, path):
        GitBackend(path).push()

    def remote_texts(self):
        names = _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").split()
        files = [self.remote_file(n) for n in names if n.startswith("specs/artifacts/_notes/")]
        return sorted(n["text"] for n in model.parse_notes(files))

    def same_writer(self):
        """Two clones sharing one writer token, so they append to the SAME file."""
        patch = mock.patch.object(GitBackend, "_writer", lambda self: "0" * 12)
        patch.start()
        self.addCleanup(patch.stop)


class Reading(Store):
    def test_a_note_sent_late_is_still_unread(self):
        b = self.repo("b", PEOPLE)
        friday = self.note(self.a, "1", "written friday")
        sunday = self.note(b, "2", "seen sunday")
        self.push(b)
        self.assertEqual(0, self.run_cli(b, "note-read", sunday["id"], "--json")[0])
        self.push(self.a)
        self.assertEqual([friday["text"]], self.texts(b, "--unread"))

    def test_read_by_one_person_stays_new_for_the_other(self):
        note = self.note(self.a, "1", "hello")
        code, got = self.run_cli(self.a, "note-read", note["id"], "--json")
        self.assertEqual((0, [note["id"]], []), (code, got["marked"], got["already"]))
        self.assertEqual([], self.texts(self.a, "--unread"))
        self.assertEqual(["hello"], self.texts(self.a, "--unread", actor="bruno"))
        again = self.run_cli(self.a, "note-read", note["id"], "--json")[1]
        self.assertEqual(([], [note["id"]]), (again["marked"], again["already"]))

    def test_reading_never_marks(self):
        self.note(self.a, "1", "hello")
        self.texts(self.a, agent=True)
        self.assertEqual(["hello"], self.texts(self.a, "--unread"))

    def test_an_unknown_person_reads_and_cannot_mark(self):
        note = self.note(self.a, "1", "hello")
        self.assertEqual(["hello"], self.texts(self.a, "--unread", actor="zed"))
        code, got = self.run_cli(self.a, "note-read", note["id"], "--json", actor="zed")
        self.assertEqual((2, "sp-note-no-reader"), (code, got["code"]))

    def test_without_people_the_store_has_one_reader(self):
        self.configure(self.a, [])
        note = self.note(self.a, "1", "hello")
        self.assertIsNone(note["author"])
        got = self.run_cli(self.a, "note-read", note["id"], "--json")[1]
        self.assertEqual({"id": "store", "single": True}, got["reader"])
        self.assertEqual([], self.texts(self.a, "--unread"))

    def test_an_unknown_id_marks_nothing(self):
        note = self.note(self.a, "1", "hello")
        code, got = self.run_cli(self.a, "note-read", note["id"], "nope", "--json")
        self.assertEqual((2, "sp-note-unknown"), (code, got["code"]))
        self.assertEqual(["hello"], self.texts(self.a, "--unread"))

    def test_filters(self):
        self.note(self.a, "1", "about one", "effort")
        self.note(self.a, "m1", "about the milestone", "milestone", actor="bruno")
        self.assertEqual(["about one"], self.texts(self.a, "--spec", "1"))
        self.assertEqual(["about the milestone"], self.texts(self.a, "--milestone", "m1"))
        self.assertEqual(["about one"], self.texts(self.a, "--subject", "effort"))
        self.assertEqual(["about the milestone"], self.texts(self.a, "--author", "bruno"))
        self.assertEqual([], self.texts(self.a, "--since", "2999-01-01"))
        self.assertEqual(2, len(self.texts(self.a, "--since", "7d")))

    def test_the_payload_follows_the_contract(self):
        self.note(self.a, "1", "hello", "question", "--refs", "1,m1")
        got = self.run_cli(self.a, "notes", "--contract", "management/v1", "--json")[1]
        self.assertEqual([], contract.validate(got))
        self.assertEqual(["1", "m1"], got["notes"][0]["refs"])


class Writing(Store):
    def test_email_and_secret_are_refused_and_nothing_is_written(self):
        before = GitBackend(self.a)._pending()
        secret = "ghp_" + "a1B2c3D4" * 5
        for extra, text, code_ in (
                ((), "write to someone@example.test", "sp-email-in-text"),
                (("--refs", "x@example.test"), "fine", "sp-email-in-text"),
                ((), f"the token is {secret}", "sp-leak")):
            code, got = self.run_cli(self.a, "note", "1", "--subject", "risk", *extra, "--json",
                                     "--", text)
            self.assertEqual((2, code_), (code, got["code"]), got)
        self.assertEqual(before, GitBackend(self.a)._pending())
        self.assertEqual([], self.texts(self.a))

    def test_the_text_is_short(self):
        code, got = self.run_cli(self.a, "note", "1", "--subject", "risk", "--json", "--",
                                 "x" * (model.MAX_TEXT + 1))
        self.assertEqual((2, "sp-note-invalid"), (code, got["code"]))

    def test_targets_and_replies(self):
        for target in ("99", "nothing", "milestone:nope"):
            code, got = self.run_cli(self.a, "note", target, "--subject", "risk", "--json", "--",
                                     "x")
            self.assertEqual(2, code, got)
        first = self.note(self.a, "spec:1", "asked", "question")
        for target, reply in (("2", first["id"]), ("1", "nope")):
            code, got = self.run_cli(self.a, "note", target, "--subject", "risk", "--reply",
                                     reply, "--json", "--", "x")
            self.assertEqual(2, code, got)

    def test_the_subjects_the_parser_takes_are_the_model_s(self):
        self.assertEqual(model.SUBJECTS, cli.NOTE_SUBJECTS)


class Mcp(Store):
    def test_the_three_verbs_answer_over_mcp(self):
        from quenching.mcp import cli as mcp_cli, server
        surface = mcp_cli.surface()

        def call(tool, verb, **args):
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
            payload, failed = surface.call_tool(tool, {"verb": verb, "root": self.a, **args},
                                                self.a, server.Session())
            self.assertFalse(failed, payload)
            return payload

        note = call("specs_write", "note", target=1, subject="risk", text="from a tool")["note"]
        self.assertEqual([note["id"]], [n["id"] for n in
                                        call("specs_read", "notes", unread=True)["notes"]])
        self.assertEqual([note["id"]], call("specs_write", "note_read",
                                            ids=[note["id"]])["marked"])


class Status(Store):
    def test_open_questions_and_answers(self):
        asked = self.note(self.a, "1", "which one?", "question", agent=True)
        self.note(self.a, "1", "the agent guesses", "question", "--reply", asked["id"],
                  agent=True)
        got = self.run_cli(self.a, "status", "1", "--json")[1]["notes"]
        self.assertIn(asked["id"], [n["id"] for n in got["open"]])
        self.note(self.a, "1", "the first", "decision", "--reply", asked["id"])
        got = self.run_cli(self.a, "status", "1", "--json")[1]["notes"]
        self.assertNotIn(asked["id"], [n["id"] for n in got["open"]])
        self.assertEqual(["the agent guesses", "the first"], [n["text"] for n in got["answers"]])
        self.assertIn("the first", self.run_cli(self.a, "status", "1")[1])
        self.assertNotIn("notes", self.run_cli(self.a, "status", "2", "--json")[1])

    def test_a_read_question_stays_open(self):
        asked = self.note(self.a, "1", "which one?", "question")
        self.run_cli(self.a, "note-read", asked["id"], "--json")
        self.assertEqual(["which one?"], self.texts(self.a, "--open"))


class Sync(Store):
    def test_two_clones_write_offline_and_sync_both_ways(self):
        for shared in (False, True):
            with self.subTest(shared_file=shared):
                if shared:
                    self.same_writer()
                self.push(self.a)
                b = self.repo(f"b{int(shared)}", PEOPLE)
                first = self.note(self.a, "1", f"from a {shared}")
                second = self.note(b, "1", f"from b {shared}")
                self.run_cli(self.a, "note-read", first["id"], "--json")
                self.run_cli(b, "note-read", second["id"], "--json")
                self.push(self.a)
                self.assertEqual(2, len(self.texts(b, "--spec", "1")) - (2 if shared else 0))
                self.push(b)
                both = {first["text"], second["text"]}
                self.assertLessEqual(both, set(self.remote_texts()))
                for path in (self.a, b):
                    self.assertLessEqual(both, set(self.texts(path)))
                    self.assertFalse(both & set(self.texts(path, "--unread")))

    def test_a_write_after_a_fetch_keeps_both_sides(self):
        self.same_writer()
        b = self.repo("b", PEOPLE)
        self.note(self.a, "1", "local")
        self.note(b, "1", "remote")
        self.push(b)
        GitBackend(self.a)._fetch()
        self.note(self.a, "1", "after the fetch")
        self.push(self.a)
        self.assertEqual(["after the fetch", "local", "remote"], self.remote_texts())

    def test_a_milestone_note_survives_a_write_during_the_sync(self):
        self.note(self.a, "m1", "sent", "milestone")
        real_push, done = GitBackend._push, []

        def push_then_write(this, lease, commit):
            result = real_push(this, lease, commit)
            if not done:
                done.append(True)
                self.note(self.a, "m1", "late", "milestone")
            return result
        with mock.patch.object(GitBackend, "_push", push_then_write):
            self.push(self.a)
        self.assertEqual(["sent"], self.remote_texts())
        self.push(self.a)
        self.assertEqual(["late", "sent"], self.remote_texts())

    def test_a_late_write_on_an_older_tip_keeps_the_remote_lines(self):
        self.same_writer()
        b = self.repo("b", PEOPLE)
        self.note(self.a, "1", "sent")
        old_tip = GitBackend(self.a)._local_tip()
        self.note(b, "1", "remote")
        self.push(b)
        backend = GitBackend(self.a)
        real_push, done = GitBackend._push, []

        def push_then_write(this, lease, commit):
            result = real_push(this, lease, commit)
            if result[0] == 0 and this is backend and not done:
                done.append(True)
                late = GitBackend(self.a)
                with mock.patch.object(late, "_local_tip", return_value=old_tip):
                    at = stamp(now_utc())                   # the day file of the others
                    late.append_log("notes", at, lambda w: [
                        {"id": "late", "at": at, "subject": "risk",
                         "target": {"kind": "spec", "id": 1}, "text": "late"}])
            return result
        with mock.patch.object(GitBackend, "_push", push_then_write):
            backend.push()
        # The pending commit the sync left holds every line, before anything replays it again.
        view = GitBackend(self.a)
        blobs = view._snapshot(view._pending()).blobs
        held = [view._texts([blob])[blob] for path, blob in blobs.items() if "/_notes/" in path]
        self.assertEqual(["late", "remote", "sent"],
                         sorted(n["text"] for n in model.parse_notes(held)))
        self.push(self.a)
        self.assertEqual(["late", "remote", "sent"], self.remote_texts())

    def test_a_clone_that_knows_no_notes_keeps_them(self):
        """An older `cq` sees `_notes` as one more standalone artifact: it must carry the
        remote's files through its own push, with a pending write of its own."""
        b = self.repo("b", PEOPLE)
        older = self.repo("older", PEOPLE)
        self.note(b, "m1", "kept", "milestone")
        self.push(b)
        with mock.patch.object(git_mod, "_is_log", lambda path: False):
            old = GitBackend(older)
            info, _ = old.read_spec(1)
            old.write_spec(info, info["text"] + "\nold write\n")
            old.push()
        self.assertEqual(["kept"], self.remote_texts())

    def test_a_note_is_not_an_artifact_that_replaces_the_remote_file(self):
        self.same_writer()
        b = self.repo("b", PEOPLE)
        self.note(self.a, "1", "a1")
        self.note(b, "1", "b1")
        self.push(b)
        self.push(self.a)
        self.note(b, "1", "b2")
        self.push(b)
        self.assertEqual(["a1", "b1", "b2"], self.remote_texts())


def _row(text: str):
    return lambda writer: [{"id": f"{text}-{writer}", "at": "2026-01-02T00:00:00Z",
                            "subject": "risk", "target": {"kind": "milestone", "id": "m1"},
                            "text": text}]


class Union(GitStoreFixture):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(git_mod, "FETCH_TTL_S", 0),
                      mock.patch.object(GitBackend, "_writer", lambda self: "0" * 12)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_two_clones_sharing_a_file_keep_both_lines(self):
        a, b = self.clone("a"), self.clone("b")
        GitBackend(a).append_log("notes", "2026-01-02T00:00:00Z", _row("a"))
        GitBackend(b).append_log("notes", "2026-01-02T00:00:00Z", _row("b"))
        GitBackend(a).push()
        GitBackend(b).push()
        held = model.parse_notes(GitBackend(self.clone("c")).read_log("notes"))
        self.assertEqual(["a", "b"], sorted(n["text"] for n in held))


if __name__ == "__main__":
    unittest.main()
