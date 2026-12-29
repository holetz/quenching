"""The grouped surface (`mcp/grouped.py`): one published tool per pillar and class, the verb as an
argument, every logical verb still reachable with the same dispatch."""

import functools
import json
import pathlib
import re
import sys
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.mcp import catalog, cli as mcp_cli, grouped, server  # noqa: E402
from quenching.specs import mcp as specs_mcp  # noqa: E402


def rpc(request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def logical_names() -> list[str]:
    return [*catalog.CATALOG, *specs_mcp.TOOLS, *specs_mcp.WRITES]


class TheGroups(unittest.TestCase):
    def test_every_logical_tool_has_one_group_named_pillar_and_class(self):
        for name in logical_names():
            pillar, verb = grouped.split(name)
            group = grouped.group_of(name)
            self.assertEqual(f"{pillar}_{grouped.logical_class(name)}", group, name)
            self.assertEqual(name, grouped.logical(group, verb), name)

    def test_specs_push_is_external_and_the_other_hand_written_writes_are_write(self):
        self.assertEqual("specs_external", grouped.group_of("specs_push"))
        self.assertEqual("specs_write", grouped.group_of("specs_section_write"))
        self.assertEqual("specs_read", grouped.group_of("specs_status"))

    def test_a_verb_of_another_class_is_not_served_by_the_group(self):
        self.assertIsNone(grouped.logical("git_read", "commit"))
        self.assertEqual("git_commit", grouped.logical("git_write", "commit"))

    def test_no_verb_takes_an_argument_named_like_the_grouped_ones(self):
        for tool in mcp_cli.surface().inner.list_tools():
            props = tool["inputSchema"].get("properties", {})
            self.assertNotIn("verb", props, tool["name"])
            self.assertNotIn("of", props, tool["name"])


class ThePublishedList(unittest.TestCase):
    def setUp(self):
        self.surface = mcp_cli.surface()
        self.tools = self.surface.list_tools()

    def test_the_whole_server_publishes_one_tool_per_pillar_and_class(self):
        expected = {grouped.group_of(name) for name in self.surface._names()}
        self.assertEqual(expected, {tool["name"] for tool in self.tools})
        self.assertLessEqual(len(self.tools), 24)

    def test_the_core_mount_publishes_at_most_eight(self):
        tools = mcp_cli.surface(only=catalog.MOUNTS["core"]).list_tools()
        self.assertLessEqual(len(tools), 8)
        self.assertEqual({"specs", "git", "components"},
                         {tool["name"].rsplit("_", 1)[0] for tool in tools})

    def test_each_tool_enumerates_its_verbs_and_help(self):
        by_name = {tool["name"]: tool for tool in self.tools}
        verbs = by_name["git_read"]["inputSchema"]["properties"]["verb"]["enum"]
        self.assertIn("state", verbs)
        self.assertIn("inventory", verbs)
        self.assertIn("hotfix_checks", verbs)
        self.assertNotIn("back_merge", verbs)
        self.assertIn("help", verbs)
        self.assertNotIn("commit", verbs)
        self.assertNotIn("promotion_branch", verbs)
        write_verbs = by_name["git_write"]["inputSchema"]["properties"]["verb"]["enum"]
        self.assertIn("promotion_branch", write_verbs)
        self.assertTrue({"window_show", "window_check", "release_status", "release_proof", "release_files", "release_steps"} <= set(verbs))
        external = by_name["git_external"]["inputSchema"]["properties"]["verb"]["enum"]
        self.assertTrue({"back_merge", "window_open", "window_close", "release_confirm", "release_step"} <= set(external))
        self.assertFalse({"release_draft", "release_publish"} & set(verbs))
        self.assertFalse({"window_open", "window_close"} & {*verbs, *write_verbs})
        self.assertFalse({"window_show", "window_check", "release_status", "release_proof", "release_files", "release_steps"} & {*external, *write_verbs})
        self.assertEqual(["verb"], by_name["git_read"]["inputSchema"]["required"])

    def test_annotations_hold_for_the_whole_tool(self):
        by_name = {tool["name"]: tool["annotations"] for tool in self.tools}
        self.assertTrue(by_name["git_read"]["readOnlyHint"])
        self.assertFalse(by_name["git_write"]["readOnlyHint"])
        self.assertTrue(by_name["git_write"]["destructiveHint"])   # worktree retire
        self.assertTrue(by_name["git_external"]["openWorldHint"])
        self.assertTrue(by_name["specs_external"]["openWorldHint"])

    def test_the_list_is_far_smaller_than_one_tool_per_verb(self):
        per_verb = len(json.dumps(self.surface.inner.list_tools()))
        self.assertLess(len(json.dumps(self.tools)), per_verb // 3)
        # what the model loads; about 14% above the 26,323 measured on 2026-12-24
        self.assertLessEqual(len(json.dumps(self.tools)), 30_000)

    def test_the_core_mount_stays_under_its_ceiling(self):
        tools = mcp_cli.surface(only=catalog.MOUNTS["core"]).list_tools()
        # about 10% above the 15,612 characters measured on 2026-12-24
        self.assertLessEqual(len(json.dumps(tools)), 17_200)

    def test_a_description_carries_whole_lines_only_for_the_verbs_that_need_one(self):
        described = {tool["name"]: tool["description"] for tool in self.tools}
        served = set(self.surface._names())
        self.assertEqual(set(), set(grouped.WHEN) - served)
        for group, names in self.surface.groups().items():
            for name in names:
                entry = f"`{grouped.split(name)[1]}` — "
                if name in grouped.WHEN:
                    self.assertIn(entry + grouped.WHEN[name], described[group], name)
                else:
                    self.assertNotIn(entry, described[group], name)
            self.assertNotIn("…", described[group], group)

    def test_each_verbs_signature_names_the_arguments_of_the_schema_that_validates_it(self):
        described = {tool["name"]: tool for tool in self.surface.inner.list_tools()}
        by_group = {tool["name"]: tool["inputSchema"]["properties"]["verb"]["description"]
                    for tool in self.tools}
        for group, names in self.surface.groups().items():
            found = dict(re.findall(r"(\w+)\(([^)]*)\)", by_group[group]))
            self.assertEqual({grouped.split(name)[1] for name in names}, set(found), group)
            for name in names:
                schema = described[name]["inputSchema"]
                required = set(schema.get("required", ()))
                expected = [arg if arg in required else f"{arg}?" for arg in schema["properties"]
                            if arg in required or arg not in grouped.PLUMBING
                            or (arg == "reason" and "as_role" not in schema["properties"])]
                self.assertEqual(expected, [a for a in found[grouped.split(name)[1]].split(", ") if a],
                                 name)

    def test_a_signature_hides_reason_only_beside_as_role(self):
        by_group = {tool["name"]: tool["inputSchema"]["properties"]["verb"]["description"]
                    for tool in self.tools}
        described = {tool["name"]: tool["inputSchema"] for tool in self.surface.inner.list_tools()}
        for group, names in self.surface.groups().items():
            found = dict(re.findall(r"(\w+)\(([^)]*)\)", by_group[group]))
            for name in names:
                properties = described[name]["properties"]
                if "reason" in properties and "as_role" not in properties:
                    self.assertIn("reason", found[grouped.split(name)[1]].replace("?", "").split(", "),
                                  name)


class TheCall(unittest.TestCase):
    def setUp(self):
        self.surface = mcp_cli.surface()

    def test_a_verb_goes_to_the_wrapped_surface_under_its_logical_name(self):
        with mock.patch.object(self.surface.inner, "call_tool",
                               return_value=({"ok": True}, False)) as call:
            payload, failed = self.surface.call_tool(
                "git_read", {"verb": "state", "root": "/w"}, "/x", None)
        self.assertEqual(({"ok": True}, False), (payload, failed))
        call.assert_called_once_with("git_state", {"root": "/w"}, "/x", None)

    def test_an_unknown_or_missing_verb_is_refused_with_the_verbs(self):
        for args in ({}, {"verb": "commit"}, {"verb": 3}):
            payload, failed = self.surface.call_tool("git_read", args, "/x", None)
            self.assertTrue(failed)
            self.assertEqual("mcp-unknown-verb", payload["code"])
            self.assertIn("state", payload["verbs"])

    def test_a_read_alias_runs_the_canonical_read_and_is_not_published(self):
        from quenching.specs import mcp as specs_mcp
        answer = (0, {"ok": True}, "")
        for verb, args, argv, call in (
                ("read", {"spec": 1}, ["show", "1"], 'verb="show", spec=1'),
                ("read", {"spec": 1, "heading": "Design"}, ["section", "1", "Design"],
                 'verb="section", spec=1, headings=["Design"]'),
                ("section_read", {"spec": 1, "name": "Design"}, ["section", "1", "Design"],
                 'verb="section", spec=1, headings=["Design"]'),
                ("get", {"spec": 1, "section": "Design"}, ["section", "1", "Design"],
                 'verb="section", spec=1, headings=["Design"]')):
            with mock.patch.object(specs_mcp, "run_core", return_value=answer) as core:
                payload, failed = self.surface.call_tool(
                    "specs_read", {"verb": verb, **args}, "/x", None)
            self.assertFalse(failed, payload)
            self.assertEqual(argv, core.call_args.args[0], verb)
            self.assertEqual(f"specs_read({call})", payload["canonicalCall"])
        published = next(t for t in self.surface.list_tools() if t["name"] == "specs_read")
        verbs = published["inputSchema"]["properties"]["verb"]["enum"]
        self.assertFalse({"read", "get", "section_read"} & set(verbs))

    def test_a_read_alias_follows_the_one_text_as_a_list_rule(self):
        from quenching.specs import mcp as specs_mcp
        with mock.patch.object(specs_mcp, "run_core", return_value=(0, {"ok": True}, "")) as core:
            _, failed = self.surface.call_tool(
                "specs_read", {"verb": "read", "spec": 1, "name": "Open Decisions"}, "/x", None)
            self.assertFalse(failed)
            self.assertEqual(["section", "1", "Open Decisions"], core.call_args.args[0])
            core.reset_mock()
            payload, failed = self.surface.call_tool(
                "specs_read", {"verb": "read", "spec": 1, "tasks": "1.1 1.2"}, "/x", None)
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))
        core.assert_not_called()

    def test_a_write_group_reads_no_alias(self):
        for group in ("specs_write", "specs_external", "git_read"):
            payload, failed = self.surface.call_tool(
                group, {"verb": "read", "spec": 1}, "/x", None)
            self.assertEqual((True, "mcp-unknown-verb"), (failed, payload["code"]), group)

    def test_a_verb_close_to_a_real_one_suggests_that_call(self):
        payload, failed = self.surface.call_tool(
            "specs_read", {"verb": "sectoin", "spec": 1}, "/x", None)
        self.assertEqual((True, "mcp-unknown-verb"), (failed, payload["code"]))
        self.assertEqual('specs_read(verb="section", spec=1)', payload["call"])
        payload, _ = self.surface.call_tool("specs_read", {"verb": "zzzz"}, "/x", None)
        self.assertNotIn("call", payload)

    def suggested(self, group, verb, **args):
        payload, failed = self.surface.call_tool(group, {"verb": verb, **args}, "/x", None)
        self.assertEqual((True, "mcp-unknown-verb"), (failed, payload["code"]), (group, verb))
        return payload

    def test_no_suggestion_is_a_write_unless_that_very_verb_was_asked(self):
        from quenching.specs import mcp as specs_mcp
        groups = self.surface.groups()
        verbs = {grouped.split(name)[1] for names in groups.values() for name in names}
        verbs |= {name[len("specs_"):] for name in specs_mcp.READ_VERBS}
        typos = {text for v in verbs for text in (v[:-1], v + "s", v[1:])} - verbs
        cached = mock.patch.object(grouped, "_accepts", functools.cache(grouped._accepts))
        cached.start()   # one parser per verb, not one per call of the walk
        self.addCleanup(cached.stop)
        listed = mock.patch.object(self.surface, "groups", return_value=groups)
        listed.start()
        self.addCleanup(listed.stop)
        for group, names in groups.items():
            own = {grouped.split(name)[1] for name in names}
            for verb in (verbs | typos) - own:
                if group == "specs_read" and f"specs_{verb}" in specs_mcp.READ_VERBS:
                    continue
                call = self.suggested(group, verb, spec=1).get("call")
                if call is None:
                    continue
                tool, named = re.match(r'(\w+)\(verb="(\w+)"', call).groups()
                if not tool.endswith("_read"):
                    self.assertEqual(verb, named, (group, verb, call))
                if verb in typos:
                    self.assertTrue(group.endswith("_read"), (group, verb, call))

    def test_a_verb_of_another_tool_names_that_tool_with_the_ready_call(self):
        for group, verb, args, call in (
                ("specs_write", "artifact_read", {"spec": 1, "name": "a"},
                 'specs_read(verb="artifact_read", spec=1, name="a")'),
                ("git_external", "window_check", {"base": "b", "head": "h"},
                 'git_read(verb="window_check", base="b", head="h")'),
                ("specs_write", "read", {"spec": 1}, 'specs_read(verb="read", spec=1)')):
            self.assertEqual(call, self.suggested(group, verb, **args)["call"])

    def test_a_suggested_call_is_ready_or_says_what_to_fill_in(self):
        payload = self.suggested("specs_read", "section_write", spec=1, heading="Design",
                                 body="x" * 200)
        self.assertEqual('specs_write(verb="section_write", spec=1, heading="Design")',
                         payload["call"])
        self.assertIn("fill in `body`", payload["message"])
        self.assertNotIn("…", payload["message"])
        payload = self.suggested("specs_write", "read", spec=1, body="b")
        self.assertNotIn("call", payload)
        self.assertIn('specs_read(verb="read")', payload["message"])

    def test_a_suggested_call_carries_the_whole_root_however_long(self):
        root = "/r/" + "d" * 200
        payload = self.suggested("specs_write", "artifact_read", spec=1, name="a", root=root)
        self.assertIn(f'root="{root}"', payload["call"])
        self.assertNotIn("fill in", payload["message"])

    def test_a_bad_argument_comes_back_with_the_verbs_schema(self):
        payload, failed = self.surface.call_tool(
            "git_read", {"verb": "state", "nope": 1}, "/x", None)
        self.assertTrue(failed)
        self.assertEqual("mcp-bad-arguments", payload["code"])
        self.assertIn("properties", payload["inputSchema"])

    def test_help_returns_each_verbs_schema_or_one(self):
        payload, failed = self.surface.call_tool("git_read", {"verb": "help"}, "/x", None)
        self.assertFalse(failed)
        self.assertIn("state", [entry["verb"] for entry in payload["verbs"]])
        payload, failed = self.surface.call_tool(
            "specs_write", {"verb": "help", "of": "section_write"}, "/x", None)
        self.assertFalse(failed)
        self.assertEqual(["section_write"], [entry["verb"] for entry in payload["verbs"]])
        self.assertIn("sections", payload["verbs"][0]["inputSchema"]["properties"])

    def test_the_protocol_lists_and_calls_the_grouped_names(self):
        tools = server.handle(rpc(1, "tools/list"), "/x", None, self.surface)["result"]["tools"]
        self.assertIn("specs_read", {tool["name"] for tool in tools})
        self.assertNotIn("specs_status", {tool["name"] for tool in tools})
        reply = server.handle(rpc(2, "tools/call", {"name": "specs_status", "arguments": {}}),
                              "/x", None, self.surface)
        self.assertIn("error", reply)

    def test_the_specs_only_server_is_grouped_too(self):
        surface = grouped.GroupedSurface(specs_mcp.SURFACE)
        self.assertEqual({"specs_read", "specs_write", "specs_external"},
                         {tool["name"] for tool in surface.list_tools()})


