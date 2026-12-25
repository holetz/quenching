"""Exercise the real functional harness, over deployed boxes, with a deterministic, contaminated CLI.

The fake emits correct tool calls even when an unrelated plugin is loaded: checking
the expected calls alone cannot prove that a session was isolated.
"""

import _paths  # noqa: F401
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _tools import WINDOWS, bash  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "quenching/assets/checks/functional-checks.sh"
BASH = bash()


def _msys(path) -> str:
    """`C:\\a\\b` as Git Bash spells it, `/c/a/b`."""
    windows = pathlib.PureWindowsPath(path)
    return "/" + windows.drive[0].lower() + windows.as_posix()[len(windows.drive):]


def write_fake_claude(folder: pathlib.Path) -> None:
    """The fake `claude` the harness finds on PATH from inside bash.

    Git Bash looks a bare name up as itself or `.exe`, never `.cmd`, and runs a `#!/bin/sh` file
    it finds: on Windows the fake is that shell script handing over to this interpreter."""
    fake = folder / "claude"
    if WINDOWS:
        body = folder / "claude.py"
        body.write_text(FAKE, encoding="utf-8")
        fake.write_text(f'#!/bin/sh\nexec "{_msys(sys.executable)}" "{_msys(body)}" "$@"\n',
                        encoding="utf-8")
    else:
        fake.write_text(f"#!{sys.executable}\n" + FAKE, encoding="utf-8")
    fake.chmod(0o755)
FAKE = r'''
import json, os, pathlib, sys
args = sys.argv[1:]
cwd = pathlib.Path.cwd()
isolated = "--setting-sources" in args and args[args.index("--setting-sources") + 1] == "project"
with open(os.environ["PROBE_LOG"], "a") as log:
    log.write(json.dumps({"isolated": isolated, "plugin_dir": "--plugin-dir" in args,
                          "deployed": (cwd / ".agents/quenching/assets/bin/cq").is_file()}) + "\n")
plugins = [{"name": "cli", "path": "builtin"}]
if not isolated or os.environ.get("FOREIGN_PLUGIN"):
    plugins.append({"name": "unrelated", "path": "/plugins/cache/unrelated/1"})
skills = sorted(p.name for p in (cwd / ".claude/skills").iterdir()) if (cwd / ".claude/skills").is_dir() else []
mode = os.environ.get("REGISTRY_MODE", "valid")
if mode != "missing":
    print(json.dumps({"type": "system", "subtype": "init",
                      "plugins": plugins if mode == "valid" else ["not an object"],
                      "slash_commands": skills}))
print(json.dumps({"type": "queue-operation", "message": "a string, not an object"}))
prompt = args[args.index("--setting-sources") + 2] if isolated else args[-1]
if prompt.startswith("/quenching-align") and not prompt.startswith("/quenching-align status"):
    # The align follows the front's reference inline (ADR 0023).
    tool, data = "Read", {"file_path": str(cwd / ".agents/quenching/references/knowledge-align/align.md")}
    if os.environ.get("ALIGN_CAP"):
        # The session ran, but hit the turn cap before it reached the front.
        tool, data = "Read", {"file_path": str(cwd / "README.md")}
        print(json.dumps({"type": "result", "subtype": "error_max_turns"}, separators=(",", ":")))
elif prompt.startswith("/quenching-"):
    tool, data = "Read", {"file_path": str(cwd / ".agents/quenching/references/selftest.md")}
else:
    target = "quenching-specs"
    if prompt.startswith("add a standard"):
        target = "quenching-knowledge"
    elif prompt.startswith("set up something"):
        target = "quenching-components"
    elif prompt.startswith("I want something"):
        target = "quenching-components"
    tool, data = "Skill", {"skill": target}
print(json.dumps({"message": {"content": [{"type": "tool_use", "name": tool, "input": data}]}}))
'''


class FunctionalSessionIsolation(unittest.TestCase):
    def run_harness(self, *, foreign=False, registry="valid", align_cap=False, only="1,2,3,4"):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            write_fake_claude(folder)
            config = folder / "profile"
            config.mkdir()
            settings = config / "settings.json"
            original = '{"enabledPlugins":{"unrelated@example":true}}\n'
            settings.write_text(original, encoding="utf-8")
            log = folder / "calls.jsonl"
            env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
                   "CLAUDE_CONFIG_DIR": str(config), "PROBE_LOG": str(log),
                   "REGISTRY_MODE": registry, "GIT_CONFIG_COUNT": "2",
                   "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "Test",
                   "GIT_CONFIG_KEY_1": "user.email", "GIT_CONFIG_VALUE_1": "test@example.invalid"}
            env.pop("FOREIGN_PLUGIN", None)
            if foreign:
                env["FOREIGN_PLUGIN"] = "1"
            env.pop("ALIGN_CAP", None)
            if align_cap:
                env["ALIGN_CAP"] = "1"
            # The harness compares the spec-store refs of the repository it measures before and
            # after the routing probes. Pointing it at the shared checkout would race with any
            # parallel test (pytest-xdist) that moves a ref there, so measure a private copy.
            repo = folder / "repo"
            # The harness never reads `quenching/tests` (the suite's own 300+ files); copying
            # them was most of each case's cost.
            source = ROOT / "quenching"
            skip = shutil.ignore_patterns("__pycache__", ".pytest_cache")
            shutil.copytree(source, repo / "quenching",
                            ignore=lambda d, names: set(skip(d, names)) | (
                                {"tests"} if pathlib.Path(d) == source else set()))
            subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
            run = subprocess.run([BASH, str(SCRIPT), "--only", only, str(repo)],
                                 env=env, capture_output=True, text=True, encoding="utf-8")
            calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(settings.read_text(encoding="utf-8"), original)
            return run, calls

    def test_every_probe_excludes_user_settings_and_keeps_the_checkout(self):
        run, calls = self.run_harness()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(len(calls), 9)
        self.assertTrue(all(call["isolated"] for call in calls), calls)
        self.assertFalse(any(call["plugin_dir"] for call in calls), calls)
        self.assertTrue(all(call["deployed"] for call in calls), calls)

    def test_foreign_plugin_fails_even_with_the_expected_tool_calls(self):
        run, _ = self.run_harness(foreign=True)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("unrelated", run.stdout)

    def test_missing_or_malformed_registry_is_inconclusive(self):
        for registry in ("missing", "malformed"):
            with self.subTest(registry=registry):
                # An unreadable registry measures nothing in any check: one is enough.
                run, _ = self.run_harness(registry=registry, only="1")
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn("nothing could be measured", run.stdout)

    def test_one_inconclusive_assertion_beside_passing_ones_is_not_a_pass(self):
        run, _ = self.run_harness(align_cap=True)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("SKIP   invoked no retired plugin-namespaced skill name", run.stdout)
        self.assertIn("2 assertion(s) inconclusive", run.stdout)

    def test_selfcheck_rejects_an_unfiltered_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = pathlib.Path(tmp) / "functional-checks.sh"
            source = SCRIPT.read_text(encoding="utf-8")
            source = source.replace(' --setting-sources project', '', 1)
            script.write_text(source, encoding="utf-8")
            run = subprocess.run([BASH, str(script), "--selfcheck", str(ROOT)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
