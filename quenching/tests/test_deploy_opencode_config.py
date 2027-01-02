"""The OpenCode extras the deploy merges into `opencode.json`: the subagent depth and the
`external_directory` allows for the slots and the store, and the global `experimental` read."""

import _paths  # noqa: F401
import json
import os
import pathlib
import sys
import tempfile
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.common import access  # noqa: E402
from quenching.deploy import mcpfiles  # noqa: E402

ARGV = ["python3", ".agents/quenching/assets/bin/cq", "mcp"]
PATTERNS = ["~/p/repo-slot-*", "~/p/repo.*"]
BASH = [".agents/quenching/bin/cq *", "python3 .agents/quenching/bin/cq *"]
EXTRAS = {"subagentDepth": mcpfiles.SUBAGENT_DEPTH, "externalDirectory": PATTERNS, "bash": BASH}


def merge(text, extras=EXTRAS):
    out = mcpfiles.merged(mcpfiles.OPENCODE, text, ARGV, extras)
    return None if out is None else json.loads(out)


def merge_text(text, extras=EXTRAS):
    return mcpfiles.merged(mcpfiles.OPENCODE, text, ARGV, extras)


class AGlobalDenyTheAskPrevailsOver(unittest.TestCase):
    """The deploy's `ask` is read after the person's global rules, so it beats their `deny`: the
    output says so, and the committed file keeps the question for everyone else (spec 3416)."""

    def warnings(self, permission):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "opencode", "opencode.json")
            path.parent.mkdir()
            path.write_text(json.dumps({"permission": permission}), encoding="utf-8")
            extras = {**EXTRAS, "ask": list(access.ASK_PATTERNS)}
            text = merge_text(None, extras)
            return [line for line in mcpfiles.shadowed_warnings(
                text, extras, {"XDG_CONFIG_HOME": tmp, "HOME": tmp}) if "`ask`" in line]

    def test_the_deny_is_named(self):
        (line,) = self.warnings({"bash": {"*finding-return*": "deny"}})
        self.assertIn("`bash` `*finding-return*`: deny", line)

    def test_a_general_deny_that_covers_the_command_is_named(self):
        for permission in ({"bash": "deny"}, {"*": "deny"}, {"bash": {"*--write*": "deny"}}):
            with self.subTest(permission=permission):
                (line,) = self.warnings(permission)
                self.assertIn("deny", line)

    def test_a_deny_the_person_gave_back_says_nothing(self):
        self.assertEqual([], self.warnings({"bash": {"*": "deny", "*--write*": "allow"}}))

    def test_no_deny_says_nothing(self):
        self.assertEqual([], self.warnings({"bash": {"*finding-return*": "ask"}}))
        self.assertEqual([], self.warnings({"bash": {"rm *": "deny"}}))


class TheOpencodeEntry(unittest.TestCase):
    """OpenCode 2.2 under `protocol: auto` probes the 2026-07-28 revision and refuses the legacy
    `initialize` after a late answer; the entry pins `legacy`, the handshake `cq mcp` serves."""

    def test_the_entry_pins_the_legacy_protocol(self):
        self.assertEqual({"type": "local", "command": ARGV, "enabled": True, "protocol": "legacy"},
                         merge(None)["mcp"]["quenching"])

    def test_an_entry_without_the_key_gets_it_on_the_next_merge(self):
        old = json.dumps({"mcp": {"quenching": {"type": "local", "command": ARGV,
                                                "enabled": True}}})
        self.assertEqual("legacy", merge(old)["mcp"]["quenching"]["protocol"])


