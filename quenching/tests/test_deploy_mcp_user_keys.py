"""The deploy owns only its own keys of the `quenching` MCP entry: what the user added to it, in
`.mcp.json`, `opencode.json` and `.codex/config.toml`, survives a write, a second write changes
nothing, drift in an owned key is repaired, and a file that does not parse is refused."""

import json
import pathlib
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.deploy import mcpfiles  # noqa: E402

ARGV = ["python3", ".agents/quenching/assets/bin/cq", "mcp"]
OTHER = ["python3", "x/cq", "specs", "mcp"]


class TheJsonEntries(unittest.TestCase):
    def check(self, rel, section, user_entry):
        text = json.dumps({"keep": [1, {"a": None}], section: {"other": {"command": "x"},
                                                              "quenching": user_entry}})
        once = mcpfiles.merged(rel, text, ARGV)
        entry = json.loads(once)[section]["quenching"]
        for key, value in user_entry.items():
            if key not in ("type", "command", "args", "protocol"):
                self.assertEqual(value, entry[key], key)
        self.assertEqual({"command": "x"}, json.loads(once)[section]["other"])
        self.assertEqual([1, {"a": None}], json.loads(once)["keep"])
        self.assertEqual(once, mcpfiles.merged(rel, once, ARGV))
        return once, entry

    def test_claude_keeps_env_and_nested_user_keys(self):
        _, entry = self.check(mcpfiles.CLAUDE, "mcpServers",
                              {"type": "stdio", "command": "old", "args": ["z"],
                               "env": {"A": "1", "N": {"deep": [1, 2]}}, "timeout": 9})
        self.assertEqual(ARGV[1:], entry["args"])
        self.assertEqual("${QUENCHING_PYTHON:-python3}", entry["command"])

    def test_opencode_keeps_a_server_the_user_turned_off(self):
        _, entry = self.check(mcpfiles.OPENCODE, "mcp",
                              {"type": "local", "command": ["old"], "enabled": False,
                               "environment": {"K": "v"}, "timeout": 5000})
        self.assertIs(False, entry["enabled"])
        self.assertEqual(["{env:QUENCHING_PYTHON}", *ARGV[1:]], entry["command"])
        self.assertEqual("legacy", entry["protocol"])

    def test_opencode_enables_a_fresh_entry(self):
        entry = json.loads(mcpfiles.merged(mcpfiles.OPENCODE, None, ARGV))["mcp"]["quenching"]
        self.assertIs(True, entry["enabled"])

    def test_drift_in_an_owned_key_is_a_difference_and_is_repaired(self):
        for rel, section in ((mcpfiles.CLAUDE, "mcpServers"), (mcpfiles.OPENCODE, "mcp")):
            good = mcpfiles.merged(rel, None, ARGV)
            doc = json.loads(good)
            doc[section]["quenching"]["env"] = {"A": "1"}
            kept = json.dumps(doc, indent=2) + "\n"
            self.assertEqual(kept, mcpfiles.merged(rel, kept, ARGV))
            drifted = mcpfiles.merged(rel, good, OTHER)
            self.assertNotEqual(good, drifted)
            doc[section]["quenching"]["args" if rel == mcpfiles.CLAUDE else "command"] = ["bad"]
            repaired = mcpfiles.merged(rel, json.dumps(doc), ARGV)
            self.assertEqual(good, json.dumps(json.loads(repaired), indent=2) + "\n"
                             if "env" not in json.loads(repaired)[section]["quenching"] else good)

    def test_a_retired_key_is_dropped_and_the_rest_stays(self):
        text = json.dumps({"mcpServers": {"quenching": {"type": "stdio", "old": 1, "mine": 2}}})
        with mock.patch.dict(mcpfiles.RETIRED, {mcpfiles.CLAUDE: ("old",)}):
            entry = json.loads(mcpfiles.merged(mcpfiles.CLAUDE, text, ARGV))["mcpServers"]["quenching"]
        self.assertNotIn("old", entry)
        self.assertEqual(2, entry["mine"])

    def test_remove_takes_the_entry_and_leaves_the_other_servers(self):
        text = json.dumps({"mcpServers": {"other": {"command": "x"},
                                          "quenching": {"command": "a", "env": {"A": "1"}}}})
        left = json.loads(mcpfiles.removed(mcpfiles.CLAUDE, text))
        self.assertEqual({"mcpServers": {"other": {"command": "x"}}}, left)
        only = json.dumps({"mcpServers": {"quenching": {"command": "a", "env": {}}}})
        self.assertEqual("", mcpfiles.removed(mcpfiles.CLAUDE, only))

    def test_invalid_input_is_refused(self):
        for rel in (mcpfiles.CLAUDE, mcpfiles.OPENCODE):
            self.assertIsNone(mcpfiles.merged(rel, '{"a": 1, // c\n}', ARGV))
            self.assertIsNone(mcpfiles.merged(rel, "[1]", ARGV))
            self.assertIsNone(mcpfiles.removed(rel, "{nope"))


