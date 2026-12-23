"""`quenching.session.live` — fixed fields only, against synthetic fixtures."""
from __future__ import annotations

import json
import contextlib
import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session.commands.cli import build_parser
from quenching.session.commands.live import cmd_live
from quenching.session import live
from quenching.session.live import read_live
from quenching.session.worktrees import list_worktrees
from quenching.session.transcript import encode_cwd

NOW = datetime(2026, 10, 16, 12, 0, 0, tzinfo=timezone.utc)
SECRET = "SECRET-TOKEN-do-not-leak"
FIELDS = {"sessionId", "pid", "cwd", "status", "statusSince", "lastEvent", "state",
          "pendingQuestion", "pendingTool", "subagents", "activity", "unparsed"}


def _ts(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _write(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(row if isinstance(row, str) else json.dumps(row) for row in lines) + "\n")


def _worktree_read(claude_root: Path, projects: Path, root: str) -> tuple[dict, list[dict]]:
    """The live rows over every worktree of `root`, asked from `root`: what the old portal's
    borrowed reader (`session/portal.py`, removed by spec 2695) composed."""
    trees = list_worktrees(root) or [{"path": root, "branch": None, "main": True}]
    return read_live(claude_root, projects=projects, cwds=[w["path"] for w in trees], asked=root), trees


class LiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = "/work/repo.one"
        self.other = "/elsewhere/repo"

    def _session(self, pid, sid, cwd, status, events, extra=None):
        info = {"pid": pid, "sessionId": sid, "cwd": cwd, "status": status,
                "statusUpdatedAt": int((NOW - timedelta(minutes=2)).timestamp() * 1000),
                "messagingSocketPath": "/tmp/" + SECRET, "name": SECRET}
        _write(self.root / "sessions" / f"{pid}.json", [info])
        (self.root / "sessions" / f"{pid}.{SECRET}.key").write_text(SECRET)
        _write(self.root / "projects" / encode_cwd(cwd) / f"{sid}.jsonl", events)

    def _read(self, **kw):
        return read_live(self.root, now=NOW, alive=lambda pid: pid != 9, **kw)

    def test_fields_are_fixed_and_secrets_never_surface(self):
        self._session(1, "s1", self.repo, "busy", [
            {"type": "user", "timestamp": _ts(3), "message": {"content": SECRET}},
            {"type": "assistant", "timestamp": _ts(1), "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash",
                 "input": {"command": SECRET}}]}},
            "not json " + SECRET,
        ])
        out = self._read()
        self.assertEqual(set(out), {"generatedAt", "windowMinutes", "sessions"})
        (row,) = out["sessions"]
        self.assertEqual(set(row), FIELDS)
        self.assertEqual((row["state"], row["unparsed"], row["lastEvent"]),
                         ("busy", 1, "2026-10-16T11:59:00Z"))
        self.assertNotIn(SECRET, json.dumps(out))
        for word in ("messagingSocketPath", "tool_result", "input"):
            self.assertNotIn(word, json.dumps(out))

    def test_pending_question_waits_until_a_result_arrives(self):
        ask = {"type": "assistant", "timestamp": _ts(5), "message": {"content": [
            {"type": "tool_use", "id": "q1", "name": "AskUserQuestion",
             "input": {"questions": [{"question": "Which one?", "options": [SECRET]}]}}]}}
        self._session(1, "s1", self.repo, "idle", [ask])
        (row,) = self._read()["sessions"]
        self.assertEqual((row["state"], row["pendingQuestion"]), ("waiting", "Which one?"))
        self.assertEqual(row["pendingTool"], "AskUserQuestion")
        self.assertNotIn(SECRET, json.dumps(row))
        answer = {"type": "user", "timestamp": _ts(4), "message": {"content": [
            {"type": "tool_result", "tool_use_id": "q1", "content": SECRET}]}}
        self._session(1, "s1", self.repo, "idle", [ask, answer])
        (row,) = self._read()["sessions"]
        self.assertEqual((row["state"], row["pendingQuestion"]), ("idle", None))
        self.assertIsNone(row["pendingTool"])

    def test_plan_approval_is_pending_as_plan(self):
        self._session(1, "s1", self.repo, "idle", [
            {"type": "assistant", "timestamp": _ts(1), "message": {"content": [
                {"type": "tool_use", "id": "p1", "name": "ExitPlanMode",
                 "input": {"plan": SECRET}}]}}])
        (row,) = self._read()["sessions"]
        self.assertEqual((row["state"], row["pendingQuestion"]), ("waiting", "plan"))
        self.assertEqual(row["pendingTool"], "ExitPlanMode")

    def test_activity_is_per_minute_oldest_first(self):
        self._session(1, "s1", self.repo, "busy", [
            {"type": "user", "timestamp": _ts(0.5)}, {"type": "assistant", "timestamp": _ts(0.2)},
            {"type": "user", "timestamp": _ts(10.5)}, {"type": "user", "timestamp": _ts(90)}])
        act = self._read()["sessions"][0]["activity"]
        self.assertEqual(len(act), 60)
        self.assertEqual((act[59], act[49], sum(act)), (2, 1, 3))

    def test_subagents_type_window_and_active(self):
        self._session(1, "s1", self.repo, "busy", [{"type": "user", "timestamp": _ts(1)}])
        sub = self.root / "projects" / encode_cwd(self.repo) / "s1" / "subagents"
        _write(sub / "agent-a.jsonl", [{"type": "assistant", "timestamp": _ts(20)},
                                       {"type": "assistant", "timestamp": _ts(0.5)}])
        (sub / "agent-a.meta.json").write_text(json.dumps({"agentType": "x:y", "model": SECRET}))
        _write(sub / "agent-old.jsonl", [{"type": "assistant", "timestamp": _ts(300)}])
        (row,) = self._read()["sessions"]
        self.assertEqual(row["subagents"], [{"agentType": "x:y", "start": "2026-10-16T11:40:00Z",
                                             "end": "2026-10-16T11:59:30Z", "active": True}])
        self.assertNotIn(SECRET, json.dumps(row))

    def test_dead_pid_is_skipped_and_cwd_filter_keeps_the_repository(self):
        self._session(9, "dead", self.repo, "idle", [])
        self._session(1, "s1", self.repo, "idle", [])
        self._session(2, "s2", self.other, "idle", [])
        self.assertEqual({r["sessionId"] for r in self._read()["sessions"]}, {"s1", "s2"})
        kept = self._read(cwds=[self.repo])["sessions"]
        self.assertEqual([r["sessionId"] for r in kept], ["s1"])

    def test_structured_identity_fields_drop_the_record_and_never_leak(self):
        self._session(1, "s1", self.repo, "idle", [])
        bad = {"sessionId": {"messagingSocketPath": SECRET}, "cwd": self.repo, "status": "idle"}
        for pid, patch in ((2, {"pid": 2}), (3, {"pid": 3, "cwd": [SECRET], "sessionId": "x"}),
                           (4, {"pid": True, "sessionId": "x", "cwd": self.repo}),
                           (5, {"pid": "5", "sessionId": "x", "cwd": self.repo})):
            _write(self.root / "sessions" / f"{pid}.json", [{**bad, **patch}])
        out = self._read()
        self.assertEqual([r["sessionId"] for r in out["sessions"]], ["s1"])
        self.assertNotIn(SECRET, json.dumps(out))

    def test_out_of_range_timestamp_becomes_null_and_keeps_other_sessions(self):
        self._session(1, "good", self.repo, "idle", [])
        for pid, value in ((2, 253402300800000), (3, 1e30), (4, float("inf")),
                           (5, float("nan")), (6, True)):
            _write(self.root / "sessions" / f"{pid}.json", [{
                "pid": pid, "sessionId": f"s{pid}", "cwd": self.repo, "status": "idle",
                "statusUpdatedAt": value}])
        rows = {r["sessionId"]: r for r in self._read()["sessions"]}
        self.assertEqual(len(rows), 6)
        self.assertIsNotNone(rows["good"]["statusSince"])
        for sid in ("s2", "s3", "s4", "s5", "s6"):
            self.assertIsNone(rows[sid]["statusSince"])

    def test_no_sessions_is_an_empty_result(self):
        (self.root / "sessions").mkdir()
        self.assertEqual(self._read()["sessions"], [])

    def test_transcripts_derive_from_the_configured_claude_root(self):
        waiting = [{"type": "assistant", "timestamp": _ts(1), "message": {"content": [
            {"type": "tool_use", "id": "q", "name": "AskUserQuestion",
             "input": {"questions": [{"question": "Pick?"}]}}]}}]
        self._session(os.getpid(), "s1", self.repo, "busy", waiting)
        here = mock.patch("os.getcwd", return_value=self.repo)
        here.start()
        self.addCleanup(here.stop)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()

        def run(env):
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cmd_live(SimpleNamespace(json=True, cwd=None)), 0)
            return json.loads(out.getvalue())["sessions"][0]

        only_root = {"QUENCHING_CLAUDE_ROOT": str(self.root)}
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QUENCHING_TRANSCRIPTS_ROOT", None)
            self.assertEqual(run(only_root)["pendingQuestion"], "Pick?")
        explicit = {**only_root, "QUENCHING_TRANSCRIPTS_ROOT": str(elsewhere)}
        self.assertIsNone(run(explicit)["pendingQuestion"])


