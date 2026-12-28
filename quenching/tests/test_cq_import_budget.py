"""A common `cq` call imports a bounded set of modules and none of the heavy ones.

Every `cq` call starts a new interpreter, so each module imported on the way in is paid again and
re-scanned by the antivirus on every call. The count is the stable measure (milliseconds vary with
the machine); the named modules are the ones a pillar once pulled in through an eager import."""
import _paths  # noqa: F401
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"

# Unique modules with `-S`, on 3.11 / 3.12 / 3.13 / 3.14. Each ceiling is the worst measure plus 1.
# The standard library's imports move the total; the package's own do not vary across the four.
# `specs status --root <empty dir>` refuses (exit 2): 186 / 184 / 187 / 197, package 61.
MODULE_CEILING = 198
PACKAGE_CEILING = 62
# `specs status --spec 1` on a git store (exit 0): 188 / 186 / 189 / 199, package 62.
STATUS_MODULE_CEILING = 200
STATUS_PACKAGE_CEILING = 63
FORBIDDEN = ("http.server", "http.client", "email", "socket", "statistics", "decimal",
             "quenching.mcp.catalog",  # the verb suggestion's, on a usage error alone
             "contextvars")  # `_contextvars`, the built-in, exports the same `ContextVar`

# What a git hook and `cq git --help` pay: `(module ceiling, package ceiling)`, the same worst
# measure of the four plus 1.
HOOK_CEILINGS = {"identity": (126, 15), "hooks": (128, 17), "help": (119, 12)}
LEAK_PACKAGE_CEILING = 22   # the verb and the scan it starts, together
HOOK_FORBIDDEN = ("typing", "difflib", "tempfile", "quenching.common.doctor", "quenching.common.brand",
                  # 3.14's `argparse` loads both itself
                  *(("dataclasses", "inspect") if sys.version_info < (3, 14) else ()))
HOOK_FORBIDDEN_PACKAGES = ("quenching.specs", "quenching.mcp")


def base_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}


