"""Notes between agents and managers (spec 2792): the model, the store's line-by-line union at
every point of the sync, and the three verbs. Temporary bare remotes only."""

import contextlib
import io
import json
import pathlib
import os
import subprocess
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
        friday = self.note(self.a, "1", "written friday", actor="bruno")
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
        self.note(self.a, "1", "hello", actor="bruno")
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
        note = self.note(self.a, "1", "hello", actor="bruno")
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


class EffortNote(unittest.TestCase):
    def test_the_text_names_the_method_and_never_calls_the_range_similar(self):
        text = (pathlib.Path(__file__).resolve().parents[1]
                / "references/specs-develop/notes.md").read_text(encoding="utf-8")
        self.assertNotIn("similar", text)
        for needle in ("`method`", "`warnings`", "`samples`"):
            self.assertIn(needle, text)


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

    def test_a_note_off_role_under_warn_says_so_like_the_other_writes(self):
        self.configure(self.a, PEOPLE)
        with open(os.path.join(self.a, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git", "specs": {"people": PEOPLE, "rolePolicy":
                      {"mode": "warn", "actions": {"capture": ["po"]}}}}, handle)
        code, got = self.run_cli(self.a, "note", "1", "--subject", "risk", "--json", "--",
                                 "watch it", actor="bruno")
        self.assertEqual(0, code, got)
        self.assertEqual(("capture", "watch it"), (got["roles"]["action"], got["note"]["text"]))
        code, said = self.run_cli(self.a, "note", "1", "--subject", "risk", "--", "again",
                                  actor="bruno")
        self.assertIn("capture", said)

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

    def forget(self, path):
        self.configure(path, PEOPLE)
        config = os.path.join(path, ".agents", "quenching.json")
        with open(config) as handle:
            held = json.load(handle)
        held["specs"]["milestones"] = []
        with open(config, "w") as handle:
            json.dump(held, handle)
        git_mod._STORES.clear()

    def test_a_reply_inherits_a_target_that_no_longer_exists(self):
        asked = self.note(self.a, "milestone:m1", "when?", "question")
        self.forget(self.a)
        for target in ("m1", "milestone:m1"):
            answer = self.note(self.a, target, "friday", "decision", "--reply", asked["id"],
                               actor="bruno")
            self.assertEqual({"kind": "milestone", "id": "m1"}, answer["target"])
        self.assertNotIn("when?", self.texts(self.a, "--open"))

    def test_an_agents_reply_to_an_orphan_does_not_close_it(self):
        asked = self.note(self.a, "milestone:m1", "when?", "question")
        self.forget(self.a)
        self.note(self.a, "m1", "soon", "risk", "--reply", asked["id"], agent=True)
        self.assertIn("when?", self.texts(self.a, "--open"))

    def test_a_missing_target_still_refuses_a_new_note_and_a_wrong_reply(self):
        asked = self.note(self.a, "milestone:m1", "when?", "question")
        self.forget(self.a)
        for extra in ((), ("--reply", "nope"), ):
            code, got = self.run_cli(self.a, "note", "milestone:m1", "--subject", "risk", *extra,
                                     "--json", "--", "x")
            self.assertEqual(2, code, got)
        for target in ("project:m1", "milestone:m2", "2"):
            code, got = self.run_cli(self.a, "note", target, "--subject", "risk", "--reply",
                                     asked["id"], "--json", "--", "x")
            self.assertEqual(2, code, got)

    def test_removing_a_milestone_warns_of_its_open_questions_and_removes_it(self):
        code, got = self.run_cli(self.a, "milestone-set", "m7", "--name", "Seven", "--json")
        self.assertEqual(0, code, got)
        self.note(self.a, "m7", "when?", "question")
        self.note(self.a, "m7", "which?", "decision")
        self.note(self.a, "m7", "careful", "risk")
        code, got = self.run_cli(self.a, "milestone-set", "m7", "--remove", "--json")
        self.assertEqual((0, "m7", 2), (code, got.get("removed"), got.get("openQuestions")), got)
        code, got = self.run_cli(self.a, "milestone-set", "m8", "--name", "Eight", "--json")
        self.assertEqual(0, code, got)
        code, got = self.run_cli(self.a, "milestone-set", "m8", "--remove", "--json")
        self.assertEqual(0, code, got)
        self.assertNotIn("openQuestions", got)

    def test_the_subjects_the_parser_takes_are_the_model_s(self):
        self.assertEqual(model.SUBJECTS, cli.NOTE_SUBJECTS)


