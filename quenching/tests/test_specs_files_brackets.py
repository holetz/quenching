"""`files:` written as a list — `[a, b]`, with or without quotes — reads as the plain paths.

Spec 2412's conclude warned `sp-deploy-mirror-undeclared` for a mirror it HAD declared: the
list's last entry reached the mirror check as `….md]`. The parser now strips the wrapping
brackets and quotes, and `validate` refuses what it still cannot read (`sp-files-unreadable`)
instead of handing an executor a path that exists nowhere. The archive is not judged."""
import os
import pathlib
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # invoked by file path from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.validate import validate_spec
from quenching.specs.parse.tasks import _split_files, files_unreadable
from quenching.specs.schema import capture_form

REF = "quenching/references/specs-align/plugin-configuration.md"
MIRROR = ".agents/quenching/references/specs-align/plugin-configuration.md"


class Split(unittest.TestCase):
    def test_a_bracketed_list_reads_as_plain_paths(self):
        self.assertEqual(_split_files("[a.py, b/c.md]"), ["a.py", "b/c.md"])

    def test_wrapping_quotes_are_removed_and_the_annotation_kept(self):
        self.assertEqual(_split_files("[\"a.py\", 'b.md', `c.sh` (new), \"d.py (new)\"]"),
                         ["a.py", "b.md", "c.sh (new)", "d.py (new)"])

    def test_a_balanced_bracket_inside_a_path_is_kept(self):
        self.assertEqual(_split_files("app/[id].tsx, b.py"), ["app/[id].tsx", "b.py"])
        self.assertIsNone(files_unreadable("app/[id].tsx"))

    def test_what_still_cannot_be_read_is_named(self):
        self.assertIsNotNone(files_unreadable(_split_files("[a.py, b.py")[0]))
        self.assertIsNotNone(files_unreadable("a.py\""))
        self.assertIsNone(files_unreadable("a.py (new)"))


class Validate(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        os.makedirs(os.path.join(self.repo, os.path.dirname(MIRROR)))
        open(os.path.join(self.repo, MIRROR), "w").close()

    def tearDown(self):
        self._tmp.cleanup()

    def _codes(self, files: str, folder: str = "plans") -> list[str]:
        doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
               .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
        doc += f"\n## Tasks\n\n### 1. Build\n\n- [ ] 1.1 Ref\n      files: {files}\n"
        b = MemoryBackend()
        b.create_spec(folder, doc)
        return [f["code"] for f in validate_spec(b, b.list_specs()[0], repo=self.repo)]

    def test_the_2412_list_with_its_mirror_last_is_clean(self):
        codes = self._codes(f"[{REF}, {MIRROR}]")
        self.assertNotIn("sp-deploy-mirror-undeclared", codes)
        self.assertNotIn("sp-files-unreadable", codes)

    def test_an_unclosed_list_is_refused(self):
        self.assertIn("sp-files-unreadable", self._codes(f"[{REF}, {MIRROR}"))

    def test_the_archive_is_not_judged(self):
        self.assertNotIn("sp-files-unreadable", self._codes(f"[{REF}, {MIRROR}", folder="archive"))


if __name__ == "__main__":
    unittest.main()
