"""The suite's own two properties: it collects something, and it needs nothing installed.

"Dependency-free stdlib Python" is the repo's oldest claim about its tools and it was never
measured — an `import yaml` added anywhere would have shipped, and the first person to find out
would be a user whose target repo has no PyYAML. `test_no_external_imports` turns the claim into
an assertion over the AST of every module the plugin ships and every module this suite runs.

`test_discovery_is_not_empty` covers the failure mode this suite is otherwise blind to: a run that
collects zero tests exits 0 and reads exactly like a run where everything passed.
"""

import ast
import concurrent.futures
import functools
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — the git isolation must exist before any test runs git alone
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

TESTS_DIR = pathlib.Path(__file__).resolve().parent
PLUGIN_ROOT = TESTS_DIR.parent
PACKAGE_DIR = PLUGIN_ROOT / "assets" / "bin" / "quenching"

def first_party() -> set[str]:
    """Names that resolve only because the suite runs from this repository.

    `tests/` joins `sys.path` through `discover`, and the repository root through `_paths.py`, which
    every test module imports first — `scripts` is this repository's own tooling, not a dependency.
    Derived from disk rather than listed: a hard-coded allowlist makes every new helper in
    `tests/` look like an external dependency, and the cheapest way out of that is to reach the
    helper through `importlib` — evading this check instead of satisfying it.
    """
    return {"quenching", "scripts"} | {path.stem for path in TESTS_DIR.glob("*.py")}


def top_level_imports(source: str) -> set[str]:
    """The root name of every module a file imports, ignoring relative imports."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


MODULE_CLEANUP_PROBE = {
    "pytest.ini": "[pytest]\n",
    "_paths.py": "",  # conftest imports it; the probe needs none of the isolation
    "_environment.py": "def watch():\n    pass\n",  # nor the watch on the environment
    "test_a.py": """
import builtins, unittest
def boom():
    raise RuntimeError("cleanup boom")
def setUpModule():
    builtins.probe = "swapped"
    unittest.addModuleCleanup(delattr, builtins, "probe")
    if RAISE:
        unittest.addModuleCleanup(boom)
def tearDownModule():
    assert builtins.probe == "swapped"  # cleanups run after this, as in unittest
class A(unittest.TestCase):
    def test_a(self):
        self.assertEqual("swapped", builtins.probe)
""",
    "test_b.py": """
import builtins, unittest
class B(unittest.TestCase):
    def test_b(self):
        self.assertFalse(hasattr(builtins, "probe"))
