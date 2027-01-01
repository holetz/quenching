"""`cq specs mcp` — the MCP read surface over stdio, a second port of the CLI's own core.

The protocol is driven twice: through a real subprocess pipe (stdout must carry JSON-RPC lines
only), and in-process against the memory backend for the tools, where the store is the fake the
rest of the specs suite uses.
"""
import io
import json
from datetime import date
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import server
from quenching.specs import backends as backends_mod
from quenching.specs import mcp
from quenching.specs.backends.memory import MemoryBackend
from _bare_store import BareStore

CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"
DOC = ("---\ntitle: {title}\ndate: 2026-01-01\n---\n\n## Problem\n\n{problem}\n\n"
       "## Tasks\n\n### 1. First\n\n- [x] 1.1 one\n- [ ] 1.2 two\n")
TOOL_NAMES = {"specs_list", "specs_status", "specs_show", "specs_section", "specs_next",
              "specs_epic_progress"}
WRITE_NAMES = {"specs_create", "specs_section_write", "specs_record", "specs_task",
               "specs_epic_add", "specs_link_add", "specs_link_remove", "specs_link_move", "specs_discover",
               "specs_promote", "specs_push"}
WRITE_VERBS = {"new", "section --write", "record", "task", "discover", "promote", "migrate",
               "serve", "release", "verification", "title", "tags", "push"}


def rpc(request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


class Stdio(unittest.TestCase):
    """The real process: only protocol lines on stdout, a notification gets no reply."""

    def test_the_pipe_carries_json_rpc_lines_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            lines = [rpc(1, "initialize", {"protocolVersion": "2025-06-18"}),
                     {"jsonrpc": "2.0", "method": "notifications/initialized"},
                     rpc(2, "tools/list"), rpc(3, "nope")]
            run = subprocess.run(
                [sys.executable, str(CQ), "--root", tmp, "specs", "mcp"],
                input="\n".join(json.dumps(m) for m in lines) + "\nnot json\n",
                capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        replies = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, None])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual({t["name"] for t in replies[1]["result"]["tools"]},
                         {"specs_read", "specs_write", "specs_external"})
        self.assertEqual(replies[2]["error"]["code"], -32601)
        self.assertEqual(replies[3]["error"]["code"], -32700)


class Protocol(unittest.TestCase):
    def test_initialize_falls_back_to_a_supported_version(self):
        reply = mcp.handle(rpc(1, "initialize", {"protocolVersion": "1999-01-01"}), "/x")
        self.assertEqual(reply["result"]["protocolVersion"], mcp.PROTOCOL_VERSIONS[0])
        self.assertEqual(set(reply["result"]["capabilities"]), {"tools", "resources"})
        self.assertEqual(reply["result"]["capabilities"]["resources"],
                         {"subscribe": False, "listChanged": False})

    def test_a_notification_gets_no_reply_and_ping_answers(self):
        self.assertIsNone(mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, "/x"))
        self.assertEqual(mcp.handle(rpc(7, "ping"), "/x")["result"], {})

    def test_an_unknown_tool_is_a_protocol_error(self):
        reply = mcp.handle(rpc(1, "tools/call", {"name": "specs_run", "arguments": {}}), "/x")
        self.assertEqual(reply["error"]["code"], -32602)

    def test_reads_are_read_only_writes_are_not_and_no_tool_takes_a_confirm_flag(self):
        listed = mcp.handle(rpc(1, "tools/list"), "/x")["result"]["tools"]
        self.assertEqual({t["name"] for t in listed}, TOOL_NAMES | WRITE_NAMES)
        for tool in listed:
            self.assertEqual(tool["annotations"]["readOnlyHint"], tool["name"] in TOOL_NAMES)
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
            self.assertNotIn("confirm", tool["inputSchema"]["properties"])

    def test_no_tool_builds_a_write_verb(self):
        samples = {"specs_list": {}, "specs_status": {"spec": 1}, "specs_show": {"spec": 1},
                   "specs_section": {"spec": 1, "headings": "Problem"}, "specs_next": {},
                   "specs_epic_progress": {"epic": 1}}
        for name, args in samples.items():
            argv = TOOLS_BUILD(name, args)
            self.assertNotIn("--write", argv)
            self.assertNotIn(argv[0], WRITE_VERBS, name)


def TOOLS_BUILD(name, args):
    return mcp.TOOLS[name][2](args)