TOML = '''# my codex config
model = "x"

[mcp_servers.other]
command = "o"  # keep

[mcp_servers.quenching]
# why this one
"startup_timeout_sec" = 30
command = 'old'
args = [
  "a",   # first
  "b",
]
env = { A = "1", "B.c" = "2" }
tools = ["x", "y"]

[mcp_servers.quenching.env_vars]
HOME = "/h"  # nested

[profiles.p]
model = "y"
'''


class TheTomlEntry(unittest.TestCase):
    def merged(self, text, argv=ARGV):
        return mcpfiles.merged(mcpfiles.CODEX, text, argv)

    def test_user_keys_comments_and_other_tables_survive(self):
        out = self.merged(TOML)
        for kept in ("# my codex config", "# why this one", '"startup_timeout_sec" = 30',
                     'env = { A = "1", "B.c" = "2" }', 'tools = ["x", "y"]',
                     "[mcp_servers.quenching.env_vars]", 'HOME = "/h"  # nested',
                     '[mcp_servers.other]', 'command = "o"  # keep', "[profiles.p]"):
            self.assertIn(kept, out)
        entry = tomllib.loads(out)["mcp_servers"]["quenching"]
        self.assertEqual("python3", entry["command"])
        self.assertEqual(ARGV[1:], entry["args"])
        self.assertEqual({"A": "1", "B.c": "2"}, entry["env"])
        self.assertEqual({"HOME": "/h"}, entry["env_vars"])
        self.assertEqual({"command": "o"}, tomllib.loads(out)["mcp_servers"]["other"])

    def test_a_second_write_is_a_no_op(self):
        once = self.merged(TOML)
        self.assertEqual(once, self.merged(once))
        fresh = self.merged(None)
        self.assertEqual(fresh, self.merged(fresh))

    def test_an_equal_value_written_another_way_is_not_drift(self):
        text = '[mcp_servers.quenching]\ncommand = \'python3\'\nargs = [".agents/quenching/assets/bin/cq", "mcp"]\n'
        self.assertEqual(text, self.merged(text))

    def test_drift_in_an_owned_key_is_repaired(self):
        once = self.merged(TOML)
        changed = self.merged(once, OTHER)
        self.assertNotEqual(once, changed)
        self.assertEqual(OTHER[1:], tomllib.loads(changed)["mcp_servers"]["quenching"]["args"])
        self.assertEqual({"A": "1", "B.c": "2"}, tomllib.loads(changed)["mcp_servers"]["quenching"]["env"])

    def test_a_missing_owned_key_is_added(self):
        out = self.merged('[mcp_servers.quenching]\nenv = { A = "1" }\n')
        entry = tomllib.loads(out)["mcp_servers"]["quenching"]
        self.assertEqual(ARGV[1:], entry["args"])
        self.assertEqual({"A": "1"}, entry["env"])

    def test_only_subtables_get_a_root_table(self):
        out = self.merged('[mcp_servers.quenching.env_vars]\nHOME = "/h"\n')
        entry = tomllib.loads(out)["mcp_servers"]["quenching"]
        self.assertEqual("python3", entry["command"])
        self.assertEqual({"HOME": "/h"}, entry["env_vars"])

    def test_a_retired_key_is_dropped(self):
        text = '[mcp_servers.quenching]\nold = [\n 1,\n]\nmine = 2\ncommand = "python3"\n'
        with mock.patch.dict(mcpfiles.RETIRED, {mcpfiles.CODEX: ("old",)}):
            entry = tomllib.loads(self.merged(text))["mcp_servers"]["quenching"]
        self.assertNotIn("old", entry)
        self.assertEqual(2, entry["mine"])

    def test_a_trailing_comment_survives_the_new_value(self):
        text = ('[mcp_servers.quenching]\ncommand = "python"  # my note\n'
                'args = ["x"]\t# another\nmine = 1\n')
        out = self.merged(text)
        self.assertIn('command = "python3"  # my note\n', out)
        self.assertIn('\t# another\n', out)
        self.assertEqual("python3", tomllib.loads(out)["mcp_servers"]["quenching"]["command"])
        self.assertEqual(1, tomllib.loads(out)["mcp_servers"]["quenching"]["mine"])

    def test_a_hash_inside_a_string_is_not_a_comment(self):
        text = ("[mcp_servers.quenching]\ncommand = 'py#thon'\n"
                'args = ["a#b", "q\\"#"]  # note # more\n')
        out = self.merged(text)
        self.assertIn('command = "python3"\n', out)
        self.assertNotIn("py#thon", out)
        self.assertIn(" # note # more\n", out)
        self.assertNotIn("a#b", out)
        entry = tomllib.loads(out)["mcp_servers"]["quenching"]
        self.assertEqual(ARGV[1:], entry["args"])

    def test_a_multiline_value_keeps_the_comment_after_its_closing_bracket(self):
        text = '[mcp_servers.quenching]\ncommand = "python3"\nargs = [\n  "a",\n]  # closes\n'
        out = self.merged(text)
        self.assertIn(f'args = {json.dumps(ARGV[1:])}  # closes\n', out)

    def test_an_equal_value_with_a_comment_is_byte_identical(self):
        text = ('[mcp_servers.quenching]\ncommand = "python3"  # c\n'
                'args = [".agents/quenching/assets/bin/cq", "mcp"]  # a\n')
        self.assertEqual(text, self.merged(text))

    def test_the_entry_in_a_form_that_cannot_be_edited_is_refused(self):
        self.assertIsNone(self.merged('[mcp_servers]\nquenching = { command = "x", args = [] }\n'))

    def test_invalid_toml_is_refused(self):
        self.assertIsNone(self.merged("[mcp_servers.quenching\ncommand = 1"))
        self.assertIsNone(mcpfiles.removed(mcpfiles.CODEX, "= nope"))

    def test_remove_takes_the_table_and_its_subtables_only(self):
        out = mcpfiles.removed(mcpfiles.CODEX, TOML)
        self.assertNotIn("quenching", out)
        self.assertIn("# my codex config", out)
        self.assertEqual({"command": "o"}, tomllib.loads(out)["mcp_servers"]["other"])
        self.assertEqual("", mcpfiles.removed(mcpfiles.CODEX, self.merged(None)))


