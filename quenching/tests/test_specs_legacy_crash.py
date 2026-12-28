"""An error nobody foresaw, raised inside the real `cq`: `tracker-store` never answers with it, and
`migrate` never ends in 0 nor leaves the key set."""
import json
import shlex
import subprocess
import sys
import unittest

from _legacy_store import CQ, DOCS, AzureStore, GitHubStore

#: `cq` with one function raising, before or after its own work.
RAISING = """import importlib, os, runpy, sys
cq, module, path, when, *argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(cq))
owner = importlib.import_module(module)
*parts, name = path.split(".")
for part in parts:
    owner = getattr(owner, part)
real = getattr(owner, name)

def raising(*args, **kw):
    if when == "after":
        real(*args, **kw)
    raise RuntimeError("nobody foresaw this")

setattr(owner, name, raising)
sys.argv = [cq, *argv]
runpy.run_path(cq, run_name="__main__")
"""
#: `cq` with one module that does not load.
UNLOADABLE = """import os, runpy, sys
cq, module, *argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(cq))
sys.modules[module] = None
sys.argv = [cq, *argv]
runpy.run_path(cq, run_name="__main__")
"""
MIGRATE = "quenching.specs.commands.migrate"


class Crash:
    READER = ""

    def setUp(self):
        super().setUp()
        self.change(self.others)
        self.hold(DOCS)

    def crash(self, module, path, *argv, when="before"):
        return subprocess.run([sys.executable, "-c", RAISING, CQ, module, path, when, *argv],
                              cwd=self.repo, env=self.env, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL)

    def test_tracker_store_is_unknown_and_one_json_object(self):
        self.configure({"specs": self.SPECS})
        for module, path in ((self.READER, "_load"), ("quenching.specs.legacy.probe", "load_config"),
                             ("quenching.specs.roles", "guard"),
                             ("quenching.specs.commands.cli", "opened_once")):
            with self.subTest(path):
                done = self.crash(*self.at(module, path), "specs", "tracker-store", "--json")
                if module.endswith((".roles", ".cli")):     # what only the other verbs need
                    self.assertEqual((1, "found"), (done.returncode, json.loads(done.stdout)["reason"]))
                    continue
                self.assertEqual(2, done.returncode, done.stdout + done.stderr)
                said = json.loads(done.stdout)
                self.assertEqual((False, "sp-tracker-store-failed"), (said["ok"], said["code"]))
                self.assertIn("RuntimeError: nobody foresaw this", said["message"])
        plain = self.crash(*self.at(self.READER, "_load"), "specs", "tracker-store")
        self.assertEqual((2, ""), (plain.returncode, plain.stderr))
        self.assertIn("nobody foresaw this", plain.stdout)

    def shell(self, script, *argv):
        """The real `cq` in a line of `sh`, where `CQ` stands for it."""
        line = shlex.join([sys.executable, CQ, *argv])
        return subprocess.run(["bash", "-o", "pipefail", "-c", script.replace("CQ", line)],
                              cwd=self.repo, env=self.env, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL)

    def test_tracker_store_never_answers_with_a_crash_outside_the_question(self):
        self.configure({"specs": self.SPECS})
        verb = ("specs", "tracker-store", "--json")
        for module, path in (("quenching.specs.commands.cli", "_parser"),
                             ("quenching.specs.commands.cli", "find_repo_root"),
                             ("quenching.specs.commands.output", "_emit"),
                             ("quenching.common.lent", "lend")):
            with self.subTest(path):
                done = self.crash(module, path, *verb)
                self.assertEqual(2, done.returncode, done.stdout + done.stderr)
                self.assertEqual("sp-tracker-store-failed", json.loads(done.stdout)["code"])
        for name, script in (("no working directory", 'mkdir gone; cd gone; rmdir ../gone; CQ'),
                             ("output closed", "CQ >&-"), ("output full", "CQ > /dev/full"),
                             ("both closed", "CQ >&- 2>&-")):
            with self.subTest(name):
                done = self.shell(script, *verb)
                self.assertEqual(2, done.returncode, done.stdout + done.stderr)
                if name != "both closed":
                    self.assertEqual("sp-tracker-store-failed",
                                     json.loads(done.stdout or done.stderr)["code"])
        self.assertNotIn(self.shell("CQ | true", *verb).returncode, (0,))

    def test_an_import_that_fails_is_no_answer(self):
        for module, verb, code in (("quenching.common.output", "tracker-store", 2),
                                   ("quenching.common.leak", "tracker-store", 2),
                                   ("quenching.specs.legacy.probe", "tracker-store", 2),
                                   ("quenching.common.output", "list", 1)):     # as any other verb
            with self.subTest(module, verb=verb):
                done = subprocess.run([sys.executable, "-c", UNLOADABLE, CQ, module, "specs", verb],
                                      cwd=self.repo, env=self.env, capture_output=True, text=True,
                                      encoding="utf-8", stdin=subprocess.DEVNULL)
                self.assertEqual(code, done.returncode, done.stdout + done.stderr)
                self.assertIn("ModuleNotFoundError", done.stdout + done.stderr)

    def test_a_printout_that_fails_does_not_undo_a_finished_move(self):
        key = self.config.read_bytes()
        for script in ("CQ > /dev/full", "CQ >&-", "CQ | true"):
            for flags in ((), ("--json",)):
                with self.subTest(script, flags=flags):
                    if self.commits():
                        self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)
                    self.config.write_bytes(key)
                    done = self.shell(script, "specs", "migrate", "--to", "git", "--write", *flags)
                    if script != "CQ | true":       # there the reader may have read it all
                        self.assertNotEqual(0, done.returncode)
                    self.assertEqual(DOCS, self.branch_docs())
                    code, said = self.cq("specs", "tracker-store")
                    self.assertEqual((0, "git"), (code, said["reason"]))

    def at(self, module, path):
        return module, f"{self.CLASS}.{path}" if module == self.READER else path

    def test_migrate_never_ends_well_nor_leaves_the_key_set(self):
        key = self.config.read_bytes()
        for name, module, path, when, pushed in (
                ("inside the reader", *self.at(self.READER, "_load"), "before", False),
                ("before the push", "quenching.specs.backends.git", "GitBackend.import_specs",
                 "before", False),
                ("between the push and the comparison", "quenching.specs.backends.git",
                 "GitBackend.import_specs", "after", True),
                ("in the comparison", MIGRATE, "diff_fronts", "before", True),
                ("before the tip is asked", MIGRATE, "_same_tip", "before", True),
                ("before the key is set", MIGRATE, "_finish_key", "before", True),
                ("while the key is set", MIGRATE, "_with_backend", "before", True),
                ("while the report is made", MIGRATE, "personal_only", "before", True)):
            with self.subTest(name):
                if self.commits():
                    self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.bare)
                self.config.write_bytes(key)
                done = self.crash(module, path, "specs", "migrate", "--to", "git", "--write", "--json",
                                  when=when)
                self.assertIn("nobody foresaw this", done.stdout + done.stderr)
                self.assertNotEqual(0, done.returncode)
                self.assertEqual((key, pushed), (self.config.read_bytes(), bool(self.commits())))
        code, said = self.migrate("--write")
        self.assertEqual((0, True, DOCS), (code, said["configChange"]["applied"], self.branch_docs()))


class OnGitHub(Crash, GitHubStore):
    READER, CLASS = "quenching.specs.legacy.github", "GitHubReader"


class OnAzure(Crash, AzureStore):
    READER, CLASS = "quenching.specs.legacy.azure", "AzureReader"


if __name__ == "__main__":
    unittest.main()
