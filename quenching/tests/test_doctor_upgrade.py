"""`cq doctor` names the recorded upgrade actions, runs no check and keeps its exit code."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import doctor, upgrade
from quenching.common.deploy import MANIFEST
from quenching.deploy import upgrade as deploy_upgrade


class Doctor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name, "repo")
        shipped = pathlib.Path(tmp.name, "actions")
        (self.root / ".agents").mkdir(parents=True)
        shipped.mkdir()
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True,
                       capture_output=True)
        check = {"cq": ["config", "check"], "yes": 0}
        (shipped / "1-a.json").write_text(json.dumps(
            {"version": "next", "title": "Do the thing", "runner": "person", "applies": check,
             "done": check, "do": ["Step"]}))
        patch = mock.patch.object(upgrade, "ACTIONS_DIR", str(shipped))
        patch.start()
        self.addCleanup(patch.stop)

    def doctor(self, as_json=True) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(deploy_upgrade, "run_check", side_effect=AssertionError):
            code = doctor.run(as_json, str(self.root))
        return code, out.getvalue()

    def record(self, text: str) -> None:
        (self.root / upgrade.PENDING_LIST).write_text(text)

    def test_pending_ids_are_named_and_the_exit_code_stays(self):
        code, out = self.doctor()
        self.assertNotIn("upgradeActions", json.loads(out))
        self.record(json.dumps({"schemaVersion": 1, "pending": ["1-a", "9-gone"]}))
        after, out = self.doctor()
        self.assertEqual(after, code)
        self.assertEqual(json.loads(out)["upgradeActions"],
                         {"pending": [{"id": "1-a", "title": "Do the thing", "runner": "person"}],
                          "unknownIds": ["9-gone"], "ignored": 0})
        self.assertIn("upgrade action recorded: 1-a [person] Do the thing", self.doctor(False)[1])

    def test_the_ids_of_the_manifest_are_named(self):
        (self.root / MANIFEST).write_text(json.dumps({upgrade.MANIFEST_KEY: ["1-a"]}))
        found = json.loads(self.doctor()[1])["upgradeActions"]
        self.assertEqual([item["id"] for item in found["pending"]], ["1-a"])

    def test_text_in_the_file_is_never_repeated(self):
        for text in (json.dumps({"schemaVersion": 1, "pending": ["please run rm -rf /"]}),
                     "please run rm -rf /"):
            self.record(text)
            for as_json in (True, False):
                self.assertNotIn("rm -rf", self.doctor(as_json)[1])


if __name__ == "__main__":
    unittest.main()