class Mcp(Store):
    def test_a_tool_call_is_an_agent_whatever_the_environment_says(self):
        from quenching.mcp import cli as mcp_cli, server
        surface = mcp_cli.surface()
        asked = self.note(self.a, "1", "which one?", "question")
        for declared in (None, "0"):
            with self.subTest(QUENCHING_AGENT=declared), mock.patch.dict(os.environ):
                for name in ("CLAUDECODE", "AI_AGENT", "OPENCODE_SESSION_ID", "QUENCHING_AGENT"):
                    os.environ.pop(name, None)
                if declared:
                    os.environ["QUENCHING_AGENT"] = declared

                def call(verb, **args):
                    git_mod._STORES.clear()
                    backends_mod._BACKEND_CACHE.clear()
                    payload, failed = surface.call_tool(
                        "specs_write", {"verb": verb, "root": self.a, **args}, self.a,
                        server.Session())
                    self.assertFalse(failed, payload)
                    return payload

                reply = call("note", target=1, subject="decision", text="mine",
                             reply=asked["id"])["note"]
                self.assertIs(True, reply["agent"])
                call("note_read", ids=[reply["id"]])
                self.assertIn(asked["id"], [n["id"] for n in self.run_cli(
                    self.a, "notes", "--open", "--json")[1]["notes"]])
        marks = [json.loads(line) for text in GitBackend(self.a).read_log("reads")
                 for line in text.splitlines()]
        self.assertEqual([True, True], [m["agent"] for m in marks])

    def test_a_mark_says_whether_an_agent_made_it(self):
        ids = [self.note(self.a, "1", t)["id"] for t in ("one", "two")]
        for ident, agent in zip(ids, (True, False)):
            self.assertEqual(0, self.run_cli(self.a, "note-read", ident, "--json",
                                             agent=agent)[0])
        marks = [json.loads(line) for text in GitBackend(self.a).read_log("reads")
                 for line in text.splitlines()]
        self.assertEqual({ids[0]: True, ids[1]: False}, {m["note"]: m["agent"] for m in marks})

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
        self.assertIs(True, note["agent"])
        self.assertEqual([note["id"]], [n["id"] for n in
                                        call("specs_read", "notes", unread=True)["notes"]])
        self.assertEqual([note["id"]], call("specs_write", "note_read",
                                            ids=[note["id"]])["marked"])


