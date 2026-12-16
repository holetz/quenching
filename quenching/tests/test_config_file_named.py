"""A message about the repository configuration names the file that is read.

`.claude/quenching.json` is read while it exists, `.agents/quenching.json` otherwise, and the home
is also the file to create when there is none. A message that names the other one sends the reader
to a file that does not exist, or whose edit nothing reads. Each message runs with the document in
the home only, in the legacy file only, in both (the home then holds a healthy document, so only
the legacy one can raise the message) and, where it is reachable, with no file at all.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401

from quenching.common import config as common_config
from quenching.specs.config import load_config as load_specs_config

ASSETS = pathlib.Path(__file__).resolve().parents[1] / "assets"
CQ = ASSETS / "bin" / "cq"
HOME, LEGACY = ".agents/quenching.json", ".claude/quenching.json"
HEALTHY = json.dumps({"backend": "git"})

# state -> (files holding the document under test, files holding a healthy one, the file named)
STATES = {
    "home": ([HOME], [], HOME),
    "legacy": ([LEGACY], [], LEGACY),
    "both": ([LEGACY], [HOME], LEGACY),
    "neither": ([], [], HOME),
}


def cq(root: str, *argv: str, env: dict | None = None) -> str:
    done = subprocess.run([sys.executable, str(CQ), *argv], cwd=root, capture_output=True,
                          encoding="utf-8", timeout=120, env={**os.environ, **(env or {})})
    return done.stdout + done.stderr


class ConfigFileNamed(unittest.TestCase):
    def check(self, document, produce, marks: tuple[str, ...], neither: bool = False,
              remote: str | None = None) -> None:
        """Run `produce(root)` per state; every line holding a mark names the file read."""
        text = document if isinstance(document, str) else json.dumps(document)
        for state, (tested, healthy, read) in STATES.items():
            if state == "neither" and not neither:
                continue
            with self.subTest(state=state), tempfile.TemporaryDirectory() as root:
                subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
                if remote:
                    subprocess.run(["git", "remote", "add", "origin", remote], cwd=root, check=True)
                for names, body in ((tested, text), (healthy, HEALTHY)):
                    for name in names:
                        path = pathlib.Path(root, name)
                        path.parent.mkdir(exist_ok=True)
                        path.write_text(body, encoding="utf-8")
                output = produce(root).replace("\\", "/")
                other = HOME if read == LEGACY else LEGACY
                for mark in marks:
                    lines = [line for line in output.splitlines() if mark in line]
                    self.assertTrue(lines, f"`{mark}` is not in:\n{output}")
                    for line in lines:
                        self.assertIn(read, line)
                        self.assertNotIn(other, line)

    # --- the loader, `cq config` and `cq doctor` ---------------------------------------------

    def test_config_init(self):
        self.check({}, lambda r: cq(r, "config", "init"), ("already exists",))

    def test_config_check(self):
        self.check("[]", lambda r: cq(r, "config", "check"), ("is not a JSON object",))
        with mock.patch.dict(STATES, {k: v for k, v in STATES.items() if k == "neither"},
                             clear=True):
            self.check("", lambda r: cq(r, "config", "check"), ("does not exist",), neither=True)

    def test_unscoped_document(self):
        def both_lines(root: str) -> str:
            refusal = common_config.load_config(root)["migrationRefusal"]
            return f"message {refusal['message']}\nremedy {refusal['remedy']}"

        self.check({"opsRoot": "scripts"}, both_lines, ("message", "remedy"))

    def test_another_provider_answers(self):
        class Service:
            name = "service"

            def read(self, repo_root):
                return None, {"name": "service", "path": None, "present": False,
                              "unparseable": None}

        def refused(root: str) -> str:
            from quenching.config import main
            common_config.register_provider(Service())
            self.addCleanup(common_config.unregister_provider, "service")
            err = io.StringIO()
            with mock.patch.dict(os.environ, {common_config.PROVIDER_ENV: "service"}), \
                    contextlib.redirect_stderr(err):
                main(["--root", root, "check"])
                # A provider with no path must not break a reader that only wants the name.
                self.assertEqual({}, load_specs_config(root)["subjects"])
            return err.getvalue()

        self.check({}, refused, ("cq config check works on",), neither=True)

    def test_unknown_provider_names_both_files_and_the_winner(self):
        with mock.patch.dict(os.environ, {common_config.PROVIDER_ENV: "nope"}):
            remedy = common_config.active_provider()[1]["remedy"].replace("\\", "/")
        self.assertIn(f"{HOME} (or {LEGACY}, which wins while it exists)", remedy)

    def test_doctor_config_line(self):
        self.check("[]", lambda r: cq(r, "doctor", "--root", r), ("is not a JSON object",))
        with mock.patch.dict(STATES, {k: v for k, v in STATES.items() if k == "neither"},
                             clear=True):
            self.check("", lambda r: cq(r, "doctor", "--root", r), ("seeds it",), neither=True,
                       remote="https://github.com/o/r.git")

    def test_config_name_reads_either_separator_and_no_path(self):
        self.assertEqual(os.path.normpath(LEGACY), common_config.config_name(f"C:/r/{LEGACY}"))
        self.assertEqual(os.path.normpath(HOME), common_config.config_name(None))


if __name__ == "__main__":
    unittest.main()