class StringArguments(unittest.TestCase):
    """A client that types no flat argument sends it as a string; the verb's schema reads it back."""

    def setUp(self):
        self.surface = mcp_cli.surface()

    def sent(self, group, args):
        """What reaches the wrapped table for one grouped call."""
        with mock.patch.object(self.surface.inner, "call_tool",
                               return_value=({"ok": True}, False)) as call:
            self.surface.call_tool(group, args, "/x", None)
        return call.call_args.args[1]

    def refusal(self, group, args):
        payload, failed = self.surface.call_tool(group, args, str(PLUGIN_ROOT), None)
        self.assertTrue(failed, payload)
        self.assertEqual("mcp-bad-arguments", payload["code"], payload)
        return payload["message"]

    def test_objects_lists_booleans_and_integers_arrive_typed(self):
        sections = [{"heading": "Problem", "body": "[1]"}]
        for group, verb, key, text, expected in (
                ("specs_write", "record", "fields", '{"mode": "compose"}', {"mode": "compose"}),
                ("specs_write", "section_write", "sections", json.dumps(sections), sections),
                ("specs_write", "create", "sections", json.dumps(sections), sections),
                ("specs_read", "list", "limit", "40", 40),
                ("specs_read", "status", "specs", '["7", 8]', ["7", 8]),
                ("git_write", "worktree_acquire", "wait", "true", True),
                ("git_write", "worktree_acquire", "wait", "false", False),
                ("git_write", "worktree_acquire", "timeout_minutes", "5", 5),
                ("git_read", "history_log", "revs", '["HEAD"]', ["HEAD"]),
                ("git_read", "history_log", "range", '["HEAD"]', ["HEAD"])):
            with self.subTest(verb=verb, key=key, text=text):
                self.assertEqual(expected, self.sent(group, {"verb": verb, key: text})[key])

    def test_a_text_where_a_list_of_texts_is_asked_is_a_list_of_one(self):
        for group, verb, key, text, expected in (
                ("git_read", "history_log", "revs", "develop..HEAD", ["develop..HEAD"]),
                ("git_read", "history_log", "range", "HEAD", ["HEAD"]),
                ("git_read", "history_diff", "path", "a.txt", ["a.txt"]),
                ("specs_read", "status", "specs", "2865", ["2865"])):
            with self.subTest(verb=verb, key=key):
                self.assertEqual(expected, self.sent(group, {"verb": verb, key: text})[key])

    def test_a_string_inside_a_list_is_read_by_the_item_schema(self):
        args = {"verb": "link_add", "epic": "1",
                "members": '[{"spec": "2", "after": "[\\"a\\"]"}]'}
        self.assertEqual([{"spec": "2", "after": '["a"]'}],
                         self.sent("specs_write", args)["members"])

    def test_a_string_field_and_a_union_with_string_are_never_converted(self):
        for group, verb, key, text in (
                ("specs_write", "discover", "text", "true"),
                ("specs_write", "section_write", "body", "[1]"),
                ("specs_read", "status", "spec", "2763"),
                ("specs_read", "section", "headings", '["Problem"]')):
            with self.subTest(verb=verb, key=key):
                self.assertEqual(text, self.sent(group, {"verb": verb, key: text})[key])

    def test_an_ambiguous_or_malformed_value_is_refused_by_name(self):
        for group, verb, key, text in (
                ("git_write", "worktree_acquire", "wait", "yes"),
                ("git_write", "worktree_acquire", "wait", "True"),
                ("specs_read", "list", "limit", "4.5"),
                ("specs_read", "list", "limit", "9" * 5000),
                ("specs_read", "next", "autonomous", "no"),
                ("specs_write", "epic_add", "move", "yes"),
                ("specs_write", "record", "fields", '{"a": 1'),
                ("specs_write", "record", "fields", '{"a": "x", "a": "y"}'),
                ("specs_write", "record", "fields", '{"a": NaN}'),
                ("specs_write", "record", "fields", '["a"]'),
                ("specs_write", "section_write", "sections", '{"heading": "Problem"}'),
                ("git_read", "history_log", "revs", "a,b"),
                ("git_read", "history_log", "revs", '["HEAD"'),
                ("git_read", "history_log", "path", ""),
                ("specs_read", "status", "specs", "1,2")):
            args = {"verb": verb, key: text}
            if verb == "record":
                args.update(spec="1", name="refined")
            elif verb in ("next", "epic_add"):
                args.update(epic="1", **({"spec": "2"} if verb == "epic_add" else {}))
            elif verb == "section_write":
                args.update(spec="1")
            with self.subTest(verb=verb, key=key, text=text[:20]):
                self.assertIn(f"`{key}`", self.refusal(group, args))