class Arguments(unittest.TestCase):
    def test_an_argument_that_looks_like_a_flag_is_refused_before_the_core_runs(self):
        for name, args in (("specs_status", {"spec": "--help"}),
                           ("specs_section", {"spec": 1, "headings": "--write"}),
                           ("specs_show", {"spec": 1, "tasks": ["--full"]}),
                           ("specs_status", {"spec": "1;rm"}), ("specs_status", {})):
            payload, failed = mcp.call_tool(name, args, "/x")
            self.assertTrue(failed, (name, args))
            self.assertEqual(payload["code"], "mcp-bad-arguments")

    def test_every_tool_refuses_an_argument_its_schema_does_not_declare(self):
        for name in (*mcp.TOOLS, *mcp.WRITES):
            payload, failed = mcp.call_tool(name, {"spec": 1, "bogusArg": True}, "/x")
            self.assertTrue(failed, name)
            self.assertEqual(payload["code"], "mcp-bad-arguments", name)
            self.assertIn("bogusArg", payload["message"], name)
            self.assertIn("reload the MCP server", payload["message"], name)

    def test_an_argument_the_schema_declares_is_not_refused_as_unknown(self):
        payload, _ = mcp.call_tool("specs_status", {"spec": "--help", "root": "/x"}, "/x")
        self.assertNotIn("unknown argument", payload.get("message", ""))

    def test_section_needs_exactly_one_of_headings_or_moment(self):
        for args in ({"spec": 1}, {"spec": 1, "headings": "Problem", "moment": "build"}):
            self.assertTrue(mcp.call_tool("specs_section", args, "/x")[1])

    def test_section_headings_list_becomes_the_cli_comma_argument(self):
        self.assertEqual(TOOLS_BUILD("specs_section", {"spec": 1, "headings": ["Problem", "Tasks"]}),
                         ["section", "1", "Problem,Tasks"])

    def test_section_headings_json_string_is_read_as_the_list(self):
        self.assertEqual(TOOLS_BUILD("specs_section", {"spec": 1, "headings": '["Problem", "Tasks"]'}),
                         ["section", "1", "Problem,Tasks"])
        self.assertEqual(TOOLS_BUILD("specs_section", {"spec": 1, "headings": '["Problem"]'}),
                         ["section", "1", "Problem"])

    def test_section_headings_json_string_keeps_the_list_refusals(self):
        for headings in ('["A,B"]', '["Problem", "--write"]', '[1.5]', '[]'):
            payload, failed = mcp.call_tool("specs_section", {"spec": 1, "headings": headings}, "/x")
            self.assertTrue(failed, headings)
            self.assertEqual(payload["code"], "mcp-bad-arguments", headings)

    def test_section_headings_non_list_bracket_string_stays_a_single_heading(self):
        self.assertEqual(TOOLS_BUILD("specs_section", {"spec": 1, "headings": "[abc"}),
                         ["section", "1", "[abc"])

    def test_section_heading_singular_is_the_headings_string(self):
        self.assertEqual(TOOLS_BUILD("specs_section", {"spec": 1, "heading": "Problem"}),
                         ["section", "1", "Problem"])
        args = {"spec": 1, "heading": "Problem", "headings": "Tasks"}
        self.assertTrue(mcp.call_tool("specs_section", args, "/x")[1])

    def test_section_headings_list_refuses_a_bad_item(self):
        for headings in (["Problem", "--write"], ["Problem", ""], ["A,B"], [1.5], ["x"] * 14, []):
            payload, failed = mcp.call_tool("specs_section", {"spec": 1, "headings": headings}, "/x")
            self.assertTrue(failed, headings)
            self.assertEqual(payload["code"], "mcp-bad-arguments", headings)


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-mcp-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for title in ("Alpha", "Beta", "Gamma"):
            self.backend.create_spec("plans", DOC.format(title=title, problem="Something."))
        self.backend.create_spec("plans", DOC.format(title="Big", problem="word " * 20000))

    def call(self, name, args=None):
        payload, failed = mcp.call_tool(name, args or {}, self.tmp)
        return payload, failed

    def test_a_read_is_an_error_only_above_findings(self):
        for code, expected in ((1, False), (2, True)):
            answer = (code, {"ok": False, "findings": []}, "")
            with self.subTest(code), mock.patch.object(mcp, "run_core", return_value=answer):
                payload, failed = self.call("specs_status", {"spec": 1})
                self.assertIs(failed, expected)
                self.assertFalse(payload["ok"])

    def test_list_pages_with_a_next_offset(self):
        payload, failed = self.call("specs_list", {"limit": 3})
        self.assertFalse(failed)
        self.assertEqual((payload["returned"], payload["count"], payload["nextOffset"]), (3, 4, 3))
        payload, _ = self.call("specs_list", {"limit": 3, "offset": 3})
        self.assertEqual((payload["returned"], payload["nextOffset"]), (1, None))

    def test_status_names_the_stage_and_carries_no_section_body(self):
        payload, failed = self.call("specs_status", {"spec": 1})
        self.assertFalse(failed)
        self.assertEqual(payload["id"], 1)
        self.assertNotIn("Something.", json.dumps(payload))

    def test_status_fields_returns_only_the_asked_paths(self):
        payload, failed = self.call("specs_status", {"spec": 1, "fields": ["tasks.checked"]})
        self.assertFalse(failed, payload)
        self.assertEqual(payload, {"id": 1, "tasks.checked": 1})
        payload, failed = self.call("specs_status", {"specs": [1, 42], "fields": ["stage"]})
        self.assertFalse(failed, payload)
        self.assertEqual([sorted(row) for row in payload["specs"]],
                         [["id", "stage"], ["found", "id"]])
        payload, failed = self.call("specs_status", {"spec": 1, "fields": "tasks.checked, id"})
        self.assertFalse(failed, payload)
        self.assertEqual(payload, {"id": 1, "tasks.checked": 1})
        for bad in ("", "stage,", "--help", '["stage"', [], ["--help"], ["stage,id"]):
            payload, failed = self.call("specs_status", {"spec": 1, "fields": bad})
            self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]), bad)

    def test_section_heading_takes_a_list_as_headings_does(self):
        for value in (["Problem"], '["Problem"]'):
            self.assertEqual(mcp._section({"spec": 1, "heading": value}),
                             ["section", "1", "Problem"], value)
        for bad in ([], ["a,b"]):
            payload, failed = self.call("specs_section", {"spec": 1, "heading": bad})
            self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]), bad)

    def test_epic_progress_reads_spec_as_epic(self):
        with mock.patch.object(mcp, "run_core", return_value=(0, {"ok": True}, "")) as core:
            payload, failed = self.call("specs_epic_progress", {"spec": 1})
        self.assertFalse(failed, payload)
        self.assertEqual(core.call_args.args[0], ["status", "--epic", "1"])
        payload, failed = self.call("specs_epic_progress", {"spec": 1, "epic": 2})
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))

    def canonical(self, name, args):
        payload, failed = self.call(name, args)
        self.assertFalse(failed, (name, args, payload))
        return payload.pop("canonicalCall", None), payload

    def test_a_single_meaning_section_read_answers_as_section_and_names_the_call(self):
        wanted, _ = self.call("specs_section", {"spec": 1, "headings": ["Problem"]})
        call = 'specs_read(verb="section", spec=1, headings=["Problem"])'
        for name in ("specs_show", "specs_read", "specs_section_read", "specs_get",
                     "specs_section"):
            for key in ("section", "sections", "heading", "headings", "name"):
                if name == "specs_section" and key in ("heading", "headings"):
                    continue
                for value in ("Problem", ["Problem"], '["Problem"]'):
                    self.assertEqual((call, wanted),
                                     self.canonical(name, {"spec": 1, key: value}), (name, key))

    def test_a_moment_reads_as_section_under_the_read_aliases(self):
        wanted, _ = self.call("specs_section", {"spec": 1, "moment": "build"})
        for name in ("specs_show", "specs_read", "specs_section_read", "specs_get"):
            call, got = self.canonical(name, {"spec": 1, "moment": "build"})
            self.assertEqual(wanted, got, name)
            self.assertEqual('specs_read(verb="section", spec=1, moment="build")', call)

    def test_read_without_a_section_answers_as_show(self):
        for args in ({"spec": 1}, {"spec": 1, "full": True}, {"spec": 1, "tasks": ["1.2"]}):
            wanted, _ = self.call("specs_show", args)
            call, got = self.canonical("specs_read", args)
            self.assertEqual(wanted, got, args)
            self.assertIn('specs_read(verb="show", spec=1', call)

    def test_a_contradiction_or_an_ambiguous_read_is_refused_with_the_ready_call(self):
        ready = 'specs_read(verb="section", spec=1, headings=["Problem", "Tasks"])'
        for name, args in (("specs_show", {"sections": "Problem", "heading": "Tasks"}),
                           ("specs_section", {"name": "Problem", "headings": ["Tasks"]}),
                           ("specs_read", {"section": "Problem", "name": "Tasks"})):
            payload, failed = self.call(name, {"spec": 1, **args})
            self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]), name)
            self.assertIn(ready if "sections" not in args else "Tasks", payload["message"], args)
            self.assertIn('specs_read(verb="section", spec=1', payload["message"], args)
        for extra in ({"full": True}, {"tasks": ["1.2"]}):
            payload, failed = self.call("specs_show", {"spec": 1, "section": "Problem", **extra})
            self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]), extra)
            self.assertIn('specs_read(verb="section", spec=1, headings=["Problem"])',
                          payload["message"])
        for name in ("specs_section_read", "specs_get"):
            payload, failed = self.call(name, {"spec": 1})
            self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]), name)
            self.assertIn('specs_read(verb="show", spec=1)', payload["message"])

    def test_show_returns_the_map_or_only_the_named_task(self):
        payload, _ = self.call("specs_show", {"spec": 1})
        self.assertEqual(payload["view"], "index")
        payload, _ = self.call("specs_show", {"spec": 1, "tasks": ["1.2"]})
        self.assertEqual([t["id"] for t in payload["tasks"]], ["1.2"])

    def test_show_full_returns_the_same_payload_as_the_cli_and_refuses_tasks_with_it(self):
        payload, failed = self.call("specs_show", {"spec": 1, "full": True})
        self.assertFalse(failed)
        self.assertEqual(payload["view"], "full")
        self.assertIn("## Problem", payload["document"])
        self.assertEqual(payload["lines"], len(payload["document"].splitlines()))
        payload, failed = self.call("specs_show", {"spec": 1, "full": True, "tasks": ["1.2"]})
        self.assertTrue(failed)
        self.assertEqual(payload["code"], "mcp-bad-arguments")
        payload, failed = self.call("specs_show", {"spec": 1, "full": "yes"})
        self.assertTrue(failed)

    def test_section_reads_the_named_headings(self):
        payload, failed = self.call("specs_section", {"spec": 1, "headings": "Problem,Tasks"})
        self.assertFalse(failed)
        self.assertEqual([s["heading"] for s in payload["sections"]], ["Problem", "Tasks"])

    def test_section_reads_a_headings_list_like_the_comma_string(self):
        payload, failed = self.call("specs_section", {"spec": 1, "headings": ["Problem", "Tasks"]})
        self.assertFalse(failed)
        self.assertEqual([s["heading"] for s in payload["sections"]], ["Problem", "Tasks"])

    def test_an_answer_above_the_ceiling_is_cut_and_flagged(self):
        payload, failed = self.call("specs_section", {"spec": 4, "headings": "Problem"})
        self.assertFalse(failed)
        self.assertTrue(payload["truncated"])
        self.assertGreater(payload["chars"], mcp.MAX_CHARS)
        self.assertEqual(len(payload["text"]), mcp.MAX_CHARS)
        wire = mcp.handle(rpc(1, "tools/call", {"name": "specs_section", "arguments":
                                                {"spec": 4, "headings": "Problem"}}), self.tmp)
        text = wire["result"]["content"][0]["text"]
        self.assertLess(len(text), mcp.MAX_CHARS * 2 + 1000)
        self.assertTrue(json.loads(text)["truncated"])

    def test_next_pages_the_front_and_answers_for_one_spec(self):
        payload, _ = self.call("specs_next", {"limit": 2})
        self.assertEqual(len(payload["candidates"]), 2)
        self.assertEqual(payload["nextOffset"], 2)
        payload, _ = self.call("specs_next", {"spec": 1})
        self.assertEqual(payload["id"], 1)

    def test_a_refusal_is_a_tool_error_carrying_the_cli_code(self):
        payload, failed = self.call("specs_epic_progress", {"epic": 1})
        self.assertFalse(failed)
        self.assertEqual((payload["ok"], payload["level"]), (True, "story"))
        payload, failed = self.call("specs_epic_progress", {"epic": 1,
                                                             "contract": "management/v1"})
        self.assertFalse(failed)
        self.assertEqual((payload["kind"], payload["schema"]), ("epic", "management/v1"))
        from quenching.specs.contract import validate
        self.assertEqual(validate(payload, "epic"), [])
        payload, failed = self.call("specs_epic_progress", {"epic": 999})
        self.assertTrue(failed)
        self.assertEqual(payload["code"], "sp-unknown-id")
        payload, _ = self.call("specs_status", {"spec": 999})
        self.assertEqual((payload["ok"], payload["code"]), (False, "sp-unknown-id"))

    def test_epic_progress_totals_the_effort_only_when_asked(self):
        payload, failed = self.call("specs_epic_progress", {"epic": 1})
        self.assertEqual((False, False), (failed, "effort" in payload))
        payload, failed = self.call("specs_epic_progress", {"epic": 1, "effort": True})
        self.assertEqual((False, 1), (failed, payload["effort"]["specs"]), payload)

    def test_a_core_exit_two_is_flagged_is_error(self):
        backends_mod._BACKEND_CACHE.clear()
        payload, failed = mcp.call_tool("specs_list", {}, self.tmp)
        self.assertTrue(failed)
        self.assertFalse(payload["ok"])


