"""`session unread`, `extract` and `done`: the ceiling, the batch, the reservation, the mark and what is
recorded (spec 3126). Every conversation here is invented."""
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.identity import SESSION_ENVS
from quenching.mcp import catalog
from quenching.session import person
from quenching.session.commands import extract
from quenching.session.commands.cli import build_parser
from quenching.session.transcript import encode_cwd

HOUR = 3600 * 1000
DAY = 24 * HOUR


class Batches(unittest.TestCase):
    """A repository with invented Claude Code sessions, and the verbs run in it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name).resolve()
        self.repo = self.home / "repo"
        self.projects = self.home / "projects"
        (self.projects / encode_cwd(self.repo)).mkdir(parents=True)
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "QUENCHING_TRANSCRIPTS_ROOT": str(self.projects),
            "QUENCHING_OPENCODE_DB": str(self.home / "none.db")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in SESSION_ENVS:
            os.environ.pop(name, None)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.now = int(time.time() * 1000)
        self.base = self.repo / ".git" / "quenching"
        self.state = self.base / "sessions.json"
        self.open = self.base / "sessions" / "open.json"

    def session(self, sid, *turns):
        """`turns` are texts, or `(text, time)` pairs; a text comes an hour after the one before."""
        path = self.projects / encode_cwd(self.repo) / f"{sid}.jsonl"
        rows = [{"type": "system", "cwd": str(self.repo), "entrypoint": "cli"}]
        for number, turn in enumerate(turns):
            text, at = turn if isinstance(turn, tuple) else (turn, self.now - 5 * DAY + number * HOUR)
            rows.append({"type": "user", "timestamp": extract.iso(at), "message": {"content": text}})
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        os.utime(path, ((self.now - HOUR) / 1000,) * 2)

    def run_verb(self, *argv, at=None):
        args = build_parser().parse_args([*argv, "--json"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("sys.stdin", io.StringIO("")), \
                mock.patch.object(extract, "now_ms", return_value=at or self.now):
            code = args.func(args)
        return code, json.loads(out.getvalue())

    def ok(self, *argv, at=None):
        code, payload = self.run_verb(*argv, at=at)
        self.assertEqual(0, code, payload)
        return payload

    def refused(self, code, *argv, at=None):
        got, payload = self.run_verb(*argv, at=at)
        self.assertEqual((2, code), (got, payload.get("code")), payload)
        return payload

    def lines(self, payload):
        text = pathlib.Path(payload["path"]).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]

    def finish(self, payload, at=None, **outcomes):
        answer = {"end": self.lines(payload)[-1]["end"], **outcomes}
        return self.run_verb("done", payload["run"], "--answer", json.dumps(answer), at=at)


class Extract(Batches):
    def test_the_batch_its_last_line_and_what_the_answer_holds(self):
        self.session("s1", "a planted sentence", "another planted one")
        self.session("s2", ("of the second", self.now - DAY))
        got = self.ok("extract")
        *turns, last = self.lines(got)
        self.assertEqual([("T001", "S01"), ("T002", "S01"), ("T003", "S02")],
                         [(row["t"], row["s"]) for row in turns])
        self.assertRegex(last["end"], r"\A[0-9a-f]{8}\Z")
        self.assertRegex(got["run"], r"\A[0-9a-f]{32}\Z")
        self.assertEqual((3, 3, 0), (got["turns"], got["taken"], got["waiting"]))
        said = json.dumps(got)
        self.assertNotIn(last["end"], said)
        self.assertNotIn("planted", said)
        self.assertNotIn("batch.json", said)

    @unittest.skipUnless(os.name == "posix", "POSIX modes")
    def test_every_file_is_0600_and_every_folder_0700(self):
        self.session("s1", "one", "two")
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        got = self.ok("extract")
        modes = {path.name: path.stat().st_mode & 0o777 for path in (self.base / "sessions").rglob("*")}
        self.assertEqual({"open.json": 0o600, got["run"]: 0o700, "extract.jsonl": 0o600,
                          "batch.json": 0o600}, modes)
        self.assertEqual(0o700, (self.base / "sessions").stat().st_mode & 0o777)
        self.finish(got)
        self.assertEqual(0o600, self.state.stat().st_mode & 0o777)

    def test_unread_counts_and_writes_nothing(self):
        self.session("s1", "a planted sentence")
        got = self.ok("unread")
        self.assertEqual((1, 1, 0), (got["turns"], got["taken"], got["waiting"]))
        self.assertGreater(got["tokens"], 0)
        self.assertEqual(["claude", "opencode"], [row["harness"] for row in got["harnesses"]])
        self.assertIn("no OpenCode database", got["harnesses"][1]["unread"])
        self.assertNotIn("planted", json.dumps(got))
        self.assertFalse(self.base.exists())

    def test_nothing_readable_and_nothing_new(self):
        code, payload = self.run_verb("extract")
        self.assertEqual((1, None, 0), (code, payload["run"], payload["turns"]))
        self.assertFalse(self.open.exists())
        shutil.rmtree(self.projects)
        self.refused("se-sessions-unreadable", "unread")
        self.refused("se-sessions-unreadable", "extract")
        self.assertFalse(self.open.exists())
        os.chdir(self.home)
        self.refused("se-sessions-no-repository", "unread")

    def test_the_named_session_is_left_out_with_no_variable(self):
        self.session("mine", "the running one")
        self.session("other", "the other one")
        got = self.ok("extract", "--session", "mine")
        self.assertEqual(["the other one"], [row["person"] for row in self.lines(got)[:-1]])
        self.assertEqual(1, self.ok("unread", "--session", "mine")["turns"])

    def test_the_ceiling_takes_the_oldest_and_never_splits_an_instant(self):
        same = self.now - 2 * DAY
        self.session("s1", ("a" * 400, self.now - 3 * DAY), ("b" * 400, same), ("c" * 400, same),
                     ("d" * 400, self.now - DAY))
        with mock.patch.object(extract, "CEILING", 260):     # two lines and a half
            got = self.ok("extract")
            self.assertEqual(["a" * 400], [row["person"] for row in self.lines(got)[:-1]])
            self.assertEqual(3, got["waiting"])
            self.finish(got)
            got = self.ok("extract")
            self.assertEqual(["b" * 400, "c" * 400], [row["person"] for row in self.lines(got)[:-1]])
            self.finish(got)
            self.assertEqual(["d" * 400], [r["person"] for r in self.lines(self.ok("extract"))[:-1]])

    def test_a_batch_stays_under_the_ceiling(self):
        self.session("s1", *(f"{n} " + "word " * 280 for n in range(100)))
        got = self.ok("extract")
        size = len(pathlib.Path(got["path"]).read_text(encoding="utf-8"))
        self.assertEqual(-(-size // 4), got["tokens"])
        self.assertLessEqual(got["tokens"], extract.CEILING)
        self.assertGreater(got["waiting"], 0)

    def test_a_turn_is_one_line_of_at_most_1900_characters(self):
        for text in ("ação é " * 400, "\"\\" * 1500, "\u2028" * 1500, "a\u0085\x7f\n" * 500):
            line = extract._line("T001", "S01", person.Turn("claude", ("claude:s",), 1, text[:1500],
                                                            "é\"\u2029" * 133))
            with self.subTest(text=text[:4]):
                self.assertLessEqual(len(line), 1900)
                self.assertEqual(1, len(line.splitlines()))
                row = json.loads(line)
                self.assertTrue(text.startswith(row["person"]) and row["person"])
                self.assertTrue(row["answer_end"].endswith("\u2029"))
        self.assertIn("ação", extract._line("T1", "S1", person.Turn("claude", ("c:s",), 1, "ação", "")))

    def test_the_verbs_answer_through_the_server(self):
        self.session("s1", "one")
        with mock.patch.object(extract, "now_ms", return_value=self.now):
            got, error = catalog.call("components_session_unread", {}, str(self.repo))
            self.assertEqual((False, 1), (error, got["turns"]))
            got, error = catalog.call("components_session_extract", {"session": "x"}, str(self.repo))
            self.assertFalse(error, got)
            gone, error = catalog.call("components_session_done", {"run": got["run"]}, str(self.repo))
            self.assertEqual((True, "se-sessions-unread"), (error, gone["code"]))
            gone, error = catalog.call("components_session_done", {"run": got["run"], "drop": True},
                                       str(self.repo))
            self.assertEqual((False, True), (error, gone["released"]))


class Reservation(Batches):
    def setUp(self):
        super().setUp()
        self.session("s1", "one", "two")

    def test_a_second_run_is_busy_and_names_the_first(self):
        first = self.ok("extract")
        got = self.refused("se-sessions-busy", "extract", at=self.now + HOUR)
        self.assertEqual((first["run"], 60), (got["run"], got["minutes"]))
        self.assertTrue(pathlib.Path(first["path"]).is_file())

    def test_after_two_hours_it_is_taken_over_and_the_first_is_lost(self):
        first = self.ok("extract")
        end = self.lines(first)[-1]["end"]
        second = self.ok("extract", at=self.now + 2 * HOUR)
        self.assertFalse(pathlib.Path(first["path"]).parent.exists())
        self.refused("se-sessions-lost", "done", first["run"], "--answer", json.dumps({"end": end}))
        self.assertFalse(self.state.exists())
        dropped = self.ok("done", first["run"], "--drop")
        self.assertFalse(dropped["released"])
        self.assertTrue(pathlib.Path(second["path"]).is_file())

    def test_two_takeovers_at_once_leave_one_owner(self):
        self.ok("extract")
        late, inner = self.now + 3 * HOUR, []
        replace = os.replace

        def both(source, target):
            """The other takeover lands between this one's reading of the old age and its own replace."""
            if not inner:
                inner.append(None)
                inner[0] = self.ok("extract", at=late)
            replace(source, target)
        with mock.patch.object(extract.os, "replace", both):
            outer = self.ok("extract", at=late)
        self.assertEqual(outer["run"], json.loads(self.open.read_text())["run"])
        self.refused("se-sessions-lost", "done", inner[0]["run"], "--answer", "{}")
        self.assertEqual(0, self.finish(outer)[0])

    def test_an_extract_that_loses_the_reservation_says_so_and_leaves_no_folder(self):
        build = extract.build

        def stolen(*args):
            self.open.write_text(json.dumps({"run": "f" * 32, "at": self.now}))
            return build(*args)
        with mock.patch.object(extract, "build", stolen):
            self.refused("se-sessions-lost", "extract")
        self.assertEqual(["open.json"], [path.name for path in self.open.parent.iterdir()])
        self.assertEqual("f" * 32, json.loads(self.open.read_text())["run"])

    def test_an_empty_or_future_reservation_ages_by_its_file(self):
        self.open.parent.mkdir(parents=True)
        for text in ("", json.dumps({"run": "a" * 32, "at": self.now + 9 * DAY})):
            with self.subTest(text=text[:5]):
                self.open.write_text(text)
                os.utime(self.open, ((self.now - HOUR) / 1000,) * 2)
                self.refused("se-sessions-busy", "extract")
                os.utime(self.open, ((self.now - 3 * HOUR) / 1000,) * 2)
                self.ok("done", self.ok("extract")["run"], "--drop")

    def test_the_owner_leaves_no_folder_but_its_own(self):
        left = self.open.parent / ("b" * 32)
        left.mkdir(parents=True)
        (left / "extract.jsonl").write_text("invented")
        got = self.ok("extract")
        self.assertEqual({"open.json", got["run"]}, {path.name for path in self.open.parent.iterdir()})

    def test_a_run_name_is_never_a_path(self):
        self.ok("extract")
        for name in ("../..", "", ".", "open.json"):
            with self.subTest(name=name):
                self.refused("se-sessions-lost", "done", name, "--answer", "{}")
                self.assertFalse(self.ok("done", name, "--drop")["released"])
        self.assertTrue(self.open.is_file())


