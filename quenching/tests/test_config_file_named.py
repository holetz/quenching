"""A message about the repository configuration names the file that is read.

`.claude/quenching.json` is read while it exists, `.agents/quenching.json` otherwise, and the home
is also the file to create when there is none. A message that names the other one sends the reader
to a file that does not exist, or whose edit nothing reads. Each message runs with the document in
the home only, in the legacy file only, in both (the home then holds a healthy document, so only
the legacy one can raise the message) and, where it is reachable, with no file at all.
"""
from __future__ import annotations

import ast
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
from quenching.git import pull
from quenching.specs.backends import azure, github
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.config import load_config as load_specs_config
from quenching.specs.config import resolve_subject, resolve_type_key

ASSETS = pathlib.Path(__file__).resolve().parents[1] / "assets"
CQ = ASSETS / "bin" / "cq"
HOME, LEGACY = ".agents/quenching.json", ".claude/quenching.json"
HEALTHY = json.dumps({"backend": "git"})
AZURE = "https://dev.azure.com/org/project/_git/repo"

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

    # --- the fronts --------------------------------------------------------------------------

    def test_specs_doctor(self):
        doctor = ("specs", "--root", ".", "doctor")
        self.check("{", lambda r: cq(r, *doctor), ("is not valid JSON", "fix the JSON"))

        def stranded(root: str) -> str:
            pathlib.Path(root, "config.json").write_text("{}", encoding="utf-8")
            return cq(root, *doctor)

        self.check({"backend": "nope", "zzz": 1, "shared": {"worktreeSetup": "true", "nope": 1},
                    "specs": {"people": "x"}}, stranded,
                   ("declares `zzz`", "declares `shared.nope`", "declares backend `nope`",
                    "declares `worktreeSetup`", "longer read", "move its keys", "fix `specs."))
        self.check({"specs": {"azurePlacement": {"workItemType": "Bug"}}},
                   lambda r: cq(r, *doctor),
                   ("declare `backend: git`", "is retired"),
                   remote=AZURE)

    def test_specs_store(self):
        from quenching.specs.store import declared_store
        for specs in ({"credential": {}}, {"store": 1}, {"store": {"azure": {"token": "x"}}},
                      {"store": {"gitlab": {}}}, {"store": {"github": {"nope": "x"}}},
                      {"store": {"github": {}}}, {"store": {"github": {"repository": "x"}}},
                      {"store": {"azure": {"organization": "a b", "project": "p"}}}):
            with self.subTest(specs=specs):
                self.check({"specs": specs}, lambda r: declared_store(r)[1]["message"],
                           ("No spec",))

    def test_specs_catalogues(self):
        document = {"specs": {"subjects": {"a": {"name": "A", "description": "d"}},
                              "workItemTypes": {"bug": {"description": "d", "azure": "Bug"}}}}
        self.check(document, lambda r: resolve_subject(load_specs_config(r), None)[1]["message"],
                   ("none resolved",))
        self.check(document, lambda r: resolve_subject(load_specs_config(r), "z")[1]["message"],
                   ("is not declared",))
        self.check(document, lambda r: resolve_type_key(load_specs_config(r), "z")[1]["message"],
                   ("is not declared",), neither=True)

    def test_azure_backend(self):
        def opened(root: str) -> str:
            return azure.open_azure_backend(root)[1]["message"]

        self.check({}, opened, ("needs the phase-to-state mapping",), neither=True, remote=AZURE)
        self.check({"specs": {"azureStates": {"plans": "Active", "archive": "Closed"}}}, opened,
                   ("needs `areaPath`",), remote=AZURE)

        def board(root: str) -> str:
            backend = azure.AzureBoardsBackend("o", "p", {}, root)
            with mock.patch.object(azure, "azure_cache_read", return_value={}), \
                    self.assertRaises(BackendRefusal) as caught:
                backend._resolve_board_field("Bug")
            return caught.exception.err["message"]

        self.check({}, board, ("needs `team`",), neither=True)

    def test_github_type_without_a_name(self):
        def created(root: str) -> str:
            backend = github.GitHubBackend("o/r", root)
            err = io.StringIO()
            with mock.patch.object(backend, "_sync_parts", side_effect=InterruptedError), \
                    contextlib.redirect_stderr(err), contextlib.suppress(InterruptedError):
                backend._finish_create("plans", 1, "u", {"frontmatter": {"workItemType": "bug"}}, [])
            return err.getvalue()

        self.check({}, created, ("no type applied",), neither=True)

    def test_delivery_and_ops(self):
        self.check("{", lambda r: cq(r, "delivery", "inventory"), ("is not valid JSON",))
        self.check({"delivery": 1}, lambda r: cq(r, "delivery", "inventory"),
                   ("must be an object",))
        self.check({}, lambda r: cq(r, "ops", "inventory"), ("must declare both",), neither=True)

    def test_git_conventions(self):
        self.check({"shared": {"gitConventions": {"prTitle": "x"}}},
                   lambda r: cq(r, "git", "conventions"), ("declared in",))
        self.check({}, lambda r: cq(r, "git", "conventions", "--audit"), ("must match in",),
                   neither=True)

    def test_merge_without_checks(self):
        def refused(root: str) -> str:
            here = os.getcwd()
            os.chdir(root)
            try:
                return pull.ci_refusal(mock.Mock(allow_no_checks=True), {}, "none")[1]
            finally:
                os.chdir(here)

        self.check({}, refused, ("declare shared.ci.enforce",), neither=True)

    def test_interpreter_that_does_not_run(self):
        def deployed(root: str) -> str:
            return cq(root, "deploy", "--target", root, "--harness", "claude")

        self.check({"backend": "git", "shared": {"mcp": {"command": ["quenching-no-such-python"]}}},
                   deployed, ("declare `shared.mcp.command`",))

        def bootstrap(root: str) -> str:
            script = pathlib.Path(root, ".quenching", "bootstrap", "bootstrap.py")
            script.parent.mkdir(parents=True)
            source = (ASSETS / "bootstrap" / "bootstrap.py").read_text(encoding="utf-8")
            script.write_text(source.replace("__CONFIG__", json.dumps(
                {"version": "test", "harnesses": ["claude"], "vscode": False})), encoding="utf-8")
            pathlib.Path(root, ".mcp.json").write_text(json.dumps(
                {"mcpServers": {"quenching": {"command": "quenching-no-such-python"}}}),
                encoding="utf-8")
            done = subprocess.run([sys.executable, str(script), "--check"], capture_output=True,
                                  encoding="utf-8", cwd=root,
                                  env={**os.environ, "HOME": root, "USERPROFILE": root})
            return done.stdout + done.stderr

        self.check({}, bootstrap, ("shared.mcp.command",), neither=True)