def scratch_store(tmp: str) -> tuple[str, dict[str, str]]:
    """`(checkout, env)`: a git store with one spec. `origin` is a bare repository on disk and the
    user's git configuration is off, so no URL can lead `cq` to a tracker."""
    env = {k: v for k, v in base_env().items() if not k.startswith(("GIT_", "QUENCHING_"))}
    env.update(XDG_CACHE_HOME=os.path.join(tmp, "cache"), LOCALAPPDATA=os.path.join(tmp, "cache"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@example.test",
               GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@example.test")
    origin, work = os.path.join(tmp, "origin.git"), os.path.join(tmp, "work")

    def run(*argv: str, cwd: str = tmp) -> None:
        subprocess.run(argv, cwd=cwd, capture_output=True, env=env, timeout=120, check=True)

    run("git", "init", "-q", "--bare", origin)
    run("git", "init", "-q", work)
    run("git", "remote", "add", "origin", origin, cwd=work)
    os.makedirs(os.path.join(work, ".agents"))
    pathlib.Path(work, ".agents", "quenching.json").write_text('{"backend": "git"}', "utf-8")
    run(sys.executable, str(CQ), "specs", "new", "one", cwd=work)
    return work, env


def imported_modules(*argv: str, exit_code: int = 0, env: dict[str, str] | None = None,
                     cwd: str | None = None) -> set[str]:
    # `-S` skips `site`: a bare interpreter loads `_distutils_hack`, `apport_python_hook` and
    # `usercustomize` that the gate's venv python does not, which moved the count by 2 (232 vs 230).
    result = subprocess.run([sys.executable, "-S", "-X", "importtime", str(CQ), *argv],
                            capture_output=True, env=env or base_env(), timeout=120, cwd=cwd)
    # The exit says which path was measured: a refusal imports less than an answer.
    if result.returncode != exit_code:
        raise AssertionError(f"`cq {' '.join(argv)}` exited {result.returncode}, not {exit_code}: "
                             f"{result.stdout.decode('utf-8', 'replace')[-500:]}")
    lines = result.stderr.decode("utf-8", "replace").splitlines()
    # A set: `importtime` prints a second line for a module imported again.
    return {line.rsplit("|", 1)[1].strip() for line in lines
            if line.startswith("import time:") and line.count("|") == 2
            and line.split("|")[0].split(":", 1)[1].strip().isdigit()}


class CqImportBudget(unittest.TestCase):
    def assert_budget(self, modules: set[str], ceiling: int = MODULE_CEILING,
                      package_ceiling: int = PACKAGE_CEILING) -> None:
        self.assertTrue(modules, "no `-X importtime` output was parsed")
        self.assertLessEqual(len(modules), ceiling, f"{len(modules)} modules imported")
        package = [m for m in modules if m.split(".")[0] == "quenching"]
        self.assertLessEqual(len(package), package_ceiling, f"{len(package)} package modules imported")
        heavy = sorted(modules & set(FORBIDDEN))
        self.assertEqual(heavy, [], f"imported eagerly on a common call: {heavy}")

    def test_specs_help_stays_inside_the_budget(self):
        self.assert_budget(imported_modules("specs", "--help"))

    def test_specs_status_refusal_stays_inside_the_budget(self):
        with tempfile.TemporaryDirectory() as root:
            self.assert_budget(imported_modules("specs", "status", "--root", root, "--json",
                                                exit_code=2))

    def test_specs_status_of_a_spec_stays_inside_the_budget(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # Windows: git's read-only objects
            work, env = scratch_store(tmp)
            modules = imported_modules("specs", "status", "--spec", "1", "--root", work, "--json",
                                       env=env)
        self.assert_budget(modules, STATUS_MODULE_CEILING, STATUS_PACKAGE_CEILING)

    def assert_git_budget(self, modules: set[str], verb: str | None, package_ceiling: int) -> None:
        """Of the `git` package, only the pillar, its release parser and the verb's own module."""
        own = {"quenching.git", "quenching.git.release_parser"} | ({f"quenching.git.{verb}"} if verb else set())
        # `-X importtime` prints no line for a package `importlib.import_module` was asked for.
        self.assertEqual({m for m in modules if m.startswith("quenching.git")} | {"quenching.git"}, own)
        package = [m for m in modules if m.split(".")[0] == "quenching"]
        self.assertLessEqual(len(package), package_ceiling, f"{len(package)} package modules imported")
        heavy = sorted(m for m in modules if m.startswith(HOOK_FORBIDDEN_PACKAGES))
        self.assertEqual(heavy, [], f"imported on a git hook: {heavy}")

    def test_git_help_stays_inside_the_budget(self):
        modules = imported_modules("git", "--help")
        ceiling, package = HOOK_CEILINGS["help"]
        self.assertLessEqual(len(modules), ceiling, f"{len(modules)} modules imported")
        self.assert_git_budget(modules, None, package)
        self.assertEqual(sorted(modules & set(HOOK_FORBIDDEN)), [])

    def test_the_hook_verbs_stay_inside_the_budget(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            work, env = scratch_store(tmp)
            for verb, argv, exit_code in (("identity", ["identity", "--staged", "--root", work], 0),
                                          ("hooks", ["hooks", "--json"], 2)):
                with self.subTest(verb=verb):
                    # `hooks` takes no `--root`: it answers for the directory it runs in.
                    modules = imported_modules("git", *argv, exit_code=exit_code, env=env, cwd=work)
                    ceiling, package = HOOK_CEILINGS[verb]
                    self.assertLessEqual(len(modules), ceiling, f"{len(modules)} modules imported")
                    self.assert_git_budget(modules, verb, package)
                    self.assertEqual(sorted(modules & set(HOOK_FORBIDDEN)), [])
            # `leak` scans in a process of its own, which `-X importtime` does not reach; the variable
            # does. That child runs `site`, so only the package's modules are judged.
            modules = imported_modules("git", "leak", "--staged", "--root", work,
                                       env={**env, "PYTHONPROFILEIMPORTTIME": "1"})
            self.assertIn("quenching.common.leak", modules)
            self.assert_git_budget(modules, "identity", LEAK_PACKAGE_CEILING)

    def test_dispatch_resolves_each_row_to_a_function(self):
        sys.path.insert(0, str(CQ.parent))
        try:
            from quenching.specs.commands.cli import DISPATCH
            for verb in DISPATCH:
                self.assertTrue(callable(DISPATCH[verb]), verb)
        finally:
            sys.path.remove(str(CQ.parent))


if __name__ == "__main__":
    unittest.main()