class TheOpencodeExtras(unittest.TestCase):
    def test_an_empty_file_gets_the_depth_and_both_allows(self):
        doc = merge(None)
        self.assertEqual(4, doc["experimental"]["subagent_depth"])
        self.assertEqual({p: "allow" for p in PATTERNS}, doc["permission"]["external_directory"])
        self.assertEqual({p: "allow" for p in BASH}, doc["permission"]["bash"])
        self.assertIn("quenching", doc["mcp"])

    def test_a_higher_project_depth_and_the_other_keys_survive(self):
        doc = merge(json.dumps({"experimental": {"subagent_depth": 6, "todo": True},
                                "permission": {"edit": "ask",
                                               "external_directory": {"*": "ask"}}}))
        self.assertEqual({"subagent_depth": 6, "todo": True}, doc["experimental"])
        self.assertEqual("ask", doc["permission"]["edit"])
        self.assertEqual("ask", doc["permission"]["external_directory"]["*"])
        self.assertEqual("allow", doc["permission"]["external_directory"][PATTERNS[0]])
        self.assertEqual({p: "allow" for p in BASH}, doc["permission"]["bash"])

    def test_a_lower_project_depth_is_raised(self):
        doc = merge(json.dumps({"experimental": {"subagent_depth": 2}}))
        self.assertEqual(4, doc["experimental"]["subagent_depth"])

    def test_no_depth_leaves_experimental_alone(self):
        doc = merge(None, {"subagentDepth": None, "externalDirectory": PATTERNS, "bash": BASH})
        self.assertNotIn("experimental", doc)

    def test_a_user_bash_entry_survives_and_a_deny_is_kept(self):
        doc = merge(json.dumps({"permission": {"bash": {"git status": "allow",
                                                        BASH[0]: "deny"}}}))
        self.assertEqual("allow", doc["permission"]["bash"]["git status"])
        self.assertEqual("deny", doc["permission"]["bash"][BASH[0]])
        self.assertEqual("allow", doc["permission"]["bash"][BASH[1]])

    def test_a_permission_that_is_not_an_object_refuses_the_merge(self):
        self.assertIsNone(merge(json.dumps({"permission": "allow"})))
        self.assertIsNone(merge(json.dumps({"experimental": []})))

    def test_removal_takes_out_only_what_still_holds_the_written_value(self):
        written = mcpfiles.merged(mcpfiles.OPENCODE, json.dumps({"theme": "dark"}), ARGV, EXTRAS)
        doc = json.loads(written)
        doc["permission"]["external_directory"][PATTERNS[1]] = "deny"
        out = json.loads(mcpfiles.removed(mcpfiles.OPENCODE, json.dumps(doc), EXTRAS))
        self.assertNotIn("experimental", out)
        self.assertEqual({PATTERNS[1]: "deny"}, out["permission"]["external_directory"])
        self.assertEqual("dark", out["theme"])

    def test_removal_of_everything_the_deploy_wrote_empties_the_file(self):
        written = mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV, EXTRAS)
        self.assertEqual("", mcpfiles.removed(mcpfiles.OPENCODE, written, EXTRAS))

    def test_strip_keeps_the_mcp_entry(self):
        written = mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV, EXTRAS)
        doc = json.loads(mcpfiles.opencode_strip(written, EXTRAS))
        self.assertEqual({"$schema", "mcp"}, set(doc))

    def test_removal_of_bash_takes_only_the_recorded_allow(self):
        user = json.dumps({"permission": {"bash": {"git status": "allow"}}})
        written = mcpfiles.merged(mcpfiles.OPENCODE, user, ARGV, EXTRAS)
        doc = json.loads(mcpfiles.removed(mcpfiles.OPENCODE, written, EXTRAS))
        self.assertEqual({"git status": "allow"}, doc["permission"]["bash"])


TOOL = mcpfiles.WORKTREE_TOOL
# What a deploy before 2307 recorded: the deny no OpenCode permission key honours.
LEGACY = {**EXTRAS, "denyTools": [TOOL]}


def guarded_target(tmp, key):
    target = pathlib.Path(tmp)
    (target / ".agents").mkdir()
    git = {} if key is None else {"worktreeGuard": key}
    (target / ".agents" / "quenching.json").write_text(
        json.dumps({"shared": {"git": git}}), encoding="utf-8")
    return target


class TheWorktreeToolIsNeverDenied(unittest.TestCase):
    """No permission key refuses `worktree_create` (OpenCode v2.4.4); only the plugin does."""

    def test_the_deploy_derives_no_deny_whatever_the_key(self):
        from quenching.deploy import cli
        for key in (True, False, None):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                target = guarded_target(tmp, key)
                for recorded in (None, {"subagentDepth": None, "externalDirectory": [], "bash": [],
                                        "denyTools": [TOOL]}):
                    extras, _ = cli._opencode_wanted(target, None, {},
                                                     recorded=recorded)
                    self.assertEqual([], extras["denyTools"])

    def test_the_next_deploy_retires_the_recorded_deny(self):
        from quenching.deploy import cli
        with tempfile.TemporaryDirectory() as tmp:
            target = guarded_target(tmp, True)
            legacy = mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV, LEGACY)
            (target / mcpfiles.OPENCODE).write_text(legacy, encoding="utf-8")
            previous = {"mcpFiles": [mcpfiles.OPENCODE],
                        "opencodeConfig": mcpfiles.written_extras(None, LEGACY)}
            out = cli._mcp_merge(target, {mcpfiles.OPENCODE: ARGV}, previous, env={})
            written = {f["rel"]: f["text"] for f in out["files"]}
            self.assertNotIn(TOOL, json.loads(written[mcpfiles.OPENCODE])["permission"])
            self.assertEqual([], out["opencode"]["denyTools"])

    def test_a_user_value_the_deploy_never_recorded_survives(self):
        for value in ("allow", "deny"):
            with self.subTest(value=value):
                user = mcpfiles.merged(mcpfiles.OPENCODE, json.dumps({"permission": {TOOL: value}}),
                                       ARGV, EXTRAS)
                stripped = json.loads(mcpfiles.opencode_strip(user, EXTRAS))
                self.assertEqual(value, stripped["permission"][TOOL])

    def test_the_strip_keeps_a_recorded_tool_the_user_turned_to_allow(self):
        doc = json.loads(mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV, LEGACY))
        doc["permission"][TOOL] = "allow"
        out = json.loads(mcpfiles.opencode_strip(json.dumps(doc), LEGACY))
        self.assertEqual("allow", out["permission"][TOOL])

    def test_the_slot_flow_never_calls_the_native_tool(self):
        root = PLUGIN_ROOT / "assets" / "bin" / "quenching" / "git"
        for path in root.glob("*.py"):
            self.assertNotIn(TOOL, path.read_text(encoding="utf-8"), path.name)


