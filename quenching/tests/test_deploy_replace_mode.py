"""The temporary `_replace` writes is never more open than the file it becomes."""
from __future__ import annotations

import os
import pathlib
import stat
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.deploy import cli as deploy_cli

NEW = b'{"token": "new"}\n'


class ReplaceMode(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = pathlib.Path(tmp.name)
        self.addCleanup(os.umask, os.umask(0o022))

    def existing(self, mode):
        path = self.folder / f"{mode:o}.json"
        path.write_bytes(b"old\n")
        path.chmod(mode)
        return path

    def mode_of(self, path):
        return stat.S_IMODE(path.stat().st_mode)

    @unittest.skipIf(os.name == "nt", "Windows has no group or other permission bits")
    def test_a_write_stopped_before_the_chmod_exposes_nothing(self):
        for umask in (0o022, 0o000):
            for passed in (None, 0o600):
                with self.subTest(umask=oct(umask), passed=passed):
                    os.umask(umask)
                    path = self.existing(0o600) if passed is None else self.folder / "new.json"
                    seen = []

                    def stopped(*_args):
                        seen.extend(self.mode_of(found) for found in self.folder.iterdir()
                                    if found.read_bytes() == NEW)
                        raise KeyboardInterrupt

                    with mock.patch.object(os, "chmod", stopped), \
                            self.assertRaises(KeyboardInterrupt):
                        deploy_cli._replace(path, NEW, passed)
                    self.assertEqual(1, len(seen))
                    self.assertEqual(0, seen[0] & 0o077, oct(seen[0]))
                    path.unlink(missing_ok=True)

    def test_an_existing_file_takes_the_bytes_and_keeps_its_mode(self):
        for mode in (0o600, 0o644, 0o755):
            with self.subTest(mode=oct(mode)):
                path = self.existing(mode)
                deploy_cli._replace(path, NEW)
                self.assertEqual(NEW, path.read_bytes())
                if os.name != "nt":
                    self.assertEqual(mode, self.mode_of(path))

    def test_a_new_file_takes_the_umask(self):
        for umask in (0o022, 0o000):
            with self.subTest(umask=oct(umask)):
                os.umask(umask)
                path = self.folder / f"new-{umask:o}.json"
                deploy_cli._replace(path, NEW)
                self.assertEqual(NEW, path.read_bytes())
                if os.name != "nt":
                    self.assertEqual(0o666 & ~umask, self.mode_of(path))


if __name__ == "__main__":
    unittest.main()
