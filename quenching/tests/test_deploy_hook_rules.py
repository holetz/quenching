"""`rules.json` as the deploy writes it: the constants of the hook bodies, the `shared.git` keys
resolved from the repository's configuration, and the generated surface — one file both hook
engines read."""

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy import rules  # noqa: E402
from quenching.deploy.cli import PROJECTIONS  # noqa: E402
from quenching.deploy.cli import main as deploy_main  # noqa: E402

RULES = ".agents/quenching/assets/hooks/rules.json"
PY = ["/opt/py/bin/python3"]


class DeployRules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)
        xdg = pathlib.Path(tempfile.mkdtemp(dir=tmp.name, prefix="xdg-"))
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg), "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, *argv) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return deploy_main(["--target", str(self.target), "--modules", "specs,git",
                                "--harness", "claude", *argv, "--json"])

    def configure(self, shared: dict, home: str = ".agents/quenching.json"):
        path = self.target / home
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"shared": {"mcp": {"command": PY}, **shared}}) + "\n",
                        encoding="utf-8")

    def written(self) -> dict:
        return json.loads((self.target / RULES).read_text(encoding="utf-8"))

    def refusal(self, *argv) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.target), "--modules", "specs,git",
                                "--harness", "claude", *argv, "--json"])
        return code, json.loads(out.getvalue())

    def test_the_declared_test_scopes_are_written_and_nothing_else_of_proof(self):
        self.configure({"git": {}})
        self.assertEqual(0, self.deploy("--write"))
        self.assertEqual({"scopes": {}}, self.written()["tests"])
        path = self.target / ".agents" / "quenching.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["proof"] = {"cost": {"scopes": {"task": " npm test -- <path> ", "ci": "npm test",
                                                 "close": "<command>", "nightly": "x"}}}
        path.write_text(json.dumps(document), encoding="utf-8")
        self.assertEqual(0, self.deploy("--write"))
        self.assertEqual({"scopes": {"task": "npm test -- <path>", "ci": "npm test"}},
                         self.written()["tests"])

    def test_a_configuration_that_cannot_be_read_refuses_and_keeps_the_installed_rules(self):
        for home in (".agents/quenching.json", ".claude/quenching.json"):
            with self.subTest(home=home):
                self.configure({"git": {"integrationBranch": "develop"}}, home)
                self.assertEqual(0, self.deploy("--write"))
                installed = (self.target / RULES).read_bytes()
                for text, where in (('{"shared": {"git": {},}}\n', "line 1, column 2"),
                                    ("", "line 1, column 1"), ("[]", "root must be an object")):
                    (self.target / home).write_text(text, encoding="utf-8")
                    for argv in (("--write",), ("--write", "--force"), ("--check",), ()):
                        code, out = self.refusal(*argv)
                        self.assertEqual((2, "ct-deploy-config", home),
                                         (code, out["code"], out["path"]), out)
                        self.assertIn(where, out["message"])
                    self.assertEqual(installed, (self.target / RULES).read_bytes())
                (self.target / home).unlink()
                self.assertEqual(0, self.deploy("--write"))

    def test_a_repeated_guard_key_refuses_and_keeps_the_installed_rules(self):
        """Spec 3098: the last declaration won, and the deploy wrote `rules.json` without the guard."""
        path = self.target / ".agents" / "quenching.json"
        self.configure({"git": {"worktreeGuard": True}})
        self.assertEqual(0, self.deploy("--write"))
        installed = (self.target / RULES).read_bytes()
        mcp = f'"mcp": {{"command": {json.dumps(PY)}}}'
        for text, named in (
                (f'{{"shared": {{{mcp}, "git": {{"worktreeGuard": true}}}}, "shared": {{{mcp}}}}}',
                 "`shared`"),
                (f'{{"shared": {{{mcp}, "git": {{"worktreeGuard": true}}, "git": {{}}}}}}', "`shared.git`"),
                (f'{{"shared": {{{mcp}, "git": {{"worktreeGuard": true, "worktreeGuard": false}}}}}}',
                 "`shared.git.worktreeGuard`"),
                (f'{{"shared": {{{mcp}, "git": {{"\\u0077orktreeGuard": true}}, "git": {{}}}}}}',
                 "`shared.git`")):
            with self.subTest(named=named):
                path.write_text(text, encoding="utf-8")
                code, out = self.refusal("--write")
                self.assertEqual((2, "ct-deploy-config"), (code, out.get("code")), out)
                self.assertIn(f"{named} is declared more than once", out["message"])
                self.assertEqual(installed, (self.target / RULES).read_bytes())
        path.write_text(f'{{"shared": {{{mcp}, "hooks": {{}}, "hooks": {{}}}}, "ops": {{}}, "ops": {{}}}}',
                        encoding="utf-8")
        self.assertEqual(0, self.deploy("--write"), "a repetition over no guard key only warns")

    def test_a_directory_in_the_place_of_the_configuration_refuses(self):
        self.configure({"git": {"worktreeGuard": True}})
        self.assertEqual(0, self.deploy("--write"))
        installed = (self.target / RULES).read_bytes()
        path = self.target / ".agents" / "quenching.json"
        path.unlink()
        path.mkdir()
        code, out = self.refusal("--write")
        self.assertEqual((2, "ct-deploy-config"), (code, out.get("code")), out)
        self.assertEqual(installed, (self.target / RULES).read_bytes())

    def test_an_emptied_guard_key_is_a_warning(self):
        for git, named in ((None, "shared.git"), ({"worktreeGuard": None}, "shared.git.worktreeGuard"),
                           ({"worktreeGuard": True}, None)):
            with self.subTest(git=git):
                self.configure({"git": git})
                said = [w for w in self.refusal()[1]["warnings"] if "no value to read" in w]
                self.assertEqual([] if named is None else [True], [f"declares {named} " in w for w in said])

    def test_a_first_deploy_over_an_unreadable_configuration_writes_nothing(self):
        path = self.target / ".agents" / "quenching.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xff{")
        code, out = self.refusal("--write")
        self.assertEqual((2, "ct-deploy-config"), (code, out["code"]), out)
        self.assertEqual([path], [p for p in (self.target / ".agents").rglob("*")])

    def test_the_file_carries_the_constants_the_resolved_git_keys_and_the_generated_surface(self):
        git = {"subjectPatterns": ["^plan/\\d+-"], "branchPattern": "^plan/", "protectBranches": True,
               "integrationBranch": "develop", "releaseBranch": "main", "worktreeGuard": True,
               "testRequired": {"code": ["src/**"], "tests": ["tests/**"]},
               "promotion": "selective", "ignored": 1}
        self.configure({"git": git})
        self.assertEqual(0, self.deploy("--write"))
        document = self.written()
        self.assertEqual(rules.VERSION, document["version"])
        self.assertEqual(rules.CONSTANTS, document["constants"])
        self.assertEqual(rules.EDITS, document["edits"])
        self.assertEqual({key: git[key] for key in rules.GIT_KEYS}, document["git"])
        self.assertIn(".agents/quenching/", document["generated"]["prefixes"])
        hooks = self.target / ".agents/quenching/assets/hooks"
        self.assertTrue((hooks / "_rules.py").is_file())
        self.assertFalse((hooks / "guard-edits.json").exists())

    def test_every_generated_entry_lives_under_a_dot_directory(self):
        """`guard-edits` reads `rules.json` only for a path whose first segment starts with a dot."""
        self.configure({"projections": list(PROJECTIONS)})
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, deploy_main(["--target", str(self.target), "--modules", "all",
                                             "--write", "--json"]))
        generated = self.written()["generated"]
        entries = generated["prefixes"] + generated["files"]
        self.assertTrue(any(entry.startswith(".github/") for entry in entries), entries)
        self.assertEqual([], [entry for entry in entries if not entry.startswith(".")],
                         "quenching/assets/hooks/guard-edits.py `generated()` skips `rules.json` "
                         "for any path that does not start with a dot, so these entries would "
                         "lose the guard's protection without a warning")
        guard = self.installed_guard()
        unguarded = ([rel for rel in generated["files"] if not guard.generated(str(self.target), rel)]
                     + [prefix for prefix in generated["prefixes"]
                        if not guard.generated(str(self.target), prefix + "x")])
        self.assertEqual([], unguarded, "the installed guard-edits.py `generated()` does not "
                                        "recognize these generated entries")

    def installed_guard(self):
        """The `guard-edits.py` this deploy installed, loaded by path from the target."""
        modules = mock.patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        sys.modules.pop("quenching_hook_rules", None)
        path = self.target / ".agents/quenching/assets/hooks/guard-edits.py"
        spec = importlib.util.spec_from_file_location("quenching_installed_guard_edits", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_legacy_home_wins_and_an_unreadable_file_declares_nothing(self):
        self.configure({"git": {"branchPattern": "agents"}})
        self.configure({"git": {"branchPattern": "legacy"}}, ".claude/quenching.json")
        self.assertEqual({"branchPattern": "legacy"}, rules.git_settings(self.target))
        (self.target / ".claude/quenching.json").write_text("{", encoding="utf-8")
        self.assertEqual({}, rules.git_settings(self.target))

    def test_a_change_to_the_declaration_is_drift_until_the_next_write(self):
        self.configure({"git": {"branchPattern": "^a/"}})
        self.assertEqual(0, self.deploy("--write"))
        self.assertEqual(0, self.deploy("--check"))
        self.configure({"git": {"branchPattern": "^b/"}})
        self.assertNotEqual(0, self.deploy("--check"))
        self.assertEqual(0, self.deploy("--write"))
        self.assertEqual({"branchPattern": "^b/"}, self.written()["git"])
        self.assertEqual(0, self.deploy("--check"))

    def test_without_a_declaration_the_seed_stands_for_the_absent_file(self):
        self.assertEqual({}, rules.git_settings(self.target, '{"shared": {"git": {}}}'))
        self.assertEqual({"protectBranches": True},
                         rules.git_settings(self.target,
                                            '{"shared": {"git": {"protectBranches": true}}}'))


class EditRules(unittest.TestCase):
    """`edits` carries the values `guard-edits.py` judges by, so the plugin copies none."""

    def test_edits_equal_the_constants_of_guard_edits_and_the_leak_patterns(self):
        path = PLUGIN_ROOT / "assets" / "hooks" / "guard-edits.py"
        spec = importlib.util.spec_from_file_location("edit_rules_guard_edits", path)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        from quenching.common import leak_patterns
        edits = rules.EDITS
        self.assertEqual(list(guard.CONFIGS), edits["configs"])
        self.assertEqual(guard.SKILL_SOURCES, edits["skillSources"])
        self.assertEqual(list(guard.IMPORT_MEMORY), edits["importMemory"])
        self.assertEqual(list(guard.FORK_ALLOWED), edits["forkAllowed"])
        self.assertEqual({"source": guard.FORK.pattern, "flags": "m"}, edits["fork"])
        self.assertEqual({"source": guard.FORK_KEYED.pattern, "flags": "m"}, edits["forkKeyed"])
        self.assertEqual({"source": guard.HAIKU.pattern, "flags": "i"}, edits["haiku"])
        self.assertEqual(list(leak_patterns.GENERIC_PATTERNS), list(edits["leak"]["patterns"]))
        for label, pattern in leak_patterns.GENERIC_PATTERNS.items():
            self.assertEqual(pattern.pattern, edits["leak"]["patterns"][label]["source"])
        self.assertEqual(leak_patterns.EXEMPT_PATH.pattern, edits["leak"]["exempt"]["source"])
        for key, pattern in (("sample", leak_patterns.SAMPLE_MARK), ("note", leak_patterns.SAMPLE_NOTE),
                             ("edge", leak_patterns.VALUE_EDGE)):
            self.assertEqual(pattern.pattern, edits["leak"][key]["source"], key)


if __name__ == "__main__":
    unittest.main()