class Writes(unittest.TestCase):
    """The write tools and the confirmation on the gated moves, against the memory backend."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-mcp-w-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.backend = BareStore()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.backend.create_spec("plans", DOC.format(title="Alpha", problem="Something."))

    def call(self, name, args, answer="unasked"):
        asked = []

        def ask(message):
            asked.append(message)
            return answer
        session = mcp.Session(ask=ask, elicitation=answer != "unasked")
        payload, failed = mcp.call_tool(name, args, self.tmp, session)
        return payload, failed, asked

    def frontmatter(self, spec=1):
        info, _ = self.backend.read_spec(spec)
        return info["frontmatter"]

    def test_create_writes_a_section_a_discovery_and_a_task(self):
        payload, failed, _ = self.call("specs_create", {"name": "gamma", "title": "Gamma"})
        self.assertFalse(failed, payload)
        payload, failed, _ = self.call("specs_section_write",
                                       {"spec": 1, "heading": "Proposal", "body": "Do the thing."})
        self.assertFalse(failed, payload)
        read, _ = mcp.call_tool("specs_section", {"spec": 1, "headings": "Proposal"}, self.tmp)
        self.assertIn("Do the thing.", json.dumps(read))
        payload, failed, _ = self.call("specs_discover", {"spec": 1, "text": "found it"})
        self.assertFalse(failed, payload)
        payload, failed, _ = self.call("specs_task", {"spec": 1, "action": "check", "task": "1.2"})
        self.assertFalse(failed, payload)
        shown, _ = mcp.call_tool("specs_show", {"spec": 1, "tasks": ["1.2"]}, self.tmp)
        self.assertTrue(shown["tasks"][0]["checked"])

    def test_task_reads_sha_as_commit_and_refuses_the_two_when_they_differ(self):
        check = {"spec": 1, "action": "check", "task": "1.2"}
        payload, failed, _ = self.call("specs_task", {**check, "sha": "abc1234", "commit": "def5678"})
        self.assertTrue(failed)
        self.assertEqual("mcp-bad-arguments", payload["code"])
        payload, failed, _ = self.call("specs_task", {**check, "sha": "abc1234"})
        self.assertFalse(failed, payload)
        status, _ = mcp.call_tool("specs_status", {"spec": 1}, self.tmp)
        self.assertIn("abc1234", json.dumps(status["tasks"]))
        self.assertNotIn("sha", mcp.WRITES["specs_task"][1]["properties"])

    def test_sections_write_several_headings_in_one_call(self):
        payload, failed, _ = self.call("specs_section_write", {"spec": 1, "sections": [
            {"heading": "Proposal", "body": "Do the thing."},
            {"heading": "Risks", "body": "- none — nothing risky"}]})
        self.assertFalse(failed, payload)
        read, _ = mcp.call_tool("specs_section", {"spec": 1, "headings": "Proposal,Risks"},
                                self.tmp)
        self.assertIn("Do the thing.", json.dumps(read))
        self.assertIn("nothing risky", json.dumps(read))

    def test_link_add_members_links_several_in_one_call_and_resolves_after(self):
        for title in ("Beta", "Gamma", "Delta"):
            self.backend.create_spec("plans", DOC.format(title=title, problem="x"))
        payload, failed, _ = self.call("specs_link_add", {"epic": 1, "members": [
            {"spec": 2, "group": "Wave 1"}, {"spec": 3, "group": "Wave 1"},
            {"spec": 4, "group": "Wave 2", "after": ["2", "S2"]}]})
        self.assertFalse(failed, payload)
        self.assertEqual([(m["spec"], m["label"]) for m in payload["members"]],
                         [("2", "S1"), ("3", "S2"), ("4", "S3")])
        text = self.backend.read_spec(1)[0]["text"]
        self.assertIn("spec: #4 — after: S1,S2", text)

    def test_link_add_members_refuses_whole_and_excludes_spec(self):
        self.backend.create_spec("plans", DOC.format(title="Beta", problem="x"))
        before = self.backend.read_spec(1)[0]["text"]
        payload, failed, _ = self.call("specs_link_add", {"epic": 1, "members": [
            {"spec": 2}, {"spec": 99}]})
        self.assertTrue(failed, payload)
        self.assertEqual(before, self.backend.read_spec(1)[0]["text"])
        payload, failed, _ = self.call("specs_link_add", {"epic": 1, "spec": 2,
                                                          "members": [{"spec": 2}]})
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))

    def test_status_specs_returns_one_brief_row_per_spec(self):
        payload, failed = mcp.call_tool("specs_status", {"specs": [1, 42]}, self.tmp)
        self.assertFalse(failed, payload)
        first, missing = payload["specs"]
        self.assertEqual((first["id"], first["stage"], missing), (1, first["stage"],
                                                                  {"id": "42", "found": False}))
        self.assertNotIn("sections", first)
        payload, failed = mcp.call_tool("specs_status", {"specs": [1], "spec": 1}, self.tmp)
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))

    def test_a_repeated_heading_in_sections_writes_none_of_them(self):
        payload, failed, _ = self.call("specs_section_write", {"spec": 1, "sections": [
            {"heading": "Proposal", "body": "One."}, {"heading": "Proposal", "body": "Two."}]})
        self.assertTrue(failed, payload)
        payload, failed, _ = self.call("specs_section_write", {"spec": 1, "sections": [
            {"heading": "Proposal", "body": "One."}, {"heading": "Bogus", "body": "Two."}]})
        self.assertTrue(failed, payload)
        read, _ = mcp.call_tool("specs_section", {"spec": 1, "headings": "Proposal"}, self.tmp)
        self.assertNotIn("One.", json.dumps(read))

    def test_sections_excludes_heading_body_and_scope(self):
        for extra in ({"heading": "Risks"}, {"body": "x"}, {"scope": "global"}):
            payload, failed, _ = self.call("specs_section_write", {
                "spec": 1, "sections": [{"heading": "Proposal", "body": "One."}], **extra})
            self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"), extra)
        for bad in ([], [{"heading": "Proposal"}], [{"heading": "A,B", "body": "x"}],
                    [{"heading": "Proposal", "body": "  "}], "Proposal"):
            payload, failed, _ = self.call("specs_section_write", {"spec": 1, "sections": bad})
            self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"), bad)

    def test_create_takes_the_first_sections_and_a_subject_in_the_capture(self):
        self.assertIn("subject", mcp.WRITES["specs_create"][1]["properties"])
        self.assertEqual(mcp._w_new({"name": "g", "subject": "plugin"})[-2:],
                         ["--subject", "plugin"])
        payload, failed, _ = self.call("specs_create", {"name": "gamma", "sections": [
            {"heading": "Problem", "body": "It breaks."},
            {"heading": "Proposal", "body": "Fix it."}]})
        self.assertFalse(failed, payload)
        new = payload.get("id")
        read, _ = mcp.call_tool("specs_section", {"spec": new, "headings": "Problem,Proposal"},
                                self.tmp)
        self.assertIn("It breaks.", json.dumps(read))
        self.assertIn("Fix it.", json.dumps(read))

    def test_root_points_one_call_at_another_repository(self):
        other = os.path.realpath(tempfile.mkdtemp(prefix="quenching-mcp-o-"))
        self.addCleanup(__import__("shutil").rmtree, other, True)
        subprocess.run(["git", "init", "-q", other], check=True)
        theirs = BareStore()
        backends_mod._BACKEND_CACHE[other] = theirs
        theirs.create_spec("plans", DOC.format(title="Theirs", problem="Over there."))
        for name, schema in [*((n, s[1]) for n, s in mcp.TOOLS.items()),
                             *((n, s[1]) for n, s in mcp.WRITES.items())]:
            self.assertIn("root", schema["properties"], name)
        read, failed = mcp.call_tool("specs_status", {"spec": 1, "root": other}, self.tmp)
        self.assertFalse(failed, read)
        self.assertEqual(read["title"], "Theirs")
        payload, failed, _ = self.call("specs_discover", {"spec": 1, "text": "there",
                                                          "root": other})
        self.assertFalse(failed, payload)
        self.assertIn("there", theirs.read_spec(1)[0]["text"])
        self.assertNotIn("there", self.backend.read_spec(1)[0]["text"])
        payload, failed, _ = self.call("specs_status", {"spec": 1, "root": "missing"})
        self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"))

    def test_a_blocking_task_needs_a_reason_and_a_free_record_needs_no_question(self):
        payload, failed, _ = self.call("specs_task", {"spec": 1, "action": "block", "task": "1.2"})
        self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"))
        payload, failed, asked = self.call("specs_record", {
            "spec": 1, "name": "refined", "fields": {"mode": "full", "date": "2026-01-02"}})
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(self.frontmatter()["refined"]["mode"], "full")

    def test_the_close_out_records_write_without_a_question(self):
        for name, fields in (("reviewed", {"date": "2026-01-02"}),
                             ("merge", {"strategy": "squash", "subject": "one"})):
            payload, failed, asked = self.call("specs_record", {"spec": 1, "name": name,
                                                                "fields": fields},
                                               {"action": "decline"})
            self.assertFalse(failed, payload)
            self.assertEqual(asked, [], name)
            self.assertEqual(self.frontmatter()[name], fields, name)

    def test_the_cost_of_delay_record_writes_through_the_mcp_like_the_cli(self):
        payload, failed, asked = self.call("specs_record", {
            "spec": 1, "name": "costOfDelay",
            "fields": {"business": 8, "time": 5, "risk": 3, "size": "m"}})
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(str(self.frontmatter()["costOfDelay"]["business"]), "8")
        self.assertEqual(mcp._w_record({"spec": 1, "name": "costOfDelay",
                                        "fields": {"business": 8}})[:5],
                         ["record", "1", "costOfDelay", "--set", "business=8"])

    def test_an_empty_scalar_field_is_written_as_the_shell_does(self):
        payload, failed, _ = self.call("specs_record", {
            "spec": 1, "name": "buildCost",
            "fields": {"status": "unavailable", "measurements": ""}})
        self.assertFalse(failed, payload)
        self.assertEqual(self.frontmatter()["buildCost"]["status"], "unavailable")
        self.assertIn("measurements", self.frontmatter()["buildCost"])

    def test_supersede_moves_a_recorded_branch_and_belongs_to_branch_only(self):
        payload, failed, _ = self.call("specs_record", {
            "spec": 1, "name": "branch", "fields": {"base": "main", "work": "plan/1-a"}})
        self.assertFalse(failed, payload)
        payload, failed, asked = self.call("specs_record", {
            "spec": 1, "name": "branch", "fields": {"work": "plan/1-a-r2"},
            "supersede": "rebuilt"})
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(self.frontmatter()["branch"],
                         {"base": "main", "work": "plan/1-a-r2", "supersedes": "plan/1-a",
                          "reason": "rebuilt"})
        self.assertEqual(mcp._w_record({"spec": 1, "name": "branch", "fields": {"work": "b"},
                                        "supersede": "why"})[-2:], ["--supersede", "why"])
        payload, failed, _ = self.call("specs_record", {
            "spec": 1, "name": "pr", "fields": {"number": "1"}, "supersede": "why"})
        self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"))

    def test_outcome_is_not_a_specs_record_because_promote_is_its_one_writer(self):
        payload, failed, _ = self.call("specs_record", {"spec": 1, "name": "outcome",
                                                        "fields": {"outcome": "done"}})
        self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"))

    def test_by_beside_a_free_record_is_read_as_fields_by(self):
        run = {"spec": 1, "name": "run", "by": "verifier",
               "fields": {"state": "done", "verifier": "pass"}}
        self.assertEqual(mcp._w_record(run),
                         mcp._w_record({"spec": 1, "name": "run",
                                        "fields": {**run["fields"], "by": "verifier"}}))
        self.assertEqual(mcp._w_record({**run, "fields": {**run["fields"], "by": "verifier"}}),
                         mcp._w_record(run))
        self.assertIsNone(mcp._gate_record(run))
        payload, failed, _ = self.call("specs_record", run)
        self.assertFalse(failed, payload)
        self.assertEqual(self.frontmatter()["run"]["by"], "verifier")
        payload, failed, _ = self.call("specs_record",
                                       {**run, "fields": {**run["fields"], "by": "other"}})
        self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"))

    def test_approved_by_inside_fields_is_the_same_call_as_by_beside_name(self):
        today = date.today().isoformat()
        base = {"spec": 1, "name": "approved"}
        for by in mcp.APPROVED_BY:
            beside = {**base, "by": by}
            for inside in ({**base, "fields": {"by": by}},
                           {**base, "fields": {"by": by, "date": today}},
                           {**beside, "fields": {"by": by}},
                           {**beside, "fields": {"date": today}}):
                with self.subTest(args=inside):
                    self.assertEqual(mcp._w_record(inside), mcp._w_record(beside))
                    self.assertEqual(mcp._gate_record(inside), mcp._gate_record(beside))
        only_date = {**base, "fields": {"date": today}}
        self.assertEqual(mcp._gate_record(only_date), mcp._gate_record(base))
        self.assertIsNotNone(mcp._gate_record(only_date))

    def test_approved_refuses_another_date_field_or_contradicting_by(self):
        today = date.today().isoformat()
        for extra in ({"fields": {"date": "2000-01-01"}},
                      {"fields": {"date": None}},
                      {"fields": {"by": "low-gear"}},
                      {"fields": {"by": None}},
                      {"fields": {"by": "session", "mode": "x"}},
                      {"fields": {}},
                      {"fields": {"date": today}, "supersede": "x", "by": "nobody"},
                      {"by": "human", "fields": {"by": "session"}},
                      {"by": "session", "fields": {"by": "human"}}):
            args = {"spec": 1, "name": "approved", **extra}
            payload, failed, asked = self.call("specs_record", args)
            self.assertEqual((failed, payload["code"], asked), (True, "mcp-bad-arguments", []),
                             args)
        self.assertNotIn("approved", self.frontmatter())

    def test_approved_by_human_inside_fields_is_asked_and_a_refusal_writes_nothing(self):
        self.fill_ready()
        args = {"spec": 1, "name": "approved", "fields": {"by": "human"}}
        payload, failed, asked = self.call("specs_record", args, {"action": "decline"})
        if payload.get("code") == "mcp-not-ready":
            self.skipTest("the memory fixture cannot reach ready: " + str(payload.get("missing")))
        self.assertEqual((failed, payload["code"]), (True, "mcp-confirmation-refused"))
        self.assertEqual(len(asked), 1)
        payload, failed, _ = self.call("specs_record", args, "unasked")
        self.assertEqual(payload["code"], "mcp-confirmation-unavailable")
        self.assertNotIn("approved", self.frontmatter())

    def test_approved_on_an_unready_spec_is_refused_before_the_human_is_asked(self):
        payload, failed, asked = self.call("specs_record", {"spec": 1, "name": "approved"},
                                           {"action": "accept", "content": {"confirm": True}})
        # the ready gate is unmet for this skeleton: refused before the human is even asked
        self.assertEqual((failed, payload["code"]), (True, "mcp-not-ready"))
        self.assertEqual(asked, [])
        self.assertNotIn("approved", self.frontmatter())

    def test_approved_on_a_ready_spec_is_stamped_by_human_after_the_accept(self):
        sections = ["Proposal", "Out of Scope", "Impact", "Validation", "Design",
                    "Alternatives Considered", "Open Decisions", "Risks"]
        for heading in sections:
            payload, failed, _ = self.call("specs_section_write",
                                           {"spec": 1, "heading": heading, "body": "Filled."})
            self.assertFalse(failed, payload)
        payload, failed, asked = self.call("specs_record", {"spec": 1, "name": "approved"},
                                           {"action": "accept", "content": {"confirm": True}})
        if payload.get("code") == "mcp-not-ready":
            self.skipTest("the memory fixture cannot reach ready: " + str(payload.get("missing")))
        self.assertFalse(failed, payload)
        self.assertEqual(len(asked), 1)
        self.assertEqual(self.frontmatter()["approved"]["by"], "human")

    def fill_ready(self):
        payload, failed, _ = self.call("specs_section_write", {"spec": 1, "sections": [
            {"heading": h, "body": "Filled."} for h in (
                "Proposal", "Out of Scope", "Impact", "Validation", "Design",
                "Alternatives Considered", "Open Decisions", "Risks")]})
        self.assertFalse(failed, payload)

    def test_a_revocation_is_asked_with_its_reason_and_a_no_writes_nothing(self):
        args = {"spec": 1, "name": "approved", "revoke": "mudou o desenho"}
        payload, failed, asked = self.call("specs_record", args,
                                           {"action": "accept", "content": {"confirm": False}})
        self.assertEqual((True, "mcp-confirmation-refused"), (failed, payload["code"]))
        self.assertIn("Revoke the approval of spec 1", asked[0])
        self.assertIn("mudou o desenho", asked[0])
        payload, failed, _ = self.call("specs_record", args)
        self.assertEqual((True, "mcp-confirmation-unavailable"), (failed, payload["code"]))
        self.assertNotIn("revoked", self.frontmatter())
        self.assertEqual(["record", "1", "approved", "--revoke", "mudou o desenho", "--set",
                          "by=human"], mcp._w_record(args))

    def test_revoke_goes_only_with_approved_and_a_word_of_a_person(self):
        payload, failed, _ = self.call("specs_record",
                                       {"spec": 1, "name": "branch", "revoke": "x"})
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))
        args = {"spec": 1, "name": "approved", "revoke": "x", "by": "human-in-context"}
        self.assertIsNone(mcp._gate_record(args))

    def test_approved_by_a_session_or_a_conductor_writes_without_asking(self):
        self.fill_ready()
        payload, failed, asked = self.call(
            "specs_record", {"spec": 1, "name": "approved", "by": "orchestrator-forced"},
            {"action": "decline"})
        if payload.get("code") == "mcp-not-ready":
            self.skipTest("the memory fixture cannot reach ready: " + str(payload.get("missing")))
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(self.frontmatter()["approved"]["by"], "orchestrator-forced")

    def test_approved_by_human_in_context_writes_without_asking(self):
        """The go the human already gave in the conversation is not asked again (spec 730)."""
        self.fill_ready()
        payload, failed, asked = self.call(
            "specs_record", {"spec": 1, "name": "approved", "by": "human-in-context"},
            {"action": "decline"})
        if payload.get("code") == "mcp-not-ready":
            self.skipTest("the memory fixture cannot reach ready: " + str(payload.get("missing")))
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(self.frontmatter()["approved"]["by"], "human-in-context")

    def test_approved_by_human_in_context_writes_on_a_client_that_cannot_ask(self):
        self.fill_ready()
        payload, failed, asked = self.call(
            "specs_record", {"spec": 1, "name": "approved", "by": "human-in-context"}, "unasked")
        if payload.get("code") == "mcp-not-ready":
            self.skipTest("the memory fixture cannot reach ready: " + str(payload.get("missing")))
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(self.frontmatter()["approved"]["by"], "human-in-context")

    def test_approved_by_human_in_context_still_needs_the_ready_gate(self):
        payload, failed, asked = self.call(
            "specs_record", {"spec": 1, "name": "approved", "by": "human-in-context"})
        self.assertEqual((failed, payload["code"], asked), (True, "mcp-not-ready", []))
        self.assertNotIn("approved", self.frontmatter())

    def test_approved_by_session_still_needs_the_ready_gate(self):
        payload, failed, asked = self.call("specs_record",
                                           {"spec": 1, "name": "approved", "by": "session"})
        self.assertEqual((failed, payload["code"], asked), (True, "mcp-not-ready", []))
        self.assertNotIn("approved", self.frontmatter())

    def test_approved_by_human_is_still_asked_and_by_is_closed(self):
        self.assertIsNotNone(mcp._gate_record({"spec": 1, "name": "approved", "by": "human"}))
        self.assertIsNotNone(mcp._gate_record({"spec": 1, "name": "approved"}))
        self.assertIsNone(mcp._gate_record({"spec": 1, "name": "approved", "by": "session"}))
        self.assertIsNone(mcp._gate_record({"spec": 1, "name": "approved",
                                            "by": "human-in-context"}))
        self.assertEqual(mcp._w_record({"spec": 1, "name": "approved", "by": "session"})[-1],
                         "by=session")
        for args in ({"spec": 1, "name": "approved", "by": "low-gear"},):
            payload, failed, _ = self.call("specs_record", args)
            self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"), args)

    def test_promote_never_forces(self):
        self.assertNotIn("force", mcp.WRITES["specs_promote"][1]["properties"])
        payload, failed, asked = self.call("specs_promote", {"spec": 1, "to": "archive"})
        self.assertEqual((failed, payload["code"], asked), (True, "sp-gate-unmet", []))

    def test_promote_dry_run_reports_the_gate_and_writes_nothing(self):
        self.assertIn("dry_run", mcp.WRITES["specs_promote"][1]["properties"])
        self.assertEqual(mcp._w_promote({"spec": 1, "to": "archive", "dry_run": True})[-1],
                         "--dry-run")
        self.assertNotIn("--dry-run", mcp._w_promote({"spec": 1, "dry_run": False}))
        payload, failed, asked = self.call("specs_promote",
                                           {"spec": 1, "to": "archive", "dry_run": True})
        self.assertEqual((failed, payload["code"], asked), (True, "sp-gate-unmet", []))
        self.assertEqual(self.backend.read_spec(1)[0]["phase"], "plans")
        payload, failed, _ = self.call("specs_promote", {"spec": 1, "dry_run": "yes"})
        self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"))

    def test_promote_archives_without_a_question_even_when_the_client_could_be_asked(self):
        self.backend.create_spec("plans", DOC.format(title="Done", problem="x").replace("[ ]", "[x]")
                                 + "\n## Outcome\n\nShipped.\n")
        payload, failed, asked = self.call("specs_promote", {"spec": 2, "to": "archive"},
                                           {"action": "accept", "content": {"confirm": True}})
        self.assertFalse(failed, payload)
        self.assertEqual(asked, [])
        self.assertEqual(self.backend.read_spec(2)[0]["phase"], "archive")
        self.assertEqual(self.backend.read_spec(2)[0]["frontmatter"]["outcome"], "done")

    def test_push_without_a_remote_is_a_tool_error_and_sends_nothing(self):
        payload, failed, asked = self.call("specs_push", {})
        self.assertTrue(failed)
        self.assertEqual("sp-git-no-remote", payload["code"])
        self.assertEqual([], asked)

    def test_a_flag_shaped_value_never_reaches_the_core(self):
        for name, args in (("specs_create", {"name": "--force"}),
                           ("specs_discover", {"spec": 1, "text": "a\nb"}),
                           ("specs_record", {"spec": 1, "name": "run", "fields": {"--x": "1"}}),
                           ("specs_record", {"spec": 1, "name": "bogus", "fields": {"a": "1"}}),
                           ("specs_section_write", {"spec": 1, "heading": "A,B", "body": "x"})):
            payload, failed, _ = self.call(name, args)
            self.assertEqual((failed, payload["code"]), (True, "mcp-bad-arguments"), (name, args))


class _GatedSurface:
    """The smallest surface the shared loop needs: one tool that asks before it writes."""

    name = "fake"

    def list_tools(self):
        return []

    def list_resources(self, root):
        return []

    def resource_templates(self):
        return []

    def read_resource(self, uri, root):
        return []

    def has_tool(self, name):
        return name == "gated"

    def call_tool(self, name, args, root, session):
        answer = session.confirm("Write it?")
        return {"ok": answer is True, "answer": answer}, answer is not True


class Elicitation(unittest.TestCase):
    """The shared loop: it asks over the wire and reads the human's answer from the same stream."""

    def run_session(self, answer, capability=True):
        lines = [rpc(1, "initialize", {"protocolVersion": "2025-06-18",
                                       "capabilities": {"elicitation": {}} if capability else {}}),
                 rpc(2, "tools/call", {"name": "gated", "arguments": {}})]
        if answer is not None:
            lines.append({"jsonrpc": "2.0", "id": "elicit-1", "result": answer})
        stdin = io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n")
        stdout = io.StringIO()
        server.serve("/x", _GatedSurface(), stdin, stdout)
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_the_server_asks_the_client_and_a_decline_is_a_refusal(self):
        replies = self.run_session({"action": "decline"})
        self.assertEqual([r.get("id") for r in replies], [1, "elicit-1", 2])
        self.assertEqual(replies[1]["method"], "elicitation/create")
        self.assertTrue(replies[2]["result"]["isError"])

    def test_a_closed_stdin_while_asking_is_a_cancel(self):
        replies = self.run_session(None)
        self.assertEqual([r.get("id") for r in replies], [1, "elicit-1", 2])
        body = json.loads(replies[2]["result"]["content"][0]["text"])
        self.assertEqual(body["answer"], False)

    def test_a_request_made_while_asking_is_answered_after_the_reply(self):
        lines = [rpc(1, "initialize", {"protocolVersion": "2025-06-18",
                                       "capabilities": {"elicitation": {}}}),
                 rpc(2, "tools/call", {"name": "gated", "arguments": {}}),
                 rpc(3, "ping"),
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": "elicit-1", "result": {"action": "accept",
                                                                  "content": {"confirm": True}}},
                 rpc(4, "ping")]
        stdin = io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n")
        stdout = io.StringIO()
        server.serve("/x", _GatedSurface(), stdin, stdout)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in replies], [1, "elicit-1", 2, 3, 4])

    def test_a_malformed_line_while_asking_gets_its_parse_error_in_arrival_order(self):
        lines = [json.dumps(rpc(1, "initialize", {"protocolVersion": "2025-06-18",
                                                  "capabilities": {"elicitation": {}}})),
                 json.dumps(rpc(2, "tools/call", {"name": "gated", "arguments": {}})),
                 "{not json",
                 json.dumps({"jsonrpc": "2.0", "id": "elicit-1",
                             "result": {"action": "accept", "content": {"confirm": True}}}),
                 "{not json"]
        stdin = io.StringIO("\n".join(lines) + "\n")
        stdout = io.StringIO()
        server.serve("/x", _GatedSurface(), stdin, stdout)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in replies], [1, "elicit-1", 2, None, None])
        self.assertEqual([r["error"]["code"] for r in replies[3:]], [-32700, -32700])

    def test_a_request_queued_while_asking_is_answered_when_stdin_closes_mid_ask(self):
        lines = [rpc(1, "initialize", {"protocolVersion": "2025-06-18",
                                       "capabilities": {"elicitation": {}}}),
                 rpc(2, "tools/call", {"name": "gated", "arguments": {}}),
                 rpc(3, "ping")]
        stdin = io.StringIO("\n".join(json.dumps(m) for m in lines) + "\n")
        stdout = io.StringIO()
        server.serve("/x", _GatedSurface(), stdin, stdout)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in replies], [1, "elicit-1", 2, 3])

    def test_a_client_without_the_capability_is_never_asked(self):
        replies = self.run_session(None, capability=False)
        self.assertEqual([r.get("id") for r in replies], [1, 2])
        self.assertEqual(json.loads(replies[1]["result"]["content"][0]["text"])["answer"], None)


