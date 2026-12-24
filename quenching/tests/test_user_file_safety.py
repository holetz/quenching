"""A write never drops the person's value or closes their file, and a file that is not UTF-8 is
refused by name."""
from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
from quenching.common.io import write_text
from quenching.config import main as config_main
from quenching.knowledge.cli import main as knowledge_main
from quenching.portal.settings_data import write_payload


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.path = self.repo / ".agents" / "quenching.json"
        self.path.parent.mkdir()

    def run_cli(self, entry, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = entry([*args])
        return code, out.getvalue(), err.getvalue()


class PathNotAnObject(Sandbox):
    def test_set_and_unset_refuse_naming_the_node_and_not_its_value(self):
        for value in ("private words", None, ["private words"]):
            before = json.dumps({"shared": {"autonomy": value}})
            self.path.write_text(before, encoding="utf-8")
            for args in (("set", "shared.autonomy.runAloneUpTo", "high"),
                         ("unset", "shared.autonomy.runAloneUpTo")):
                code, out, _ = self.run_cli(config_main, "--root", str(self.repo), *args,
                                            "--layer", "project", "--json")
                payload = json.loads(out)
                self.assertEqual((2, "cq-config-path-not-object", "shared.autonomy"),
                                 (code, payload["code"], payload["node"]))
                self.assertNotIn("private words", out)
                self.assertEqual(before, self.path.read_text(encoding="utf-8"))

    def test_the_portal_preview_refuses_the_same_way(self):
        before = json.dumps({"shared": "private words"})
        self.path.write_text(before, encoding="utf-8")
        status, body = write_payload(str(self.repo), {
            "key": "shared.autonomy.runAloneUpTo", "layer": "project", "value": "high"},
            threading.Lock())
        self.assertEqual((409, "cq-config-path-not-object", "shared"),
                         (status, body["code"], body["node"]))
        self.assertNotIn("private words", json.dumps(body))
        self.assertEqual(before, self.path.read_text(encoding="utf-8"))


@unittest.skipIf(os.name == "nt", "POSIX mode bits")
class FileMode(Sandbox):
    def mode(self):
        return stat.S_IMODE(self.path.stat().st_mode)

    def test_an_existing_file_keeps_its_mode(self):
        for mode in (0o644, 0o640, 0o600):
            self.path.write_text("{}", encoding="utf-8")
            self.path.chmod(mode)
            write_text(str(self.path), "new")
            self.assertEqual((mode, "new"), (self.mode(), self.path.read_text(encoding="utf-8")))

    def test_a_new_file_stays_private(self):
        write_text(str(self.path), "new")
        self.assertEqual(0o600, self.mode())

    def test_a_chmod_that_fails_does_not_lose_the_write(self):
        self.path.write_text("{}", encoding="utf-8")
        with mock.patch("os.chmod", side_effect=PermissionError):
            write_text(str(self.path), "new")
        self.assertEqual("new", self.path.read_text(encoding="utf-8"))
        self.assertEqual([self.path], list(self.path.parent.iterdir()))


class NotUtf8(Sandbox):
    def assert_refused(self, entry, *args, name):
        code, out, err = self.run_cli(entry, *args)
        self.assertEqual(2, code, out + err)
        self.assertIn(name, out + err)
        self.assertNotIn("Traceback", out + err)

    def test_config_set_and_unset(self):
        self.path.write_bytes(b'{"shared": "\xe9"}')
        for args in (("set", "shared.components.usageWindowDays", "3"),
                     ("unset", "shared.components.usageWindowDays")):
            self.assert_refused(config_main, "--root", str(self.repo), *args, "--layer", "project",
                                "--json", name="quenching.json")
        self.assertEqual(b'{"shared": "\xe9"}', self.path.read_bytes())

    def test_knowledge_project_write(self):
        (self.repo / "glossary.md").write_bytes(b"## Terms\n\n- caf\xe9 \xe2\x80\x94 x\n")
        self.assert_refused(knowledge_main, "project", str(self.repo), "--write", name="glossary.md")

    def test_knowledge_listing_names_the_listing_or_the_doc(self):
        standards = self.repo / "standards"
        standards.mkdir()
        index = standards / "index.md"
        index.write_bytes(b"\xe9")
        self.assert_refused(knowledge_main, "listing", str(self.repo), "--json", name="index.md")
        index.write_text("<!-- BEGIN GENERATED -->\n<!-- END GENERATED -->\n", encoding="utf-8")
        (standards / "latin.md").write_bytes(b"\xe9")
        self.assert_refused(knowledge_main, "listing", str(self.repo), "--write", name="latin.md")


if __name__ == "__main__":
    unittest.main()