class OneTextForAList(unittest.TestCase):
    """Walks every published list of texts: one word is a list of one; a text with a space is one
    item only in a list of free text; a command's words are never read from a text."""

    def setUp(self):
        self.surface = mcp_cli.surface()

    def lists_of_texts(self):
        for tool in self.surface.inner.list_tools():
            for key, prop in tool["inputSchema"]["properties"].items():
                if prop.get("type") == "array" and "string" in (prop["items"].get("type") or ""):
                    yield tool["name"], key, prop

    def test_every_list_of_texts_reads_one_text_only_where_it_has_one_meaning(self):
        seen = set()
        for name, key, prop in self.lists_of_texts():
            seen.add((name, key))
            words = (name, key) in grouped.COMMAND_WORDS
            # a command-word list described otherwise would slip into the wrapping rule unseen
            self.assertEqual(words, "command to" in prop.get("description", ""), (name, key))
            for text in ("word", "b.py c.py", "b.py\nc.py"):
                wrapped = not words and (text == "word" or (name, key) in grouped.TEXT_LISTS)
                args = {"verb": grouped.split(name)[1], key: text}
                with self.subTest(name=name, key=key, text=text), mock.patch.object(
                        self.surface.inner, "call_tool",
                        return_value=({"ok": True}, False)) as call:
                    payload, failed = self.surface.call_tool(
                        grouped.group_of(name), args, "/x", None)
                    if wrapped:
                        self.assertEqual([text], call.call_args.args[1][key])
                        continue
                    self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]))
                    self.assertIn(f"`{key}` is a list", payload["message"])
                    call.assert_not_called()
        self.assertIn(("specs_task", "files"), seen)
        self.assertLessEqual(grouped.COMMAND_WORDS | grouped.TEXT_LISTS, seen)

    def refusal(self, text):
        with mock.patch.object(server, "dispatch") as run:
            payload, failed = self.surface.call_tool(
                "config_read", {"verb": "host", "plan": True, "command": text},
                str(PLUGIN_ROOT.parent), None)
        self.assertEqual((True, "mcp-bad-arguments"), (failed, payload["code"]), text)
        run.assert_not_called()
        return payload["message"]

    def test_a_command_of_plain_words_is_refused_with_the_ready_call(self):
        for text, words in (("make test", ["make", "test"]), ("pytest", ["pytest"]),
                            (" make  a_1\tK=v,w@x%+:. ", ["make", "a_1", "K=v,w@x%+:."])):
            with self.subTest(text=text):
                self.assertIn('config_read(verb="host", plan=true, command=%s)'
                              % json.dumps(words), self.refusal(text))

    def test_any_other_command_is_refused_with_the_shape_and_no_call(self):
        for text in ("p -m x", "p a # note", "p {a,b}", "p [ab].py", "! p a", "V='a b' p", "V=1 p",
                     "make a && make b", "p\nq", "p\xa0q", "p *", "~/p", "-p", '["make"', "",
                     "p 'a b'", "p é"):
            with self.subTest(text=text):
                message = self.refusal(text)
                self.assertIn("one item per word", message)
                self.assertNotIn("config_read(", message)

    def test_a_json_list_keeps_a_name_with_a_space(self):
        for group, verb, key in (("config_read", "host", "command"),
                                 ("specs_write", "task", "files")):
            with self.subTest(key=key), mock.patch.object(
                    self.surface.inner, "call_tool", return_value=({"ok": True}, False)) as call:
                self.surface.call_tool(group, {"verb": verb, key: '["a b", "c"]'}, "/x", None)
                self.assertEqual(["a b", "c"], call.call_args.args[1][key])