class TheRecordIsOnlyWhatWasWritten(unittest.TestCase):
    def test_an_empty_file_records_the_depth_and_both_allows(self):
        self.assertEqual({"subagentDepth": 4, "denyTools": [], "externalDirectory": PATTERNS, "bash": BASH},
                         mcpfiles.written_extras(None, EXTRAS))

    def test_a_user_depth_equal_or_higher_is_not_recorded(self):
        for value in (4, 6):
            text = json.dumps({"experimental": {"subagent_depth": value}})
            self.assertIsNone(mcpfiles.written_extras(text, EXTRAS)["subagentDepth"])

    def test_a_lower_user_depth_is_raised_and_recorded(self):
        text = json.dumps({"experimental": {"subagent_depth": 2}})
        self.assertEqual(4, mcpfiles.written_extras(text, EXTRAS)["subagentDepth"])

    def test_an_allow_the_user_already_had_is_not_recorded(self):
        text = json.dumps({"permission": {"external_directory": {PATTERNS[0]: "allow"}}})
        self.assertEqual([PATTERNS[1]], mcpfiles.written_extras(text, EXTRAS)["externalDirectory"])

    def test_a_bash_allow_the_user_already_had_is_not_recorded(self):
        text = json.dumps({"permission": {"bash": {BASH[0]: "allow"}}})
        self.assertEqual([BASH[1]], mcpfiles.written_extras(text, EXTRAS)["bash"])

    def test_removal_keeps_the_depth_and_the_allow_the_user_already_had(self):
        user = json.dumps({"experimental": {"subagent_depth": 4},
                           "permission": {"external_directory": {PATTERNS[0]: "allow"}}})
        written = mcpfiles.merged(mcpfiles.OPENCODE, user, ARGV, EXTRAS)
        recorded = mcpfiles.written_extras(user, EXTRAS)
        out = json.loads(mcpfiles.removed(mcpfiles.OPENCODE, written, recorded))
        self.assertEqual(4, out["experimental"]["subagent_depth"])
        self.assertEqual({PATTERNS[0]: "allow"}, out["permission"]["external_directory"])
        self.assertNotIn("mcp", out)


class TheGlobalExperimental(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name)
        (self.home / "opencode").mkdir()
        self.env = {"XDG_CONFIG_HOME": str(self.home)}

    def write(self, text, name="opencode.jsonc"):
        (self.home / "opencode" / name).write_text(text, encoding="utf-8")

    def test_jsonc_comments_and_trailing_commas_are_read(self):
        self.write('{\n  // a note\n  "url": "http://x//y",\n  /* block */\n'
                   '  "experimental": {"todo": true, "subagent_depth": 5,},\n}\n')
        found, unreadable = mcpfiles.global_experimental(self.env)
        self.assertEqual([], unreadable)
        self.assertEqual(["subagent_depth", "todo"], list(found.values())[0])

    def test_a_global_key_the_project_lacks_is_hidden(self):
        self.write('{"experimental": {"todo": true, "subagent_depth": 5}}')
        hidden, _ = mcpfiles.hidden_by_depth(None, self.env)
        self.assertEqual([["todo"]], list(hidden.values()))

    def test_a_global_depth_alone_hides_nothing(self):
        self.write('{"experimental": {"subagent_depth": 5}}')
        self.assertEqual(({}, []), mcpfiles.hidden_by_depth(None, self.env))

    def test_a_key_the_project_already_carries_hides_nothing(self):
        self.write('{"experimental": {"todo": true}}')
        project = json.dumps({"experimental": {"todo": False}})
        self.assertEqual(({}, []), mcpfiles.hidden_by_depth(project, self.env))

    def test_an_unreadable_global_is_reported(self):
        self.write("{ not json")
        hidden, unreadable = mcpfiles.hidden_by_depth(None, self.env)
        self.assertEqual({}, hidden)
        self.assertEqual(1, len(unreadable))

    def test_opencode_config_comes_first(self):
        custom = self.home / "custom.json"
        custom.write_text('{"experimental": {"todo": true}}', encoding="utf-8")
        paths = mcpfiles.global_config_paths({**self.env, "OPENCODE_CONFIG": str(custom)})
        self.assertEqual(str(custom), paths[0])
        self.assertEqual(os.path.join(str(self.home), "opencode", "opencode.json"), paths[1])


if __name__ == "__main__":
    unittest.main()