""",
}


class ModuleCleanups(unittest.TestCase):
    """`conftest.py` makes pytest run what `addModuleCleanup` registered."""

    def run_probe(self, raising: bool) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            for name, text in MODULE_CLEANUP_PROBE.items():
                (root / name).write_text(text.replace("RAISE", str(raising)), encoding="utf-8")
            conftest = (TESTS_DIR / "conftest.py").read_text(encoding="utf-8")
            (root / "conftest.py").write_text(conftest, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", "-p", "no:cacheprovider",
                 "test_a.py", "test_b.py"],
                cwd=root, capture_output=True, text=True, timeout=120)

    def test_a_module_cleanup_runs_before_the_next_module(self):
        done = self.run_probe(raising=False)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def test_a_raising_cleanup_fails_the_run_once(self):
        done = self.run_probe(raising=True)
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn("2 passed, 1 error", done.stdout)
        self.assertIn("cleanup boom", done.stdout)


class SuiteIntegrity(unittest.TestCase):
    def test_no_external_imports(self):
        """Every module the plugin ships, and every module this suite runs, imports stdlib only."""
        files = sorted(PACKAGE_DIR.rglob("*.py")) + sorted(TESTS_DIR.glob("*.py"))
        self.assertTrue(files, "no python files found to inspect")
        allowed = sys.stdlib_module_names | first_party()
        for path in files:
            with self.subTest(path=str(path.relative_to(PLUGIN_ROOT))):
                foreign = sorted(top_level_imports(path.read_text(encoding="utf-8")) - allowed)
                self.assertEqual([], foreign)

    def test_discovery_is_not_empty(self):
        """`discover -s tests` collects tests — an empty run is a green that proves nothing."""
        suite = unittest.defaultTestLoader.discover(str(TESTS_DIR), top_level_dir=str(TESTS_DIR))
        self.assertGreater(suite.countTestCases(), 0)
        self.assertEqual([], unittest.defaultTestLoader.errors)


class GitIsolation(unittest.TestCase):
    """The suite reads this configuration instead of the machine's — and proves it with git."""

    def test_the_global_file_replaces_the_machines(self):
        import _paths  # noqa: F401  — the import is what exports it

        global_file = pathlib.Path(os.environ["GIT_CONFIG_GLOBAL"])
        text = global_file.read_text(encoding="utf-8")
        self.assertEqual("1", os.environ.get("GIT_CONFIG_NOSYSTEM"))
        self.assertIn("defaultBranch = main", text)
        self.assertIn("fsync = none", text)
        self.assertNotIn("user", text)  # identity stays per repository, never command scope
        run_root = os.environ.get("QUENCHING_TEST_TMPROOT") or os.environ["TMPDIR"]
        self.assertTrue(global_file.is_relative_to(pathlib.Path(run_root)), global_file)

    def test_a_fresh_repository_inherits_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            head = subprocess.run(["git", "-C", tmp, "symbolic-ref", "--short", "HEAD"],
                                  check=True, capture_output=True, text=True).stdout.strip()
            fsync = subprocess.run(["git", "-C", tmp, "config", "--get", "core.fsync"],
                                   check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual("main", head)
        self.assertEqual("none", fsync)

    def test_a_repository_setting_beats_the_global_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "config", "init.defaultBranch", "trunk"], check=True)
            read = subprocess.run(["git", "-C", tmp, "config", "--get", "init.defaultBranch"],
                                  check=True, capture_output=True, text=True).stdout.strip()
        self.assertEqual("trunk", read)


BIN = PLUGIN_ROOT / "assets" / "bin"
OPTIONAL = ("design", "ops", "proof", "toolchain", "delivery", "opensource", "security")
COMBINATIONS = ("core", *(f"core,{name}" for name in OPTIONAL))

# An import of a module a combination does not ship, outside `try/except ImportError`, and why it
# cannot fail there: (deployed file, module). An entry no combination produces any more is refused.
_PILLAR = "PILLARS row: cq refuses an absent pillar by name before importing it"
UNSHIPPED_OK = {
    **{("cq", f"quenching.{name}"): _PILLAR
       for name in ("design.cli", "ops.cli", "proof.cli", "delivery.cli", "toolchain.cli",
                    "security", "opensource.cli")},
    ("quenching/mcp/catalog.py", "quenching.security"):
        "only on the `leak` row, a verb of quenching-security: no such tool without the module",
    **{("quenching/specs/commands/validate.py", name):
        "the name compared with ModuleNotFoundError.name, not an import"
       for name in ("quenching.proof", "quenching.proof.config")},
}

# Run by a clean interpreter against the deployed `bin`: imports every module, then `--help` of
# every verb of every pillar the tree carries, walking each parser's subcommands.
PROBE = r"""
import argparse, contextlib, importlib, io, json, pathlib, runpy, sys, traceback
bin_dir = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(bin_dir))
failures, verbs = [], []
for path in sorted((bin_dir / "quenching").rglob("*.py")):
    parts = list(path.relative_to(bin_dir).with_suffix("").parts)
    name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
    try:
        importlib.import_module(name)
    except BaseException:
        failures.append(f"import {name}: {traceback.format_exc(limit=-1)}")
cq = runpy.run_path(str(bin_dir / "cq"), run_name="cq_probe")
seen = []
original = argparse.ArgumentParser.print_help
def record(self, file=None):
    seen.append(self)
    original(self, file)
argparse.ArgumentParser.print_help = record

def help_of(argv):
    seen.clear()
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cq["run"]([*argv, "--help"])
    except SystemExit as exc:
        code = exc.code
    except BaseException:
        code = traceback.format_exc(limit=-3)
    if code not in (0, None):
        failures.append(f"{' '.join(argv)} --help: {code} {err.getvalue()}")
        return
    verbs.append(" ".join(argv))
    for action in list(seen[-1]._actions) if seen else []:
        if isinstance(action, argparse._SubParsersAction):
            for name in action.choices:
                help_of([*argv, name])

for pillar in cq["PILLARS"]:
    if cq["present"](pillar):
        help_of([pillar])
for top in ("deploy", "doctor", "modules"):
    help_of([top])
sys.__stdout__.write(json.dumps({"failures": failures, "verbs": verbs}))
"""


