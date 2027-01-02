"""A process started on old code never gets its lean rows accepted by new code."""
import _paths  # noqa: F401
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ASSETS = pathlib.Path(__file__).resolve().parents[1] / "assets"

# The long-lived server: imports first, waits, then writes a row the way `list --lean` does.
OLD = """
import sys
import quenching.specs.backends.git
from quenching.specs.backends.lean_cache import LeanCache
print("ready", flush=True)
sys.stdin.readline()
cache = LeanCache(sys.argv[1])
cache.put("plans:abc", {"title": "old derivation"})
cache.save({"plans:abc"})
"""

NEW = """
import sys
import quenching.specs.backends.git
from quenching.specs.backends.lean_cache import LeanCache
print(LeanCache(sys.argv[1]).get("plans:abc", ["title"]))
"""


class OldProcessRows(unittest.TestCase):
    def served_after_editing(self, source: str | None) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            skip = shutil.ignore_patterns("__pycache__")
            shutil.copytree(ASSETS / "bin" / "quenching", root / "bin" / "quenching", ignore=skip)
            shutil.copytree(ASSETS / "specs", root / "specs", ignore=skip)
            run = [sys.executable, "-B", "-c"]
            with subprocess.Popen([*run, OLD, tmp], cwd=root / "bin", text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as old:
                self.assertEqual(old.stdout.readline(), "ready\n")
                if source:
                    with open(root / "bin" / "quenching" / source, "a", encoding="utf-8") as fh:
                        fh.write("\n# the derivation changed\n")
                old.communicate("go\n", timeout=60)
            self.assertEqual(old.returncode, 0)
            new = subprocess.run([*run, NEW, tmp], cwd=root / "bin", capture_output=True,
                                 text=True, timeout=60, check=True)
            return new.stdout.strip()

    def test_a_row_is_served_while_the_code_is_the_same(self):
        self.assertIn("old derivation", self.served_after_editing(None))

    def test_a_row_of_older_code_is_not_served(self):
        for source in ("specs/backends/git.py", "specs/backends/tree.py", "specs/backends/pg_rows.py", "specs/parse/derive.py",
                       "specs/findings.py", "specs/elements.py", "specs/activity.py",
                       "common/frontmatter.py", "common/text.py"):
            with self.subTest(source=source):
                self.assertEqual(self.served_after_editing(source), "None")


if __name__ == "__main__":
    unittest.main()
