"""The checks of an upgrade action: three answers, and nothing but a read."""
from __future__ import annotations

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
from quenching.common import upgrade
from quenching.config.seed import seed_document
from quenching.deploy import upgrade as deploy_upgrade
from quenching.mcp import catalog

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
CHECK = {"cq": ["config", "check"], "yes": 0}


def snapshot(root: pathlib.Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)

    def config(self, document) -> None:
        path = self.target / ".agents" / "quenching.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(document))


class ThreeAnswers(Base):
    def test_yes_no_and_unknown_and_nothing_is_written(self):
        for document, expected in ((None, ("unknown", 2)), ({}, ("no", 1)),
                                   (seed_document(str(self.target)), ("yes", 0))):
            if document is not None:
                self.config(document)
            before = snapshot(self.target)
            self.assertEqual(deploy_upgrade.run_check(CHECK, self.target), expected)
            self.assertEqual(snapshot(self.target), before)

    def test_an_exit_with_no_json_object_and_a_timeout_are_unknown(self):
        script = self.target / "fake.py"
        for body, code in (("raise RuntimeError", 1), ("print('[1]')", 0), ("print('{}'); exit(3)", 3)):
            script.write_text(body)
            with self.subTest(body), mock.patch.object(catalog, "ROUTER_PATH", str(script)):
                self.assertEqual(deploy_upgrade.run_check(CHECK, self.target), ("unknown", code))
        script.write_text("import time; time.sleep(30)")
        with mock.patch.object(catalog, "ROUTER_PATH", str(script)), \
                mock.patch.object(deploy_upgrade, "CHECK_SECONDS", 0.5):
            self.assertEqual(deploy_upgrade.run_check(CHECK, self.target), ("unknown", None))


class OnlyReads(unittest.TestCase):
    def test_a_check_cannot_be_made_to_write(self):
        pillars = deploy_upgrade.owned_pillars(PLUGIN_ROOT)
        self.assertIsNone(deploy_upgrade.check_refusal(["config", "check"], pillars))
        for words in (["config", "init"], ["config", "check", "--write"],
                      ["config", "check", "--wri"], ["config", "check", "--json"],
                      ["config", "check", "--root=/"], ["git", "builds", "--delete"],
                      ["specs", "artifact", "read", "1", "x", "--out", "f"],
                      ["specs", "migrate"], ["specs", "reconcile"], ["git", "push"],
                      ["config", "che"], ["conf", "check"], ["config"], ["deploy"],
                      ["config", "check", "extra"], ["knowledge", "validate"]):
            with self.subTest(words=words):
                self.assertIsNotNone(deploy_upgrade.check_refusal(words, pillars))

    def test_validation_refuses_the_action_and_a_run_that_names_no_verb(self):
        def one(**extra):
            document = {"version": "next", "title": "t", "runner": "command", "applies": CHECK,
                        "done": CHECK, "run": ["config", "init", "--write"], **extra}
            return {"1-a": upgrade.parse("1-a", document)}
        deploy_upgrade.validate(one(), PLUGIN_ROOT)
        for extra in ({"applies": {"cq": ["config", "init"], "yes": 0}},
                      {"done": {"cq": ["config", "check", "--write"], "yes": 0}},
                      {"run": ["config", "nothing"]}, {"run": ["nothing"]},
                      {"run": ["config", "init", "--wri"]}):
            with self.subTest(extra=extra), self.assertRaises(upgrade.PayloadError):
                deploy_upgrade.validate(one(**extra), PLUGIN_ROOT)

    def test_every_shipped_action_holds(self):
        deploy_upgrade.load(PLUGIN_ROOT)


if __name__ == "__main__":
    unittest.main()
