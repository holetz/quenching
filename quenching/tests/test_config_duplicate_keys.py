"""A key declared twice in the configuration is named instead of silently dropping a declaration."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
import test_specs_git_backend as store

from quenching.common.doctor import _config_line, config_report
from quenching.common.jsonkeys import loads_noting_duplicates
from quenching.config.effective import effective

REPO_ROOT = Path(__file__).resolve().parents[2]
CQ = REPO_ROOT / "quenching" / "assets" / "bin" / "cq"
NESTED = ('{"backend": "git", "shared": {"dispatch": {"bodies": [{"path": "a.py", "path": "b.py"}]},'
          ' "hooks": {}, "hooks": {}}}')


class Loader(unittest.TestCase):
    def test_a_nested_repetition_is_named_by_its_full_path(self):
        document, keys = loads_noting_duplicates(NESTED)
        self.assertEqual(["shared.dispatch.bodies[0].path", "shared.hooks"], keys)
        self.assertEqual(json.loads(NESTED), document)

    def test_the_same_key_in_two_objects_is_not_a_repetition(self):
        text = '{"a": {"x": 1}, "b": {"x": 2}, "c": [{"x": 1}, {"x": 1}]}'
        self.assertEqual((json.loads(text), []), loads_noting_duplicates(text))


class Readers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.path = self.repo / ".agents" / "quenching.json"
        self.path.parent.mkdir()
        self.path.write_text(NESTED, encoding="utf-8")

    def cq(self, *args):
        return subprocess.run([sys.executable, str(CQ), *args], cwd=self.repo, capture_output=True,
                              encoding="utf-8", timeout=120)

    def test_config_check_refuses_naming_the_paths(self):
        done = self.cq("config", "check", "--json")
        self.assertEqual(2, done.returncode, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual("cq-config-duplicate-key", payload["code"])
        self.assertEqual(["shared.dispatch.bodies[0].path", "shared.hooks"], payload["keys"])

    def test_set_does_not_rewrite_the_earlier_declaration_away(self):
        done = self.cq("config", "set", "shared.components.usageWindowDays", "3",
                       "--layer", "project")
        self.assertEqual(2, done.returncode, done.stdout)
        self.assertEqual(NESTED, self.path.read_text(encoding="utf-8"))

    def test_the_other_readers_warn_and_go_on(self):
        self.assertIn("shared.hooks", " ".join(effective(str(self.repo))["warnings"]))
        self.assertIn("shared.hooks", _config_line(config_report(str(self.repo)), str(self.path)))
        # a document the deploy accepts, so only the repetition is left to speak of
        self.path.write_text('{"backend": "git", "shared": {"hooks": {}, "hooks": {}}}',
                             encoding="utf-8")
        done = self.cq("deploy", "--target", str(self.repo), "--json")
        self.assertNotEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn("shared.hooks", " ".join(json.loads(done.stdout)["warnings"]))


class UnreadStore(store.GitStoreFixture):
    def test_a_repeated_key_and_a_refused_store_read_are_both_said(self):
        path = self.clone("a")
        config = Path(path) / ".agents" / "quenching.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text('{"backend": "git", "shared": {"hooks": {}, "hooks": {}}}',
                          encoding="utf-8")
        os.rename(self.remote, self.remote + ".gone")
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cold")}):
            said = " ".join(effective(path)["warnings"])
        self.assertIn("shared.hooks", said)
        self.assertIn("refused", said)


class ThisRepository(unittest.TestCase):
    def test_the_joined_dispatch_block_loads_both_hooks(self):
        text = (REPO_ROOT / ".agents" / "quenching.json").read_text(encoding="utf-8")
        document, keys = loads_noting_duplicates(text)
        self.assertEqual([], keys)
        self.assertEqual({"scripts/hooks/guard-test-scope.py", "scripts/hooks/pending.py"},
                         {body["path"] for body in document["shared"]["dispatch"]["bodies"]})


if __name__ == "__main__":
    unittest.main()