STANDARD = ("---\ntitle: Alpha rule\ndescription: The alpha rule.\nauthority: current\n---\n\n"
            "# Alpha rule\n\nIntro.\n\n## The first, with a comma\n\nFirst body.\n\n"
            "```bash\n## not a heading\n```\n\n## The second\n\nSecond body.\n")
GLOSSARY = ("---\ntitle: Glossary\n---\n\n# Glossary\n\n## Terms\n\n"
            "- **front** — one local surface.\n"
            "- [Fixpoint](concepts/fixpoint.md) — the state where one more pass changes nothing.\n"
            "  A continuation line.\n"
            "- **probe** — the read-only opening run.\n")


class Resources(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-mcp-res-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        std = pathlib.Path(self.tmp, "docs", "standards")
        (std / "area").mkdir(parents=True)
        (std / "area" / "alpha.md").write_text(STANDARD, encoding="utf-8")
        (std / "huge.md").write_text(
            "---\ntitle: Huge\nauthority: background\n---\n\n# Huge\n\n## Part\n\n"
            + "word " * 9000 + "\n\n## Tail\n\nTail body.\n", encoding="utf-8")
        pathlib.Path(self.tmp, "docs", "glossary.md").write_text(GLOSSARY, encoding="utf-8")

    def read(self, uri):
        return mcp.handle(rpc(1, "resources/read", {"uri": uri}), self.tmp)

    def texts(self, uri):
        reply = self.read(uri)
        self.assertNotIn("error", reply, reply)
        return reply["result"]["contents"]

    def test_the_list_names_config_glossary_the_index_and_each_standard_with_its_authority(self):
        listed = mcp.handle(rpc(1, "resources/list"), self.tmp)["result"]["resources"]
        by_uri = {r["uri"]: r for r in listed}
        self.assertEqual(set(by_uri), {
            "quenching://config", "quenching://glossary", "quenching://standards",
            "quenching://standards/area/alpha", "quenching://standards/huge"})
        self.assertIn("[current] The alpha rule.", by_uri["quenching://standards/area/alpha"]["description"])
        templates = mcp.handle(rpc(2, "resources/templates/list"), self.tmp)["result"]
        self.assertEqual(len(templates["resourceTemplates"]), 2)

    def test_a_repository_without_docs_lists_only_the_configuration(self):
        with tempfile.TemporaryDirectory() as bare:
            listed = mcp.handle(rpc(1, "resources/list"), bare)["result"]["resources"]
        self.assertEqual([r["uri"] for r in listed], ["quenching://config"])

    def test_config_is_the_payload_of_the_specs_config_verb(self):
        body = json.loads(self.texts("quenching://config")[0]["text"])
        self.assertTrue(body["ok"])
        self.assertIn("backend", body)

    def test_a_small_standard_reads_whole_with_its_outline_and_no_frontmatter(self):
        contents = self.texts("quenching://standards/area/alpha")
        self.assertEqual(contents[0]["mimeType"], "text/markdown")
        self.assertIn("Second body.", contents[0]["text"])
        self.assertNotIn("authority:", contents[0]["text"])
        outline = json.loads(contents[1]["text"])
        self.assertEqual([h["heading"] for h in outline["outline"]],
                         ["Alpha rule", "The first, with a comma", "The second"])

    def test_a_large_standard_answers_its_outline_and_a_section_read_answers_the_section(self):
        contents = self.texts("quenching://standards/huge")
        self.assertEqual(len(contents), 1)
        body = json.loads(contents[0]["text"])
        self.assertTrue(body["truncated"])
        self.assertEqual(body["authority"], "background")
        self.assertNotIn("word word", contents[0]["text"])
        tail = self.texts("quenching://standards/huge?section=Tail")[0]["text"]
        self.assertEqual(tail, "## Tail\n\nTail body.")

    def test_a_section_resolves_by_prefix_and_a_fence_is_not_a_heading(self):
        text = self.texts("quenching://standards/area/alpha?section=The%20first")[0]["text"]
        self.assertIn("First body.", text)
        self.assertIn("## not a heading", text)
        self.assertNotIn("Second body.", text)
        reply = self.read("quenching://standards/area/alpha?section=Nope")
        self.assertEqual(reply["error"]["code"], mcp.BAD_PARAMS)
        self.assertIn("Nope", reply["error"]["message"])

    def test_a_section_above_the_ceiling_is_cut_and_flagged(self):
        pathlib.Path(self.tmp, "docs", "standards", "wide.md").write_text(
            "# Wide\n\n## Body\n\n" + "x" * (mcp.MAX_CHARS + 500) + "\n", encoding="utf-8")
        content = self.texts("quenching://standards/wide?section=Body")[0]
        body = json.loads(content["text"])
        self.assertTrue(body["truncated"])
        self.assertEqual(body["kept"], mcp.MAX_CHARS)

    def test_the_glossary_lists_terms_and_answers_entries_by_term(self):
        terms = json.loads(self.texts("quenching://glossary")[0]["text"])
        self.assertEqual(terms["terms"], ["front", "Fixpoint", "probe"])
        entry = self.texts("quenching://glossary?term=FIXPOINT")[0]["text"]
        self.assertIn("A continuation line.", entry)
        self.assertNotIn("probe", entry)
        prefix = self.texts("quenching://glossary?term=pro")[0]["text"]
        self.assertIn("read-only opening run", prefix)
        reply = self.read("quenching://glossary?term=missing")
        self.assertEqual(reply["error"]["code"], mcp.BAD_PARAMS)

    def test_a_path_that_leaves_docs_standards_is_refused(self):
        outside = pathlib.Path(self.tmp, "secret.md")
        outside.write_text("# Secret\n\nnope\n", encoding="utf-8")
        link_ok = True
        try:
            os.symlink(outside, pathlib.Path(self.tmp, "docs", "standards", "link.md"))
        except (OSError, NotImplementedError):
            link_ok = False
        uris = ["quenching://standards/../../secret", "quenching://standards//etc/passwd",
                "quenching://standards/area/..%2f..%2fsecret", "quenching://standards/a\\b",
                "quenching://standards/area/alpha.md", "quenching://standards/.hidden/x"]
        if link_ok:
            uris.append("quenching://standards/link")
        for uri in uris:
            reply = self.read(uri)
            self.assertIn("error", reply, uri)
            self.assertIn(reply["error"]["code"], (mcp.BAD_PARAMS, mcp.NOT_FOUND), uri)
        if link_ok:
            listed = mcp.handle(rpc(1, "resources/list"), self.tmp)["result"]["resources"]
            self.assertNotIn("quenching://standards/link", {r["uri"] for r in listed})

    def test_an_unknown_uri_is_not_found_and_a_foreign_query_is_refused(self):
        self.assertEqual(self.read("quenching://nope")["error"]["code"], mcp.NOT_FOUND)
        self.assertEqual(self.read("file:///etc/passwd")["error"]["code"], mcp.NOT_FOUND)
        self.assertEqual(self.read("quenching://config?x=1")["error"]["code"], mcp.BAD_PARAMS)
        self.assertEqual(self.read("quenching://glossary?section=a")["error"]["code"],
                         mcp.BAD_PARAMS)
        self.assertEqual(self.read(None)["error"]["code"], mcp.BAD_PARAMS)

    def test_the_tool_tables_are_unchanged_and_nothing_here_calls_a_write_verb(self):
        self.assertEqual(set(mcp.TOOLS), TOOL_NAMES)
        self.assertEqual(set(mcp.WRITES), WRITE_NAMES)
        calls = []
        real = mcp.run_core
        mcp.run_core = lambda argv, root, stdin=None: (calls.append(argv), real(argv, root, stdin))[1]
        self.addCleanup(setattr, mcp, "run_core", real)
        for uri in ("quenching://config", "quenching://glossary",
                    "quenching://standards/area/alpha"):
            self.read(uri)
        self.assertEqual(calls, [["config"]])

    def test_the_real_pipe_serves_a_resource_and_keeps_stdout_to_protocol_lines(self):
        lines = [rpc(1, "initialize", {"protocolVersion": "2025-06-18"}),
                 rpc(2, "resources/read", {"uri": "quenching://glossary?term=front"})]
        run = subprocess.run([sys.executable, str(CQ), "--root", self.tmp, "specs", "mcp"],
                             input="\n".join(json.dumps(m) for m in lines) + "\n",
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        replies = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2])
        self.assertIn("one local surface", replies[1]["result"]["contents"][0]["text"])


if __name__ == "__main__":
    unittest.main()