class EveryTypedArgument(unittest.TestCase):
    """Walks every argument the server publishes, so one added later is held to the same rule."""

    GOOD = {"boolean": ("false", False), "integer": ("3", 3), "number": ("3", 3),
            "array": ('["1"]', ["1"]), "object": ('{"a": "b"}', {"a": "b"})}
    BAD = {"boolean": ("0", "False", "yes", ""), "integer": ("1.5", "abc", "9" * 5000, ""),
           "number": ("abc", "9" * 5000, ""), "array": ("x,y", '{"a": 1}', ""),
           "object": ("x", "[1]", "")}

    def setUp(self):
        self.surface = mcp_cli.surface()

    def typed_arguments(self):
        for tool in self.surface.inner.list_tools():
            for key, prop in tool["inputSchema"]["properties"].items():
                if isinstance(prop.get("type"), str) and prop["type"] != "string":
                    yield tool["name"], tool["inputSchema"], key, prop["type"]

    def others(self, name, schema, key):
        """The other arguments one call needs to reach the check of `key`."""
        dummy = {"array": ["x"], "integer": 1, "object": {"a": "b"}}
        out = {other: schema["properties"][other].get("enum", [None])[0]
               or dummy.get(str(schema["properties"][other].get("type")), "1")
               for other in schema.get("required", ()) if other != key}
        extra = {"specs_record": {"name": "refined", "fields": {"a": "b"}},
                 "specs_section_write": {"heading": "Problem", "body": "x"},
                 "specs_status": {} if key == "specs" else {"spec": "1"},
                 "specs_link_add": {"epic": "1"},
                 "specs_artifact_write": {"from_path": __file__},
                 "specs_handoff_write": {"from_path": __file__}}.get(name, {})
        if name == "specs_section_write" and key == "sections":
            extra = {}
        out.update({other: value for other, value in extra.items() if other != key})
        return out

    def test_a_well_formed_string_reaches_the_table_typed(self):
        for name, _, key, kind in self.typed_arguments():
            group, verb = grouped.group_of(name), grouped.split(name)[1]
            with self.subTest(name=name, key=key), mock.patch.object(
                    self.surface.inner, "call_tool", return_value=({"ok": True}, False)) as call:
                text, expected = self.GOOD[kind]
                self.surface.call_tool(group, {"verb": verb, key: text}, "/x", None)
                got = call.call_args.args[1][key]
                self.assertEqual((type(expected), expected), (type(got), got))

    def test_a_wrong_string_is_refused_by_name_and_runs_nothing(self):
        for name, schema, key, kind in self.typed_arguments():
            group, verb = grouped.group_of(name), grouped.split(name)[1]
            for bad in self.BAD[kind]:
                if (name, key, bad) == ("specs_status", "fields", "x,y"):
                    bad = "x,,y"   # `status` splits `fields` on commas, as the CLI does
                args = {"verb": verb, **self.others(name, schema, key), key: bad}
                with self.subTest(name=name, key=key, bad=bad[:12]), \
                        mock.patch.object(server, "dispatch") as run:
                    payload, failed = self.surface.call_tool(
                        group, args, str(PLUGIN_ROOT.parent), None)
                    self.assertTrue(failed, payload)
                    self.assertEqual("mcp-bad-arguments", payload["code"], payload)
                    self.assertIn(f"`{key}", payload["message"])
                    run.assert_not_called()

    def test_a_text_that_looks_like_json_stays_text(self):
        for group, verb, key in (("git_write", "commit", "subject"),
                                 ("git_write", "commit", "task"),
                                 ("specs_write", "discover", "text"),
                                 ("specs_write", "title", "title")):
            for text in ('{"a": 1}', "[1]", "false", "0"):
                with self.subTest(verb=verb, key=key, text=text), mock.patch.object(
                        self.surface.inner, "call_tool",
                        return_value=({"ok": True}, False)) as call:
                    self.surface.call_tool(group, {"verb": verb, key: text}, "/x", None)
                    self.assertEqual(text, call.call_args.args[1][key])

    def test_a_members_after_sent_as_a_json_list_is_read_as_the_list(self):
        members = [{"spec": "2", "after": '["a", "b"]'}]
        self.assertEqual(["a", "b"], specs_mcp._members({"members": members})[0]["after"])
        with self.assertRaises(specs_mcp.ToolArgs):
            specs_mcp._members({"members": [{"spec": "2", "after": '["a"'}]})


if __name__ == "__main__":
    unittest.main()
