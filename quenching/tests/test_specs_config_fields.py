"""`cq specs config --fields` and the tool's `fields`: the asked paths only."""
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import catalog, cli as mcp_cli
from quenching.specs.commands import cli


class ConfigFields(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="quenching-config-fields-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        # A readable store: without an `origin` every answer would carry `configUnread`.
        origin = os.path.realpath(tempfile.mkdtemp(prefix="quenching-config-fields-origin-"))
        self.addCleanup(shutil.rmtree, origin, True)
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True)
        subprocess.run(["git", "-C", self.tmp, "remote", "add", "origin", origin], check=True)
        config = pathlib.Path(self.tmp) / ".agents" / "quenching.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"backend": "git", "shared": {"sharedPaths": [".tmp"]}}),
                          encoding="utf-8")

    def run_cq(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--root", self.tmp, "config", *argv])
        return code, out.getvalue()

    def test_only_the_asked_paths_on_one_line(self):
        code, out = self.run_cq("--fields", "sharedPaths,flow,profiles.installed")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("\n"), 1)
        row = json.loads(out)
        self.assertEqual(list(row), ["ok", "sharedPaths", "flow", "profiles.installed"])
        self.assertEqual(row["sharedPaths"], [".tmp"])
        self.assertIsNone(row["profiles.installed"])

    def test_a_key_the_repository_does_not_declare_reads_null(self):
        code, out = self.run_cq("--fields", "storeRefusal")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out), {"ok": True, "storeRefusal": None})

    def test_guidance_is_answered_only_when_declared(self):
        code, out = self.run_cq("--fields", "guidance.execute")
        self.assertEqual(code, 0, out)
        self.assertIsNone(json.loads(out)["guidance.execute"])
        self.assertNotIn("guidance", json.loads(self.run_cq("--json")[1]))
        config = pathlib.Path(self.tmp) / ".agents" / "quenching.json"
        config.write_text(json.dumps({"backend": "git", "shared": {"guidance": {
            "execute": " small steps ", "review": "  "}}}), encoding="utf-8")
        self.assertEqual(json.loads(self.run_cq("--json")[1])["guidance"], {"execute": "small steps"})
        self.assertEqual(json.loads(self.run_cq("--fields", "guidance.execute")[1])["guidance.execute"],
                         "small steps")

    def test_an_unknown_or_empty_field_is_refused_with_the_valid_ones(self):
        for asked in ("sharedPaths,nope", "fileDeclared", ""):
            with self.subTest(asked=asked):
                code, out = self.run_cq("--fields", asked, "--json")
                self.assertEqual(code, 2, out)
                payload = json.loads(out)
                self.assertEqual(payload["code"], "sp-unknown-field")
                self.assertIn("sharedPaths", payload["fields"])
                self.assertNotIn("fileDeclared", payload["fields"])

    def test_a_file_that_cannot_be_read_is_named_without_being_asked(self):
        cases = (('{"backend": "git",}', "unparseable"),
                 ('{"worktreeSetup": "make"}', "migrationRefusal"))
        config = pathlib.Path(self.tmp) / ".agents" / "quenching.json"
        for text, signal in cases:
            with self.subTest(signal=signal):
                config.write_text(text, encoding="utf-8")
                code, out = self.run_cq("--fields", "hooks,sharedPaths")
                self.assertEqual(code, 0, out)
                row = json.loads(out)
                self.assertEqual(list(row), ["ok", "hooks", "sharedPaths", signal])
                whole = json.loads(self.run_cq("--json")[1])
                self.assertEqual(row[signal], whole[signal])
                asked = json.loads(self.run_cq("--fields", f"{signal},hooks")[1])
                self.assertEqual(list(asked), ["ok", signal, "hooks"])

    def test_a_store_configuration_that_was_not_read_is_named_without_being_asked(self):
        unread = {"code": "sp-role-policy-unread", "exit": 2, "message": "not read"}
        with mock.patch("quenching.specs.backends.git.held_config", lambda root: ({}, unread)):
            code, out = self.run_cq("--fields", "people")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out), {"ok": True, "people": [], "configUnread": unread})
        code, out = self.run_cq("--fields", "configUnread")
        self.assertEqual((code, json.loads(out)), (0, {"ok": True, "configUnread": None}), out)

    def test_without_fields_the_answer_is_the_whole_one(self):
        code, out = self.run_cq("--json")
        self.assertEqual(code, 0, out)
        payload = json.loads(out)
        self.assertIn("tagCatalog", payload)
        self.assertIn("subjects", payload)

    def test_the_tool_takes_a_list_and_a_lone_name(self):
        for asked, keys in ((["sharedPaths", "flow"], ["sharedPaths", "flow"]),
                            ("sharedPaths", ["sharedPaths"])):
            with self.subTest(asked=asked):
                payload, is_error = mcp_cli.surface().call_tool(
                    "specs_read", {"verb": "config", "fields": asked}, self.tmp, None)
                self.assertFalse(is_error, payload)
                self.assertEqual(list(payload), ["ok", *keys], payload)

    def test_the_tool_refuses_an_empty_list(self):
        payload, is_error = catalog.call("specs_config", {"fields": []}, self.tmp)
        self.assertTrue(is_error, payload)
        self.assertEqual(payload["code"], "sp-unknown-field")


if __name__ == "__main__":
    unittest.main()