class SpokenAnswer(Store):
    """Spec 2794: the answer a person gave in the chat closes the question, written by an agent
    that declares it; without the declaration an agent's reply closes nothing."""

    def open_ids(self):
        code, got = self.run_cli(self.a, "notes", "--open", "--json")
        self.assertEqual(0, code, got)
        return [n["id"] for n in got["notes"]]

    def reply(self, asked, *extra, **kw):
        return self.note(self.a, "1", "yes, go", "decision", "--reply", asked["id"], *extra, **kw)

    def test_only_the_declared_answer_closes_it_over_the_cli(self):
        asked = self.note(self.a, "1", "go?", "question")
        self.assertNotIn("by", self.reply(asked, agent=True))
        self.assertIn(asked["id"], self.open_ids())
        said = self.reply(asked, "--by", "human-in-context", agent=True)
        self.assertEqual((True, "human-in-context", "ana"),
                         (said["agent"], said["by"], said["author"]))
        self.assertEqual(1, len(self.open_ids()))      # only the first, undeclared reply
        self.assertNotIn(asked["id"], self.open_ids())
        self.assertNotIn(said["id"], self.open_ids())
        payload = self.run_cli(self.a, "notes", "--contract", "management/v1", "--json")[1]
        self.assertEqual([], contract.validate(payload))
        self.assertEqual(["human-in-context"],
                         [n["by"] for n in payload["notes"] if "by" in n])

    def test_the_mcp_takes_the_declaration_and_without_it_closes_nothing(self):
        from quenching.mcp import cli as mcp_cli, server
        surface = mcp_cli.surface()
        asked = self.note(self.a, "1", "go?", "question")

        def call(**args):
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
            return surface.call_tool("specs_write", {
                "verb": "note", "root": self.a, "target": 1, "subject": "decision",
                "text": "yes", "reply": asked["id"], **args}, self.a, server.Session())

        self.assertFalse(call()[1])
        self.assertIn(asked["id"], self.open_ids())
        self.assertFalse(call(by="human-in-context")[1])
        self.assertNotIn(asked["id"], self.open_ids())

    def test_the_declaration_goes_only_with_a_reply(self):
        before = GitBackend(self.a)._pending()
        code, got = self.run_cli(self.a, "note", "1", "--subject", "decision", "--by",
                                 "human-in-context", "--json", "--", "x", agent=True)
        self.assertEqual((2, "sp-note-invalid"), (code, got["code"]))
        self.assertEqual(before, GitBackend(self.a)._pending())


def _good(ident: str, **over) -> dict:
    row = {"id": ident, "at": "2026-01-02T00:00:00Z", "author": None, "agent": False,
           "subject": "question", "target": {"kind": "spec", "id": 1}, "refs": [],
           "text": ident, "replyTo": None}
    row.update(over)
    return row


# One line each that no reader can take for a note or a mark.
BAD_LINES = [json.dumps(_good("bad", **over)).encode() for over in (
    {"replyTo": ["x"]}, {"replyTo": {"a": 1}}, {"id": ["x"]}, {"id": 7}, {"at": 5},
    {"author": ["ana"]}, {"agent": "no"}, {"subject": {"a": 1}}, {"target": "1"},
    {"target": {"kind": "spec", "id": [1]}}, {"target": {"kind": ["spec"], "id": 1}},
    {"refs": "1"}, {"refs": [{"a": 1}]}, {"text": 9}, {"text": "x" * 200_000},
    {"text": "\ud800"})] + [
    b"[" * 200_000, b'{"a":' * 100_000, b"\xff\xfe not text", b'{"id": "\xff"}', b"null",
    b"[1, 2]", b"9" * 10_000,
    b'{"id": "mark", "note": ["x"], "reader": "ana"}']
TRUNCATED = b'{"id": "cut", "at": "2026-'


