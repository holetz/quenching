"""A common `cq` call imports a bounded set of modules and none of the heavy ones.

Every `cq` call starts a new interpreter, so each module imported on the way in is paid again and
re-scanned by the antivirus on every call. The count is the stable measure (milliseconds vary with
the machine); the named modules are the ones a pillar once pulled in through an eager import."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"

# Unique modules of `specs status`, the larger of the two paths, with `-S`: 208 on 3.11, 206 on 3.12,
# 209 on 3.13, 219 on 3.14. The standard library's imports are what move it; the package's own stay
# at 80 on all four, so they get their own ceiling. Each ceiling is the worst measure plus 1.
MODULE_CEILING = 220
PACKAGE_CEILING = 81
FORBIDDEN = ("http.server", "http.client", "email", "socket", "statistics", "decimal",
             "quenching.mcp.catalog")  # the verb suggestion's, on a usage error alone


def imported_modules(*argv: str) -> set[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    # `-S` skips `site`: a bare interpreter loads `_distutils_hack`, `apport_python_hook` and
    # `usercustomize` that the gate's venv python does not, which moved the count by 2 (232 vs 230).
    result = subprocess.run([sys.executable, "-S", "-X", "importtime", str(CQ), *argv],
                            capture_output=True, env=env, timeout=120)
    lines = result.stderr.decode("utf-8", "replace").splitlines()
    # A set: `importtime` prints a second line for a module imported again.
    return {line.rsplit("|", 1)[1].strip() for line in lines
            if line.startswith("import time:") and line.count("|") == 2
            and line.split("|")[0].split(":", 1)[1].strip().isdigit()}


class CqImportBudget(unittest.TestCase):
    def assert_budget(self, modules: set[str]) -> None:
        self.assertTrue(modules, "no `-X importtime` output was parsed")
        self.assertLessEqual(len(modules), MODULE_CEILING, f"{len(modules)} modules imported")
        package = [m for m in modules if m.split(".")[0] == "quenching"]
        self.assertLessEqual(len(package), PACKAGE_CEILING, f"{len(package)} package modules imported")
        heavy = sorted(modules & set(FORBIDDEN))
        self.assertEqual(heavy, [], f"imported eagerly on a common call: {heavy}")

    def test_specs_help_stays_inside_the_budget(self):
        self.assert_budget(imported_modules("specs", "--help"))

    def test_specs_status_stays_inside_the_budget(self):
        with tempfile.TemporaryDirectory() as root:
            self.assert_budget(imported_modules("specs", "status", "--root", root, "--json"))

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