class ForeignQuestionTest(unittest.TestCase):
    """Without `--cwd`, the list stays whole and the question of another repository is omitted."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "claude"
        self.repo = self.home / "work" / "repo"
        self.other = self.home / "work" / "other"
        self.nested = self.repo / "vendor" / "nested"
        self.sub = self.repo / "src"
        self.tree = self.home / "slot"
        for path in (self.repo, self.other, self.nested):
            (path / ".git").mkdir(parents=True)
        self.sub.mkdir()
        self.tree.mkdir()
        entry = self.repo / ".git" / "worktrees" / "slot"
        entry.mkdir(parents=True)
        (entry / "commondir").write_text("../..\n")
        (entry / "gitdir").write_text(f"{self.tree / '.git'}\n")
        (self.tree / ".git").write_text(f"gitdir: {entry}\n")
        env = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "QUENCHING_CLAUDE_ROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("QUENCHING_TRANSCRIPTS_ROOT", None)
        self.addCleanup(os.chdir, os.getcwd())
        for sid, cwd in (("own", self.repo), ("sub", self.sub), ("tree", self.tree),
                         ("nested", self.nested), ("other", self.other)):
            self._asking(sid, cwd, {"name": "AskUserQuestion", "input": {
                "questions": [{"question": f"{SECRET} {sid}?"}]}})

    def _asking(self, sid, cwd, tool):
        _write(self.root / "sessions" / f"{sid}.json", [
            {"pid": os.getpid(), "sessionId": sid, "cwd": str(cwd), "status": "idle"}])
        events = [{"type": "assistant", "timestamp": _ts(1), "message": {"content": [
            {"type": "tool_use", "id": "q", **tool}]}}] if tool else []
        _write(self.root / "projects" / encode_cwd(cwd) / f"{sid}.jsonl", events)

    def _run(self, here, *argv):
        os.chdir(here)
        args = build_parser().parse_args(["live", *argv])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(args.func(args), 0)
        return out.getvalue()

    def _rows(self, here, *argv):
        return {r["sessionId"]: r for r in json.loads(self._run(here, "--json", *argv))["sessions"]}

    def test_the_list_is_whole_and_only_the_foreign_question_is_omitted(self):
        for here in (self.repo, self.sub, self.tree):
            with self.subTest(here=here):
                rows = self._rows(here)
                self.assertEqual(set(rows), {"own", "sub", "tree", "nested", "other"})
                for sid in ("own", "sub", "tree"):
                    self.assertEqual(rows[sid]["pendingQuestion"], f"{SECRET} {sid}?")
                    self.assertIs(rows[sid]["questionOmitted"], False)
                for sid in ("nested", "other"):
                    self.assertIsNone(rows[sid]["pendingQuestion"])
                    self.assertIs(rows[sid]["questionOmitted"], True)
                    self.assertEqual((rows[sid]["state"], rows[sid]["pendingTool"]),
                                     ("waiting", "AskUserQuestion"))
                    self.assertNotIn(SECRET, json.dumps(rows[sid]))

    def test_outside_a_repository_only_the_exact_directory_shows_its_question(self):
        rows = self._rows(self.home / "work")
        self.assertEqual({sid for sid, r in rows.items() if r["questionOmitted"]}, set(rows))
        self._asking("loose", self.home / "work", {"name": "ExitPlanMode", "input": {}})
        row = self._rows(self.home / "work")["loose"]
        self.assertEqual((row["pendingQuestion"], row["questionOmitted"]), ("plan", False))

    def test_a_foreign_session_with_no_question_omits_nothing(self):
        self._asking("other", self.other, None)
        row = self._rows(self.repo)["other"]
        self.assertEqual((row["pendingQuestion"], row["questionOmitted"], row["state"]),
                         (None, False, "idle"))

    def test_an_explicit_cwd_shows_that_repository(self):
        rows = self._rows(self.repo, "--cwd", str(self.other))
        self.assertEqual(set(rows), {"other"})
        self.assertEqual((rows["other"]["pendingQuestion"], rows["other"]["questionOmitted"]),
                         (f"{SECRET} other?", False))

    def _assert_nested_omitted(self, rows):
        self.assertEqual(set(rows), {"own", "sub", "tree", "nested"})
        for sid in ("own", "sub", "tree"):
            self.assertEqual(rows[sid]["pendingQuestion"], f"{SECRET} {sid}?")
            self.assertFalse(rows[sid].get("questionOmitted", False))
        self.assertIsNone(rows["nested"]["pendingQuestion"])
        self.assertIs(rows["nested"]["questionOmitted"], True)
        self.assertEqual((rows["nested"]["state"], rows["nested"]["pendingTool"]),
                         ("waiting", "AskUserQuestion"))

    def test_an_explicit_cwd_omits_the_question_of_a_nested_repository(self):
        for cwd in (self.repo, self.sub, self.tree):
            with self.subTest(cwd=cwd):
                self._assert_nested_omitted(self._rows(self.other, "--cwd", str(cwd)))
        out = self._run(self.other, "--cwd", str(self.repo))
        self.assertNotIn(f"{SECRET} nested?", out)
        self.assertEqual(out.count("question omitted"), 1)

    def test_an_explicit_cwd_on_the_nested_repository_shows_its_question(self):
        rows = self._rows(self.repo, "--cwd", str(self.nested))
        self.assertEqual({sid: (r["pendingQuestion"], r["questionOmitted"])
                          for sid, r in rows.items()}, {"nested": (f"{SECRET} nested?", False)})

    def test_an_explicit_cwd_outside_any_repository_shows_what_lies_under_it(self):
        rows = self._rows(self.other, "--cwd", str(self.home / "work"))
        self.assertIn("nested", rows)
        for sid, row in rows.items():
            self.assertEqual((row["pendingQuestion"], row["questionOmitted"]),
                             (f"{SECRET} {sid}?", False))

    def test_the_worktree_read_omits_the_question_of_a_nested_repository(self):
        for here in (self.repo, self.tree):
            with self.subTest(here=here):
                live_rows, _ = _worktree_read(self.root, self.root / "projects", str(here))
                self._assert_nested_omitted({r["sessionId"]: r for r in live_rows["sessions"]})

    def test_a_worktree_that_lost_its_git_file_does_not_lift_the_omission(self):
        (self.tree / ".git").unlink()
        live_rows, trees = _worktree_read(self.root, self.root / "projects", str(self.repo))
        self.assertIn(str(self.tree), [w["path"] for w in trees])
        rows = {r["sessionId"]: r for r in live_rows["sessions"]}
        self.assertEqual(rows["own"]["pendingQuestion"], f"{SECRET} own?")
        self.assertIsNone(rows["nested"]["pendingQuestion"])

    def test_the_cost_ignores_the_worktree_count_and_is_paid_only_for_a_pending_question(self):
        with mock.patch("quenching.session.worktrees._common_dir", return_value="x") as common:
            for cwds in ([str(self.repo), str(self.tree)],
                         [str(self.repo), str(self.tree), *[str(self.home / f"w{i}") for i in range(9)]]):
                common.reset_mock()
                read_live(self.root, cwds=cwds, asked=str(self.repo))
                self.assertEqual(common.call_count, 2 * 3)  # `own` is the asked directory itself
            for sid, cwd in (("own", self.repo), ("sub", self.sub), ("tree", self.tree),
                             ("nested", self.nested)):
                self._asking(sid, cwd, None)
            common.reset_mock()
            read_live(self.root, cwds=[str(self.repo), str(self.tree)])
            common.assert_not_called()

    def test_the_text_output_says_the_question_was_omitted(self):
        out = self._run(self.repo)
        self.assertNotIn(f"{SECRET} other?", out)
        self.assertIn(f"{SECRET} own?", out)
        self.assertEqual(out.count("question omitted: outside this repository"), 2)
        self.assertIn("5 live session(s)", out)

    def test_the_worktree_read_keeps_its_rows(self):
        os.chdir(self.other)
        live_rows, _ = _worktree_read(self.root, self.root / "projects", str(self.repo))
        rows = {r["sessionId"]: r for r in live_rows["sessions"]}
        self.assertEqual(rows["own"]["pendingQuestion"], f"{SECRET} own?")
        self.assertEqual(set(rows["own"]), FIELDS)

    def _shown(self, rows):
        for row in rows.values():
            if row["pendingQuestion"] is None:
                self.assertIs(row["questionOmitted"], True)
        return {sid for sid, row in rows.items() if row["pendingQuestion"]}

    def _everywhere(self, asked):
        """The rows of `asked` by the worktree read and by the command, which must agree."""
        live_rows, _ = _worktree_read(self.root, self.root / "projects", str(asked))
        rows = {r["sessionId"]: r for r in live_rows["sessions"]}
        command = self._rows(self.other, "--cwd", str(asked))
        self.assertEqual((set(command), self._shown(command)), (set(rows), self._shown(rows)))
        return rows

    def test_an_unreadable_git_file_under_the_repository_never_takes_the_list_down(self):
        foreign = os.fsencode(self.home) + b"/proje\xe7o/.git/worktrees/ext"
        (self.nested / ".git").rmdir()
        for name, content in (("latin-1", b"gitdir: " + foreign + b"\n"),
                              ("null byte", b"gitdir: /a\0b\n"), ("noise", b"\xff\xfe\x00"),
                              ("empty", b"")):
            with self.subTest(name):
                (self.nested / ".git").write_bytes(content)
                rows = self._everywhere(self.repo)
                self.assertEqual(set(rows), {"own", "sub", "tree", "nested"})
                self.assertEqual(self._shown(rows), {"own", "sub", "tree"})
                bare = self._rows(self.repo)
                self.assertEqual(set(bare), {"own", "sub", "tree", "nested", "other"})
                self.assertEqual(self._shown(bare), {"own", "sub", "tree"})

    def test_an_unreadable_commondir_never_takes_the_list_down(self):
        entry = self.home / "far" / ".git" / "worktrees" / "ext"
        entry.mkdir(parents=True)
        (self.nested / ".git").rmdir()
        (self.nested / ".git").write_text(f"gitdir: {entry}\n")
        for content in (b"/x/proje\xe7o/.git\n", b"../..\0\n", b"\xff"):
            with self.subTest(content):
                (entry / "commondir").write_bytes(content)
                rows = self._everywhere(self.repo)
                self.assertEqual(set(rows), {"own", "sub", "tree", "nested"})
                self.assertEqual(self._shown(rows), {"own", "sub", "tree"})
                self.assertEqual(self._shown(self._rows(self.repo)), {"own", "sub", "tree"})

    def test_a_linked_worktree_on_a_path_that_is_not_utf8_shows_its_question(self):
        try:
            tree = Path(os.fsdecode(os.fsencode(self.home) + b"/proje\xe7o"))
            tree.mkdir()
        except (OSError, UnicodeError):
            # Windows names are UTF-16: a byte name that is not UTF-8 does not decode there.
            self.skipTest("this file system refuses a name that is not UTF-8")
        entry = self.repo / ".git" / "worktrees" / "latin"
        entry.mkdir()
        (entry / "commondir").write_text("../..\n")
        (entry / "gitdir").write_bytes(os.fsencode(tree) + b"/.git\n")
        (tree / ".git").write_text(f"gitdir: {entry}\n")
        self._asking("latin", tree, {"name": "ExitPlanMode", "input": {}})
        for asked in (self.repo, tree):
            with self.subTest(asked=asked):
                self.assertEqual(self._shown(self._everywhere(asked)), {"own", "sub", "tree", "latin"})
        self.assertIn("latin", self._shown(self._rows(self.repo)))

    def test_a_worktree_folder_that_became_another_repository_is_omitted(self):
        (self.tree / ".git").unlink()
        (self.tree / ".git").mkdir()
        rows = self._everywhere(self.repo)
        self.assertEqual(set(rows), {"own", "sub", "tree", "nested"})
        self.assertEqual(self._shown(rows), {"own", "sub"})

    def test_a_worktree_without_its_git_file_inside_the_nested_repository_is_omitted(self):
        inner = self.nested / "wt"
        inner.mkdir()
        entry = self.repo / ".git" / "worktrees" / "inner"
        entry.mkdir()
        (entry / "commondir").write_text("../..\n")
        (entry / "gitdir").write_text(f"{inner / '.git'}\n")
        self._asking("inner", inner, {"name": "ExitPlanMode", "input": {}})
        rows = self._everywhere(self.repo)
        self.assertEqual(set(rows), {"own", "sub", "tree", "nested", "inner"})
        self.assertEqual(self._shown(rows), {"own", "sub", "tree"})

    def test_a_recorded_directory_no_path_can_be_is_skipped(self):
        # NTFS accepts a lone surrogate (WTF-16), so there it is a path and the session is listed.
        for cwd in ("/a\0b",) + (() if os.name == "nt" else ("/a\ud800",)):
            with self.subTest(repr(cwd)):
                _write(self.root / "sessions" / "odd.json", [
                    {"pid": os.getpid(), "sessionId": "odd", "cwd": cwd, "status": "idle"}])
                self.assertEqual(set(self._rows(self.repo)), {"own", "sub", "tree", "nested", "other"})


class AliveWindows(unittest.TestCase):
    """`_alive_nt` sem tocar em kernel32: uma API falsa decide cada desfecho."""

    class Api:
        def __init__(self, handle=7, code=259, error=0):
            self.handle, self.code, self.error = handle, code, error
            self.closed = []

        def open(self, pid):
            return self.handle

        def exit_code(self, handle):
            return self.code

        def close(self, handle):
            self.closed.append(handle)

        def last_error(self):
            return self.error

    def test_processo_vivo_quando_o_codigo_e_still_active(self):
        api = self.Api(code=259)
        self.assertTrue(live._alive_nt(123, api))  # noqa: SLF001
        self.assertEqual(api.closed, [7])

    def test_processo_morto_quando_o_codigo_ja_saiu(self):
        self.assertFalse(live._alive_nt(123, self.Api(code=0)))  # noqa: SLF001

    def test_acesso_negado_conta_como_vivo(self):
        self.assertTrue(live._alive_nt(123, self.Api(handle=0, error=5)))  # noqa: SLF001

    def test_outro_erro_ao_abrir_conta_como_morto(self):
        self.assertFalse(live._alive_nt(123, self.Api(handle=0, error=87)))  # noqa: SLF001

    def test_falha_ao_ler_o_codigo_conta_como_vivo(self):
        self.assertTrue(live._alive_nt(123, self.Api(code=None)))  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()