def _dotted(base: pathlib.Path) -> set[str]:
    """Every module and namespace package under `base/quenching`."""
    names = set()
    for path in (base / "quenching").rglob("*.py"):
        parts = list(path.relative_to(base).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        names.update(".".join(parts[:end]) for end in range(1, len(parts) + 1))
    return names


@functools.cache
def _imports(relative: str, text: str, source: frozenset[str]) -> frozenset[tuple[str, bool]]:
    """(module, guarded) for each `quenching` import of one file, a string naming a source module
    included. Cached: the combinations deploy mostly the same files, and the parse is the cost."""
    tree = ast.parse(text)
    guarded = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(
                handler.type is None or re.search("ImportError|ModuleNotFoundError",
                                                  ast.unparse(handler.type))
                for handler in node.handlers):
            guarded.update(id(child) for stmt in node.body for child in ast.walk(stmt))
    found = set()
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            package = relative.split("/")[:-1]
            base = node.module or ""
            if node.level:
                base = ".".join([*package[:len(package) - node.level + 1],
                                 *([base] if base else [])])
            names = [base, *(f"{base}.{alias.name}" for alias in node.names
                             if f"{base}.{alias.name}" in source)]
        elif isinstance(node, ast.Constant) and node.value in source:
            names = [node.value]
        found.update((name, id(node) in guarded) for name in names
                     if name.split(".")[0] == "quenching")
    return frozenset(found)


def unshipped_imports(bin_dir: pathlib.Path, source: set[str]) -> set[tuple[str, str, bool]]:
    """(file, module, guarded) for each import, anywhere in a deployed file, of a module the tree
    lacks; a string naming a source module counts, since `import_module` takes one."""
    shipped, known = _dotted(bin_dir), frozenset(source)
    found = set()
    for path in [bin_dir / "cq", *(bin_dir / "quenching").rglob("*.py")]:
        relative = path.relative_to(bin_dir).as_posix()
        found.update((relative, name, guarded)
                     for name, guarded in _imports(relative, path.read_text(encoding="utf-8"), known)
                     if name not in shipped)
    return found


def _git(repo: pathlib.Path, *argv: str) -> None:
    subprocess.run(["git", "-C", str(repo), *argv], check=True, capture_output=True)


def _exercise(root: pathlib.Path, modules: str) -> dict:
    """Deploy `modules` into a clone of a local bare origin, then probe the deployed tree."""
    origin, target = root / "origin.git", root / "target"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid")):
        _git(target, "config", key, value)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}

    def run(*argv: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *argv], cwd=target, env=env, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)

    deployed = run(str(BIN / "cq"), "deploy", "--target", str(target), "--modules", modules,
                   "--write")
    if deployed.returncode:
        return {"failures": [f"deploy: {deployed.stdout}{deployed.stderr}"]}
    config = target / ".agents" / "quenching.json"
    config.write_text(json.dumps({**json.loads(config.read_text(encoding="utf-8")),
                                  "backend": "git"}), encoding="utf-8")
    _git(target, "remote", "add", "origin", str(origin))
    _git(target, "commit", "-q", "--allow-empty", "-m", "one")
    _git(target, "push", "-q", "origin", "HEAD")
    bin_dir = target / ".agents" / "quenching" / "assets" / "bin"
    probe = run("-I", "-c", PROBE, str(bin_dir))
    if probe.returncode:
        return {"failures": [f"probe: {probe.stderr}"]}
    report = json.loads(probe.stdout)
    rpc = "".join(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method,
                              "params": params}) + "\n" for ident, method, params in (
        (1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "t", "version": "1"}}),
        (2, "tools/list", {}),
        (3, "tools/call", {"name": "specs_read", "arguments": {"verb": "validate"}})))
    for argv, stdin in ((("specs", "new", "alpha", "--title", "Alpha"), "## Problem\n\nA problem.\n"),
                        (("specs", "validate"), ""), (("specs", "doctor"), ""),
                        (("specs", "status", "--spec", "1"), ""), (("specs", "list"), ""),
                        (("git", "state", "--json"), ""), (("mcp",), rpc)):
        done = run(str(bin_dir / "cq"), *argv, stdin=stdin)
        if done.returncode or "Traceback" in done.stderr:
            report["failures"].append(f"{' '.join(argv)}: exit {done.returncode} {done.stdout[:1500]}{done.stderr[:500]}")
        elif argv == ("mcp",):
            replies = {m.get("id"): m for m in map(json.loads, done.stdout.splitlines())}
            if not replies.get(2, {}).get("result", {}).get("tools"):
                report["failures"].append(f"mcp tools/list: {replies.get(2)}")
            if replies.get(3, {}).get("result", {}).get("isError", True):
                report["failures"].append(f"mcp specs_read validate: {replies.get(3)}")
    report["bin"] = bin_dir
    return report


