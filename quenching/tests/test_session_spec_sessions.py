import _paths  # noqa: F401
import json
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"))

from quenching.session import spec_sessions  # noqa: E402
from quenching.specs.commands import agent_time  # noqa: E402


def repository(path: pathlib.Path) -> str:
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return str(path)


class SignalTests(unittest.TestCase):
    def test_title_and_request_name_the_spec(self):
        self.assertEqual(spec_sessions.attribute(spec_sessions.title_ids("Build spec 12"), set()), "12")
        self.assertEqual(spec_sessions.attribute(spec_sessions.request_ids("on plan/13-x")), "13")

    def test_a_declared_spec_wins_over_a_branch_it_mentions(self):
        self.assertEqual(spec_sessions.request_ids("Spec: 5. In flight: plan/6-y"), {"5"})

    def test_signals_that_disagree_leave_no_owner(self):
        self.assertEqual(spec_sessions.attribute({"1"}, {"2"}), "")
        self.assertIsNone(spec_sessions.attribute(set(), set()))

    def test_a_child_inherits_only_when_it_has_no_signal(self):
        got = spec_sessions.inherit({"a": "1", "b": None, "c": "", "d": "2"},
                                    {"a": None, "b": "a", "c": "a", "d": "a"})
        self.assertEqual(got, {"a": "1", "b": "1", "c": "", "d": "2"})


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.repo = repository(self.root / "repo")
        other = repository(self.root / "other")
        gone = str(self.root / "repo-removed")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, directory TEXT, project_id TEXT, title TEXT);
            CREATE TABLE session_message (session_id TEXT, type TEXT, seq INT, data TEXT);""")
        self.db.executemany("INSERT INTO session_v2 VALUES (?,?,?,?,?)", [
            ("live", None, self.repo, "p1", "Build spec 7"),
            ("removed", None, gone, "p1", "anything"),
            ("scratch", "live", str(self.root), "global", None),
            ("elsewhere", None, other, "p2", "Build spec 7"),
            ("child-elsewhere", "live", other, "p2", None)])
        self.db.execute("INSERT INTO session_message VALUES ('removed', 'user', 1, ?)",
                        (json.dumps({"text": "Spec: 8"}),))

    def test_the_same_number_in_another_repository_stays_out(self):
        kept = spec_sessions.opencode_repository(self.db, {"session_v2"}, pathlib.Path(self.repo))
        self.assertEqual(kept, {"live", "removed", "scratch"})

    def test_title_prompt_and_inheritance_in_the_store(self):
        parents = {"live": None, "removed": None, "scratch": "live", "elsewhere": None}
        got = spec_sessions.opencode_specs(self.db, {"session_v2", "session_message"}, parents)
        self.assertEqual(got, {"live": "7", "removed": "8", "scratch": "7", "elsewhere": "7"})


class EvidenceTests(unittest.TestCase):
    def worked(self, name, args):
        return spec_sessions.call_specs(name, args)[0]

    def script(self, code):
        return self.worked("execute", {"code": code})

    def test_claim_worktree_and_task_are_evidence_by_any_route(self):
        self.assertEqual(self.script('const q = tools.quenching; await q.specs_external('
                                     '{verb:"claim_acquire", claim_id:"5"})'), {"5"})
        self.assertEqual(self.script("await tools.quenching.git_write({verb: 'worktree_acquire', "
                                     "branch: 'plan/6-x', spec: 6})"), {"6"})
        self.assertEqual(self.worked("mcp__quenching__specs_write",
                                                {"verb": "task", "spec": "7"}), {"7"})
        self.assertEqual(self.worked(
            "shell", {"command": "cd /repo && .agents/quenching/bin/cq specs task 8 --check 1.1"}), {"8"})

    def test_reading_searching_quoting_and_fixtures_are_not_evidence(self):
        self.assertEqual(self.script('await tools.quenching.specs_read({verb:"status", spec:"5"})'), set())
        for command in ('grep -rn "cq specs claim acquire 5" .', "cat <<'E'\ncq specs task 5\nE"):
            self.assertEqual(self.worked("shell", {"command": command}), set(), command)

    def test_reading_a_record_through_the_mcp_is_not_recording_it(self):
        def recorded(tail):
            code = f'await tools.quenching.specs_write({{verb: "record", spec: "9", name: "run"{tail}}})'
            return spec_sessions.call_specs("execute", {"code": code})[1]

        for args in ({"verb": "record", "spec": "9", "name": "run"},
                     {"verb": "record", "spec": "9", "name": "run", "fields": {}}):
            self.assertEqual(spec_sessions.call_specs("quenching_specs_write", args)[1], set())
        self.assertEqual(recorded(""), set())
        for tail in (', fields: {state: "done"}', ', by: "session"', ", fields"):
            self.assertEqual(recorded(tail), {"9"}, tail)

    def test_evidence_beats_mention_two_specs_and_a_verifier_stay_unmeasured(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE session_v2 (id TEXT, agent TEXT, title TEXT);
            CREATE TABLE session_message (session_id TEXT, type TEXT, seq INT, data TEXT);
            CREATE TABLE session_part (session_id TEXT, data TEXT);""")
        rows = [("worker", "quenching-spec-runner", "Construir 1"), ("two", "build", "Build spec 1"),
                ("errored", "build", "Build spec 3"), ("check", "quenching-spec-verifier", "Verify"),
                ("under", "general", "a child of the verifier")]
        db.executemany("INSERT INTO session_v2 VALUES (?,?,?)", rows)
        db.execute("INSERT INTO session_message VALUES ('check', 'user', 1, ?)",
                   (json.dumps({"text": "Spec: 1"}),))

        def claim(sid, spec, status="completed"):
            db.execute("INSERT INTO session_part VALUES (?, ?)", (sid, json.dumps({
                "type": "tool", "name": "quenching_specs_external",
                "state": {"status": status, "input": {"verb": "claim_acquire", "claim_id": spec}}})))

        claim("worker", "1")
        claim("two", "1")
        claim("two", "2")
        claim("errored", "4", "error")
        parents = {sid: None for sid, _, _ in rows} | {"under": "check"}
        got = spec_sessions.opencode_specs(db, {"session_v2", "session_message", "session_part"}, parents)
        self.assertEqual(got, {"worker": "1", "two": "", "errored": "3", "check": "", "under": ""})


class ConductorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.repo, self.other = repository(root / "repo"), repository(root / "other")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, directory TEXT, title TEXT);
            CREATE TABLE session_message (session_id TEXT, type TEXT, seq INT, data TEXT);
            CREATE TABLE session_part (session_id TEXT, data TEXT);""")
        self.parents = {}

    def session(self, sid, parent=None, agent="build", prompt=None):
        self.parents[sid] = parent
        self.db.execute("INSERT INTO session_v2 VALUES (?,?,?,?,NULL)", (sid, parent, agent, self.repo))
        if prompt:
            self.db.execute("INSERT INTO session_message VALUES (?, 'user', 1, ?)",
                            (sid, json.dumps({"text": prompt})))

    def call(self, sid, name, **args):
        self.db.execute("INSERT INTO session_part VALUES (?, ?)", (sid, json.dumps(
            {"type": "tool", "name": name, "state": {"status": "completed", "input": args}})))

    def claim(self, sid, spec, **more):
        self.call(sid, "quenching_specs_external", verb="claim_acquire", claim_id=spec, **more)

    def specs(self):
        return spec_sessions.opencode_specs(
            self.db, {"session_v2", "session_message", "session_part"}, self.parents,
            pathlib.Path(self.repo))

    def test_a_session_that_launched_work_on_another_spec_is_not_a_builder(self):
        for sid, spec in (("builds", "2"), ("checks", "1")):
            self.session(sid)
            self.claim(sid, "1")
            if spec == "2":
                self.session("child", sid, "quenching-spec-runner")
                self.claim("child", spec)
            else:
                self.session("own-check", sid, "quenching-spec-verifier", "Spec: 1")
        self.session("lead")
        self.claim("lead", "1")
        self.session("check", "lead", "quenching-spec-verifier", "Spec: 3")
        self.session("loose", "lead", "explore")
        got = self.specs()
        self.assertEqual((got["builds"], got["child"], got["checks"], got["lead"], got["loose"]),
                         ("", "2", "1", "", ""))

    def test_merging_or_recording_for_another_spec_is_not_building(self):
        self.session("merges")
        self.claim("merges", "1")
        self.call("merges", "quenching_git_external", verb="pr_merge", url="u", spec="2")
        self.session("records")
        self.claim("records", "1")
        self.call("records", "execute", code='const other = "2"; await tools.quenching.specs_write('
                  '{verb: "record", spec: other, name: "run", fields: {state: "done"}})')
        self.session("own")
        self.claim("own", "1")
        self.call("own", "shell", command="cq specs record 1 run --field state=done")
        got = self.specs()
        self.assertEqual((got["merges"], got["records"], got["own"]), ("", "", "1"))

    def test_reading_a_record_of_another_spec_is_not_recording_it(self):
        self.session("reads")
        self.claim("reads", "1")
        self.call("reads", "shell", command="cq specs record 2 branch --json && cq specs record 2 pr")
        for sid, command in (("set", "cq specs record 2 run --set state=done"),
                             ("by", "cq specs record 2 approved --by human"),
                             ("loose", "cq specs record 2 run state=done"),
                             ("wrapped", "cq specs record 2 run \\\n  --field state=done")):
            self.session(sid)
            self.claim(sid, "1")
            self.call(sid, "shell", command=command)
        got = self.specs()
        self.assertEqual((got["reads"], got["set"], got["by"], got["loose"], got["wrapped"]),
                         ("1", "", "", "", ""))

    def test_a_command_continued_on_the_next_line_is_one_command(self):
        for sid, command in (("acquire", "cq git worktree acquire --branch b \\\n  --spec 2"),
                             ("claim", "cq specs claim acquire \\\n  2"),
                             ("merge", "cq git pr merge --url u \\\n  --spec 2"),
                             ("argument", "echo \\\ncq specs claim acquire 3")):
            self.session(sid)
            if sid == "merge":
                self.claim(sid, "1")
            self.call(sid, "shell", command=command)
        got = self.specs()
        self.assertEqual((got["acquire"], got["claim"], got["merge"], got["argument"]), ("2", "2", "", ""))

    def test_a_comment_ending_in_a_backslash_does_not_hide_the_next_command(self):
        for command in ("# note \\\ncq specs claim acquire 1", "echo x # it's \\\ncq specs claim acquire 1",
                        "echo x \\\\\ncq specs claim acquire 1", "echo $# \"#\" && \\\ncq specs claim acquire 1"):
            self.assertEqual(spec_sessions.call_specs("shell", {"command": command})[0], {"1"}, command)

    def test_a_continued_line_inside_quotes_is_no_command(self):
        for command in ('echo "x; cq specs claim acquire \\\n1"', "echo 'x; cq specs claim acquire \\\n1'",
                        "echo $'it\\'s; cq specs claim acquire \\\n1'",
                        'echo "a \\\ncq specs claim acquire 1"'):
            self.assertEqual(spec_sessions.call_specs("shell", {"command": command})[0], set(), command)

    def test_a_call_aimed_at_another_repository_is_no_evidence(self):
        aimed = {
            "root": ("quenching_specs_external",
                     {"verb": "claim_acquire", "claim_id": "1", "root": self.other}),
            "script": ("execute", {"code": f'const root="{self.other}"; await tools.quenching.'
                                           'specs_external({verb:"claim_acquire", claim_id:"1", root})'}),
            "cd": ("shell", {"command": f"cd {self.other} && cq specs claim acquire 1"}),
            "variable": ("shell", {"command": f"W={self.other}; cd \"$W\" && cq specs claim acquire 1"}),
            "flag": ("shell", {"command": f"cq --root {self.other} specs task 1 --check 1.1"}),
        }
        for sid, (name, args) in aimed.items():
            self.session(sid)
            self.call(sid, name, **args)
        self.session("home")
        self.call("home", "shell", command=f"cd {self.repo} && cq specs claim acquire 1")
        got = self.specs()
        self.assertEqual(got, {sid: "" for sid in aimed} | {"home": "1"})

    def test_a_call_from_a_removed_slot_of_this_repository_is_still_evidence(self):
        slot = f"{self.repo}-slot-3"
        for sid, root in (("slot", slot), ("folder", f"{slot}/quenching"), ("gone", f"{self.repo}-gone"),
                          ("theirs", f"{self.other}-slot-3")):
            self.session(sid)
            self.claim(sid, "1", root=root)
        got = self.specs()
        self.assertEqual((got["slot"], got["folder"], got["gone"], got["theirs"]), ("1", "1", "", ""))
        self.assertTrue(agent_time._ran_in(slot, pathlib.Path(self.repo), {}))
        self.assertFalse(agent_time._ran_in(f"{self.repo}-gone", pathlib.Path(self.repo), {}))


class ClaudeTests(unittest.TestCase):
    def transcript(self, *records):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = pathlib.Path(tmp.name) / "s.jsonl"
        path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n")
        return path

    def test_title_and_branch(self):
        path = self.transcript({"type": "custom-title", "customTitle": "Build spec 3"},
                               {"type": "user", "gitBranch": "plan/3-x", "message": {"content": "go"}})
        self.assertEqual(spec_sessions.claude_spec(path), "3")

    def test_a_session_on_two_spec_branches_has_no_owner(self):
        path = self.transcript({"type": "assistant", "gitBranch": "plan/3-x"},
                               {"type": "assistant", "gitBranch": "plan/4-y"})
        self.assertEqual(spec_sessions.claude_spec(path), "")

    def test_a_launched_subagent_for_another_spec_counts_and_its_branch_does_not(self):
        ran = {"cwd": "/nowhere", "type": "user", "gitBranch": "plan/9-other"}
        main = self.transcript({"type": "user", "message": {"content": "Spec: 3"}})
        children = main.parent / main.stem / "subagents"
        children.mkdir(parents=True)
        (children / "agent-a.jsonl").write_text(json.dumps(ran | {"message": {"content": "do not touch plan/8-x"}}))
        self.assertEqual(spec_sessions.claude_spec(main), "3")
        (children / "agent-b.jsonl").write_text(json.dumps(ran | {"message": {"content": "Spec: 4"}}))
        self.assertEqual(spec_sessions.claude_spec(main), "")


if __name__ == "__main__":
    unittest.main()
