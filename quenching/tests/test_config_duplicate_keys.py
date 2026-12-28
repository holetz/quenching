"""A key declared twice in the configuration is named instead of silently dropping a declaration."""
from __future__ import annotations

import argparse
import contextlib
import io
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
from quenching.common.io import loads_noting_duplicates
from quenching.config import cmd_export
from quenching.config.effective import effective
from quenching.specs.backends.git import GitBackend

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


class LayerFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        (self.repo / ".agents").mkdir(parents=True)
        self.user = Path(temp.name) / "config.json"
        self.local = self.repo / ".agents" / "quenching.local.json"
        self.config = self.repo / ".agents" / "quenching.json"
        self.config.write_text("{}", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user)})
        env.start()
        self.addCleanup(env.stop)

    def cq(self, *args):
        return subprocess.run([sys.executable, str(CQ), *args], cwd=self.repo, capture_output=True,
                              encoding="utf-8", timeout=120)


class Layers(LayerFiles):
    def test_check_and_doctor_name_the_other_layers_without_refusing(self):
        before = self.cq("config", "check", "--json").returncode
        self.local.write_text('{"shared": {}, "shared": {}}', encoding="utf-8")
        self.user.write_text('{"specs": {}, "specs": {}}', encoding="utf-8")
        done = self.cq("config", "check", "--json")
        self.assertEqual(before, done.returncode, done.stdout + done.stderr)
        warnings = json.loads(done.stdout)["warnings"]
        self.assertEqual(2, len(warnings), warnings)
        for text in (done.stderr, _config_line(config_report(str(self.repo)), str(self.config))):
            self.assertIn(f"{self.user} declares", text)
            self.assertIn("quenching.local.json declares", text)

    def test_the_specs_doctor_names_a_repeated_key_of_every_file(self):
        """Spec 3098: only `cq config show` said it."""
        self.config.write_text('{"shared": {"hooks": {}, "hooks": {}}}', encoding="utf-8")
        self.local.write_text('{"shared": {}, "shared": {}}', encoding="utf-8")
        self.user.write_text('{"specs": {}, "specs": {}}', encoding="utf-8")
        said = [f["message"] for f in json.loads(self.cq("specs", "doctor", "--json").stdout)["findings"]
                if f["code"] == "sp-config-layer"]
        for name, key in (("quenching.json", "shared.hooks"), ("quenching.local.json", "shared"),
                          ("config.json", "specs")):
            self.assertTrue(any(f"{name} declares" in line and line.endswith(f": {key}")
                                for line in said), (name, said))

    def test_a_directory_in_the_place_of_the_file_is_said(self):
        self.config.unlink()
        self.config.mkdir()
        (self.repo / ".git").mkdir()
        done = self.cq("config", "check", "--json")
        self.assertEqual((2, "cq-config-unparseable"),
                         (done.returncode, json.loads(done.stdout)["code"]))
        self.assertIn("is not a JSON object",
                      _config_line(config_report(str(self.repo)), str(self.config)))

    def test_the_repository_refusal_still_names_the_other_layers(self):
        self.config.write_text(NESTED, encoding="utf-8")
        self.local.write_text('{"shared": {}, "shared": {}}', encoding="utf-8")
        done = self.cq("config", "check", "--json")
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertIn("quenching.local.json", json.loads(done.stdout)["warnings"][0])

    def test_no_reader_prints_a_control_character_of_a_key(self):
        key = json.dumps("x\x1b[2J\x9b\ny")
        self.config.write_text('{"shared": {%s: 1, %s: 2}}' % (key, key), encoding="utf-8")
        for args in (("config", "check"), ("config", "export"), ("doctor",)):
            done = self.cq(*args)
            said = done.stdout + done.stderr
            self.assertEqual([], [c for c in said if c != "\n" and not c.isprintable()], args)
        self.config.write_text('{"shared": {%s: 1}}' % key, encoding="utf-8")
        for args in (("config", "check"), ("config", "export")):
            said = self.cq(*args).stdout
            self.assertIn("\\x1b" if args[1] == "check" else "\\u001b", said)
            self.assertNotIn("\x9b", said)

    def test_a_deeply_nested_document_is_answered_without_a_traceback(self):
        # 3.11's parser itself stops near 1000 levels and refuses; later ones read the document
        for depth in (1500, 200_000 if sys.version_info >= (3, 12) else 5000):
            self.config.write_text('{"shared": ' + '{"a": ' * depth + "1" + "}" * depth + "}",
                                   encoding="utf-8")
            for args in (("config", "check"), ("config", "export"), ("doctor",),
                         ("config", "show", "--effective")):
                if depth > 1500 and (args[0] == "doctor" or args[1] == "show"):
                    continue
                done = self.cq(*args)
                self.assertNotIn("Traceback", done.stderr, (depth, args, done.stderr[-600:]))

    def test_export_refuses_a_document_the_encoder_cannot_write(self):
        # forced: which depth overflows depends on the interpreter
        out = io.StringIO()
        with mock.patch("quenching.config._terminal_safe", side_effect=RecursionError), \
                contextlib.redirect_stdout(out):
            code = cmd_export(argparse.Namespace(root=str(self.repo), json=True))
        self.assertEqual((2, "cq-config-too-deep"), (code, json.loads(out.getvalue())["code"]))