class DeployedTreeImportsOnlyWhatItShips(unittest.TestCase):
    """The source tree has every module, so only a deploy shows an import of one it lacks."""

    def test_every_optional_module_has_a_combination(self):
        manifest = json.loads((PLUGIN_ROOT / "assets" / "modules.json").read_text("utf-8"))
        core = {"specs", "git", "knowledge", "components"}
        self.assertEqual({m["name"].removeprefix("quenching-") for m in manifest["modules"]}
                         - core, set(OPTIONAL))

    def test_every_deployed_combination_answers_and_explains_its_unshipped_imports(self):
        # One test on purpose: xdist would repeat a class-level deploy in every worker it reached.
        with tempfile.TemporaryDirectory() as tmp:
            roots = {m: pathlib.Path(tmp, m.replace(",", "-")) for m in COMBINATIONS}
            for root in roots.values():
                root.mkdir()
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures = {m: pool.submit(_exercise, root, m) for m, root in roots.items()}
                reports = {m: future.result() for m, future in futures.items()}
            source = _dotted(BIN)
            for report in reports.values():     # one at a time, so each file is parsed once
                if "bin" in report:
                    report["unshipped"] = unshipped_imports(report["bin"], source)
        seen = set()
        for modules, report in reports.items():
            found = report.get("unshipped", set())
            seen.update((file, name) for file, name, _ in found)
            with self.subTest(modules=modules):
                self.assertEqual(report["failures"], [])
                self.assertIn("specs validate", report["verbs"])
                self.assertEqual(sorted((f, n) for f, n, guarded in found
                                        if not guarded and (f, n) not in UNSHIPPED_OK), [])
        self.assertEqual(sorted(set(UNSHIPPED_OK) - seen), [], "stale UNSHIPPED_OK entry")

    def test_the_scan_sees_an_import_inside_a_function(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = pathlib.Path(tmp, "quenching")
            package.mkdir()
            pathlib.Path(tmp, "cq").write_text("", "utf-8")
            (package / "a.py").write_text(
                "def f():\n    from quenching import gone\n"
                "def g():\n    try:\n        import quenching.gone\n"
                "    except ImportError:\n        pass\n", "utf-8")
            found = unshipped_imports(pathlib.Path(tmp), {"quenching.gone"})
        self.assertEqual(sorted(found), [("quenching/a.py", "quenching.gone", False),
                                         ("quenching/a.py", "quenching.gone", True)])


if __name__ == "__main__":
    unittest.main()