# Where a fixed name is right: the file a writer seeds or migrates to, static help, and the JSON
# fields that keep their value. Every other text takes the name from `config_name`.
FIXED = {
    "bin/cq", "bin/quenching/common/config.py", "bin/quenching/components/bench_cycle.py",
    "bin/quenching/config/__init__.py", "bin/quenching/deploy/cli.py",
    "bin/quenching/deploy/mcpfiles.py", "bin/quenching/deploy/rules.py",
    "bin/quenching/deploy/tree.py", "bin/quenching/security/probe.py",
    "bootstrap/bootstrap.py",
}


def fixed_names(tree: ast.AST) -> list[int]:
    """Lines whose text fixes the home: `{CONFIG_FILE}` in an f-string, or the literal outside a
    docstring."""
    docs = {id(node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    return sorted({node.lineno for node in ast.walk(tree)
                   if (isinstance(node, ast.FormattedValue) and isinstance(node.value, ast.Name)
                       and node.value.id == "CONFIG_FILE")
                   or (isinstance(node, ast.Constant) and isinstance(node.value, str)
                       and id(node) not in docs and HOME in node.value)})


class NoFixedName(unittest.TestCase):
    def test_the_scan_sees_both_shapes(self):
        self.assertEqual([1, 2], fixed_names(ast.parse(
            'a = f"{CONFIG_FILE} is bad"\nb = "in .agents/quenching.json"\nc = CONFIG_FILE')))

    def test_no_message_fixes_the_home(self):
        sources = [CQ, ASSETS / "bootstrap" / "bootstrap.py",
                   *(ASSETS / "bin" / "quenching").rglob("*.py")]
        self.assertGreater(len(sources), 100)
        bad = []
        for path in sources:
            rel = path.relative_to(ASSETS).as_posix()
            if rel not in FIXED:
                bad += [f"{rel}:{line}"
                        for line in fixed_names(ast.parse(path.read_text(encoding="utf-8")))]
        self.assertEqual([], bad, "take the name from `config_name`: " + ", ".join(bad))


if __name__ == "__main__":
    unittest.main()