class UnreadableValues(LayerFiles):
    def test_an_integer_past_the_digit_limit_is_a_file_that_cannot_be_read(self):
        huge = '{"shared": {"components": {"usageWindowDays": %s}}}' % ("9" * 5000)
        before = self.cq("config", "check", "--json")
        for path, other in ((self.user, self.local), (self.local, self.user)):
            path.write_text(huge, encoding="utf-8")
            other.write_text('{"shared": {}, "shared": {}}', encoding="utf-8")
            done = self.cq("config", "check", "--json")
            self.assertEqual(before.returncode, done.returncode, done.stderr)
            said = json.loads(done.stdout)
            self.assertEqual(json.loads(before.stdout)["missing"], said["missing"])
            warnings = " | ".join(said["warnings"])
            self.assertIn(f"{path.name} cannot be read", warnings)
            self.assertIn(f"{other.name} declares", warnings)
            for args in (("doctor",), ("config", "show", "--effective")):
                self.assertNotIn("Traceback", self.cq(*args).stderr, (path.name, args))

    def test_show_escapes_keys_in_text_and_keeps_them_in_json(self):
        key = "x\x1b\x07y"
        self.config.write_text(json.dumps({"shared": {key: 1}}), encoding="utf-8")
        self.local.write_text(json.dumps({"shared": {key + "z": 1}}), encoding="utf-8")
        text = self.cq("config", "show", "--effective").stdout
        self.assertEqual([], [c for c in text if c != "\n" and not c.isprintable()])
        self.assertIn("shared.x\\x1b\\x07y ", text)
        said = json.loads(self.cq("config", "show", "--effective", "--json").stdout)
        self.assertIn(f"shared.{key}", [row["key"] for row in said["values"]])


class UnreadStore(store.GitStoreFixture):
    def test_the_specs_doctor_names_a_repeated_key_of_the_store_branch(self):
        path = self.clone("a")
        folder = Path(path, ".agents")
        folder.mkdir()
        (folder / "quenching.json").write_text('{"backend": "git"}', encoding="utf-8")
        backend = GitBackend(path)
        text = '{"specs": {"areas": [], "areas": []}}'
        backend._store(lambda _view: ({"quenching.json": text}, None), "configure")
        done = subprocess.run([sys.executable, str(CQ), "--root", path, "specs", "doctor", "--json"],
                              cwd=path, capture_output=True, encoding="utf-8", timeout=120)
        self.assertIn("quenching:quenching.json declares", done.stdout)
        self.assertIn("specs.areas", done.stdout)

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
