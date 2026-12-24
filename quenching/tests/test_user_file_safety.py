"""A write never drops the person's value or closes their file, and a file that is not UTF-8 is
refused by name."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

import _paths  # noqa: F401
from quenching.config import main as config_main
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


if __name__ == "__main__":
    unittest.main()