class Done(Batches):
    def test_the_mark_moves_past_the_batch_and_a_grown_session_gives_only_the_new(self):
        self.session("s1", "one", "two")
        got = self.ok("extract")
        self.assertEqual(0, self.finish(got)[0])
        self.assertEqual([], list(self.open.parent.iterdir()))
        self.assertEqual(1, self.run_verb("extract")[0])
        self.session("s1", "one", "two", "three")
        self.assertEqual(["three"], [r["person"] for r in self.lines(self.ok("extract"))[:-1]])

    def test_an_answer_that_does_not_prove_the_reading_moves_nothing(self):
        self.session("s1", "one")
        got = self.ok("extract")
        for answer in ("", "[]", "{}", "not json", '{"end": "00000000"}', '{"end": null}'):
            with self.subTest(answer=answer):
                self.refused("se-sessions-unread", "done", got["run"], "--answer", answer)
        self.refused("se-sessions-unread", "done", got["run"])
        self.assertFalse(self.state.exists())
        self.assertTrue(pathlib.Path(got["path"]).is_file())

    def test_a_drop_moves_nothing_and_the_same_turns_come_again(self):
        self.session("s1", "one")
        got = self.ok("extract")
        self.assertTrue(self.ok("done", got["run"], "--drop")["released"])
        self.assertFalse(self.state.exists())
        self.assertEqual(["one"], [r["person"] for r in self.lines(self.ok("extract"))[:-1]])

    def test_a_declined_and_a_refused_pattern_are_kept_the_refused_with_no_text(self):
        self.session("s1", "a planted sentence", "two")
        got = self.ok("extract")
        code, payload = self.finish(
            got, declined=[{"title": "An invented title", "kind": "pending", "theme": "tests"}],
            refused=[{"kind": "correction", "rule": "batch-words", "turns": ["T001", "T002"]},
                     {"kind": None, "rule": "sp-leak", "turns": []}])
        self.assertEqual((0, 2, 1, 2), (code, payload["turns"], payload["declined"], payload["refused"]))
        held = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(["An invented title"], [row["title"] for row in held["declined"]])
        self.assertEqual({"kind", "rule", "turns", "at"}, set(held["refused"][0]))
        self.assertEqual("claude:s1", held["refused"][0]["turns"][0]["session"])
        self.assertNotIn("planted", json.dumps(held))

    def test_an_outcome_out_of_shape_records_nothing(self):
        self.session("s1", "one")
        got = self.ok("extract")
        end = self.lines(got)[-1]["end"]
        for bad in ({"patterns": []}, {"declined": "x"}, {"declined": [{"title": "t"}]},
                    {"declined": [{"title": "a\nb", "kind": "pending", "theme": "t"}]},
                    {"refused": [{"kind": "pending", "rule": "The sentence they wrote", "turns": []}]},
                    {"refused": [{"kind": "pending", "rule": "path", "turns": ["T999"]}]},
                    {"refused": [{"kind": "pending", "rule": "path", "turns": [], "text": "x"}]}):
            with self.subTest(bad=bad):
                self.refused("se-sessions-outcome", "done", got["run"], "--answer",
                             json.dumps({"end": end, **bad}))
        self.assertFalse(self.state.exists())

    def test_marks_last_the_window_and_records_ninety_days(self):
        self.session("s1", "one")
        self.base.mkdir(parents=True)
        rows = [{"title": t, "kind": "pending", "theme": "x", "at": self.now - age * DAY}
                for t, age in (("old", 91), ("kept", 89))]
        self.state.write_text(json.dumps({
            "marks": {"claude:gone": self.now - 31 * DAY, "claude:near": self.now - DAY, "claude:bad": "x"},
            "declined": rows, "refused": "damaged"}), encoding="utf-8")
        self.finish(self.ok("extract"))
        held = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual({"claude:near", "claude:s1"}, set(held["marks"]))
        self.assertEqual(["kept"], [row["title"] for row in held["declined"]])

    def test_a_damaged_mark_reads_the_window_again(self):
        self.session("s1", "one")
        self.finish(self.ok("extract"))
        self.state.write_text("{broken", encoding="utf-8")
        self.assertEqual(1, self.ok("unread")["turns"])


if __name__ == "__main__":
    unittest.main()