class TheWarningForAFileItCannotMerge(unittest.TestCase):
    def warnings(self, rel, text):
        from quenching.deploy import cli
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp)
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            (target / rel).write_text(text, encoding="utf-8")
            out = cli._mcp_merge(target, {rel: ARGV}, None, env={})
            self.assertEqual([], out["files"])
            self.assertEqual(text, (target / rel).read_text(encoding="utf-8"))
            return out["warnings"]

    def test_a_valid_toml_in_an_unsupported_form_names_the_table_to_edit(self):
        for text in ('[mcp_servers]\nquenching = { command = "x", args = [] }\n',
                     '[mcp_servers]\nquenching.command = "x"\n',
                     'mcp_servers.quenching.command = "x"\n'):
            with self.subTest(text=text):
                [warning] = self.warnings(mcpfiles.CODEX, text)
                self.assertIn("valid TOML", warning)
                self.assertNotIn("not valid", warning)
                self.assertIn("[mcp_servers.quenching]", warning)

    def test_a_broken_toml_is_called_invalid(self):
        [warning] = self.warnings(mcpfiles.CODEX, "[mcp_servers.quenching\ncommand = 1")
        self.assertIn("not valid TOML", warning)
        self.assertNotIn("[mcp_servers.quenching]", warning)

    def test_the_json_files_keep_their_warning(self):
        [warning] = self.warnings(mcpfiles.CLAUDE, "[1]")
        self.assertIn("is not a file this deploy can merge", warning)


if __name__ == "__main__":
    unittest.main()
