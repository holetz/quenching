"""The reader of what the person wrote: which sessions and turns it takes on both harnesses, and what
never leaves them (spec 3126). Every conversation, repository and secret here is invented."""
import json
import os
import pathlib
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.identity import SESSION_ENVS
from quenching.session import person
from quenching.session.transcript import encode_cwd

NOW = 1_790_000_000_000
HOUR = 3600 * 1000
DAY = 24 * HOUR
TOKEN = "ghp_" + "Ab3" * 12
KEY_HEAD, KEY_TAIL = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"


def stamp(at):
    return datetime.fromtimestamp(at / 1000, timezone.utc).isoformat().replace("+00:00", "Z")


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name).resolve()
        self.projects = self.home / "projects"
        self.projects.mkdir()
        self.db = self.home / "opencode.db"
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "QUENCHING_TRANSCRIPTS_ROOT": str(self.projects), "QUENCHING_OPENCODE_DB": str(self.db)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in SESSION_ENVS:
            os.environ.pop(name, None)
        self.repo = self.home / "repo"
        self.git(self.home, "init", "-q", str(self.repo))
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "root")
        self.root_commit = self.git(self.repo, "rev-list", "--max-parents=0", "HEAD")

    def git(self, cwd, *argv):
        return subprocess.run(["git", "-c", "user.name=probe", "-c", "user.email=probe@localhost", *argv],
                              cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def texts(self, reading):
        return [turn.person for turn in reading.turns]


class ClaudeCode(Fixture):
    def session(self, sid, *records, cwd=None, host="cli", written=NOW - HOUR):
        cwd = cwd or self.repo
        folder = self.projects / encode_cwd(cwd)
        folder.mkdir(exist_ok=True)
        path = folder / f"{sid}.jsonl"
        head = {"type": "system", "cwd": str(cwd), "entrypoint": host}
        path.write_text("".join(json.dumps(r) + "\n" for r in (head, *records)), encoding="utf-8")
        os.utime(path, (written / 1000, written / 1000))
        return path

    def said(self, text, at=NOW - DAY, **extra):
        return {"type": "user", "timestamp": stamp(at), "message": {"content": text}, **extra}

    def answered(self, *texts, **extra):
        return {"type": "assistant", "timestamp": stamp(NOW - DAY),
                "message": {"content": [{"type": "text", "text": t} for t in texts]}, **extra}

    def read(self, marks=None, running=None, cwd=None):
        return person.read_claude(cwd or self.repo, marks or {}, NOW, running)

    def test_a_turn_comes_with_the_end_of_the_answer_before_it(self):
        tool = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read"}]}}
        result = self.said([{"type": "tool_result", "content": "a file"}])
        self.session("s1", self.said("first request", NOW - 3 * DAY), self.answered("x" * 500 + "the end"),
                     tool, result, self.said([{"type": "text", "text": "no, the other one"}]),
                     self.said("and a third", NOW - HOUR * 2))
        reading = self.read()
        self.assertEqual(["first request", "no, the other one", "and a third"], self.texts(reading))
        self.assertEqual(["", "x" * 393 + "the end", ""], [t.answer_end for t in reading.turns])
        self.assertEqual((("claude:s1",), NOW - 3 * DAY), (reading.turns[0].sessions, reading.turns[0].at))

    def test_what_is_no_turn_of_the_person(self):
        self.session(
            "s1", self.said("meta", isMeta=True), self.said("side", isSidechain=True),
            self.said("summary", isCompactSummary=True), self.said("[Request interrupted by user]"),
            self.said("<command-name>/x</command-name>"),
            self.said("<system-reminder>note</system-reminder> and more of the harness"),
            self.said([{"type": "tool_result", "content": "x"}, {"type": "text", "text": "beside a result"}]),
            self.said("<pasted_content id=\"1\">pasted</pasted_content> do it"))
        self.assertEqual(["do it"], self.texts(self.read()))

    def test_a_prompt_typed_while_it_works(self):
        def queued(**inner):
            return {"type": "attachment", "timestamp": stamp(NOW - DAY),
                    "attachment": {"type": "queued_command", "commandMode": "prompt", **inner}}
        self.session("s1", queued(prompt="stop, use the other"),
                     queued(prompt=[{"type": "text", "text": "as blocks"}]),
                     queued(prompt="a job ended", commandMode="task-notification"),
                     {"type": "attachment", "timestamp": stamp(NOW - DAY), "attachment": {"type": "file"}})
        self.assertEqual(["as blocks", "stop, use the other"], sorted(self.texts(self.read())))

    def test_which_sessions_are_left_out_and_counted(self):
        turn = self.said("a request")
        self.session("mine", self.said("mine"), host="claude-desktop")
        for host in ("opencode", "sdk-cli", "sdk-ts", "unknown", ""):
            self.session(f"by-{host}", turn, host=host)
        self.session("recent", turn, written=NOW - 60_000)
        self.session("named", turn)
        other = self.home / "other"
        self.git(self.home, "init", "-q", str(other))
        self.session("moved", turn).write_text(
            json.dumps({"type": "system", "cwd": str(other), "entrypoint": "cli"}) + "\n"
            + json.dumps(turn) + "\n", encoding="utf-8")
        sub = self.projects / encode_cwd(self.repo) / "mine" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(json.dumps(turn) + "\n", encoding="utf-8")
        reading = self.read(running="named")
        self.assertEqual(["mine"], self.texts(reading))
        self.assertEqual({"unattended": 5, "running": 2, "other-repository": 1, "subagent": 1},
                         dict(reading.sessions_out))

    def test_a_linked_worktree_is_the_same_repository(self):
        linked = self.home / "linked"
        self.git(self.repo, "worktree", "add", "-q", "--detach", str(linked))
        self.session("main", self.said("in the main one", NOW - 2 * DAY))
        self.session("linked", self.said("in the linked one"), cwd=linked)
        for cwd in (self.repo, linked):
            with self.subTest(cwd=cwd.name):
                self.assertEqual(["in the main one", "in the linked one"], self.texts(self.read(cwd=cwd)))

    def test_the_mark_the_window_and_a_line_that_is_no_json(self):
        path = self.session("s1", self.said("too old", NOW - 31 * DAY), self.said("read", NOW - 2 * DAY),
                            self.said("new"), self.said("no time", timestamp=None))
        path.write_text(path.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8")
        os.utime(path, ((NOW - HOUR) / 1000,) * 2)
        reading = self.read()
        self.assertEqual(["read", "new"], self.texts(reading))
        self.assertEqual({"older": 1, "unreadable": 2}, dict(reading.turns_out))
        self.assertEqual(["new"], self.texts(self.read({"claude:s1": NOW - 2 * DAY})))

    def test_no_transcript_folder_says_why(self):
        self.assertIn("of this repository", self.read().why)
        with mock.patch.dict(os.environ, {"QUENCHING_TRANSCRIPTS_ROOT": str(self.home / "none")}):
            self.assertIn("on this machine", self.read().why)


class OpenCode(Fixture):
    def setUp(self):
        super().setUp()
        self.seq = 0
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, project_id TEXT, directory TEXT,
                                     metadata TEXT, time_created INT, time_updated INT);
            CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, data TEXT);
            CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, data TEXT);""")
        self.store = db

    def session(self, sid, *turns, project="remote-id", directory=None, parent=None, metadata=None,
                created=NOW - 5 * DAY, updated=NOW - HOUR):
        """`turns` are texts, `(text, time)` pairs, or whole `(type, data)` rows."""
        self.store.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?)", (
            sid, parent, project, str(directory or self.repo),
            json.dumps(metadata) if metadata else None, created, updated))
        for turn in turns:
            text, at = turn if isinstance(turn, tuple) else (turn, NOW - DAY)
            self.message(sid, "user", {"text": text, "time": {"created": at}})
        self.store.commit()

    def message(self, sid, kind, data):
        self.seq += 1
        self.store.execute("INSERT INTO session_message VALUES (?,?,?,?,?)",
                           (f"m{self.seq}", sid, kind, self.seq,
                            data if isinstance(data, str) else json.dumps(data)))
        self.store.commit()
        return f"m{self.seq}"

    def read(self, marks=None, running=None):
        return person.read_opencode(self.repo, marks or {}, NOW, running)

    def one(self, text):
        """What leaves of one turn with this text."""
        self.session("one", text)
        turns = self.read().turns
        self.assertEqual(1, len(turns))
        return turns[0].person

    # --- which sessions --------------------------------------------------------------------------- #

    def test_a_turn_comes_with_the_last_text_of_the_answer_before_it(self):
        self.session("s1", ("first", NOW - 3 * DAY))
        self.message("s1", "assistant", {"content": [
            {"type": "text", "text": "an earlier answer"}, {"type": "tool", "name": "read"}]})
        self.message("s1", "assistant", {"content": [{"type": "tool", "name": "read"}]})
        self.message("s1", "synthetic", {"text": "injected", "time": {"created": NOW - 2 * DAY}})
        self.message("s1", "user", {"text": "second", "time": {"created": NOW - 2 * DAY}})
        mid = self.message("s1", "assistant", {"content": []})
        self.store.execute("INSERT INTO session_part VALUES (?,?,?,?)",
                           (mid, "s1", 0, json.dumps({"type": "text", "text": "still in its parts"})))
        self.message("s1", "user", {"text": "third", "time": {"created": NOW - DAY}})
        self.message("s1", "user", {"text": "fourth", "time": {"created": NOW - HOUR}})
        self.assertEqual([("first", ""), ("second", "an earlier answer"), ("third", "still in its parts"),
                          ("fourth", "")], [(t.person, t.answer_end) for t in self.read().turns])

    def test_which_sessions_are_left_out_and_counted(self):
        self.session("mine", "mine")
        self.session("child", "a brief", parent="mine")
        self.session("started", "a job", metadata={"sessionOrigin": {"sessionID": "x"}})
        self.session("recent", "still open", updated=NOW - 60_000)
        self.session("root", "asked here")
        self.session("asking", "on its behalf", parent="root")
        self.session("global", "outside git", project="global")
        self.session("unrelated", "another project", project="another", directory=self.home / "else")
        reading = self.read(running="asking")
        self.assertEqual(["mine"], self.texts(reading))
        self.assertEqual({"subagent": 2, "unattended": 1, "running": 2}, dict(reading.sessions_out))

    def test_a_session_whose_directory_is_gone_is_read_under_the_newest_id_alone(self):
        gone = self.home / "moved-away"
        self.session("before-the-remote", "an old id", project=self.root_commit, created=NOW - 9 * DAY)
        self.session("now", "here", created=NOW - 2 * DAY)
        self.session("gone-newest", "it moved", directory=gone)
        self.session("gone-older", "whose was it", directory=gone, project=self.root_commit)
        reading = self.read()
        self.assertEqual({"an old id", "here", "it moved"}, set(self.texts(reading)))
        self.assertEqual({"other-repository": 1}, dict(reading.sessions_out))

    def test_a_private_copy_that_shares_the_root_commit_is_another_repository(self):
        copy = self.home / "private-copy"
        self.git(self.home, "clone", "-q", str(self.repo), str(copy))
        self.session("mine", "mine", project=self.root_commit)
        self.session("private", "a private matter", project=self.root_commit, directory=copy)
        self.session("removed", "one more", project=self.root_commit, directory=self.home / "removed")
        reading = self.read()
        self.assertEqual(["mine"], self.texts(reading))
        self.assertEqual({"other-repository": 2}, dict(reading.sessions_out))

    def test_a_fork_counts_once_and_moves_the_mark_of_every_copy(self):
        self.session("first", ("the same correction", NOW - 2 * DAY))
        self.session("fork", ("the same correction", NOW - 2 * DAY), ("its own", NOW - DAY))
        reading = self.read()
        self.assertEqual([("the same correction", ("opencode:first", "opencode:fork")),
                          ("its own", ("opencode:fork",))], [(t.person, t.sessions) for t in reading.turns])
        self.assertEqual({"copy": 1}, dict(reading.turns_out))

    def test_a_fork_made_after_its_original_was_read_gives_its_own_turns(self):
        self.session("first", ("the same correction", NOW - 2 * DAY))
        self.session("fork", ("the same correction", NOW - 2 * DAY), ("its own", NOW - DAY))
        self.assertEqual(["its own"], self.texts(self.read({"opencode:first": NOW - 2 * DAY})))

    def test_the_window_a_grown_session_and_a_row_that_is_no_json(self):
        self.session("s1", ("too old", NOW - 31 * DAY), ("read", NOW - 2 * DAY), ("new", NOW - DAY))
        self.message("s1", "user", "{broken")
        reading = self.read({"opencode:s1": NOW - 2 * DAY})
        self.assertEqual(["new"], self.texts(reading))
        self.assertEqual({"read": 2, "unreadable": 1}, dict(reading.turns_out))
        self.assertEqual({"older": 1, "unreadable": 1}, dict(self.read().turns_out))

    def test_a_store_it_cannot_read_says_why_and_the_other_harness_goes_on(self):
        self.store.execute("ALTER TABLE session_v2 RENAME COLUMN project_id TO other")
        self.store.commit()
        claude, opencode = person.read(self.repo, now=NOW)
        self.assertEqual(("claude", "opencode"), (claude.harness, opencode.harness))
        self.assertIn("schema", opencode.why)
        with mock.patch.dict(os.environ, {"QUENCHING_OPENCODE_DB": str(self.home / "none.db")}):
            self.assertIn("no OpenCode database", self.read().why)

    def test_the_running_session_comes_from_the_argument_or_the_environment(self):
        self.session("s1", "one")
        self.assertEqual(1, len(person.read(self.repo, now=NOW)[1].turns))
        self.assertEqual([], person.read(self.repo, now=NOW, session="s1")[1].turns)
        with mock.patch.dict(os.environ, {SESSION_ENVS[0]: "s1"}):
            self.assertEqual([], person.read(self.repo, now=NOW)[1].turns)

    # --- what never leaves ------------------------------------------------------------------------ #

    def test_a_token_across_either_cut_is_not_in_the_output(self):
        self.session("s1", ("before", NOW - 2 * DAY))
        self.message("s1", "assistant", {"content": [
            {"type": "text", "text": "ask " + TOKEN + " " + "b" * (person.ANSWER_CHARS - 20)}]})
        self.message("s1", "user", {"text": "a" * (person.PERSON_CHARS - 20) + " " + TOKEN + " end",
                                    "time": {"created": NOW - DAY}})
        turn = self.read().turns[1]
        self.assertLessEqual(len(turn.person), person.PERSON_CHARS)
        self.assertLessEqual(len(turn.answer_end), person.ANSWER_CHARS)
        self.assertTrue(turn.answer_end.endswith("bbb"))
        for text in (turn.person, turn.answer_end):
            self.assertNotIn("ghp_", text)
            self.assertNotIn("Ab3", text)

    def test_the_body_of_a_private_key_goes_with_its_header(self):
        for number, tail in enumerate((f"\n{KEY_TAIL} after", "")):
            with self.subTest(closed=bool(tail)):
                self.store.execute("DELETE FROM session_v2")
                self.store.execute("DELETE FROM session_message")
                got = self.one(f"see {KEY_HEAD}\nInventedBody{number}\nMoreBody{tail}")
                self.assertEqual("see [redacted]" + (" after" if tail else ""), got)

    def test_pasted_blocks_are_removed_whole_before_the_cut(self):
        long = "x" * 3000
        got = self.one(f'<file name="a.txt">{long} <file> inner </file> rest</file> fix it\n'
                       f"<system-reminder>{long}</system-reminder>\n```py\n{long}\n```\nas I said "
                       "see: ```inline``` please <pasted_content id=\"7\">never closed")
        self.assertEqual("fix it as I said see: please", " ".join(got.split()))

    def test_an_email_digits_and_a_split_token_are_redacted(self):
        eleven = "123" * 3 + "45"
        dotted = "123.123.123" + "-45"
        spaced = "(11) 9" + "1234-" + "5678"
        hidden = TOKEN[:20] + "\u200b" + TOKEN[20:]
        got = self.one(f"a {eleven} b {dotted} c {spaced} d someone@example.org e {hidden} f 2026 g")
        self.assertEqual("a [redacted] b [redacted] c ([redacted] d [redacted] e [redacted] f 2026 g", got)

    def test_a_turn_that_was_only_pasted_text_is_counted(self):
        self.session("s1", "```\ncode\n```")
        reading = self.read()
        self.assertEqual(([], {"pasted": 1}), (reading.turns, dict(reading.turns_out)))


if __name__ == "__main__":
    unittest.main()