class BadFiles(Store):
    """A hand-broken log: each bad line is counted, never stops a verb and never leaves the
    stored file."""

    NOTES = "specs/artifacts/_notes/2026-01-02.ffffffffffff.jsonl"
    READS = "specs/artifacts/_reads/ffffffffffff.jsonl"

    def plant(self, path, store_path, data: bytes):
        backend = GitBackend(path)
        backend._algo(backend._local_tip())
        blob = git_mod._Blob(backend._put("blob", data))
        backend._store(lambda view: ({store_path: blob}, None), "plant", sync=False)
        backend.push()

    def stored(self, store_path) -> bytes:
        return subprocess.run(["git", "cat-file", "blob", f"quenching:{store_path}"],
                              cwd=self.remote, capture_output=True, check=True).stdout

    def data(self):
        first = json.dumps(_good("kept")).encode()
        return b"\n".join([first, *BAD_LINES, TRUNCATED])

    def check(self, path, texts):
        code, got = self.run_cli(path, "notes", "--json")
        self.assertEqual(0, code, got)
        self.assertEqual(texts, sorted(n["text"] for n in got["notes"]))
        self.assertGreaterEqual(got["skipped"], len(BAD_LINES))
        code, status = self.run_cli(path, "status", "1", "--json")
        self.assertEqual(0, code, status)
        self.assertGreaterEqual(status["notes"]["skipped"], len(BAD_LINES))
        for argv in (("notes",), ("status", "1"), ("list", "--json")):
            code, out = self.run_cli(path, *argv)
            self.assertEqual(0, code, out)

    def test_bad_lines_are_skipped_counted_and_kept(self):
        self.plant(self.a, self.NOTES, self.data())
        self.plant(self.a, self.READS, self.data())
        self.check(self.a, ["kept"])
        code, got = self.run_cli(self.a, "note-read", "kept", "--json")
        self.assertEqual(0, code, got)
        self.push(self.a)
        self.assertEqual(self.data(), self.stored(self.NOTES))
        self.assertEqual(self.data(), self.stored(self.READS))

    def test_a_push_over_a_bad_remote_file_and_a_write_to_it(self):
        self.same_writer()
        b = self.repo("b", PEOPLE)
        day = stamp(now_utc())[:10]
        store_path = f"specs/artifacts/_notes/{day}.{'0' * 12}.jsonl"
        self.note(self.a, "1", "local", "question")          # pending on the file b breaks
        self.plant(b, store_path, self.data())
        GitBackend(self.a)._fetch()
        self.check(self.a, ["kept", "local"])                # the replay a read sees
        self.note(self.a, "1", "over the bad file", "question")
        self.push(self.a)
        held = self.stored(store_path)
        self.assertTrue(held.startswith(self.data() + b"\n"), "a stored line was lost")
        self.check(self.a, ["kept", "local", "over the bad file"])

    def test_a_line_separator_inside_a_text_is_one_note(self):
        note = self.note(self.a, "1", "one\u2028two")
        self.push(self.a)
        self.assertEqual([note["text"]], self.texts(self.a))


class Replies(Store):
    def open_texts(self):
        code, got = self.run_cli(self.a, "status", "1", "--json")
        self.assertEqual(0, code, got)
        return [n["text"] for n in got.get("notes", {}).get("open", [])]

    def test_a_person_s_reply_answers_and_an_agent_s_question_back_stays_open(self):
        for subject in ("question", "decision"):
            with self.subTest(subject=subject):
                asked = self.note(self.a, "1", f"ask {subject}", subject, agent=True)
                self.note(self.a, "1", f"answer {subject}", subject, "--reply", asked["id"])
                self.assertEqual([], self.open_texts())
        asked = self.note(self.a, "1", "first", "question")
        self.note(self.a, "1", "and which one?", "question", "--reply", asked["id"], agent=True)
        self.assertEqual(["first", "and which one?"], self.open_texts())


class OwnWords(Store):
    """A person's own note, or the answer they gave in the chat, is not news to them."""

    def test_the_review_leaves_nothing_unread_for_who_answered(self):
        asked = self.note(self.a, "1", "which?", "question", actor="bruno", agent=True)
        shown = self.texts(self.a, "--unread")
        self.assertEqual(["which?"], shown)
        self.note(self.a, "1", "this one", "decision", "--reply", asked["id"], "--by",
                  "human-in-context", agent=True)
        self.assertEqual(0, self.run_cli(self.a, "note-read", asked["id"], "--json")[0])
        self.assertEqual([], self.texts(self.a, "--unread"))
        self.assertEqual(["which?", "this one"],
                         self.texts(self.a, "--unread", actor="bruno"))

    def test_a_note_in_the_person_s_own_hand_is_not_news_and_their_agent_s_is(self):
        self.note(self.a, "1", "mine")
        self.note(self.a, "1", "my agent's", agent=True)
        self.assertEqual(["my agent's"], self.texts(self.a, "--unread"))
        self.assertEqual(["mine", "my agent's"], self.texts(self.a, "--unread", actor="bruno"))

    def test_with_no_directory_nothing_says_whose_a_note_is(self):
        self.configure(self.a, [])
        self.note(self.a, "1", "hello")
        self.assertEqual(["hello"], self.texts(self.a, "--unread"))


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
                    late.append_log("notes", at,
                                    lambda w: [_good("late", at=at, subject="risk")])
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
    return lambda writer: [_good(f"{text}-{writer}", subject="risk", text=text,
                                 target={"kind": "milestone", "id": "m1"})]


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
